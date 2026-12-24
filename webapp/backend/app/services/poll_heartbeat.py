"""When a scheduled poll last finished, so the next one knows how far back to look (#1638).

The reminder polls run every minute and send what came due since a moment ago.
"A moment ago" was always five minutes, so a scheduler or worker that was away
for ten lost every reminder due in the gap, with nothing logged. Looking back an
hour every time would be wrong the other way: a session confirmed 23½ hours
ahead would be sent its 24-hour reminder at once.

So each poll records when it ran, and the next looks back as far as that: five
minutes normally, and up to :data:`LONGEST_LOOK_BACK` after an outage.

The record is in Redis DB 0 and never expires: an expired one would shrink the
look-back exactly when an outage made it matter. Without Redis a poll looks back
five minutes, as it always did.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from app import redis_pool

logger = logging.getLogger(__name__)

#: How far back a poll looks when the one before it ran on time.
USUAL_LOOK_BACK = timedelta(minutes=5)
#: The furthest back a poll looks after an outage. A reminder later than this is
#: left out rather than sent long after its time.
LONGEST_LOOK_BACK = timedelta(hours=1)

SESSION_REMINDERS = "session_reminders"
RSVP_NUDGES = "rsvp_nudges"


def _key(poll: str) -> str:
    return f"qb:poll:{poll}:last_run"


async def look_back_to(poll: str, now: datetime) -> datetime:
    """The earliest due time *poll* should still send for, at *now*."""
    usual = now - USUAL_LOOK_BACK
    try:
        async with redis_pool.client() as redis:
            raw = await redis.get(_key(poll))
        if raw is None:
            return usual
        last = datetime.fromisoformat(raw.decode() if isinstance(raw, bytes) else raw)
        if last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)
    except Exception as exc:
        logger.warning("%s: could not read when it last ran: %s", poll, exc)
        return usual
    if last < usual:
        logger.warning("%s: last ran at %s, looking back to it", poll, last.isoformat())
    return max(now - LONGEST_LOOK_BACK, min(usual, last))


async def finished(poll: str, now: datetime) -> None:
    """Record that *poll*, started at *now*, got through its work."""
    try:
        async with redis_pool.client() as redis:
            await redis.set(_key(poll), now.isoformat())
    except Exception as exc:
        logger.warning("%s: could not record that it ran: %s", poll, exc)
