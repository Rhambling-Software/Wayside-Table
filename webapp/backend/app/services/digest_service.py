"""The weekly email digest (#11): who is due one, and what it says.

One email a week, from 08:00 in the reader's own zone on the weekday they chose
(``users.digest_weekday``, Monday unless they picked another), across every live
campaign they are in: the sessions coming up in the next week and the answer
they gave, the sessions played in the last week, and the time votes still
waiting on them. Off for everyone until they turn it on (D48: the digest is an
email option, ``users.digest_email_opt_in``).

**Titles and links only.** A digest never carries a session's summary,
transcript, description or any other content (D96: nothing of a session's
content leaves Wayside Table before a GM approves it, and even after approval
the digest is a pointer, not a copy — D152's rule for notification email,
applied here too). A session is read for a title, a number, a time and a
status; a test holds the line with a session that has a summary.

The knobs a reviewer may want to change are the constants just below; each is
one line.
"""

from __future__ import annotations

import html
import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import and_, exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.enqueue import off_loop
from app.models.campaign import Campaign, CampaignMember
from app.models.notification import CampaignMute
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_attendance import SessionAttendance
from app.models.timeslot import TimeSlot
from app.models.user import User
from app.models.vote import Vote
from app.notifications.templates import EmailButton, footer, render
from app.services import email_tokens, reader_time
from app.services.bot_pubsub import app_url_for
from app.services.session_label import display_title
from app.time_zones import zone_named

logger = logging.getLogger(__name__)

#: The default weekday, as ``datetime.weekday()`` counts it (Monday is 0).
#: Each person's own choice is ``users.digest_weekday`` (0 Monday to 6 Sunday).
DIGEST_WEEKDAY = 0
#: The local hour the digest goes out from. It stays due for the rest of that
#: day, so a scheduler that was away at 08:00 costs an hour or two and not the
#: week (#1641).
DIGEST_HOUR = 8
#: Nobody is sent a second digest inside this long. Six days, not seven, so a
#: digest that went out late last Monday does not push this one past its day.
DIGEST_MIN_GAP = timedelta(days=6)
#: How far ahead "coming up" looks, and how far back "played" does.
DIGEST_LOOKAHEAD = timedelta(days=7)
DIGEST_LOOKBACK = timedelta(days=7)
#: The zone for someone who never set one.
DIGEST_FALLBACK_ZONE = "UTC"

SUBJECT = "[Wayside Table] Your week ahead"
#: Where the footer sends somebody who wants out: the notification settings.
SETTINGS_PATH = "/profile/notifications"

H_UPCOMING = "Coming up"
H_PLAYED = "Played this week"
H_VOTE = "Waiting for your vote"
BUTTON_LABEL = "Open Wayside Table"
STOP_TEXT = "Stop these emails"
UNSUBSCRIBE_TEXT = (
    "Change the day or turn the weekly digest off in Settings → Notifications"
)
WHY = "Sent by Wayside Table because you asked for a weekly digest."

_RSVP_WORDS = {
    "yes": "you're in",
    "maybe": "you said maybe",
    "no": "you can't make it",
    None: "you haven't answered",
}


@dataclass(frozen=True)
class DigestSession:
    session_id: uuid.UUID
    campaign_name: str
    title: str
    when: datetime | None = None
    #: "yes" | "maybe" | "no" | None (not answered) — upcoming sessions only.
    rsvp: str | None = None


@dataclass
class DigestContent:
    upcoming: list[DigestSession] = field(default_factory=list)
    played: list[DigestSession] = field(default_factory=list)
    awaiting_vote: list[DigestSession] = field(default_factory=list)

    def is_empty(self) -> bool:
        return not (self.upcoming or self.played or self.awaiting_vote)


def user_zone(user: User) -> ZoneInfo:
    """The user's own zone, else :data:`DIGEST_FALLBACK_ZONE` (not the
    campaign's: one digest spans several campaigns)."""
    return zone_named(user.timezone) or ZoneInfo(DIGEST_FALLBACK_ZONE)


def is_due(user: User, now: datetime) -> bool:
    """Whether it is 08:00 or later on *user*'s chosen weekday, in their own
    zone, and they have not been sent one in the last :data:`DIGEST_MIN_GAP`."""
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    local = now.astimezone(user_zone(user))
    weekday = DIGEST_WEEKDAY if user.digest_weekday is None else user.digest_weekday
    if local.weekday() != weekday or local.hour < DIGEST_HOUR:
        return False
    sent = user.digest_sent_at
    if sent is not None:
        if sent.tzinfo is None:
            sent = sent.replace(tzinfo=timezone.utc)
        if now - sent < DIGEST_MIN_GAP:
            return False
    return True


