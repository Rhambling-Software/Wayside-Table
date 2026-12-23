"""What the clock says about a session (#1636): when it is over, and when its
vote closes. One answer each, for the poller, the session's own actions and the
pages that show it."""

from datetime import datetime, timedelta, timezone

from app.models.campaign import Campaign
from app.models.session import Session

#: A session with no end time is over this long after it started.
LONGEST_EVENING = timedelta(hours=8)


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def time_is_up(session: Session, now: datetime) -> bool:
    """Whether the clock would complete *session* now, if it is being played.

    Its end has passed, or ``LONGEST_EVENING`` has gone by since it started.
    "Started" is ``started_at`` where there is one, because starting the
    recording starts the session (D116) and may do so well before the confirmed
    time. An end that is not after the start is no end at all (#1159).
    """
    start = session.started_at or session.confirmed_time
    if start is None:
        return False
    start = _utc(start)
    if session.end_time is not None and start < _utc(session.end_time) < now:
        return True
    return start < now - LONGEST_EVENING


def vote_opened_at(session: Session) -> datetime:
    """When the vote that is open now opened: later than ``created_at`` when it
    was started again."""
    return _utc(session.voting_opened_at or session.created_at)


def vote_closes_at(session: Session, campaign: Campaign) -> datetime | None:
    """When Quest Board is due to close the vote, or None when it won't.

    None too once that time has passed: a vote still open then had nobody free
    and waits for the GM (D405). It follows the campaign's setting as it is
    now, so a setting changed while the vote is open moves it, although the
    vote closes on the setting it opened with.
    """
    if not campaign.vote_auto_close_hours:
        return None
    closes = vote_opened_at(session) + timedelta(hours=campaign.vote_auto_close_hours)
    return closes if closes > datetime.now(timezone.utc) else None
