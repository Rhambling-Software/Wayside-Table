"""iCalendar (.ics) generation shared by two consumers:

  - Per-session download: ``GET /api/sessions/{id}/calendar.ics``
    (routers/sessions.py), a single VEVENT for one confirmed session.
  - Per-user subscribable feed: ``GET /calendar/feed/{token}.ics``
    (routers/calendar.py), a multi-VEVENT feed across all of a user's
    campaigns (issue #107 Phase A).

Both build on the same VEVENT-formatting logic so escaping/date-formatting
behaviour never drifts between the two.
"""

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember
from app.models.session import Session, SessionStatus

# Feed window: only sessions whose confirmed_time falls within this many days
# in the past are included in the multi-session feed, so a long-lived
# campaign's subscription payload stays small. Calendar clients re-poll the
# feed URL periodically (commonly every 15-60 minutes to once a day depending
# on the client), so a session simply ages out of the feed once its
# confirmed_time falls outside the window — there is no explicit tombstone.
FEED_WINDOW_DAYS = 90

# Default event length when a session has no explicit end_time.
_DEFAULT_DURATION = timedelta(hours=4)

_ICS_STATUS = {
    SessionStatus.confirmed: "CONFIRMED",
    SessionStatus.in_progress: "CONFIRMED",
    SessionStatus.completed: "CONFIRMED",
    SessionStatus.cancelled: "CANCELLED",
}

# Statuses eligible for the per-user feed. proposed sessions are excluded —
# they have no reliable confirmed_time yet and would churn constantly.
FEED_STATUSES = (
    SessionStatus.confirmed,
    SessionStatus.in_progress,
    SessionStatus.completed,
    SessionStatus.cancelled,
)


def _fmt(dt: datetime) -> str:
    """Format a datetime as a UTC iCal DATE-TIME (``...Z``)."""
    return dt.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _escape(text: str) -> str:
    """Escape TEXT-value special characters per RFC 5545 (§3.3.11).

    Backslash must be escaped first so it doesn't double-escape the
    characters escaped after it.
    """
    return (
        text.replace("\\", "\\\\")
        .replace(",", "\\,")
        .replace(";", "\\;")
        .replace("\n", "\\n")
    )


def _build_vevent(session: Session, campaign_name: str) -> str:
    """Return a single ``BEGIN:VEVENT ... END:VEVENT`` block for one session.

    Assumes ``session.confirmed_time`` is not None — callers are responsible
    for filtering out sessions with no confirmed time.
    """
    confirmed = session.confirmed_time.astimezone(timezone.utc)  # type: ignore[union-attr]
    dtend = (
        session.end_time.astimezone(timezone.utc)
        if session.end_time is not None
        else confirmed + _DEFAULT_DURATION
    )
    now = datetime.now(timezone.utc)
    updated = session.updated_at.astimezone(timezone.utc)

    title = _escape(session.title or "Game Session")
    campaign = _escape(campaign_name)
    summary = f"{title} — {campaign}"
    desc = _escape(session.description or "")
    ics_status = _ICS_STATUS.get(session.status, "CONFIRMED")
    # Monotonic and rises whenever the session row changes (reschedule,
    # cancel, etc.) so calendar clients know to refresh their copy of the
    # event rather than treat a same-UID update as a no-op.
    sequence = int(updated.timestamp())

    return (
        "BEGIN:VEVENT\r\n"
        f"UID:{session.id}@questboard\r\n"
        f"DTSTAMP:{_fmt(now)}\r\n"
        f"DTSTART:{_fmt(confirmed)}\r\n"
        f"DTEND:{_fmt(dtend)}\r\n"
        f"SUMMARY:{summary}\r\n"
        f"DESCRIPTION:{desc}\r\n"
        f"STATUS:{ics_status}\r\n"
        f"SEQUENCE:{sequence}\r\n"
        f"LAST-MODIFIED:{_fmt(updated)}\r\n"
        "END:VEVENT\r\n"
    )


def build_ics_document(events: list[str]) -> str:
    """Wrap zero or more pre-built VEVENT blocks in a VCALENDAR document."""
    return (
        "BEGIN:VCALENDAR\r\n"
        "VERSION:2.0\r\n"
        "PRODID:-//Quest Board//Quest Board//EN\r\n"
        "CALSCALE:GREGORIAN\r\n"
        "METHOD:PUBLISH\r\n" + "".join(events) + "END:VCALENDAR\r\n"
    )


def build_single_session_ics(session: Session, campaign_name: str) -> str:
    """Build a one-VEVENT VCALENDAR document for a single session download."""
    return build_ics_document([_build_vevent(session, campaign_name)])