async def due_users(db: AsyncSession, now: datetime) -> list[User]:
    """Opted-in people with an address, whose digest is due."""
    users = (
        (
            await db.execute(
                select(User)
                .where(
                    User.digest_email_opt_in.is_(True),
                    User.email.isnot(None),
                    User.is_system.is_(False),
                )
                .order_by(User.created_at)
            )
        )
        .scalars()
        .all()
    )
    return [user for user in users if is_due(user, now)]


async def collect(db: AsyncSession, user: User, now: datetime) -> DigestContent:
    """What goes in *user*'s digest. Live, unarchived, unmuted campaigns only."""
    campaigns = {
        row.id: row.name
        for row in (
            await db.execute(
                select(Campaign.id, Campaign.name)
                .join(CampaignMember, CampaignMember.campaign_id == Campaign.id)
                .outerjoin(
                    CampaignMute,
                    and_(
                        CampaignMute.campaign_id == Campaign.id,
                        CampaignMute.user_id == user.id,
                    ),
                )
                .where(
                    CampaignMember.user_id == user.id,
                    Campaign.deleted_at.is_(None),
                    Campaign.is_archived.is_(False),
                    # A muted campaign is "only the bell" (D48).
                    CampaignMute.user_id.is_(None),
                )
            )
        ).all()
    }
    content = DigestContent()
    if not campaigns:
        return content
    ids = list(campaigns)

    upcoming = (
        await db.execute(
            select(Session, SessionAttendance.rsvp_status)
            .outerjoin(
                SessionAttendance,
                and_(
                    SessionAttendance.session_id == Session.id,
                    SessionAttendance.user_id == user.id,
                ),
            )
            .where(
                Session.campaign_id.in_(ids),
                Session.status == SessionStatus.confirmed,
                Session.confirmed_time > now,
                Session.confirmed_time <= now + DIGEST_LOOKAHEAD,
            )
            .order_by(Session.confirmed_time)
        )
    ).all()
    for session, rsvp in upcoming:
        content.upcoming.append(
            DigestSession(
                session_id=session.id,
                campaign_name=campaigns[session.campaign_id],
                title=display_title(session),
                when=session.confirmed_time,
                rsvp=rsvp.value if rsvp is not None else None,
            )
        )

    played = (
        (
            await db.execute(
                select(Session)
                .where(
                    Session.campaign_id.in_(ids),
                    Session.status == SessionStatus.completed,
                    Session.confirmed_time <= now,
                    Session.confirmed_time > now - DIGEST_LOOKBACK,
                )
                .order_by(Session.confirmed_time)
            )
        )
        .scalars()
        .all()
    )
    for session in played:
        content.played.append(
            DigestSession(
                session_id=session.id,
                campaign_name=campaigns[session.campaign_id],
                title=display_title(session),
                when=session.confirmed_time,
            )
        )

    # A vote this person has not cast on any of the session's slots.
    cast = (
        select(Vote.id)
        .join(TimeSlot, TimeSlot.id == Vote.time_slot_id)
        .where(TimeSlot.session_id == Session.id, Vote.user_id == user.id)
    )
    has_slots = select(TimeSlot.id).where(TimeSlot.session_id == Session.id)
    voting = (
        (
            await db.execute(
                select(Session)
                .where(
                    Session.campaign_id.in_(ids),
                    Session.status == SessionStatus.proposed,
                    Session.scheduling_mode == SchedulingMode.vote,
                    exists(has_slots),
                    ~exists(cast),
                )
                .order_by(Session.created_at)
            )
        )
        .scalars()
        .all()
    )
    for session in voting:
        content.awaiting_vote.append(
            DigestSession(
                session_id=session.id,
                campaign_name=campaigns[session.campaign_id],
                title=display_title(session),
            )
        )
    return content


def stop_url_for(user: User) -> str:
    """This person's signed "Stop these emails" page (the shared ``/email/stop``
    page, which asks before it acts). Carries a token: never log it."""
    token = email_tokens.make_stop_token(user.id, email_tokens.DIGEST_WHAT)
    return app_url_for(f"/email/stop?t={token}") or f"/email/stop?t={token}"


def _link(session_id: uuid.UUID) -> str:
    return app_url_for(f"/sessions/{session_id}") or f"/sessions/{session_id}"


