"""A moment's trouble at Discord or Wayside Table does not lose a notification (#1617)."""

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock

import discord
import httpx
import pytest

from questboard_bot.cogs.notifications import NotificationsCog
from questboard_bot.services import redis_bus
from questboard_bot.utils import retry

SESSION_ID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
CAMPAIGN_ID = "11111111-2222-3333-4444-555555555555"
SLOT_A = "aaaaaaaa-0000-0000-0000-000000000001"


@pytest.fixture
def cog(bot, channel):
    c = NotificationsCog(bot)
    c._resolve_channel = AsyncMock(return_value=(channel, None))
    return c


def _discord(status: int, kind=discord.HTTPException) -> discord.HTTPException:
    return kind(MagicMock(status=status), "refused")


def _backend(status: int) -> httpx.HTTPStatusError:
    return httpx.HTTPStatusError(
        "refused",
        request=httpx.Request("GET", "http://qb"),
        response=httpx.Response(status),
    )


def _payload(event_type: str, extra: dict | None = None, event_id: str = "evt-1") -> dict:
    return {
        "event_id": event_id,
        "event_type": event_type,
        "session_id": SESSION_ID,
        "campaign_id": CAMPAIGN_ID,
        "guild_id": "777666555444333222",
        "channel_id": "999888777666555444",
        "extra": {"title": "T", **(extra or {})},
    }


def _reported(bot) -> dict:
    return bot.api.post_delivery_status.call_args.kwargs


# ── The retry itself ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (_discord(503, discord.DiscordServerError), True),
        (_discord(429), True),
        (_discord(400), False),
        (_discord(403, discord.Forbidden), False),
        (_discord(404, discord.NotFound), False),
        (_backend(502), True),
        (_backend(404), False),
        (httpx.ConnectError("down"), True),
        (asyncio.TimeoutError(), True),
        (ValueError("a bug"), False),
    ],
)
def test_only_a_passing_failure_is_worth_another_try(exc, expected):
    assert retry.is_transient(exc) is expected


async def test_it_waits_longer_each_time_and_then_gives_up(monkeypatch):
    slept = []

    async def sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr(retry.asyncio, "sleep", sleep)
    call = AsyncMock(side_effect=httpx.ConnectError("down"))

    with pytest.raises(httpx.ConnectError):
        await retry.again(call, what="try", delays=(2, 10, 30))

    assert slept == [2, 10, 30]
    assert call.await_count == 4


async def test_a_refusal_is_not_asked_twice():
    call = AsyncMock(side_effect=_discord(403, discord.Forbidden))
    with pytest.raises(discord.Forbidden):
        await retry.again(call, what="try")
    assert call.await_count == 1


# ── Posts ─────────────────────────────────────────────────────────────────────


async def test_a_post_that_fails_once_is_posted_once_and_counted(cog, bot, channel):
    channel.send.side_effect = [_discord(503, discord.DiscordServerError), AsyncMock()]
    payload = _payload("session_reminder", {"hours_until": 24})

    await cog.on_bot_notify(payload)

    first, second = channel.send.call_args_list
    # Discord drops the second of two posts with one nonce, so a first try that
    # landed although its answer was lost does not appear twice.
    assert first.kwargs["nonce"] == second.kwargs["nonce"]
    assert len(first.kwargs["nonce"]) <= 25
    assert _reported(bot)["state"] == "ok"

    await cog.on_bot_notify(payload)
    assert channel.send.await_count == 2


async def test_two_posts_never_share_a_nonce(cog, channel):
    for event_id in ("evt-1", "evt-2"):
        await cog.on_bot_notify(_payload("session_reminder", event_id=event_id))
    first, second = channel.send.call_args_list
    assert first.kwargs["nonce"] != second.kwargs["nonce"]