def build_itip_invite(
    session: Session,
    campaign_name: str,
    *,
    organizer_email: str,
    attendee_email: str,
    method: str,
) -> str:
    """Build a single-VEVENT iTIP VCALENDAR document for a per-member invite.

    ``method`` is ``"REQUEST"`` (session confirmed or rescheduled) or
    ``"CANCEL"`` (session cancelled) per RFC 5546. Reuses the same UID
    (so a calendar client recognises a reschedule/cancel as an update to the
    same event, not a new one), SEQUENCE, and date/escaping helpers as the
    feed and download builders (issue #107), plus an ORGANIZER and a single
    ATTENDEE line addressed to the recipient (issue #189).

    Unlike ``_build_vevent`` (which derives STATUS from the session's own
    status for the read-only feed/download), a CANCEL invite always carries
    ``STATUS:CANCELLED`` regardless of the session's current status — the
    session may already have moved on (e.g. reopened for a new vote) by the
    time this cancellation notice is built.
    """
    confirmed = session.confirmed_time.astimezone(timezone.utc)  # type: ignore[union-attr]
    dtend = (
        session.end_time.astimezone(timezone.utc)
        if session.end_time is not None
        else confirmed + _DEFAULT_DURATION
    )
    now = datetime.now(timezone.utc)
    updated = session.updated_at.astimezone(timezone.utc)

    title = _escape(session.title or "Game Session")
    campaign = _escape(campaign_name)
    summary = f"{title} — {campaign}"
    desc = _escape(session.description or "")
    ics_status = "CANCELLED" if method == "CANCEL" else "CONFIRMED"
    sequence = int(updated.timestamp())

    vevent = (
        "BEGIN:VEVENT\r\n"
        f"UID:{session.id}@questboard\r\n"
        f"DTSTAMP:{_fmt(now)}\r\n"
        f"DTSTART:{_fmt(confirmed)}\r\n"
        f"DTEND:{_fmt(dtend)}\r\n"
        f"SUMMARY:{summary}\r\n"
        f"DESCRIPTION:{desc}\r\n"
        f"STATUS:{ics_status}\r\n"
        f"SEQUENCE:{sequence}\r\n"
        f"LAST-MODIFIED:{_fmt(updated)}\r\n"
        f"ORGANIZER;CN=Quest Board:mailto:{organizer_email}\r\n"
        f"ATTENDEE;ROLE=REQ-PARTICIPANT;RSVP=TRUE:mailto:{attendee_email}\r\n"
        "END:VEVENT\r\n"
    )

    return (
        "BEGIN:VCALENDAR\r\n"
        "VERSION:2.0\r\n"
        "PRODID:-//Quest Board//Quest Board//EN\r\n"
        "CALSCALE:GREGORIAN\r\n"
        f"METHOD:{method}\r\n"
        f"{vevent}"
        "END:VCALENDAR\r\n"
    )


def build_session_feed(
    sessions: list[Session], *, campaign_names: dict[uuid.UUID, str]
) -> str:
    """Build a multi-VEVENT VCALENDAR document for a user's subscribed feed.

    ``campaign_names`` maps campaign_id -> campaign display name, used to
    build each event's SUMMARY. Sessions with no matching entry fall back to
    "Campaign".
    """
    events = [
        _build_vevent(s, campaign_names.get(s.campaign_id, "Campaign"))
        for s in sessions
    ]
    return build_ics_document(events)


async def build_feed_for_user(db: AsyncSession, user_id: uuid.UUID) -> str:
    """Build the full multi-session VCALENDAR feed for a user's subscription.

    Includes sessions across every campaign the user is a member of (any
    role), limited to FEED_STATUSES with a non-null confirmed_time within the
    last FEED_WINDOW_DAYS days (see module docstring for why the window
    exists).
    """
    window_start = datetime.now(timezone.utc) - timedelta(days=FEED_WINDOW_DAYS)

    result = await db.execute(
        select(Session)
        .join(CampaignMember, CampaignMember.campaign_id == Session.campaign_id)
        .where(
            CampaignMember.user_id == user_id,
            Session.status.in_(FEED_STATUSES),
            Session.confirmed_time.isnot(None),
            Session.confirmed_time >= window_start,
        )
        .order_by(Session.confirmed_time)
    )
    sessions = list(result.scalars().unique().all())

    campaign_ids = {s.campaign_id for s in sessions}
    campaign_names: dict[uuid.UUID, str] = {}
    if campaign_ids:
        camp_result = await db.execute(
            select(Campaign.id, Campaign.name).where(Campaign.id.in_(campaign_ids))
        )
        campaign_names = {row[0]: row[1] for row in camp_result.all()}

    return build_session_feed(sessions, campaign_names=campaign_names)
