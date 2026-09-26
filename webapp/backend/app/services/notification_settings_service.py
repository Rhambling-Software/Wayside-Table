"""Who wants to hear about what, and where (#655).

One module owns three questions, so that nothing else has to hold an opinion
about them:

1. **Which category does a kind belong to?** ``CATEGORY_FOR_KIND``. The grid a
   person sees has a handful of rows, not twelve, because "sessions" is the
   unit people actually think in.
2. **Is this channel on for this person and category?** ``channel_enabled``.
   An absent settings row is the *default*, and the default is off — with one
   exception, below, that is the whole of this module's history.
3. **Is this channel even possible, here and for this person?**
   ``channel_availability``. Email needs SMTP. A Discord DM needs something
   that can send one at all — nothing can until lane 10 (#736), which is what
   ``CHANNELS_NOT_DELIVERED_YET`` says — and then the bot configured *and*
   this person's Discord link verified, which is a fact about them rather than
   about the instance, so the answer takes a user. D36 throughout: a control
   exists only where it can work, and HOME-6's grid draws no column it cannot
   honour.

The exception: ``(recaps, email)``
----------------------------------
Quest Board already had exactly one per-user email opt-in —
``users.recap_email_opt_in``, the post-session recap. The grid must not quietly
unsubscribe those people, and it must not become a second place where the same
fact is stored. So:

* migration ``f5a6b7c8d9eb`` writes an explicit ``(sessions, email, true)`` row
  for everyone who had opted in, ``b8c9d0e1f2a3`` moves those rows into the
  ``recaps`` category the grid draws (D48), and
* ``channel_enabled`` falls back to the column when there is no explicit row.

The fallback is not belt-and-braces for the migration; it is what makes a
schema built by ``create_all`` — the test suite's, which never runs migrations
— behave like a migrated one, the same self-healing idea as the built-in game
systems. It also means the column keeps being a meaningful default for a row
nobody has touched.

Writes go the other way through ``set_channel``: it writes the row *and*
mirrors the column when the cell is ``(recaps, email)``, so ``PATCH /api/me
{recap_email_opt_in}`` and the grid can never disagree about the same person.
The mirror goes when the column does.

Calendar invites are the fourth question, and the odd one out
-------------------------------------------------------------
``users.calendar_invite_opt_in`` is a column, not a grid cell: the thing it
switches on is a *file* attached to an email, not a notification with a bell
row behind it, and there is no in-app or Discord form of it to have a column
for (SH-133). It is exposed beside the grid — ``calendar_invites`` in the
settings payload — so HOME-6 can draw it as the mail-only row the drawing
shows, and it is offered only when the instance can send mail at all.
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
from app.models.platform_link import PlatformLink, PlatformType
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
    # The write-up afterwards, on its own row since D48 — it was in ``wiki``
    # because summarising feeds the wiki, which is a fact about the pipeline
    # and not about what the reader is being told.
    NotificationKind.summary_ready: NotificationCategory.recaps,
    NotificationKind.transcript_ready: NotificationCategory.gm_tasks,
    NotificationKind.transcript_failed: NotificationCategory.gm_tasks,
    NotificationKind.member_joined: NotificationCategory.gm_tasks,
    NotificationKind.ownership_offer: NotificationCategory.gm_tasks,
    NotificationKind.ownership_answered: NotificationCategory.gm_tasks,
    # Table rules & safety has something waiting (#121). The GM's to act on.
    NotificationKind.safety_waiting: NotificationCategory.gm_tasks,
    # "New threads, replies to you, and questions for you" (#654, T5(a)). The
    # row had no kinds until these, so switching its email on did nothing (D36).
    NotificationKind.thread_started: NotificationCategory.discussions,
    NotificationKind.thread_reply: NotificationCategory.discussions,
    NotificationKind.rumour_decided: NotificationCategory.discussions,
    NotificationKind.thread_widened: NotificationCategory.discussions,
    # The server itself being offered or handed on (D68) is the same shape as
    # a campaign's ownership changing hands — something to act on, addressed
    # to one person — so it shares campaign ownership's row rather than
    # getting one of its own.
    NotificationKind.server_ownership_offer: NotificationCategory.gm_tasks,
    NotificationKind.campaign_handed_on: NotificationCategory.gm_tasks,
}

CATEGORIES: tuple[str, ...] = tuple(c.value for c in NotificationCategory)
CHANNELS: tuple[str, ...] = tuple(c.value for c in NotificationChannel)

#: The one cell whose default is a user column rather than ``false``.
_RECAP_CELL = (NotificationCategory.recaps.value, NotificationChannel.email.value)

#: Channels nothing can send yet, whatever else is true about them.
#:
#: **One switch, two consumers.** ``channel_availability`` reports a channel in
#: here as unavailable, so nobody is offered a control that does nothing (D36);
#: ``app.tasks.notifications`` skips it before claiming a delivery row, so a
#: widening of availability can never spend a claim on a message that is not
#: sent. Taking ``discord_dm`` out of here when lane 10 (#736) builds the bot's
#: DM path turns both on at once, which is the point of there being one set.
CHANNELS_NOT_DELIVERED_YET: frozenset[str] = frozenset(
    {NotificationChannel.discord_dm.value}
)

#: What to say about a channel in that set. A reason, not a shrug: "not yet" is
#: a different fact from "not here" and from "not linked", and the settings
#: page has to be able to tell somebody which.
NOT_DELIVERED_YET_WHY = "Discord DMs arrive with a later release."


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


async def discord_dm_reachable(db: AsyncSession, user_id: uuid.UUID) -> bool:
    """Whether a Discord DM could reach *user_id*: a verified link, or not.

    A link that exists but has not been verified is not enough. Verification is
    the bot saying "this Discord account is that Quest Board account"; without
    it the id is something a person typed, and messaging it would be messaging
    a stranger.
    """
    return (
        await db.scalar(
            select(PlatformLink.id).where(
                PlatformLink.user_id == user_id,
                PlatformLink.platform == PlatformType.discord,
                PlatformLink.verified_at.isnot(None),
            )
        )
    ) is not None


async def channel_availability(
    db: AsyncSession, user: User | None = None
) -> list[dict]:
    """Per channel: can it be used here and for this person, and if not, why.

    The settings page needs a reason, not a disabled toggle with no
    explanation — "off" and "impossible here" are different states and a
    self-hoster has to be able to tell which one they are looking at.

    Email is the instance's answer alone. A Discord DM is three: **nothing can
    send one yet** (``CHANNELS_NOT_DELIVERED_YET``), and when something can,
    the bot has to be configured *and* this person's Discord has to be linked
    and verified — which is why *user* is a parameter. Without a *user* the
    answer is the instance's half only, which is what a caller with no
    particular reader in mind wants.

    **The first of the three wins, and that is D36.** A control exists only
    when it can work, and a switch nothing delivers cannot; so while the
    channel is in that set the answer is "not yet" whatever the bot and the
    link say, and HOME-6 draws no DM column at all. The bot and link checks
    below are still run and still right — they are the live path the day lane
    10 (#736) takes the channel out of the set, and they are tested that way.
    """
    from app.services import settings_service

    smtp = await settings_service.get_smtp_config(db)
    bot_url = await settings_service.get_bot_url(db)
    bot_key = await settings_service.get_bot_api_key(db)
    bot_configured = bool(bot_url and bot_key)

    linked = (
        await discord_dm_reachable(db, user.id)
        if (bot_configured and user is not None)
        else False
    )
    deliverable = NotificationChannel.discord_dm.value not in CHANNELS_NOT_DELIVERED_YET
    if not deliverable:
        discord_why: str | None = NOT_DELIVERED_YET_WHY
    elif not bot_configured:
        discord_why = "The bot is not configured"
    elif not linked:
        discord_why = "Link your Discord under Connected accounts"
    else:
        discord_why = None

    return [
        {
            "id": NotificationChannel.email.value,
            "available": smtp is not None,
            "why": None if smtp is not None else "No mail server is configured",
        },
        {
            "id": NotificationChannel.discord_dm.value,
            "available": deliverable and bot_configured and linked,
            "why": discord_why,
        },
    ]


async def available_channel_ids(db: AsyncSession, user: User | None = None) -> set[str]:
    """Just the ids of the channels that can be used for *user*."""
    return {c["id"] for c in await channel_availability(db, user) if c["available"]}


# ── Calendar invites, the column beside the grid ──────────────────────────────


async def mail_is_possible(db: AsyncSession) -> bool:
    """Whether this instance can send email at all."""
    from app.services import settings_service

    return (await settings_service.get_smtp_config(db)) is not None


async def calendar_invites(db: AsyncSession, user: User) -> dict[str, bool] | None:
    """The calendar-invites row of the grid, or ``None`` where there is no mail.

    ``None`` rather than ``{"email": False}``: on an instance that sends no
    mail there is no such choice to make, and Profile says so in its own words
    beside the calendar link (SH-133).
    """
    if not await mail_is_possible(db):
        return None
    return {NotificationChannel.email.value: bool(user.calendar_invite_opt_in)}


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

    ``muted_at`` rides along because the page says *since when* — "Muted since
    Friday: only the bell" (HOME-6) — and a mute with no date reads as a state
    somebody has always been in rather than a thing they did.
    """
    rows = await db.execute(
        select(Campaign.id, Campaign.name, CampaignMute.muted_at)
        .join(CampaignMute, CampaignMute.campaign_id == Campaign.id)
        .where(CampaignMute.user_id == user_id, Campaign.deleted_at.is_(None))
        .order_by(Campaign.name)
    )
    return [
        {"campaign_id": r.id, "campaign_name": r.name, "muted_at": r.muted_at}
        for r in rows
    ]
