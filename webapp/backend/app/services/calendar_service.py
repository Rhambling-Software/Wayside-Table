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

from app.config import settings
from app.services.session_label import display_title
from app.models.campaign import Campaign, CampaignMember
from app.models.session import Session, SessionStatus
from app.services import wiki_links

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


def _session_url(session: Session) -> str:
    return f"{settings.app_url.rstrip('/')}/sessions/{session.id}"


def _description(
    title: str, description: str | None, *, cancel_reason: str | None = None
) -> str:
    """``DESCRIPTION``'s text: the reason first when there is one (lane 10
    #736, "on CANCEL, the reason at the top"), then the title — which moved
    out of ``SUMMARY`` to make room for the session number (D86) — then
    whatever free-text description the GM wrote.

    Deliberately excludes RSVP counts: they would go stale the moment
    somebody answers after the invite is sent (§8 departures, lane 10 survey).
    """
    parts = []
    if cancel_reason:
        parts.append(f"Canceled: {cancel_reason}")
    parts.append(title)
    if description:
        parts.append(wiki_links.plain_text(description))
    return _escape("\n\n".join(parts))


def _event_end(session: Session, confirmed: datetime) -> datetime:
    """When the event ends: the session's end, unless it is missing or not after
    the start (#1159: a moved session once kept an end from before its new
    start), in which case the default length."""
    if session.end_time is not None:
        end = session.end_time.astimezone(timezone.utc)
        if end > confirmed:
            return end
    return confirmed + _DEFAULT_DURATION


def _build_vevent(session: Session, campaign_name: str) -> str:
    """Return a single ``BEGIN:VEVENT ... END:VEVENT`` block for one session.

    Assumes ``session.confirmed_time`` is not None — callers are responsible
    for filtering out sessions with no confirmed time.
    """
    confirmed = session.confirmed_time.astimezone(timezone.utc)  # type: ignore[union-attr]
    dtend = _event_end(session, confirmed)
    now = datetime.now(timezone.utc)
    updated = session.updated_at.astimezone(timezone.utc)

    title = display_title(session)
    campaign = _escape(campaign_name)
    # The number, not the title, is what SUMMARY carries (D86): a calendar app
    # shows SUMMARY in the grid, and "Session 14 · The Amberwake Accord" is
    # the label that means something at a glance across a whole campaign's
    # worth of sessions with the same title. The title moved into DESCRIPTION.
    summary = f"Session {session.number} · {campaign}"
    ics_status = _ICS_STATUS.get(session.status, "CONFIRMED")
    desc = _description(
        title,
        session.description,
        cancel_reason=(
            session.cancel_reason if session.status == SessionStatus.cancelled else None
        ),
    )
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
        f"URL:{_session_url(session)}\r\n"
        f"STATUS:{ics_status}\r\n"
        f"SEQUENCE:{sequence}\r\n"
        f"LAST-MODIFIED:{_fmt(updated)}\r\n"
        "END:VEVENT\r\n"
    )


def _fold(line: str) -> str:
    """Fold one content line to 75 octets per RFC 5545 §3.1, CRLF-terminated.

    Continuation lines start with a single space, which counts towards their
    75. The split is on a character boundary, never inside a multi-byte UTF-8
    sequence, so a campaign called "Ærenfell" survives being folded.
    """
    out: list[str] = []
    current = ""
    size = 0
    limit = 75
    for ch in line:
        width = len(ch.encode("utf-8"))
        if size + width > limit:
            out.append(current)
            current = " "
            size = 1
        current += ch
        size += width
    out.append(current)
    return "\r\n".join(out) + "\r\n"


# What a calendar that holds every campaign's sessions is called (R1-2), and
# the suffix a single campaign's calendar wears after its own name.
APP_CALENDAR_NAME = "Wayside Table"
FEED_DESCRIPTION = "Your sessions from every Wayside Table campaign you are in."


def campaign_calendar_name(campaign_name: str) -> str:
    """The name of a calendar that holds one campaign: "<campaign> · Wayside Table"."""
    return f"{campaign_name} · {APP_CALENDAR_NAME}"


def _calendar_names(name: str, description: str | None) -> str:
    """The calendar's own name, and its description when it has one (R1-2).

    Without these a client has nothing to call a subscription but its URL —
    which is what Google Calendar did with the feed. ``NAME`` and
    ``DESCRIPTION`` are RFC 7986's; ``X-WR-CALNAME`` and ``X-WR-CALDESC`` are
    what Google Calendar and Apple Calendar actually read. Both are TEXT, so
    both are escaped, and folded because a campaign's name has no length a
    content line is obliged to fit.
    """
    text = _escape(name)
    lines = _fold(f"NAME:{text}") + _fold(f"X-WR-CALNAME:{text}")
    if description:
        desc = _escape(description)
        lines += _fold(f"DESCRIPTION:{desc}") + _fold(f"X-WR-CALDESC:{desc}")
    return lines


