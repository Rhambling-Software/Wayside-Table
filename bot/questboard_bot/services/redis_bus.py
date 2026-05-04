"""Redis pub/sub integration for bot notifications and recording status."""

import asyncio
import json
import logging
from typing import Any

import redis.asyncio as aioredis

log = logging.getLogger(__name__)

BOT_NOTIFICATIONS_CHANNEL = "qb:bot:notifications"
RECORDING_STATUS_TTL_SECONDS = 15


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


async def listen_for_bot_notifications(bot: Any, redis_url: str) -> None:
    """Subscribe to backend-published bot notification events."""
    if not redis_url:
        log.info("Redis URL not configured; bot notification subscriber disabled.")
        return

    retry_delay = 1.0
    while not bot.is_closed():
        redis = aioredis.from_url(redis_url, decode_responses=True)
        pubsub = redis.pubsub()
        try:
            await pubsub.subscribe(BOT_NOTIFICATIONS_CHANNEL)
            log.info("Subscribed to Redis channel %s.", BOT_NOTIFICATIONS_CHANNEL)
            retry_delay = 1.0

            async for message in pubsub.listen():
                if bot.is_closed():
                    break
                if message.get("type") != "message":
                    continue
                try:
                    payload = json.loads(message.get("data") or "{}")
                except json.JSONDecodeError:
                    log.warning("Ignoring malformed bot notification payload.")
                    continue
                bot.dispatch("bot_notify", payload)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning(
                "Redis bot notification subscriber failed; retrying in %.1fs: %s",
                retry_delay,
                exc,
            )
            await asyncio.sleep(retry_delay)
            retry_delay = min(retry_delay * 2, 30.0)
        finally:
            try:
                await pubsub.close()
            finally:
                await redis.close()
