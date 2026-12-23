"""Redis integration for bot notifications and recording status.

Backend session events arrive over a durable Redis **Stream**
(:data:`BOT_EVENTS_STREAM`) consumed through a **consumer group**. This gives
at-least-once delivery: an event published while the bot is down stays in the
stream and is drained on the next start, instead of being silently dropped by
fire-and-forget pub/sub. Each event carries a UUID ``event_id`` and the
notifications cog deduplicates re-deliveries, so an entry that is redelivered
after a crash (or a copy that also came in over the HTTP ``/notify`` fast path)
is handled at most once.

The ephemeral **recording live-status** channel stays plain pub/sub — those
messages are a best-effort ticker and are fine to lose.
"""

import asyncio
import json
import logging
from typing import Any

import redis.asyncio as aioredis
from redis import exceptions as redis_exceptions

log = logging.getLogger(__name__)

RECORDING_STATUS_TTL_SECONDS = 15

# Durable bot-event stream + consumer group (must match the backend's
# app/services/bot_pubsub.py). A single stable consumer name is used so that,
# after a restart, ``XREADGROUP ... 0`` returns *this* consumer's pending
# (delivered-but-unacked) backlog for crash recovery.
BOT_EVENTS_STREAM = "qb:bot:events"
BOT_EVENTS_GROUP = "qb-bot-workers"
BOT_EVENTS_CONSUMER = "questboard-bot"

# How long XREADGROUP blocks waiting for new entries, in milliseconds. On
# timeout we loop (checking bot.is_closed()) rather than block forever.
_BLOCK_MS = 5000

#: The consumer's read timeout: the block plus room for the reply (#1492
#: follow-up). redis-py 8 gives every client a 5-second ``socket_timeout`` by
#: default, where 5.x gave none, and a socket timeout also caps how long a
#: blocking read may wait. With ``_BLOCK_MS`` at exactly 5 seconds every idle
#: read raced the timeout, so from 5.0.0 the bot logged "Timeout reading from
#: redis" and dropped into its reconnect backoff — up to 30 seconds in which
#: no event (a recording start, a summary to post) was read. Kept finite so a
#: Redis that hangs mid-reply is still noticed.
_CONSUMER_SOCKET_TIMEOUT_S = _BLOCK_MS / 1000 + 10


def recording_channel(guild_id: int | str) -> str:
    return f"recording:{guild_id}"


def recording_status_key(guild_id: int | str) -> str:
    return f"qb:recording:{guild_id}:status"


async def publish_recording_status(
    redis_url: str,
    guild_id: int | str,
    payload: dict,
) -> None:
    """Publish and cache the latest recording status for a guild."""
    if not redis_url:
        return
    async with aioredis.from_url(redis_url, decode_responses=True) as redis:
        encoded = json.dumps(payload)
        await redis.set(
            recording_status_key(guild_id),
            encoded,
            ex=RECORDING_STATUS_TTL_SECONDS,
        )
        await redis.publish(recording_channel(guild_id), encoded)


async def _ensure_group(redis: Any) -> None:
    """Create the consumer group (and stream) if absent; ignore BUSYGROUP.

    Created at id ``0`` so that entries which the backend XADDed *before* the
    group ever existed (bot's very first start) are still delivered rather than
    skipped. On subsequent starts the group already exists and keeps its own
    last-delivered position, so this is a no-op (BUSYGROUP).
    """
    try:
        await redis.xgroup_create(
            BOT_EVENTS_STREAM, BOT_EVENTS_GROUP, id="0", mkstream=True
        )
    except redis_exceptions.ResponseError as exc:
        if "BUSYGROUP" not in str(exc):
            raise


