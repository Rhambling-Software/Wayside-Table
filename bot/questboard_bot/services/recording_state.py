"""Where an active recording says it exists, outside this process (#393).

``RecordingCog._active`` is a plain dict. It is the right thing for the live
state — it holds a voice client and an open sink, neither of which survives a
process — but it was also the *only* record that a recording existed, and that
made a restart a silent data loss:

* the channel still showed "🔴 Recording started" and never heard another word;
* `/record stop` answered "No recording is currently active in this server",
  which is true of the process and false of the evening;
* the raw capture tracks were left on the volume with nobody told they were
  there.

#399 fixed the last of those — the audio is recovered and handed off at the
next start, and the sweep no longer deletes it. What it could not fix is the
*telling*, because the facts needed to tell anyone (which channel, which
session, what it was called, when it started) died with the process.

So each start writes them to Redis DB 0 under ``qb:bot:recording:<guild_id>``,
alongside the message mappings the notifications cog already keeps there.
Never DB 1 or 2 — those are Celery's.

Everything here is best-effort and never raises. A recording must not fail to
start because Redis is unavailable; the cost of that outage is the restart
message, not the session.
"""

import json
import logging
import time

log = logging.getLogger(__name__)

RECORDING_KEY_PREFIX = "qb:bot:recording:"

#: Long enough that a bot down for a weekend still finds the state when it
#: returns, short enough that a guild whose bot never comes back does not keep
#: a key for ever. The key is deleted on a clean stop and after the restart
#: message is posted, so expiry is a backstop, not the normal path.
RECORDING_STATE_TTL_SECONDS = 7 * 24 * 60 * 60


def recording_state_key(guild_id: int | str) -> str:
    return f"{RECORDING_KEY_PREFIX}{guild_id}"


async def _client(redis_url: str):
    import redis.asyncio as aioredis

    return aioredis.from_url(redis_url, decode_responses=True)


async def save_active_recording(
    redis_url: str,
    guild_id: int | str,
    *,
    session_id,
    session_title: str,
    channel_id: str,
    started_at: float | None = None,
    session_number: int | None = None,
    take_id: str | None = None,
) -> bool:
    """Record that *guild_id* is recording *session_id*. True if it was stored.

    *started_at* is wall-clock epoch seconds, deliberately not the
    ``time.monotonic()`` value the cog uses for durations: monotonic time is
    meaningless in the next process, and this exists to be read by the next
    process.
    """
    if not redis_url:
        return False
    payload = {
        "guild_id": str(guild_id),
        "session_id": str(session_id),
        "session_title": session_title,
        "channel_id": str(channel_id or ""),
        "started_at": float(started_at if started_at is not None else time.time()),
    }
    # "Session 14" for the restart's explanation (lane 10). Only when known, so
    # a state is unchanged for a session with no number.
    if isinstance(session_number, int) and not isinstance(session_number, bool):
        payload["session_number"] = session_number
    # Which take of the session this is, so a restart explains this one and not
    # an earlier one that went through (#1613).
    if isinstance(take_id, str) and take_id:
        payload["take_id"] = take_id
    try:
        redis = await _client(redis_url)
        try:
            await redis.set(
                recording_state_key(guild_id),
                json.dumps(payload),
                ex=RECORDING_STATE_TTL_SECONDS,
            )
        finally:
            await redis.aclose()
        return True
    except Exception as exc:
        log.warning(
            "Could not persist the active recording for guild %s: %s. The "
            "recording continues; a restart will not be announced.",
            guild_id,
            exc,
        )
        return False


async def clear_active_recording(redis_url: str, guild_id: int | str) -> None:
    """Forget the active recording for *guild_id* (clean stop, or announced)."""
    if not redis_url:
        return
    try:
        redis = await _client(redis_url)
        try:
            await redis.delete(recording_state_key(guild_id))
        finally:
            await redis.aclose()
    except Exception as exc:
        log.warning(
            "Could not clear the active recording state for guild %s: %s",
            guild_id,
            exc,
        )


async def load_active_recording(redis_url: str, guild_id: int | str) -> dict | None:
    """The persisted state for *guild_id*, or None."""
    if not redis_url:
        return None
    try:
        redis = await _client(redis_url)
        try:
            raw = await redis.get(recording_state_key(guild_id))
        finally:
            await redis.aclose()
    except Exception as exc:
        log.warning("Could not read the recording state for guild %s: %s", guild_id, exc)
        return None
    return _decode(raw)


async def load_all_active_recordings(redis_url: str) -> list[dict]:
    """Every persisted recording state. Empty on any failure.

    ``scan_iter`` rather than ``keys``: this runs at startup against the same
    Redis the web app uses for sessions, and a blocking KEYS over a production
    keyspace to find at most a handful of entries is not a trade worth making.
    """
    if not redis_url:
        return []
    states: list[dict] = []
    try:
        redis = await _client(redis_url)
        try:
            async for key in redis.scan_iter(match=f"{RECORDING_KEY_PREFIX}*"):
                state = _decode(await redis.get(key))
                if state is not None:
                    states.append(state)
        finally:
            await redis.aclose()
    except Exception as exc:
        log.warning("Could not list persisted recording states: %s", exc)
        return []
    return states


def _decode(raw) -> dict | None:
    if not raw:
        return None
    try:
        state = json.loads(raw)
    except (TypeError, ValueError):
        log.warning("Ignoring an unreadable recording state entry.")
        return None
    if not isinstance(state, dict) or not state.get("session_id"):
        return None
    return state
