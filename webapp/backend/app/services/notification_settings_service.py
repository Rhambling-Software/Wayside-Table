"""Who wants to hear about what, and where (#655).

One module owns three questions, so that nothing else has to hold an opinion
about them:

1. **Which category does a kind belong to?** ``CATEGORY_FOR_KIND``. The grid a
   person sees has four rows, not twelve, because "sessions" is the unit people
   actually think in.
2. **Is this channel on for this person and category?** ``channel_enabled``.
   An absent settings row is the *default*, and the default is off — with one
   exception, below, that is the whole of this module's history.
3. **Is this channel even possible on this instance?** ``channel_availability``.
   Email needs SMTP; Discord DMs need a bot, and are not delivered at all yet.

The exception: ``(sessions, email)``
------------------------------------
Quest Board already had exactly one per-user email opt-in —
``users.recap_email_opt_in``, the post-session recap. The grid must not quietly
unsubscribe those people, and it must not become a second place where the same
fact is stored. So:

* migration ``f5a6b7c8d9eb`` writes an explicit ``(sessions, email, true)`` row
  for everyone who had opted in, and
* ``channel_enabled`` falls back to the column when there is no explicit row.

The fallback is not belt-and-braces for the migration; it is what makes a
schema built by ``create_all`` — the test suite's, which never runs migrations
— behave like a migrated one, the same self-healing idea as the built-in game
systems. It also means the column keeps being a meaningful default for a row
nobody has touched.

Writes go the other way through ``set_channel``: it writes the row *and*
mirrors the column when the cell is ``(sessions, email)``, so the old Profile
page and the new grid can never disagree about the same person. When the old
page goes (lane 1, PR 5) the mirror goes with it and the row stands alone.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.notification import (
    CampaignMute,
    NotificationCategory,
    NotificationChannel,
    NotificationKind,
    NotificationSetting,
)
from app.models.user import User

#: Which row of the grid each kind lives in. Every kind must appear here —
#: ``category_of`` raises rather than guessing, so a kind added without a home
#: fails loudly in a test instead of silently becoming unconfigurable.
CATEGORY_FOR_KIND: dict[NotificationKind, NotificationCategory] = {
    NotificationKind.session_scheduled: NotificationCategory.sessions,
    NotificationKind.session_confirmed: NotificationCategory.sessions,
    NotificationKind.session_cancelled: NotificationCategory.sessions,
    NotificationKind.vote_opened: NotificationCategory.sessions,
    NotificationKind.rsvp_requested: NotificationCategory.sessions,
    NotificationKind.calendar_invite: NotificationCategory.sessions,
    NotificationKind.wiki_suggestions: NotificationCategory.wiki,
    NotificationKind.summary_ready: NotificationCategory.wiki,
    NotificationKind.transcript_ready: NotificationCategory.gm_tasks,
    NotificationKind.member_joined: NotificationCategory.gm_tasks,
    NotificationKind.ownership_offer: NotificationCategory.gm_tasks,
    NotificationKind.ownership_answered: NotificationCategory.gm_tasks,
}

CATEGORIES: tuple[str, ...] = tuple(c.value for c in NotificationCategory)
CHANNELS: tuple[str, ...] = tuple(c.value for c in NotificationChannel)

#: The one cell whose default is a user column rather than ``false``.
_RECAP_CELL = (NotificationCategory.sessions.value, NotificationChannel.email.value)


def category_of(kind: NotificationKind | str) -> str:
    """The settings category for *kind*. Raises for a kind with no home."""
    key = NotificationKind(kind)
    try:
        return CATEGORY_FOR_KIND[key].value
    except KeyError:  # pragma: no cover — guarded by test_notification_kinds
        raise KeyError(f"No notification category is defined for kind {key.value!r}")


# ── Reading the grid ──────────────────────────────────────────────────────────


async def _explicit_rows(
    db: AsyncSession, user_ids: Iterable[uuid.UUID]
) -> dict[tuple[uuid.UUID, str, str], bool]:
    ids = list(user_ids)
    if not ids:
        return {}
    rows = await db.execute(
        select(
            NotificationSetting.user_id,
            NotificationSetting.category,
            NotificationSetting.channel,
            NotificationSetting.enabled,
        ).where(NotificationSetting.user_id.in_(ids))
    )
    return {(r.user_id, r.category, r.channel): r.enabled for r in rows}


async def _recap_defaults(
    db: AsyncSession, user_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, bool]:
    ids = list(user_ids)
    if not ids:
        return {}
    rows = await db.execute(
        select(User.id, User.recap_email_opt_in).where(User.id.in_(ids))
    )
    return {r.id: bool(r.recap_email_opt_in) for r in rows}


async def channel_enabled(
    db: AsyncSession,
    user_id: uuid.UUID,
    category: str,
    channel: str,
) -> bool:
    """Whether *user_id* wants *category* news on *channel*.

    Says nothing about whether the channel works on this instance, or whether
    the campaign is muted — ``deliver_notification`` checks all three, in that
    order, and each answers a different question.
    """
    enabled = await db.scalar(
        select(NotificationSetting.enabled).where(
            NotificationSetting.user_id == user_id,
            NotificationSetting.category == category,
            NotificationSetting.channel == channel,
        )
    )
    if enabled is not None:
        return bool(enabled)
    if (category, channel) == _RECAP_CELL:
        return bool(
            await db.scalar(select(User.recap_email_opt_in).where(User.id == user_id))
        )
    return False


async def enabled_user_ids(
    db: AsyncSession,
    user_ids: Iterable[uuid.UUID],
    category: str,
    channel: str,
) -> set[uuid.UUID]:
    """``channel_enabled`` for a crowd, in two queries rather than 2N.

    The recap email asks this about everyone who attended a session, so the
    N+1 shape matters.
    """
    ids = list(user_ids)
    if not ids:
        return set()
    explicit = await _explicit_rows(db, ids)
    fallback: dict[uuid.UUID, bool] = {}
    if (category, channel) == _RECAP_CELL:
        fallback = await _recap_defaults(db, ids)
    return {
        uid
        for uid in ids
        if explicit.get((uid, category, channel), fallback.get(uid, False))
    }


async def get_grid(db: AsyncSession, user_id: uuid.UUID) -> dict[str, dict[str, bool]]:
    """The whole four-by-two grid for one user, defaults filled in."""
    explicit = await _explicit_rows(db, [user_id])
    recap_default = (await _recap_defaults(db, [user_id])).get(user_id, False)
    grid: dict[str, dict[str, bool]] = {}
    for category in CATEGORIES:
        grid[category] = {}
        for channel in CHANNELS:
            default = recap_default if (category, channel) == _RECAP_CELL else False
            grid[category][channel] = bool(
                explicit.get((user_id, category, channel), default)
            )
    return grid


# ── Writing the grid ──────────────────────────────────────────────────────────


async def set_channel(
    db: AsyncSession,
    user: User,
    category: str,
    channel: str,
    enabled: bool,
) -> None:
    """Record one decision. The caller commits.

    Mirrors ``users.recap_email_opt_in`` for the one cell that has a column, so
    the old Profile page and the new grid cannot disagree. See the module
    docstring for why the mirror is temporary.
    """
    await db.execute(
        pg_insert(NotificationSetting)
        .values(
            user_id=user.id, category=category, channel=channel, enabled=bool(enabled)
        )
        .on_conflict_do_update(
            index_elements=["user_id", "category", "channel"],
            set_={"enabled": bool(enabled)},
        )
    )
    if (category, channel) == _RECAP_CELL:
        user.recap_email_opt_in = bool(enabled)


async def apply_grid(
    db: AsyncSession,
    user: User,
    grid: dict[str, dict[str, bool]],
) -> None:
    """Apply a partial grid — only the cells present are touched."""
    for category, channels in grid.items():
        for channel, enabled in channels.items():
            await set_channel(db, user, category, channel, enabled)


# ── What this instance can actually do ────────────────────────────────────────


async def channel_availability(db: AsyncSession) -> list[dict]:
    """Per channel: can this instance use it, and if not, why not.

    The settings page needs a reason, not a disabled toggle with no
    explanation — "off" and "impossible here" are different states and a
    self-hoster has to be able to tell which one they are looking at.
    """
    from app.services import settings_service

    smtp = await settings_service.get_smtp_config(db)
    bot_url = await settings_service.get_bot_url(db)
    bot_key = await settings_service.get_bot_api_key(db)
    bot_configured = bool(bot_url and bot_key)

    if bot_configured:
        # Deliberate: the adapter exists as an interface and the channel is
        # listed, but nothing delivers a Discord DM yet — that is a later PR.
        # Saying "available" here would let someone switch it on and then hear
        # nothing, which is worse than being told it is not ready.
        discord_why = "Discord messages are not delivered yet"
    else:
        discord_why = "The bot is not configured"

    return [
        {
            "id": NotificationChannel.email.value,
            "available": smtp is not None,
            "why": None if smtp is not None else "No mail server is configured",
        },
        {
            "id": NotificationChannel.discord_dm.value,
            "available": False,
            "why": discord_why,
        },
    ]


async def available_channel_ids(db: AsyncSession) -> set[str]:
    """Just the ids of the channels this instance can use."""
    return {c["id"] for c in await channel_availability(db) if c["available"]}


# ── Mutes ─────────────────────────────────────────────────────────────────────


async def muted_campaign_ids(db: AsyncSession, user_id: uuid.UUID) -> set[uuid.UUID]:
    """Campaigns this user has muted."""
    rows = await db.execute(
        select(CampaignMute.campaign_id).where(CampaignMute.user_id == user_id)
    )
    return set(rows.scalars().all())


async def filter_unmuted(
    db: AsyncSession,
    user_ids: Iterable[uuid.UUID],
    campaign_id: uuid.UUID | None,
) -> set[uuid.UUID]:
    """Of *user_ids*, those who have **not** muted *campaign_id*."""
    ids = set(user_ids)
    if campaign_id is None or not ids:
        return ids
    rows = await db.execute(
        select(CampaignMute.user_id).where(
            CampaignMute.campaign_id == campaign_id,
            CampaignMute.user_id.in_(list(ids)),
        )
    )
    return ids - set(rows.scalars().all())


async def is_muted(
    db: AsyncSession, user_id: uuid.UUID, campaign_id: uuid.UUID | None
) -> bool:
    if campaign_id is None:
        return False
    return (
        await db.scalar(
            select(CampaignMute.user_id).where(
                CampaignMute.user_id == user_id,
                CampaignMute.campaign_id == campaign_id,
            )
        )
    ) is not None


async def mute_campaign(
    db: AsyncSession, user_id: uuid.UUID, campaign_id: uuid.UUID
) -> None:
    """Mute, idempotently. The caller commits."""
    await db.execute(
        pg_insert(CampaignMute)
        .values(user_id=user_id, campaign_id=campaign_id)
        .on_conflict_do_nothing(index_elements=["user_id", "campaign_id"])
    )


async def unmute_campaign(
    db: AsyncSession, user_id: uuid.UUID, campaign_id: uuid.UUID
) -> None:
    """Unmute, idempotently. The caller commits."""
    await db.execute(
        delete(CampaignMute).where(
            CampaignMute.user_id == user_id,
            CampaignMute.campaign_id == campaign_id,
        )
    )


async def listed_mutes(db: AsyncSession, user_id: uuid.UUID) -> list[dict]:
    """Muted campaigns with their names, for the settings page.

    Trashed campaigns are left out: a mute on something the user can no longer
    see is not a setting they can act on.
    """
    rows = await db.execute(
        select(Campaign.id, Campaign.name)
        .join(CampaignMute, CampaignMute.campaign_id == Campaign.id)
        .where(CampaignMute.user_id == user_id, Campaign.deleted_at.is_(None))
        .order_by(Campaign.name)
    )
    return [{"campaign_id": r.id, "campaign_name": r.name} for r in rows]