async def _process_entry(bot: Any, redis: Any, entry_id: str, fields: dict) -> None:
    """Dispatch one stream entry to the notifications handler, then XACK it.

    Idempotency (the ``event_id`` check) lives inside the cog's ``on_bot_notify``
    so both this stream path and the HTTP ``/notify`` fast path dedupe against
    one store. The handler is *awaited* before the XACK — that ``mark → ack``
    ordering means a crash after handling but before ack redelivers the entry,
    which the idempotency store then recognises and skips (no double post).

    The entry is XACKed even when it could not be handled (channel gone,
    malformed payload, an error nobody expected): a poison entry left unacked
    would be read again first on every reconnection and stop every event behind
    it. The handler has already done the trying again (#1617). The durability
    guarantee this design targets is the *bot-was-down* case, which the group's
    pending list already covers.

    That ack used to be the end of the story for a misconfigured channel, which
    made it indistinguishable from a delivered one (#369). It still acks — the
    poison-entry argument stands — but ``on_bot_notify`` now records the failure
    against the campaign *before* returning, and this function awaits it, so
    "acked" no longer means "nobody will ever know". If that record cannot be
    written either, the cog logs at error, so nothing is ever both unrecorded
    and acked without a trace.
    """
    raw = fields.get("data") if fields else None
    if raw:
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = None
        if not isinstance(payload, dict):
            log.warning("Ignoring malformed bot event %s.", entry_id)
        elif (cog := bot.get_cog("Notifications")) is not None:
            try:
                await cog.on_bot_notify(payload)
            except Exception:
                log.exception("Bot event %s could not be handled.", entry_id)
        else:
            # Cog not loaded yet — dispatch so the event still reaches a
            # listener (and records its event_id) rather than being lost.
            bot.dispatch("bot_notify", payload)
    await redis.xack(BOT_EVENTS_STREAM, BOT_EVENTS_GROUP, entry_id)


async def _drain_pending(bot: Any, redis: Any) -> None:
    """Replay this consumer's delivered-but-unacked backlog (id ``0``).

    Covers entries handed to this consumer before a crash. Reads with id ``0``
    return the pending list; each is reprocessed and XACKed until none remain.
    This is a one-shot drain of the stream backlog, NOT a periodic catch-up
    poll — after it empties, the caller switches to blocking reads for new
    entries.
    """
    while not bot.is_closed():
        resp = await redis.xreadgroup(
            BOT_EVENTS_GROUP,
            BOT_EVENTS_CONSUMER,
            {BOT_EVENTS_STREAM: "0"},
            count=100,
        )
        entries = resp[0][1] if resp else []
        if not entries:
            return
        for entry_id, fields in entries:
            await _process_entry(bot, redis, entry_id, fields)


async def listen_for_bot_notifications(bot: Any, redis_url: str) -> None:
    """Consume backend session events from the durable Redis stream.

    On each (re)connection: ensure the group exists, drain any pending backlog
    (crash recovery + events published while the bot was down), then block for
    new entries via ``XREADGROUP ... >``.
    """
    if not redis_url:
        log.info("Redis URL not configured; bot notification subscriber disabled.")
        return

    retry_delay = 1.0
    while not bot.is_closed():
        redis = aioredis.from_url(
            redis_url,
            decode_responses=True,
            socket_timeout=_CONSUMER_SOCKET_TIMEOUT_S,
        )
        try:
            await _ensure_group(redis)
            log.info(
                "Consuming bot events from stream %s (group %s).",
                BOT_EVENTS_STREAM,
                BOT_EVENTS_GROUP,
            )

            # Backlog first (unacked pending + anything queued while we were
            # down), then block for new entries.
            await _drain_pending(bot, redis)
            # Only now is this connection known to work: a Redis that lets the
            # group be made and fails the read must still be backed off from.
            retry_delay = 1.0

            while not bot.is_closed():
                resp = await redis.xreadgroup(
                    BOT_EVENTS_GROUP,
                    BOT_EVENTS_CONSUMER,
                    {BOT_EVENTS_STREAM: ">"},
                    count=10,
                    block=_BLOCK_MS,
                )
                if not resp:
                    continue
                for _stream, entries in resp:
                    for entry_id, fields in entries:
                        if bot.is_closed():
                            break
                        await _process_entry(bot, redis, entry_id, fields)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning(
                "Redis bot event consumer failed; retrying in %.1fs: %s",
                retry_delay,
                exc,
            )
            await asyncio.sleep(retry_delay)
            retry_delay = min(retry_delay * 2, 30.0)
        finally:
            try:
                await redis.aclose()
            except Exception:
                pass
