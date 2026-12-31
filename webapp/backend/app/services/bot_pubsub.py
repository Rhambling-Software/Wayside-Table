"""Redis helpers for backend ↔ bot messaging.

Bot session events (``session_proposed``, ``session_confirmed``,
``session_reminder``, ``session_completed``,
``vote_update``, ``session_summary_approved`` …) are delivered over a Redis
**Stream** (:data:`BOT_EVENTS_STREAM`) consumed by the bot through a consumer
group. The stream gives at-least-once delivery: an event ``XADD``-ed while the
bot is down stays in the stream and is drained on restart, unlike the old
fire-and-forget pub/sub which silently dropped anything published with no live
subscriber. Every event is stamped with a UUID ``event_id`` so the bot can
deduplicate re-deliveries (and the optional HTTP ``/notify`` fast path).

The ephemeral **recording live-status** channel stays plain pub/sub — it is a
best-effort ticker whose messages are fine to lose, so it must not go on the
durable stream.

Redis DB 0 (``settings.redis_url``) is used — never DB 1/2, which belong to
Celery.
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from collections.abc import AsyncIterator, Iterable
from datetime import datetime, timezone

import redis

from app import redis_pool
from app.config import settings

logger = logging.getLogger(__name__)

RECORDING_STATUS_TTL_SECONDS = 15

#: How long the backend's own memo of the last active recording outlives the
#: bot's status key. Long enough that a GM who opens the app a few minutes after
#: the bot died is still told the recording went quiet; short enough that a
#: guild nobody has touched since lunchtime is not still claiming one.
RECORDING_LAST_ACTIVE_TTL_SECONDS = 600

# Durable bot-event stream + consumer group (bot side must match these names).
BOT_EVENTS_STREAM = "qb:bot:events"
BOT_EVENTS_GROUP = "qb-bot-workers"


# Cap the stream so a bot that is down for a long time (or never starts) cannot
# grow it without bound. ``~`` (approximate) lets Redis trim on macro-node
# boundaries, which is cheaper than exact trimming.
#
# Configurable since #415: every tenant's events share this one stream, so the
# right cap depends on deployment volume and how long a maintenance window
# realistically runs. Trimming an *unread* entry loses it outright — there is
# no catch-up — so an instance that outgrows its cap needs to know before that
# happens, which is what ``detect_unread_trim`` below is for.
def _events_maxlen() -> int:
    """Read the cap at call time so a settings change needs no code change."""
    return settings.bot_events_maxlen


# Kept for callers and tests that referenced the old constant. The functions
# below read the setting rather than this, so overriding the setting works.
BOT_EVENTS_MAXLEN = 10000

# Pooled connections (Redis DB 0) so every publish / status call reuses one
# rather than opening a fresh connection per call (see #96). Clients created
# against a pool check out a connection per command and return it; closing a
# client does not disconnect the shared pool.
#
# The sync pool is a module global because a synchronous connection has nothing
# to be bound to. The async one *is* bound — to the event loop it was opened on
# — so it comes from :mod:`app.redis_pool`, which keys it on the running loop.
# Both of the async callers below are reachable from Celery beat tasks
# (``check_bot_event_stream``, ``warn_before_audio_deletion``), each of which is
# its own ``asyncio.run``; a shared module-level async pool hands the second
# task a connection whose loop is closed. That is #573, and its shape here would
# have been quieter still than in the slot service — ``detect_unread_trim``
# reads any failure as "no stream yet" and reports *no data loss*.
#
# It carries the same connect/read timeouts as the async pool (#841): its only
# command is a non-blocking ``XADD``, so nothing here waits on Redis for data.
_sync_pool = redis.ConnectionPool.from_url(
    settings.redis_url, decode_responses=True, **redis_pool.TIMEOUT_KWARGS
)


def recording_channel(guild_id: str) -> str:
    return f"recording:{guild_id}"


def recording_status_key(guild_id: str) -> str:
    return f"qb:recording:{guild_id}:status"


def recording_last_active_key(guild_id: str) -> str:
    """The backend's own memo of the last *active* status it saw (#727, SH-6).

    The bot's status key lives for 15 seconds and is republished every two, so
    a bot that dies mid-recording leaves nothing behind after fifteen seconds
    and the live bar would say "not being recorded" — which is the one thing
    IS-001 says it must never say when it does not know. This key is written by
    the backend, is not part of the bot contract, and outlives the bot's own by
    ten minutes so that "we heard a recording recently and have not heard the
    end of it" is a state the endpoint can actually report.
    """
    return f"qb:bot:recording:last_active:{guild_id}"


def stamp_event_id(payload: dict) -> str:
    """Ensure *payload* carries a stable ``event_id`` and return it.

    Called at publish time so every copy of an event (the durable stream entry
    and the optional HTTP ``/notify`` fast path) shares one id the bot can
    deduplicate against. If the caller already stamped an id (e.g. before the
    HTTP fast path posted it), that id is preserved.
    """
    event_id = payload.get("event_id")
    if not event_id:
        event_id = str(uuid.uuid4())
        payload["event_id"] = event_id
    return event_id


# ── Deep links (#391) ─────────────────────────────────────────────────────────
#
# Every notification the bot posts is about something with a page in Wayside
# Table. These build
# that URL in one place so the answer cannot drift between call sites, and they
# live next to the publish helpers because the URL is part of the event payload
# rather than part of any one task.


def app_url_for(path: str) -> str | None:
    """Absolute Wayside Table URL for *path*, or ``None`` when ``app_url`` is unset.

    ``None`` rather than a relative path on purpose: a Discord embed can only
    carry an absolute URL, and a half-built one renders as literal text in the
    channel. An instance with no ``APP_URL`` configured therefore gets embeds
    with no link — exactly what it had before — instead of broken ones.

    ``app_url`` is read at call time, not captured at import, so a reconfigured
    process (or a test) sees the new value without reimporting this module.
    """
    base = (settings.app_url or "").strip().rstrip("/")
    if not base:
        return None
    return f"{base}/{path.lstrip('/')}"


def session_url_for(session_id) -> str | None:
    """Deep link to a session's page, or ``None`` if it cannot be built."""
    if not session_id:
        return None
    return app_url_for(f"/sessions/{session_id}")


