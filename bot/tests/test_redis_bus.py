"""Tests for the bot-event stream consumer (services/redis_bus).

Redis is mocked (no live server): these cover the consume→dispatch→XACK path,
the consumer-group creation semantics (MKSTREAM, ignore BUSYGROUP), and the
one-shot backlog drain. A real cross-restart delivery test needs a live Redis
and is documented as a manual procedure in the PR notes.
"""

import json
from unittest.mock import AsyncMock, MagicMock

import pytest
from redis import exceptions as redis_exceptions

from questboard_bot.services.redis_bus import (
    BOT_EVENTS_GROUP,
    BOT_EVENTS_STREAM,
    _drain_pending,
    _ensure_group,
    _process_entry,
)


def _fake_redis() -> MagicMock:
    redis = MagicMock()
    redis.xack = AsyncMock()
    redis.xgroup_create = AsyncMock()
    redis.xreadgroup = AsyncMock()
    return redis


# ── _process_entry ────────────────────────────────────────────────────────────


async def test_process_entry_dispatches_to_cog_and_acks():
    cog = MagicMock()
    cog.on_bot_notify = AsyncMock()
    bot = MagicMock()
    bot.get_cog.return_value = cog
    redis = _fake_redis()

    payload = {"event_type": "session_completed", "event_id": "e1"}
    await _process_entry(bot, redis, "1-0", {"data": json.dumps(payload)})

    cog.on_bot_notify.assert_awaited_once_with(payload)
    redis.xack.assert_awaited_once_with(BOT_EVENTS_STREAM, BOT_EVENTS_GROUP, "1-0")


async def test_process_entry_acks_malformed_without_dispatch():
    cog = MagicMock()
    cog.on_bot_notify = AsyncMock()
    bot = MagicMock()
    bot.get_cog.return_value = cog
    redis = _fake_redis()

    await _process_entry(bot, redis, "1-0", {"data": "not-json"})

    cog.on_bot_notify.assert_not_awaited()
    # Poison entries are still acked so they cannot block the group forever.
    redis.xack.assert_awaited_once_with(BOT_EVENTS_STREAM, BOT_EVENTS_GROUP, "1-0")


async def test_process_entry_falls_back_to_dispatch_when_cog_absent():
    bot = MagicMock()
    bot.get_cog.return_value = None
    bot.dispatch = MagicMock()
    redis = _fake_redis()

    payload = {"event_type": "vote_update", "event_id": "e2"}
    await _process_entry(bot, redis, "2-0", {"data": json.dumps(payload)})

    bot.dispatch.assert_called_once_with("bot_notify", payload)
    redis.xack.assert_awaited_once()


# ── _drain_pending ────────────────────────────────────────────────────────────


async def test_drain_pending_processes_backlog_until_empty():
    cog = MagicMock()
    cog.on_bot_notify = AsyncMock()
    bot = MagicMock()
    bot.is_closed.return_value = False
    bot.get_cog.return_value = cog
    redis = _fake_redis()

    entry = ("1-0", {"data": json.dumps({"event_type": "session_completed", "event_id": "e1"})})
    redis.xreadgroup.side_effect = [
        [[BOT_EVENTS_STREAM, [entry]]],  # one pending entry
        [[BOT_EVENTS_STREAM, []]],       # then empty → stop
    ]

    await _drain_pending(bot, redis)

    cog.on_bot_notify.assert_awaited_once()
    redis.xack.assert_awaited_once_with(BOT_EVENTS_STREAM, BOT_EVENTS_GROUP, "1-0")
    assert redis.xreadgroup.await_count == 2
    # Backlog is read at id "0" (pending list), not ">".
    assert redis.xreadgroup.call_args_list[0].args[2] == {BOT_EVENTS_STREAM: "0"}


async def test_drain_pending_stops_when_no_backlog():
    bot = MagicMock()
    bot.is_closed.return_value = False
    bot.get_cog.return_value = MagicMock(on_bot_notify=AsyncMock())
    redis = _fake_redis()
    redis.xreadgroup.side_effect = [[]]

    await _drain_pending(bot, redis)

    redis.xack.assert_not_awaited()
    assert redis.xreadgroup.await_count == 1


# ── _ensure_group ─────────────────────────────────────────────────────────────


async def test_ensure_group_creates_stream_and_group():
    redis = _fake_redis()
    await _ensure_group(redis)
    redis.xgroup_create.assert_awaited_once()
    kwargs = redis.xgroup_create.call_args.kwargs
    assert kwargs["mkstream"] is True
    assert kwargs["id"] == "0"


async def test_ensure_group_ignores_busygroup():
    redis = _fake_redis()
    redis.xgroup_create.side_effect = redis_exceptions.ResponseError(
        "BUSYGROUP Consumer Group name already exists"
    )
    # Must not raise — the group already existing is the normal steady state.
    await _ensure_group(redis)


async def test_ensure_group_reraises_other_errors():
    redis = _fake_redis()
    redis.xgroup_create.side_effect = redis_exceptions.ResponseError("WRONGTYPE bad key")
    with pytest.raises(redis_exceptions.ResponseError):
        await _ensure_group(redis)
