"""Remind the people who have not answered "Are you in?" (#1158, D302, D303).

One sender, two callers: the GM's button (``POST /sessions/{id}/remind-
unanswered``) and the automatic nudge the reminder poller sends a campaign-set
time before the session. They share the audience, the message, the 12-hour
limit and the way a send is claimed, so the two cannot disagree about any of
them.

**Who is asked.** The campaign's players with no answer to this confirmed
session. A "maybe" is an answer. A GM is not asked (the GM set the time), and
somebody who has muted the campaign hears nothing from it. Nobody unanswered
means nothing is sent, and nothing is claimed.

**Where it goes.** A campaign with a Discord channel gets one post there naming
only those people (``rsvp_nudge``, to a bot that says it can, see
``bot_features``): a mention for each linked account. Somebody with no linked
account is counted in that line and is reminded in Wayside Table instead, by a
``session_reminder`` notification in their bell; when nobody is linked nothing
is posted at all. A campaign with no Discord at all gets the same by email, as a
``session_reminder`` notification to each unanswered member who has an address
and has not turned Sessions email off. That kind is the one the session emails
already carry the "I'm in / Maybe / I can't" buttons on.

**Sent at most once, even with two workers.** A send is claimed with one
conditional ``UPDATE`` on the session row, committed before anything leaves:
the 12-hour limit (``rsvp_nudged_at``) for both callers, and for the automatic
one also ``rsvp_auto_nudged_for``, the ``confirmed_time`` it went out for. A
second worker's identical ``UPDATE`` finds the row already changed and claims
nothing. A send that then fails puts the previous values back, so the next
poll, or the GM, can try again.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.enqueue import off_loop
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.notification import NotificationKind
from app.models.platform_link import PlatformLink, PlatformType
from app.models.session import Session, SessionStatus
from app.models.session_attendance import SessionAttendance
from app.models.user import User
from app.services import (
    bot_features,
    campaign_service,
    notification_service,
    notification_settings_service,
    reader_time,
)
from app.services.bot_post_facts import session_facts, when_iso
from app.services.bot_pubsub import publish_bot_event, session_url_extra

logger = logging.getLogger(__name__)

#: The shortest time between two nudges to one session, whoever sent them.
NUDGE_INTERVAL = timedelta(hours=12)

#: What the campaign's setting means by default (D303): 48 hours before.
DEFAULT_NUDGE_MINUTES = 2880


class NudgeRefused(Exception):
    """A nudge that cannot go, and the one sentence that says why.

    HTTP 409 by default; 503 when the cause is that the bot did not answer.
    """

    def __init__(self, detail: str, status_code: int = 409) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


@dataclass(frozen=True)
class NudgeResult:
    """What a nudge did: how many were reminded, how, and when."""

    reminded: int
    # "discord", "email", or "app" when the campaign posts to Discord but none
    # of the unanswered has linked it: nothing was posted, and the reminder
    # they already get in Wayside Table is the nudge.
    via: str
    at: datetime


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def blocked_reason(
    session: Session, campaign: Campaign | None, now: datetime
) -> str | None:
    """Why this session is never nudged, or None when it may be.

    Confirmed and still to come, in a campaign that is neither binned nor
    archived. A pencilled-in session (soft answers, D100) is ``proposed``, a
    vote is ``proposed``, and cancelled, started and played sessions have
    their own statuses, so one test covers them all.
    """
    if campaign is None or campaign.deleted_at is not None:
        return "This campaign is in the trash."
    if not campaign_service.campaign_accepts_outbound(campaign):
        return "This campaign is archived, so it sends nothing."
    if session.status != SessionStatus.confirmed:
        return "Only a confirmed session asks who is in."
    if session.confirmed_time is None or _aware(session.confirmed_time) <= now:
        return "This session has already started."
    return None


def next_allowed_at(session: Session) -> datetime | None:
    """When the 12-hour limit lets another nudge go, or None if it already does."""
    if session.rsvp_nudged_at is None:
        return None
    return _aware(session.rsvp_nudged_at) + NUDGE_INTERVAL


async def audience(
    db: AsyncSession, session_id: uuid.UUID, campaign: Campaign
) -> list[tuple[User, PlatformLink | None]]:
    """The unanswered players of *session_id*, each with a verified Discord link or None.

    In name order. A GM, a member who has answered (yes, maybe or no) and a
    member who has muted the campaign are not in it.
    """
    rows = (
        await db.execute(
            select(User, PlatformLink)
            .join(CampaignMember, CampaignMember.user_id == User.id)
            .outerjoin(
                SessionAttendance,
                and_(
                    SessionAttendance.session_id == session_id,
                    SessionAttendance.user_id == User.id,
                ),
            )
            .outerjoin(
                PlatformLink,
                and_(
                    PlatformLink.user_id == User.id,
                    PlatformLink.platform == PlatformType.discord,
                    PlatformLink.verified_at.is_not(None),
                ),
            )
            .where(
                CampaignMember.campaign_id == campaign.id,
                CampaignMember.role == MemberRole.player,
                or_(
                    SessionAttendance.id.is_(None),
                    SessionAttendance.rsvp_status.is_(None),
                ),
            )
            .order_by(User.display_name, User.id)
        )
    ).all()
    seen: set[uuid.UUID] = set()
    unique: list[tuple[User, PlatformLink | None]] = []
    for user, link in rows:
        if user.id in seen:
            continue
        seen.add(user.id)
        unique.append((user, link))
    unmuted = await notification_settings_service.filter_unmuted(
        db, [u.id for u, _ in unique], campaign.id
    )
    return [(u, link) for u, link in unique if u.id in unmuted]


async def count_unanswered(
    db: AsyncSession, session_id: uuid.UUID, campaign: Campaign
) -> int:
    return len(await audience(db, session_id, campaign))


_MARKERS = ["rsvp_nudged_at", "rsvp_auto_nudged_for"]


async def _restore(db: AsyncSession, session: Session, **previous) -> None:
    """Put the markers a failed send had claimed back as they were."""
    await db.execute(
        update(Session)
        .where(Session.id == session.id)
        .values(**previous)
        .execution_options(synchronize_session=False)
    )
    await db.commit()
    await db.refresh(session, _MARKERS)


async def send_nudge(
    db: AsyncSession,
    session: Session,
    campaign: Campaign | None,
    *,
    automatic: bool,
    now: datetime | None = None,
) -> NudgeResult | None:
    """Remind the people who have not answered *session*, or say why not.

    Raises :class:`NudgeRefused` when it cannot go (the GM's button shows the
    sentence). For the automatic nudge a refusal is an ordinary "not now" and
    the caller logs it; it also returns ``None`` when another worker claimed
    this session's nudge first. The send is committed here.
    """
    now = now or datetime.now(timezone.utc)
    reason = blocked_reason(session, campaign, now)
    if reason:
        raise NudgeRefused(reason)
    assert campaign is not None  # blocked_reason refused a missing campaign

    # Everything the send needs is read now: the claim below commits, and the
    # rows are not read again after it (#1115).
    session_id = session.id
    campaign_id = campaign.id
    confirmed = _aware(session.confirmed_time)
    previous_nudged = session.rsvp_nudged_at
    previous_auto = session.rsvp_auto_nudged_for

    if previous_nudged is not None and _aware(previous_nudged) + NUDGE_INTERVAL > now:
        zone = reader_time.reader_zone(None, campaign)
        raise NudgeRefused(
            "Somebody reminded these people recently. You can remind them again after "
            f"{reader_time.format_in_zone(_aware(previous_nudged) + NUDGE_INTERVAL, zone)}."
        )

    people = await audience(db, session_id, campaign)
    if not people:
        raise NudgeRefused("Everyone has answered, so there is nobody to remind.")

    to_discord = bool(campaign.guild_id and campaign.notification_channel_id)
    payload: dict = {}
    if to_discord:
        linked = [
            (u, link)
            for u, link in people
            if link is not None and link.platform_user_id
        ]
        # Nobody to ping: no post at all, and the bot need not be new enough.
        if linked:
            features = await bot_features.bot_features(db)
            if features is None:
                # Not asked yet, or not answering: that is not "out of date".
                raise NudgeRefused(
                    "The bot isn't answering. Try again in a minute.",
                    status_code=503,
                )
            if bot_features.FEATURE_RSVP_NUDGE not in features:
                raise NudgeRefused(
                    "The bot is an older version and can't post this yet. "
                    "Ask whoever runs Wayside Table to update it."
                )
        payload = {
            "event_type": "rsvp_nudge",
            "session_id": str(session_id),
            "campaign_id": str(campaign_id),
            "guild_id": campaign.guild_id,
            "channel_id": campaign.notification_channel_id,
            "extra": {
                **{
                    k: v
                    for k, v in session_facts(session, campaign).items()
                    if k != "title"
                },
                "confirmed_time": when_iso(confirmed),
                "discord_user_ids": [link.platform_user_id for _, link in linked],
                # No title, campaign name or display name: the bot's line holds
                # no text a person typed. The zone is the campaign's IANA name,
                # which the bot resolves and never prints.
                "timezone": campaign.timezone,
                "unanswered_count": len(people),
                # A count, never names (#1166 rule 1): the bot says how many
                # could not be pinged and prints nobody's name.
                "unlinked_count": len(people) - len(linked),
                **session_url_extra(session_id),
            },
        }
        if not linked:
            payload = {}
        # Whoever cannot be pinged is reminded in Wayside Table instead, so the
        # line's "have not linked Discord" is followed by something that
        # reaches them. A mute already left the audience, and in-app is not a
        # channel a person can turn off (NotificationChannel), so there is no
        # ``wants`` test here; their email and DM settings apply to the row as
        # they do to any notification.
        linked_ids = {u.id for u, _ in linked}
        recipients: list[uuid.UUID] = [
            u.id for u, _ in people if u.id not in linked_ids
        ]
        reminded, via = len(people), ("discord" if linked else "app")
    else:
        if notification_settings_service.campaign_has_discord_channel(campaign):
            raise NudgeRefused(
                "This campaign reaches Discord only through a webhook, which "
                "cannot ping people."
            )
        recipients = []
        for user, _ in people:
            if user.email and await notification_settings_service.wants(
                db,
                user.id,
                NotificationKind.session_reminder,
                "email",
                campaign,
            ):
                recipients.append(user.id)
        if not recipients:
            raise NudgeRefused("Wayside Table can't email anyone who hasn't answered.")
        reminded, via = len(recipients), "email"

    # Claim it: one conditional UPDATE, committed before anything leaves.
    cutoff = now - NUDGE_INTERVAL
    claim = update(Session).where(
        Session.id == session_id,
        or_(Session.rsvp_nudged_at.is_(None), Session.rsvp_nudged_at <= cutoff),
    )
    values: dict = {"rsvp_nudged_at": now}
    if automatic:
        claim = claim.where(
            or_(
                Session.rsvp_auto_nudged_for.is_(None),
                Session.rsvp_auto_nudged_for != confirmed,
            ),
            Session.confirmed_time == confirmed,
        )
        values["rsvp_auto_nudged_for"] = confirmed
    claimed = await db.execute(
        claim.values(**values)
        .returning(Session.id)
        .execution_options(synchronize_session=False)
    )
    if claimed.first() is None:
        await db.refresh(session, _MARKERS)
        if automatic:
            return None
        again = next_allowed_at(session)
        if again is None:
            raise NudgeRefused("Someone else has just sent this reminder.")
        zone = reader_time.reader_zone(None, campaign)
        raise NudgeRefused(
            "Somebody reminded these people recently. You can remind them again after "
            f"{reader_time.format_in_zone(again, zone)}."
        )
    await db.commit()
    await db.refresh(session, _MARKERS)

    try:
        if to_discord and payload:
            await off_loop(publish_bot_event, payload)
        if recipients:
            # In the bell for the people who cannot be pinged: it is the only
            # place they would see it. ``in_bell=False`` is for the rows that
            # exist to go by email beside a channel the person already sees
            # (a campaign with no Discord, where the email is the reminder).
            rows = await notification_service.notify(
                db,
                kind=NotificationKind.session_reminder,
                subject_type="session",
                subject_id=session_id,
                recipients=recipients,
                campaign_id=campaign_id,
                in_bell=to_discord,
            )
            if rows:
                await db.commit()
            elif not payload:
                raise RuntimeError("no notification could be written")
            else:
                # The post is out; do not hand the claim back and post twice.
                logger.warning(
                    "rsvp nudge for session %s: post sent, in-app rows were not",
                    session_id,
                )
    except Exception:
        logger.exception("rsvp nudge for session %s could not be sent", session_id)
        await _restore(
            db,
            session,
            rsvp_nudged_at=previous_nudged,
            **({"rsvp_auto_nudged_for": previous_auto} if automatic else {}),
        )
        raise NudgeRefused(
            "The reminder could not be sent just now. Try again in a minute."
        )

    return NudgeResult(reminded=reminded, via=via, at=now)