async def test_an_attachment_is_built_afresh_for_each_try(cog, bot, channel, message):
    """discord.py closes a file once it has tried to send it."""
    bot.api.get_file = AsyncMock(return_value=(b"a map", "map.png"))
    seen = []

    async def send(**kwargs):
        seen.append(kwargs["file"].fp.read())
        kwargs["file"].close()
        if len(seen) == 1:
            raise _discord(503, discord.DiscordServerError)
        return message

    channel.send.side_effect = send

    await cog.on_bot_notify(_payload("handout_shown", {"file_id": SESSION_ID}))

    assert seen == [b"a map", b"a map"]


async def test_a_post_that_never_lands_is_reported_to_the_gm(cog, bot, channel):
    channel.send.side_effect = _discord(503, discord.DiscordServerError)

    await cog.on_bot_notify(_payload("session_reminder"))

    assert channel.send.await_count == 4
    assert _reported(bot)["state"] == "failing"
    assert _reported(bot)["reason"] == "unknown"
    assert "couldn't post" in _reported(bot)["message"]


async def test_a_second_copy_waits_for_nobody_and_posts_nothing(cog, channel):
    """The HTTP and stream copies of one event can overlap while one retries."""
    started, release = asyncio.Event(), asyncio.Event()

    async def send(**_kwargs):
        started.set()
        await release.wait()
        return AsyncMock()

    channel.send.side_effect = send
    payload = _payload("session_reminder")
    first = asyncio.create_task(cog.on_bot_notify(payload))
    await started.wait()

    await cog.on_bot_notify(dict(payload))
    release.set()
    await first

    assert channel.send.await_count == 1


# ── What a handler does around its post ───────────────────────────────────────


async def test_a_poll_gets_its_letter_on_a_later_try(cog, bot, channel, message):
    bot.api.get_session_timeslots.side_effect = _backend(404)
    message.add_reaction.side_effect = [_discord(503, discord.DiscordServerError), None]

    await cog.on_bot_notify(_payload("session_proposed", {"slot_ids": [SLOT_A]}))

    assert [c.args[0] for c in message.add_reaction.call_args_list] == ["🇦", "🇦"]
    assert channel.send.await_count == 1


@pytest.mark.parametrize("status", [503, 404])
async def test_a_poll_is_left_alone_when_its_times_cannot_be_read(
    cog, bot, channel, message, status
):
    """Redrawn without them it would lose every time people voted on."""
    bot.api.get_session_timeslots.side_effect = _backend(404)
    await cog.on_bot_notify(_payload("session_proposed", {"slot_ids": [SLOT_A]}))
    before = await cog.get_message_mapping(message.id)
    poll = AsyncMock()
    poll.id = message.id
    channel.fetch_message = AsyncMock(return_value=poll)
    bot.get_channel.return_value = channel
    bot.api.get_session_timeslots.side_effect = _backend(status)
    bot.api.post_delivery_status.reset_mock()

    await cog.on_bot_notify(_payload("session_slate_changed", event_id="evt-2"))

    poll.edit.assert_not_awaited()
    assert await cog.get_message_mapping(message.id) == before
    # A session that is gone is nothing for the GM to act on; an outage is.
    states = [c.kwargs["state"] for c in bot.api.post_delivery_status.call_args_list]
    assert ("failing" in states) is (status == 503)


async def test_an_approved_summary_is_posted_even_if_its_draft_stays(cog, channel):
    channel.fetch_message = AsyncMock(
        side_effect=_discord(503, discord.DiscordServerError)
    )

    await cog.on_bot_notify(
        _payload(
            "session_summary_approved",
            {"summary": "They won.", "summary_discord_message_id": "42"},
        )
    )

    assert channel.fetch_message.await_count == 4
    assert channel.send.await_count == 1


async def test_a_taken_back_post_that_may_still_be_up_is_reported(cog, bot, channel):
    bot.get_channel.return_value = channel
    channel.fetch_message = AsyncMock(
        side_effect=_discord(503, discord.DiscordServerError)
    )
    entries = [{"channel_id": "1", "message_id": str(n)} for n in (10, 11)]

    await cog.on_bot_notify(_payload("reveal_taken_back", {"messages": entries}))

    # The second gets one try: Discord was already given its time.
    assert channel.fetch_message.await_count == 5
    assert _reported(bot)["state"] == "failing"
    assert "delete it in Discord" in _reported(bot)["message"]


