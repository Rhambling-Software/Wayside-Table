"""Redis helpers for backend ↔ bot messaging.

Bot session events (``session_proposed``, ``session_confirmed``,
``session_reminder``, ``session_completed``, ``session_summarised``,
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
from collections.abc import AsyncIterator

import redis
import redis.asyncio as aioredis

from app.config import settings

logger = logging.getLogger(__name__)

RECORDING_STATUS_TTL_SECONDS = 15

# Durable bot-event stream + consumer group (bot side must match these names).
BOT_EVENTS_STREAM = "qb:bot:events"
BOT_EVENTS_GROUP = "qb-bot-workers"
# Cap the stream so a bot that is down for a long time (or never starts) cannot
# grow it without bound. ``~`` (approximate) lets Redis trim on macro-node
# boundaries, which is cheaper than exact trimming.
BOT_EVENTS_MAXLEN = 10000

# Module-level connection pools (Redis DB 0) built once at import so every publish
# / status call reuses pooled connections instead of opening a fresh connection
# per call (see #96). One sync pool for ``publish_bot_event`` (called from Celery
# tasks) and one async pool for the async handlers. Clients created against a pool
# check out a connection per command and return it; closing a client does not
# disconnect the shared pool.
_sync_pool = redis.ConnectionPool.from_url(settings.redis_url, decode_responses=True)
_async_pool = aioredis.ConnectionPool.from_url(
    settings.redis_url, decode_responses=True
)


def recording_channel(guild_id: str) -> str:
    return f"recording:{guild_id}"


def recording_status_key(guild_id: str) -> str:
    return f"qb:recording:{guild_id}:status"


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


def publish_bot_event(payload: dict) -> None:
    """Publish a bot notification event to the stream from synchronous code."""
    stamp_event_id(payload)
    client = redis.Redis(connection_pool=_sync_pool)
    client.xadd(
        BOT_EVENTS_STREAM,
        {"data": json.dumps(payload)},
        maxlen=BOT_EVENTS_MAXLEN,
        approximate=True,
    )


async def publish_bot_event_async(payload: dict) -> None:
    """Publish a bot notification event to the stream from async handlers."""
    stamp_event_id(payload)
    client = aioredis.Redis(connection_pool=_async_pool)
    await client.xadd(
        BOT_EVENTS_STREAM,
        {"data": json.dumps(payload)},
        maxlen=BOT_EVENTS_MAXLEN,
        approximate=True,
    )


async def get_cached_recording_status(guild_id: str) -> dict | None:
    """Return the latest bot-published recording status for a guild, if fresh."""
    client = aioredis.Redis(connection_pool=_async_pool)
    raw = await client.get(recording_status_key(guild_id))
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        logger.warning(
            "Ignoring malformed cached recording status for guild %s.", guild_id
        )
        return None


async def subscribe_recording_status(guild_id: str) -> AsyncIterator[dict]:
    """Yield live recording-status payloads published for a guild."""
    redis_client = aioredis.Redis(connection_pool=_async_pool)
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
                yield json.loads(message.get("data") or "{}")
            except json.JSONDecodeError:
                logger.warning(
                    "Ignoring malformed recording status payload for guild %s.",
                    guild_id,
                )
    finally:
        # Closing the pubsub returns its dedicated connection to the shared pool;
        # the client itself is pool-backed so it must not be aclose()-d here.
        await pubsub.close()