def build_digest_email(content: DigestContent, user: User) -> tuple[str, str, str]:
    """``(subject, html, text)``. A pure builder, like ``build_recap_email``.

    Free text (session titles, campaign names) is escaped where it enters the
    HTML. Times are in the reader's zone, with its abbreviation.
    """
    zone = user_zone(user)
    settings_url = app_url_for(SETTINGS_PATH) or SETTINGS_PATH
    home_url = app_url_for("/dashboard") or "/dashboard"

    def line(item: DigestSession, extra: str) -> tuple[str, str]:
        url = _link(item.session_id)
        text = f"- {item.title} ({item.campaign_name}){extra}\n  {url}"
        html_line = (
            "<li style='margin-bottom:8px;'>"
            f"<a href='{html.escape(url, quote=True)}'>{html.escape(item.title)}</a>"
            f" <span style='color:#666;'>({html.escape(item.campaign_name)})</span>"
            f"{html.escape(extra)}</li>"
        )
        return html_line, text

    sections: list[tuple[str, list[tuple[str, str]]]] = []
    if content.upcoming:
        rows = []
        for item in content.upcoming:
            when = reader_time.format_in_zone(item.when, zone) if item.when else ""
            rows.append(line(item, f": {when}, {_RSVP_WORDS[item.rsvp]}"))
        sections.append((H_UPCOMING, rows))
    if content.played:
        sections.append((H_PLAYED, [line(item, "") for item in content.played]))
    if content.awaiting_vote:
        sections.append((H_VOTE, [line(item, "") for item in content.awaiting_vote]))

    body_html = ""
    text_parts = ["Your week ahead", ""]
    for heading, rows in sections:
        body_html += (
            f"<h3 style='margin:16px 0 8px;'>{html.escape(heading)}</h3>"
            "<ul style='padding-left:18px;margin:0;'>"
            + "".join(r[0] for r in rows)
            + "</ul>"
        )
        text_parts.append(heading)
        text_parts.extend(r[1] for r in rows)
        text_parts.append("")

    stop_url = stop_url_for(user)
    unsub_html = (
        f"<a href='{html.escape(stop_url, quote=True)}'>{html.escape(STOP_TEXT)}</a>"
        f" · <a href='{html.escape(settings_url, quote=True)}'>"
        f"{html.escape(UNSUBSCRIBE_TEXT)}</a>."
    )
    html_body, _ = render(
        heading="Your week ahead",
        body_html=body_html,
        button=EmailButton(BUTTON_LABEL, html.escape(home_url, quote=True)),
        footer_html=footer(why=WHY, unsubscribe_html=unsub_html),
    )
    text_parts += [
        f"{BUTTON_LABEL}: {home_url}",
        "",
        "---",
        WHY,
        f"{STOP_TEXT}: {stop_url}",
        f"{UNSUBSCRIBE_TEXT}: {settings_url}",
    ]
    return SUBJECT, html_body, "\n".join(text_parts)


async def queue_due_digests(
    db: AsyncSession,
    now: datetime,
    queue_one: Callable[[str, str, str, str, str], object],
) -> int:
    """Queue one digest per due person; return how many were queued.

    ``queue_one(to_address, subject, html, text, stop_url)`` is a synchronous
    helper that publishes to the broker, so it runs through ``off_loop`` (#841),
    once per person. The stamp
    (``digest_sent_at``) is written and committed per person right after the
    enqueue succeeds: a failed enqueue leaves that person
    unstamped, so the next hourly poll of their day tries again,
    and a stamped person is never queued again. A commit that fails after the
    enqueue leaves no stamp, so that one is repeated. A person with nothing to
    say is not stamped either, so something that appears later the same day is
    still sent.

    One person whose digest cannot be read or built is logged and passed over;
    the loop used to end there, and everyone after them had none (#1641).
    """
    queued = 0
    for user in await due_users(db, now):
        user_id = user.id
        try:
            # In a savepoint, so a query that fails leaves the transaction
            # usable for the next person.
            async with db.begin_nested():
                content = await collect(db, user, now)
            if content.is_empty():
                continue
            subject, html_body, text_body = build_digest_email(content, user)
        except Exception:
            logger.exception("Weekly digest could not be built for user %s", user_id)
            continue
        try:
            await off_loop(
                queue_one,
                user.email,
                subject,
                html_body,
                text_body,
                stop_url_for(user),
            )
            user.digest_sent_at = now
            await db.commit()
            queued += 1
        except Exception:
            # Nothing is written before the enqueue succeeds, so there is
            # nothing to undo but a half-set stamp.
            user.digest_sent_at = None
            logger.exception("Weekly digest could not be queued for user %s", user_id)
    return queued