def build_ics_document(
    events: list[str], *, name: str, description: str | None = None
) -> str:
    """Wrap zero or more pre-built VEVENT blocks in a named VCALENDAR document."""
    return (
        "BEGIN:VCALENDAR\r\n"
        "VERSION:2.0\r\n"
        "PRODID:-//Wayside Table//Wayside Table//EN\r\n"
        "CALSCALE:GREGORIAN\r\n"
        "METHOD:PUBLISH\r\n"
        + _calendar_names(name, description)
        + "".join(events)
        + "END:VCALENDAR\r\n"
    )


def build_single_session_ics(session: Session, campaign_name: str) -> str:
    """Build a one-VEVENT VCALENDAR document for a single session download.

    Named for its campaign: a client that opens it as a calendar of its own
    (Apple Calendar does, on "New Calendar") shows that, not the file name.
    """
    return build_ics_document(
        [_build_vevent(session, campaign_name)],
        name=campaign_calendar_name(campaign_name),
    )


def build_itip_invite(
    session: Session,
    campaign_name: str,
    *,
    organizer_email: str,
    attendee_email: str,
    method: str,
    reason: str = "",
) -> str:
    """Build a single-VEVENT iTIP VCALENDAR document for a per-member invite.

    ``method`` is ``"REQUEST"`` (session confirmed or rescheduled) or
    ``"CANCEL"`` (session cancelled) per RFC 5546. Reuses the same UID
    (so a calendar client recognises a reschedule/cancel as an update to the
    same event, not a new one), SEQUENCE, and date/escaping helpers as the
    feed and download builders (issue #107), plus an ORGANIZER and a single
    ATTENDEE line addressed to the recipient (issue #189).

    ``reason``, on a ``CANCEL``, is the GM's cancellation reason (D101), at
    the top of ``DESCRIPTION`` (lane 10, #736) — the caller's, not the
    session's own ``cancel_reason``: the session may already have moved on
    (e.g. reopened for a new vote) by the time this notice is built, same as
    the STATUS override below.

    Unlike ``_build_vevent`` (which derives STATUS from the session's own
    status for the read-only feed/download), a CANCEL invite always carries
    ``STATUS:CANCELLED`` regardless of the session's current status.

    ``RSVP=FALSE`` (O8, lane 10): a reply here goes to Wayside Table's own
    from-address, which nothing reads (headline 10 of the survey) — the email
    body says "Answer in Wayside Table" instead, and asking Gmail/Outlook to
    solicit a reply that vanishes would be worse than not asking.

    It carries no calendar name (R1-2), unlike the feed and the download: an
    invitation is an event for the recipient's own calendar, not a calendar.
    """
    confirmed = session.confirmed_time.astimezone(timezone.utc)  # type: ignore[union-attr]
    dtend = _event_end(session, confirmed)
    now = datetime.now(timezone.utc)
    updated = session.updated_at.astimezone(timezone.utc)

    title = display_title(session)
    campaign = _escape(campaign_name)
    summary = f"Session {session.number} · {campaign}"
    ics_status = "CANCELLED" if method == "CANCEL" else "CONFIRMED"
    desc = _description(
        title, session.description, cancel_reason=reason if method == "CANCEL" else None
    )
    sequence = int(updated.timestamp())

    vevent = (
        "BEGIN:VEVENT\r\n"
        f"UID:{session.id}@questboard\r\n"
        f"DTSTAMP:{_fmt(now)}\r\n"
        f"DTSTART:{_fmt(confirmed)}\r\n"
        f"DTEND:{_fmt(dtend)}\r\n"
        f"SUMMARY:{summary}\r\n"
        f"DESCRIPTION:{desc}\r\n"
        f"URL:{_session_url(session)}\r\n"
        f"STATUS:{ics_status}\r\n"
        f"SEQUENCE:{sequence}\r\n"
        f"LAST-MODIFIED:{_fmt(updated)}\r\n"
        f"ORGANIZER;CN=Wayside Table:mailto:{organizer_email}\r\n"
        f"ATTENDEE;ROLE=REQ-PARTICIPANT;RSVP=FALSE:mailto:{attendee_email}\r\n"
        "END:VEVENT\r\n"
    )

    return (
        "BEGIN:VCALENDAR\r\n"
        "VERSION:2.0\r\n"
        "PRODID:-//Wayside Table//Wayside Table//EN\r\n"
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
    return build_ics_document(
        events, name=APP_CALENDAR_NAME, description=FEED_DESCRIPTION
    )


async def build_feed_for_user(db: AsyncSession, user_id: uuid.UUID) -> str:
    """Build the full multi-session VCALENDAR feed for a user's subscription.

    Includes sessions across every campaign the user is a member of (any
    role) that is not in the trash, limited to FEED_STATUSES with a non-null confirmed_time within the
    last FEED_WINDOW_DAYS days (see module docstring for why the window
    exists).
    """
    window_start = datetime.now(timezone.utc) - timedelta(days=FEED_WINDOW_DAYS)

    result = await db.execute(
        select(Session)
        .join(CampaignMember, CampaignMember.campaign_id == Session.campaign_id)
        .join(Campaign, Campaign.id == Session.campaign_id)
        .where(
            CampaignMember.user_id == user_id,
            Campaign.deleted_at.is_(None),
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
