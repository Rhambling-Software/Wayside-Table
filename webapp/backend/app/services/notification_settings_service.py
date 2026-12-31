"""Who wants to hear about what, and where (#655).

One module owns three questions, so that nothing else has to hold an opinion
about them:

1. **Which category does a kind belong to?** ``CATEGORY_FOR_KIND``. The grid a
   person sees has a handful of rows, not one per kind, because "sessions" is the
   unit people actually think in.
2. **Is this channel on for this person and category?** ``channel_enabled``.
   An absent settings row is the *default*, and the default is off — with one
   exception, below, that is the whole of this module's history.
3. **Is this channel even possible, here and for this person?**
   ``channel_availability``. Email needs SMTP. A Discord DM needs the bot
   configured, a bot build that says it can send DMs (lane 10, #736), *and*
   this person's Discord link verified, which is a fact about them rather than
   about the instance, so the answer takes a user. D36 throughout: a control
   exists only where it can work, and HOME-6's grid draws no column it cannot
   honour.

Two defaults are not "off" (lane 10): GM tasks × Discord DM is on (D151), and
a campaign with no Discord channel emails its members their session news
unless they have said otherwise (D153, ``wants``).

The exception: ``(recaps, email)``
----------------------------------
Wayside Table already had exactly one per-user email opt-in —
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
    # Whether sessions can be recorded (#1857).
    NotificationKind.ai_turned_on: NotificationCategory.sessions,
    NotificationKind.ai_turned_off: NotificationCategory.sessions,
    NotificationKind.added_to_campaign: NotificationCategory.sessions,
    NotificationKind.wiki_suggestions: NotificationCategory.wiki,
    # The write-up afterwards, on its own row since D48 — it was in ``wiki``
    # because summarising feeds the wiki, which is a fact about the pipeline
    # and not about what the reader is being told.
    NotificationKind.summary_ready: NotificationCategory.recaps,
    NotificationKind.transcript_ready: NotificationCategory.gm_tasks,
    NotificationKind.transcript_failed: NotificationCategory.gm_tasks,
    NotificationKind.voices_to_name: NotificationCategory.gm_tasks,
    NotificationKind.backup_failed: NotificationCategory.gm_tasks,
    NotificationKind.server_filling_up: NotificationCategory.gm_tasks,
    NotificationKind.erasure_finished: NotificationCategory.gm_tasks,
    NotificationKind.erasure_incomplete: NotificationCategory.gm_tasks,
    NotificationKind.admin_processing_again: NotificationCategory.gm_tasks,
    NotificationKind.admin_new_summary: NotificationCategory.gm_tasks,
    NotificationKind.admin_stopped_processing: NotificationCategory.gm_tasks,
    NotificationKind.admin_wiki_suggestions: NotificationCategory.gm_tasks,
    NotificationKind.vote_undecided: NotificationCategory.gm_tasks,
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
    # Lane 10 (#736). A reminder is session news like the rest (D153); the
    # two warnings that used to go to the whole table's channel are the GM's
    # (D151).
    NotificationKind.session_reminder: NotificationCategory.sessions,
    # The star-and-wish ask is the player's own choice (D161), but on its own
    # row under Sessions rather than sharing one (D232, O29): somebody who
    # wants "there is a session coming up" news but not "how was it" pings
    # would otherwise have no way to say so.
    NotificationKind.feedback_requested: NotificationCategory.session_feedback,
    NotificationKind.session_at_risk: NotificationCategory.gm_tasks,
    NotificationKind.audio_deletion_pending: NotificationCategory.gm_tasks,
    # Taking a reveal back is the GM's business (O10, lane 10 PR 4b).
    NotificationKind.reveal_taken_back: NotificationCategory.gm_tasks,
    # A handout shown to them (lane 8 PR 5, D61) — wiki news, like a
    # suggestion waiting to be reviewed.
    NotificationKind.handout_shown: NotificationCategory.wiki,
    # "Level n is waiting" (D255, #1007) is about a character's own page, so
    # it sits with the wiki's news — but no cell of the grid switches it:
    # it is the bell's only (``app.tasks.notifications.KINDS_IN_APP_ONLY``).
    NotificationKind.level_waiting: NotificationCategory.wiki,
    # An invitation to a new campaign (#125, Q190) is something addressed to
    # one person to act on, the same shape as an ownership offer, so it shares
    # that row (the grid has no row about joining).
    NotificationKind.campaign_invitation: NotificationCategory.gm_tasks,
}

CATEGORIES: tuple[str, ...] = tuple(c.value for c in NotificationCategory)
CHANNELS: tuple[str, ...] = tuple(c.value for c in NotificationChannel)

#: The one cell whose default is a user column rather than ``false``.
_RECAP_CELL = (NotificationCategory.recaps.value, NotificationChannel.email.value)

#: Cells that are **on** by default (D151): the GM's tasks by Discord DM. It
#: only ever matters once somebody has a verified Discord link — the column is
#: unavailable before that — so "on by default once a GM links Discord" is
#: this default plus availability, with nothing to switch at link time.
_DEFAULT_ON: frozenset[tuple[str, str]] = frozenset(
    {(NotificationCategory.gm_tasks.value, NotificationChannel.discord_dm.value)}
)

#: Session news emailed by default to the members of a campaign with no
#: Discord channel (D153): a time vote, confirmed, reminders, cancelled.
#: Default only — an explicit ``(sessions, email)`` row, on or off, wins —
#: and only for these kinds: everything else follows each person's settings.
NO_DISCORD_EMAIL_KINDS: frozenset[str] = frozenset(
    {
        NotificationKind.vote_opened.value,
        NotificationKind.session_confirmed.value,
        NotificationKind.session_reminder.value,
        NotificationKind.session_cancelled.value,
    }
)

#: Channels nothing can send yet, whatever else is true about them.
#:
#: **One switch, two consumers.** ``channel_availability`` reports a channel in
#: here as unavailable, so nobody is offered a control that does nothing (D36);
#: ``app.tasks.notifications`` skips it before claiming a delivery row, so a
#: widening of availability can never spend a claim on a message that is not
#: sent. Lane 10 (#736) built the bot's DM path and took ``discord_dm`` out;
#: whether a DM can go is now the bot's own answer (``bot_features``). The set
#: stays as the switch for the next channel that is built in halves.
CHANNELS_NOT_DELIVERED_YET: frozenset[str] = frozenset()

#: What to say about a channel in that set. A reason, not a shrug: "not yet" is
#: a different fact from "not here" and from "not linked", and the settings
#: page has to be able to tell somebody which.
NOT_DELIVERED_YET_WHY = "Discord DMs arrive with a later release."

#: The bot is configured and answering, but is a build that cannot send DMs.
BOT_TOO_OLD_WHY = "The bot needs updating to send DMs"
#: The bot is configured and has never answered this process.
BOT_NOT_ANSWERING_WHY = "The bot isn't answering"
#: The DM column stays, with one of these beside it, when Discord refused the
#: last DM. Which one is the bot's ``dm-status`` report (``closed`` /
#: ``no_shared_server``); ``DM_FAILED_WARNING`` is the fallback for a row with
#: no recorded reason or one this build does not know.
DM_FAILED_WARNING = (
    "Discord couldn't deliver your last message: allow DMs from the server's "
    "members, or rejoin it."
)
DM_CLOSED_WARNING = (
    "It refused the last direct message Wayside Table sent you: your DMs are "
    "closed to the server’s members. Allow direct messages from that server "
    "in Discord’s Privacy Settings, and the next one gets through."
)
DM_NO_SERVER_WARNING = (
    "You’re no longer in a Discord server with Wayside Table’s bot, so it can’t "
    "message you. Rejoin your campaign’s server, and the next one gets "
    "through."
)
_DM_WARNINGS: dict[str, str] = {
    "closed": DM_CLOSED_WARNING,
    "no_shared_server": DM_NO_SERVER_WARNING,
}


def campaign_has_discord_channel(campaign: Campaign | None) -> bool:
    """Whether the campaign's session news reaches a Discord channel (D153).

    The bot's notification channel (a guild *and* a channel — the bot posts to
    nothing with a guild alone), or the campaign's own webhook, which still
    posts confirmations and reminders.
    """
    if campaign is None:
        return False
    if campaign.guild_id and campaign.notification_channel_id:
        return True
    return bool(campaign.discord_webhook_url)


def _default(category: str, channel: str, recap_default: bool) -> bool:
    """What an absent settings row means for one cell."""
    if (category, channel) == _RECAP_CELL:
        return recap_default
    return (category, channel) in _DEFAULT_ON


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
    return (category, channel) in _DEFAULT_ON


async def wants(
    db: AsyncSession,
    user_id: uuid.UUID,
    kind: NotificationKind | str,
    channel: str,
    campaign: Campaign | None,
) -> bool:
    """Whether *user_id* wants this notification on *channel*.

    ``channel_enabled`` for the kind's category, with the one default that
    depends on the campaign rather than on the person (D153): a member of a
    campaign with no Discord channel is emailed its session news unless they
    have said otherwise.
    """
    category = category_of(kind)
    explicit = await db.scalar(
        select(NotificationSetting.enabled).where(
            NotificationSetting.user_id == user_id,
            NotificationSetting.category == category,
            NotificationSetting.channel == channel,
        )
    )
    if explicit is not None:
        return bool(explicit)
    if (
        channel == NotificationChannel.email.value
        and NotificationKind(kind).value in NO_DISCORD_EMAIL_KINDS
        and campaign is not None
        and not campaign_has_discord_channel(campaign)
    ):
        return True
    return await channel_enabled(db, user_id, category, channel)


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
        if explicit.get(
            (uid, category, channel),
            _default(category, channel, fallback.get(uid, False)),
        )
    }


async def get_grid(db: AsyncSession, user_id: uuid.UUID) -> dict[str, dict[str, bool]]:
    """The whole grid for one user, defaults filled in."""
    explicit = await _explicit_rows(db, [user_id])
    recap_default = (await _recap_defaults(db, [user_id])).get(user_id, False)
    grid: dict[str, dict[str, bool]] = {}
    for category in CATEGORIES:
        grid[category] = {}
        for channel in CHANNELS:
            default = _default(category, channel, recap_default)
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
    """Apply a partial grid — only the cells present, and of those only the
    ones that **change**, are written.

    The Notifications page sends its whole grid back on every save. Writing
    every cell would turn each default into an explicit row the first time
    somebody saved the page for any reason, and a default that is not a plain
    "off" would then be lost without anybody choosing to lose it: D153's
    "emailed unless you've turned Sessions email off" is a default that
    depends on the campaign, so the grid can only ever show it as off, and an
    echoed off must not become a decision.
    """
    current = await get_grid(db, user.id)
    for category, channels in grid.items():
        for channel, enabled in channels.items():
            if current.get(category, {}).get(channel) == bool(enabled):
                continue
            await set_channel(db, user, category, channel, enabled)


# ── What this instance can actually do ────────────────────────────────────────


async def verified_discord_link(
    db: AsyncSession, user_id: uuid.UUID
) -> PlatformLink | None:
    """*user_id*'s verified Discord link, or ``None``.

    A link that exists but has not been verified is not enough. Verification is
    the bot saying "this Discord account is that Wayside Table account"; without
    it the id is something a person typed, and messaging it would be messaging
    a stranger.
    """
    return await db.scalar(
        select(PlatformLink).where(
            PlatformLink.user_id == user_id,
            PlatformLink.platform == PlatformType.discord,
            PlatformLink.verified_at.isnot(None),
        )
    )


async def channel_availability(
    db: AsyncSession, user: User | None = None
) -> list[dict]:
    """Per channel: can it be used here and for this person, and if not, why.

    The settings page needs a reason, not a disabled toggle with no
    explanation — "off" and "impossible here" are different states and a
    self-hoster has to be able to tell which one they are looking at.

    Email is the instance's answer alone. A Discord DM is four, in this order:
    something in this build has to deliver it (``CHANNELS_NOT_DELIVERED_YET``,
    empty since lane 10); the bot has to be configured; the bot has to say it
    can send DMs (``features`` on its ``/identity``, #736 — an older bot
    cannot); and this person's Discord has to be linked and verified, which is
    why *user* is a parameter. Without a *user* the answer is the instance's
    half only, which is what a caller with no particular reader in mind wants.

    **The first failing one wins, and that is D36.** A control exists only
    when it can work, so each answer says which of the four it is.

    ``warning`` is the one state that keeps the column: Discord refused the
    last DM (closed DMs, or no server shared with the bot). The switch still
    works — the next DM that lands clears it — so it is not *unavailable*, but
    somebody whose DMs are going nowhere has to be told.
    """
    from app.services import bot_features, settings_service

    smtp = await settings_service.get_smtp_config(db)
    bot_url = await settings_service.get_bot_url(db)
    bot_key = await settings_service.get_bot_api_key(db)
    bot_configured = bool(bot_url and bot_key)

    deliverable = NotificationChannel.discord_dm.value not in CHANNELS_NOT_DELIVERED_YET
    features: frozenset[str] | None = frozenset()
    if deliverable and bot_configured:
        features = await bot_features.bot_features(db)
    link = (
        await verified_discord_link(db, user.id)
        if (deliverable and bot_configured and user is not None)
        else None
    )

    if not deliverable:
        discord_why: str | None = NOT_DELIVERED_YET_WHY
    elif not bot_configured:
        discord_why = "The bot is not configured"
    elif features is None:
        discord_why = BOT_NOT_ANSWERING_WHY
    elif bot_features.FEATURE_DM not in features:
        discord_why = BOT_TOO_OLD_WHY
    elif link is None:
        discord_why = "Link your Discord under Connected accounts"
    else:
        discord_why = None

    warning: str | None = None
    warning_kind: str | None = None
    warning_at: str | None = None
    if discord_why is None and link is not None and link.dm_failed_at is not None:
        reason = link.dm_failed_reason
        if reason in _DM_WARNINGS:
            warning, warning_kind = _DM_WARNINGS[reason], reason
        else:
            warning, warning_kind = DM_FAILED_WARNING, "unknown"
        warning_at = link.dm_failed_at.isoformat()

    return [
        {
            "id": NotificationChannel.email.value,
            "available": smtp is not None,
            "why": None if smtp is not None else "No mail server is configured",
            "warning": None,
            "warning_kind": None,
            "warning_at": None,
        },
        {
            "id": NotificationChannel.discord_dm.value,
            "available": discord_why is None,
            "why": discord_why,
            "warning": warning,
            "warning_kind": warning_kind,
            "warning_at": warning_at,
        },
    ]


async def available_channel_ids(db: AsyncSession, user: User | None = None) -> set[str]:
    """Just the ids of the channels that can be used for *user*."""
    return {c["id"] for c in await channel_availability(db, user) if c["available"]}


async def record_dm_status(db: AsyncSession, discord_user_id: str, status: str) -> bool:
    """Record what Discord did with the last DM to this account (#736).

    ``ok`` clears a recorded failure; anything else is the failure's reason.
    Returns whether a linked account was found. Commits.
    """
    from datetime import datetime, timezone

    link = await db.scalar(
        select(PlatformLink).where(
            PlatformLink.platform == PlatformType.discord,
            PlatformLink.platform_user_id == discord_user_id,
        )
    )
    if link is None:
        return False
    if status == "ok":
        link.dm_failed_at = None
        link.dm_failed_reason = None
    else:
        link.dm_failed_at = datetime.now(timezone.utc)
        link.dm_failed_reason = status
    await db.commit()
    return True


async def gms_reachable_by_dm(db: AsyncSession, campaign_id: uuid.UUID) -> bool:
    """Whether at least one GM of the campaign would get a GM-tasks DM (D151).

    The GM's warnings ("session at risk", "audio about to be deleted") go to
    the campaign's channel only when this is false: the channel is the whole
    table, and a warning only a GM can act on belongs there only when no GM
    can be told privately.

    "Would get" is every gate ``deliver_notification`` applies — the bot can
    DM, the GM's link is verified, the GM has not muted the campaign and has
    GM tasks × Discord DM on (the default, D151) — plus one it does not:
    Discord has not refused their last DM. A GM whose DMs are closed is not a
    reason to stay out of the channel.
    """
    from app.models.campaign import CampaignMember, MemberRole
    from app.services import bot_features

    if not await bot_features.bot_can(db, bot_features.FEATURE_DM):
        return False
    rows = await db.execute(
        select(PlatformLink.user_id)
        .join(CampaignMember, CampaignMember.user_id == PlatformLink.user_id)
        .where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.role == MemberRole.gm,
            PlatformLink.platform == PlatformType.discord,
            PlatformLink.verified_at.isnot(None),
            PlatformLink.dm_failed_at.is_(None),
        )
    )
    candidates = await filter_unmuted(db, rows.scalars().all(), campaign_id)
    wanting = await enabled_user_ids(
        db,
        candidates,
        NotificationCategory.gm_tasks.value,
        NotificationChannel.discord_dm.value,
    )
    return bool(wanting)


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


async def digest(db: AsyncSession, user: User) -> dict[str, bool] | None:
    """The weekly-digest row (#11), or ``None`` where there is no mail.

    Beside the grid rather than in it, as calendar invites are: it is one email
    on Monday morning across every campaign, not a kind of news with a bell row
    behind it.
    """
    if not await mail_is_possible(db):
        return None
    return {NotificationChannel.email.value: bool(user.digest_email_opt_in)}


# ── Mutes ─────────────────────────────────────────────────────────────────────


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