def session_url_extra(session_id) -> dict[str, str]:
    """``{"session_url": ...}`` to splat into an event's ``extra``, or ``{}``.

    The splat form keeps each call site to one line and makes "omit the field"
    the default when there is nothing to link — the bot renders fine without it.
    """
    url = session_url_for(session_id)
    return {"session_url": url} if url else {}


def publish_bot_event(payload: dict) -> None:
    """Publish a bot notification event to the stream from synchronous code."""
    stamp_event_id(payload)
    client = redis.Redis(connection_pool=_sync_pool)
    client.xadd(
        BOT_EVENTS_STREAM,
        {"data": json.dumps(payload)},
        maxlen=_events_maxlen(),
        approximate=True,
    )


async def publish_bot_event_async(payload: dict) -> None:
    """Publish a bot notification event to the stream from async handlers."""
    stamp_event_id(payload)
    client = redis_pool.client()
    await client.xadd(
        BOT_EVENTS_STREAM,
        {"data": json.dumps(payload)},
        maxlen=_events_maxlen(),
        approximate=True,
    )


def _stream_id_sort_key(entry_id: str) -> tuple[int, int]:
    """Order Redis stream ids, which are ``<ms>-<seq>`` and not comparable as text.

    ``"9-0"`` sorts after ``"10-0"`` lexically, which would invert the very
    comparison this exists to make.
    """
    ms, _, seq = entry_id.partition("-")
    return int(ms), int(seq or 0)