async def test_a_taken_back_post_already_gone_is_not_a_problem(cog, bot, channel):
    bot.get_channel.return_value = channel
    channel.fetch_message = AsyncMock(side_effect=_discord(404, discord.NotFound))

    await cog.on_bot_notify(
        _payload(
            "reveal_taken_back", {"messages": [{"channel_id": "1", "message_id": "10"}]}
        )
    )

    bot.api.post_delivery_status.assert_not_awaited()


# ── The stream (#1617, #1620) ─────────────────────────────────────────────────


def _redis() -> MagicMock:
    redis = MagicMock()
    redis.xack = AsyncMock()
    redis.xgroup_create = AsyncMock()
    redis.xreadgroup = AsyncMock()
    redis.aclose = AsyncMock()
    return redis


async def test_an_event_is_acked_only_once_it_has_been_handled():
    order = []
    cog, bot, redis = MagicMock(), MagicMock(), _redis()
    cog.on_bot_notify = AsyncMock(side_effect=lambda _p: order.append("handled"))
    redis.xack.side_effect = lambda *_a: order.append("acked")
    bot.get_cog.return_value = cog

    await redis_bus._process_entry(bot, redis, "1-0", {"data": "{}"})

    assert order == ["handled", "acked"]


@pytest.mark.parametrize("data", ['["a list"]', '"text"', "null", "{}"])
async def test_an_entry_that_cannot_be_handled_never_blocks_the_rest(data):
    cog, bot, redis = MagicMock(), MagicMock(), _redis()
    cog.on_bot_notify = AsyncMock(side_effect=RuntimeError("a bug"))
    bot.get_cog.return_value = cog

    await redis_bus._process_entry(bot, redis, "1-0", {"data": data})

    assert cog.on_bot_notify.await_count == (1 if data == "{}" else 0)
    redis.xack.assert_awaited_once()


async def test_the_listener_handles_what_an_earlier_run_left_first(monkeypatch):
    handled, asked = [], []
    closed = False
    cog, bot, redis = MagicMock(), MagicMock(), _redis()
    bot.is_closed.side_effect = lambda: closed
    bot.get_cog.return_value = cog

    async def notify(payload):
        nonlocal closed
        handled.append(payload["event_id"])
        closed = payload["event_id"] == "new"

    cog.on_bot_notify = notify

    def entry(name):
        return (f"{name}-0", {"data": json.dumps({"event_id": name})})

    pending = [[entry("left over")], []]

    async def read(_group, _consumer, streams, **_kwargs):
        position = streams[redis_bus.BOT_EVENTS_STREAM]
        asked.append(position)
        rows = pending.pop(0) if position == "0" else [entry("new")]
        return [[redis_bus.BOT_EVENTS_STREAM, rows]]

    redis.xreadgroup.side_effect = read
    monkeypatch.setattr(redis_bus.aioredis, "from_url", lambda *_a, **_k: redis)

    await redis_bus.listen_for_bot_notifications(bot, "redis://x")

    assert handled == ["left over", "new"]
    assert asked == ["0", "0", ">"]


async def test_the_wait_grows_until_a_connection_really_works(monkeypatch):
    """A Redis that makes the group and then fails the read was asked every second."""
    slept = []
    bot, redis = MagicMock(), _redis()
    bot.is_closed.side_effect = lambda: len(slept) >= 5
    down = ConnectionError("down")
    # Three failed drains, then one that works and a read that fails.
    redis.xreadgroup.side_effect = [down, down, down, [], down, down]

    async def sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr(redis_bus.asyncio, "sleep", sleep)
    monkeypatch.setattr(redis_bus.aioredis, "from_url", lambda *_a, **_k: redis)

    await redis_bus.listen_for_bot_notifications(bot, "redis://x")

    assert slept == [1.0, 2.0, 4.0, 1.0, 2.0]
