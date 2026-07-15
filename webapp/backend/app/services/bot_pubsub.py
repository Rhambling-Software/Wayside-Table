"""Redis pub/sub helpers for backend ↔ bot messaging."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator

import redis
import redis.asyncio as aioredis

from app.config import settings

logger = logging.getLogger(__name__)

BOT_NOTIFICATIONS_CHANNEL = "qb:bot:notifications"
RECORDING_STATUS_TTL_SECONDS = 15


def recording_channel(guild_id: str) -> str:
    return f"recording:{guild_id}"


def recording_status_key(guild_id: str) -> str:
    return f"qb:recording:{guild_id}:status"


def publish_bot_event(payload: dict) -> None:
    """Publish a bot notification event from synchronous code."""
    client = redis.from_url(settings.redis_url, decode_responses=True)
    try:
        client.publish(BOT_NOTIFICATIONS_CHANNEL, json.dumps(payload))
    finally:
        client.close()


async def publish_bot_event_async(payload: dict) -> None:
    """Publish a bot notification event from async request handlers."""
    async with aioredis.from_url(settings.redis_url, decode_responses=True) as client:
        await client.publish(BOT_NOTIFICATIONS_CHANNEL, json.dumps(payload))


async def get_cached_recording_status(guild_id: str) -> dict | None:
    """Return the latest bot-published recording status for a guild, if fresh."""
    async with aioredis.from_url(settings.redis_url, decode_responses=True) as client:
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
    redis_client = aioredis.from_url(settings.redis_url, decode_responses=True)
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
        await pubsub.close()
        await redis_client.aclose()