async def detect_unread_trim() -> int | None:
    """Return how many entries were trimmed before the bot read them (#415).

    The cap is enforced by ``XADD MAXLEN``, which drops the *oldest* entries
    regardless of whether anyone consumed them. A bot down long enough loses
    those outright — the stream is the durable path, so there is no catch-up.

    Detected by comparing the consumer group's ``last-delivered-id`` against
    the stream's oldest surviving entry. If the group never got as far as what
    is now the first entry, everything between was trimmed unread.

    Returns 0 when the group is keeping up, ``None`` when there is nothing to
    compare yet (no stream, no group, or an empty stream) — deliberately not 0,
    because "no data" and "no loss" are different answers and only one of them
    should reassure anyone.
    """
    client = redis_pool.client()
    try:
        info = await client.xinfo_stream(BOT_EVENTS_STREAM)
        groups = await client.xinfo_groups(BOT_EVENTS_STREAM)
    except Exception as exc:
        # A missing stream is the normal state before the first event.
        logger.debug("Bot event stream not inspectable yet: %s", exc)
        return None

    first_entry = info.get("first-entry")
    if not first_entry:
        return None
    first_id = first_entry[0] if isinstance(first_entry, (list, tuple)) else first_entry

    group = next((g for g in groups if g.get("name") == BOT_EVENTS_GROUP), None)
    if group is None:
        return None
    last_delivered = group.get("last-delivered-id")
    if not last_delivered:
        return None

    if _stream_id_sort_key(last_delivered) >= _stream_id_sort_key(first_id):
        return 0

    # The group's cursor is behind the oldest surviving entry: the gap between
    # them is gone. Redis cannot say exactly how many, so report the group's
    # own lag if it offers one and fall back to "at least one".
    lag = group.get("lag")
    return int(lag) if isinstance(lag, int) and lag > 0 else 1


async def remember_recording_status(guild_id: str, payload: dict | None) -> None:
    """Keep (or clear) the backend's memo of the last active recording.

    Called from every path where the backend *sees* a status payload, which is
    the only way it can learn anything: the bot writes its key and republishes
    every two seconds, and it does not write this one.

    * An **active** payload refreshes the memo. Ten minutes later it is gone by
      itself, so a guild nobody has looked at since lunchtime never claims to
      still be recording.
    * An **inactive** payload deletes it. A bot that says "I have stopped" has
      stopped; leaving the memo would make a clean stop read as a recording
      that went quiet.
    * **Nothing at all** leaves it alone, because absence is not evidence of a
      stop — that is the whole case this memo exists for.

    The residual gap, worth knowing: if the bot publishes its stop while nobody
    is polling, the inactive payload expires unseen and the memo survives its
    ten minutes, so a clean stop can read as ``stale`` for a few minutes. That
    is the safe direction of the two — IS-001 is that a recording nobody can
    account for must not read as "not being recorded".

    Never raises. A Redis hiccup here must not fail the read it rode in on.
    """
    if payload is None:
        return
    client = redis_pool.client()
    key = recording_last_active_key(guild_id)
    try:
        if payload.get("active"):
            await client.set(
                key,
                json.dumps(
                    {
                        "payload": payload,
                        "seen_at": datetime.now(timezone.utc).isoformat(),
                    }
                ),
                ex=RECORDING_LAST_ACTIVE_TTL_SECONDS,
            )
        else:
            await client.delete(key)
    except Exception as exc:  # pragma: no cover — Redis unavailable
        logger.debug(
            "Could not update the recording memo for guild %s: %s", guild_id, exc
        )


async def get_last_active_recording(
    guild_id: str,
) -> tuple[dict | None, datetime | None]:
    """The last active status the backend saw, and when it saw it.

    ``(None, None)`` when there is no memo — which, ten minutes after the fact,
    is also how "it ended and nobody is watching" looks.
    """
    client = redis_pool.client()
    try:
        raw = await client.get(recording_last_active_key(guild_id))
    except Exception as exc:  # pragma: no cover — Redis unavailable
        logger.debug(
            "Could not read the recording memo for guild %s: %s", guild_id, exc
        )
        return None, None
    if not raw:
        return None, None
    try:
        memo = json.loads(raw)
        seen_at = datetime.fromisoformat(memo["seen_at"])
    except (json.JSONDecodeError, KeyError, TypeError, ValueError):
        logger.warning("Ignoring a malformed recording memo for guild %s.", guild_id)
        return None, None
    if seen_at.tzinfo is None:
        seen_at = seen_at.replace(tzinfo=timezone.utc)
    return memo.get("payload"), seen_at


async def get_cached_recording_status(guild_id: str) -> dict | None:
    """Return the latest bot-published recording status for a guild, if fresh."""
    client = redis_pool.client()
    raw = await client.get(recording_status_key(guild_id))
    if not raw:
        return None
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        logger.warning(
            "Ignoring malformed cached recording status for guild %s.", guild_id
        )
        return None
    await remember_recording_status(guild_id, payload)
    return payload


async def cached_recording_sessions(guild_ids: Iterable[str]) -> set[uuid.UUID]:
    """The sessions that the bot is recording in these Discord servers."""
    keys = [recording_status_key(guild_id) for guild_id in guild_ids]
    found = set()
    for raw in await redis_pool.client().mget(keys) if keys else ():
        try:
            status = json.loads(raw) if raw else {}
            if status.get("active"):
                found.add(uuid.UUID(status["session_id"]))
        except (ValueError, KeyError, TypeError, AttributeError):
            continue  # "Test the bot" has no session
    return found


async def get_cached_recording_status_with_age(
    guild_id: str,
) -> tuple[dict | None, float | None]:
    """The cached status and how many seconds ago the bot wrote it.

    The bot's payload carries no timestamp, and adding one would be a contract
    change on both sides for something Redis already knows: the key is written
    with a fixed TTL, so what is left of that TTL *is* its age. One extra
    round trip, pipelined with the read.

    Age is ``None`` when there is nothing cached, and is clamped at zero — a
    key whose TTL was somehow raised should read as "just now" rather than
    negative.

    Also refreshes the backend's own memo of the last active recording, which
    is what lets ``/live`` still say something once this key has expired.
    """
    client = redis_pool.client()
    key = recording_status_key(guild_id)
    pipe = client.pipeline()
    pipe.get(key)
    pipe.pttl(key)
    raw, pttl = await pipe.execute()
    if not raw:
        return None, None
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        logger.warning(
            "Ignoring malformed cached recording status for guild %s.", guild_id
        )
        return None, None
    await remember_recording_status(guild_id, payload)
    if not isinstance(pttl, int) or pttl < 0:
        # No TTL on the key (or Redis could not say): treat it as just written
        # rather than inventing an age the caller would act on.
        return payload, 0.0
    age = RECORDING_STATUS_TTL_SECONDS - (pttl / 1000.0)
    return payload, max(0.0, age)


async def subscribe_recording_status(guild_id: str) -> AsyncIterator[dict]:
    """Yield live recording-status payloads published for a guild.

    Every payload also updates the memo. A GM watching the recording dashboard
    is the case this covers: the SSE stream is open for the whole session, so
    the memo stays warm even when nobody is polling ``/live``, and the *stop*
    is seen the moment it is published rather than being missed and leaving a
    clean stop reading as ``stale``.
    """
    # The one blocking reader in the backend: the SSE stream waits on a
    # subscription for up to 30 s per ``get_message``. A client with a read
    # timeout (#841) would raise on every quiet gap, so this one has no read
    # timeout; ``get_message(timeout=30.0)`` is what bounds the wait.
    redis_client = redis_pool.blocking_client()
    pubsub = redis_client.pubsub()
    try:
        await pubsub.subscribe(recording_channel(guild_id))
        while True:
            message = await pubsub.get_message(
                ignore_subscribe_messages=True,
                timeout=30.0,
            )
            if message is None:
                await asyncio.sleep(0.1)
                continue
            try:
                payload = json.loads(message.get("data") or "{}")
            except json.JSONDecodeError:
                logger.warning(
                    "Ignoring malformed recording status payload for guild %s.",
                    guild_id,
                )
                continue
            await remember_recording_status(guild_id, payload)
            yield payload
    finally:
        # Closing the pubsub returns its dedicated connection to the shared pool;
        # the client itself is pool-backed so it must not be aclose()-d here.
        await pubsub.close()
