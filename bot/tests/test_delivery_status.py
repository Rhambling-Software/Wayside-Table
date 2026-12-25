"""A channel that cannot be reached stops being a silent black hole (#369).

`notification_channel_id` is a snowflake a GM types into a text box with no
validation. Wrong, deleted, or invisible to the bot, and `_resolve_channel`
returned None, a warning went into a log nobody reads, and `_process_entry`
XACKed the entry exactly as if it had been delivered. Every notification that
campaign would ever send vanished, permanently, with no error anywhere.

The ack stays — a poison entry must not block the consumer group forever — but
it is no longer the whole story: the reason is now recorded against the campaign
in Wayside Table first, and the campaign page shows it. These lock in that the
record happens, that it says *why*, that it clears itself, and that a failure to
record is itself loud.
"""

import json
import logging
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from questboard_bot.cogs.notifications import NotificationsCog
from questboard_bot.services.redis_bus import (
    BOT_EVENTS_GROUP,
    BOT_EVENTS_STREAM,
    _process_entry,
)

CAMPAIGN_ID = "11111111-2222-3333-4444-555555555555"
CHANNEL_ID = "999888777666555444"


def _payload(channel_id: str = CHANNEL_ID, event_type: str = "session_reminder") -> dict:
    return {
        "event_id": "evt-1",
        "event_type": event_type,
        "session_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        "campaign_id": CAMPAIGN_ID,
        "guild_id": "777666555444333222",
        "channel_id": channel_id,
        "extra": {"title": "Session", "campaign_name": "Westmarch", "hours_until": 24},
    }


def _http_error() -> Exception:
    """What api_client raises when Wayside Table itself is unreachable."""
    return RuntimeError("Wayside Table unreachable")


@pytest.fixture
def cog(bot):
    return NotificationsCog(bot)


# ── Each way a channel can fail names itself ──────────────────────────────────


async def test_a_deleted_channel_is_recorded_as_not_found(cog, bot):
    bot.get_channel.return_value = None
    bot.fetch_channel.side_effect = discord.NotFound(MagicMock(), "Unknown Channel")

    await cog.on_bot_notify(_payload())

    bot.api.post_delivery_status.assert_awaited_once()
    kwargs = bot.api.post_delivery_status.call_args.kwargs
    assert kwargs["state"] == "failing"
    assert kwargs["reason"] == "not_found"
    assert kwargs["channel_id"] == CHANNEL_ID
    assert kwargs["event_type"] == "session_reminder"
    # The message is what a GM actually reads, so it has to name the fix.
    assert "typo" in kwargs["message"] or "deleted" in kwargs["message"]
    assert bot.api.post_delivery_status.call_args.args[0] == CAMPAIGN_ID


async def test_an_invisible_channel_is_recorded_as_forbidden(cog, bot):
    bot.get_channel.return_value = None
    bot.fetch_channel.side_effect = discord.Forbidden(MagicMock(), "Missing Access")

    await cog.on_bot_notify(_payload())

    kwargs = bot.api.post_delivery_status.call_args.kwargs
    assert kwargs["reason"] == "forbidden"
    assert "View Channel" in kwargs["message"]


async def test_a_non_numeric_channel_id_is_recorded_as_invalid(cog, bot):
    await cog.on_bot_notify(_payload(channel_id="#general"))

    kwargs = bot.api.post_delivery_status.call_args.kwargs
    assert kwargs["reason"] == "invalid_id"
    bot.fetch_channel.assert_not_awaited()


async def test_a_voice_channel_is_recorded_as_not_text(cog, bot):
    bot.get_channel.return_value = MagicMock(spec=discord.VoiceChannel)

    await cog.on_bot_notify(_payload())

    kwargs = bot.api.post_delivery_status.call_args.kwargs
    assert kwargs["reason"] == "not_text"


async def test_a_campaign_with_no_channel_configured_is_recorded(cog, bot):
    """guild_id set but no channel: the backend still publishes, nothing lands."""
    await cog.on_bot_notify(_payload(channel_id=""))

    kwargs = bot.api.post_delivery_status.call_args.kwargs
    assert kwargs["state"] == "failing"
    assert kwargs["reason"] == "invalid_id"


async def test_a_channel_it_cannot_post_in_is_recorded_as_cannot_send(
    cog, bot, channel
):
    """Resolvable but not postable — the second most common misconfiguration.

    Indistinguishable from success in the old code: resolution succeeded, so
    nothing recorded a problem, and the send exception was swallowed by the
    generic handler.
    """
    bot.get_channel.return_value = channel
    channel.send.side_effect = discord.Forbidden(MagicMock(), "Missing Permissions")

    await cog.on_bot_notify(_payload())

    kwargs = bot.api.post_delivery_status.call_args.kwargs
    assert kwargs["state"] == "failing"
    assert kwargs["reason"] == "cannot_send"
    assert "Send Messages" in kwargs["message"]


@pytest.mark.parametrize("event_type", ["session_proposed", "session_confirmed"])
async def test_a_post_it_cannot_react_to_still_counts_answers_and_says_so(
    cog, bot, channel, message, event_type
):
    """#1615: the post is out, so its mapping must be too, whatever follows."""
    bot.get_channel.return_value = channel
    bot.api.get_session_timeslots.side_effect = RuntimeError("down")
    message.add_reaction.side_effect = discord.Forbidden(MagicMock(), "Missing")
    payload = _payload(event_type=event_type)
    payload["session_id"] = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    payload["extra"] = {
        "title": "T",
        "slot_ids": ["aaaaaaaa-0000-0000-0000-000000000001"],
        "confirmed_time": "2026-04-01T19:00:00+00:00",
    }

    await cog.on_bot_notify(payload)

    assert await cog.get_message_mapping(message.id) is not None
    bot.api.post_delivery_status.assert_awaited_once()
    kwargs = bot.api.post_delivery_status.call_args.kwargs
    assert kwargs["state"] == "failing"
    assert kwargs["reason"] == "cannot_react"

    # A reminder landing doesn't mean the next poll will have its reactions.
    reminder = _payload()
    reminder["event_id"] = "evt-2"
    await cog.on_bot_notify(reminder)
    assert bot.api.post_delivery_status.await_count == 1


# ── The warning clears itself ─────────────────────────────────────────────────


async def test_the_first_successful_post_clears_the_warning(cog, bot, channel):
    bot.get_channel.return_value = channel

    await cog.on_bot_notify(_payload())

    bot.api.post_delivery_status.assert_awaited_once()
    assert bot.api.post_delivery_status.call_args.kwargs["state"] == "ok"


async def test_further_successes_do_not_re_report(cog, bot, channel):
    """One call per campaign per process, not one per notification."""
    bot.get_channel.return_value = channel

    await cog.on_bot_notify(_payload())
    second = _payload()
    second["event_id"] = "evt-2"
    await cog.on_bot_notify(second)

    assert bot.api.post_delivery_status.await_count == 1


async def test_a_failure_after_a_success_is_reported_again(cog, bot, channel):
    bot.get_channel.return_value = channel
    await cog.on_bot_notify(_payload())

    bot.get_channel.return_value = None
    bot.fetch_channel.side_effect = discord.NotFound(MagicMock(), "Unknown Channel")
    second = _payload()
    second["event_id"] = "evt-2"
    await cog.on_bot_notify(second)

    assert bot.api.post_delivery_status.await_count == 2
    assert bot.api.post_delivery_status.call_args.kwargs["state"] == "failing"


async def test_the_admin_test_ping_has_no_campaign_to_report_against(
    cog, bot, channel
):
    bot.get_channel.return_value = channel
    payload = _payload(event_type="test")
    payload["campaign_id"] = ""

    await cog.on_bot_notify(payload)

    bot.api.post_delivery_status.assert_not_awaited()


# ── The entry is still acked, but never silently ──────────────────────────────


async def test_an_unreachable_channel_is_acked_only_after_it_is_recorded(cog, bot):
    """The regression this issue exists for.

    The ack is correct — an entry the bot cannot handle must not wedge the
    consumer group — but on its own it made a black hole look like a delivery.
    """
    bot.get_channel.return_value = None
    bot.fetch_channel.side_effect = discord.NotFound(MagicMock(), "Unknown Channel")
    bot.get_cog.return_value = cog
    redis = MagicMock()
    redis.xack = AsyncMock()

    await _process_entry(bot, redis, "1-0", {"data": json.dumps(_payload())})

    bot.api.post_delivery_status.assert_awaited_once()
    assert bot.api.post_delivery_status.call_args.kwargs["state"] == "failing"
    redis.xack.assert_awaited_once_with(BOT_EVENTS_STREAM, BOT_EVENTS_GROUP, "1-0")


async def test_a_failure_that_cannot_even_be_recorded_is_logged_at_error(
    cog, bot, caplog
):
    """Wayside Table down *and* the channel wrong: the one case with no record.

    It is still acked, so the log line is the only trace that will ever exist —
    which is exactly why it is an error and names the campaign and reason.
    """
    bot.get_channel.return_value = None
    bot.fetch_channel.side_effect = discord.NotFound(MagicMock(), "Unknown Channel")
    bot.api.post_delivery_status.side_effect = _http_error()
    bot.get_cog.return_value = cog
    redis = MagicMock()
    redis.xack = AsyncMock()

    with caplog.at_level(logging.ERROR):
        await _process_entry(bot, redis, "1-0", {"data": json.dumps(_payload())})

    errors = [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert errors, "an unrecorded, acked failure must not be silent"
    said = errors[0].getMessage()
    assert CAMPAIGN_ID in said
    assert "not_found" in said
    redis.xack.assert_awaited_once()


async def test_a_failed_report_is_retried_next_time(cog, bot, channel):
    """A dropped 'ok' must not be remembered as sent, or the banner sticks."""
    bot.get_channel.return_value = channel
    bot.api.post_delivery_status.side_effect = _http_error()
    await cog.on_bot_notify(_payload())

    bot.api.post_delivery_status.side_effect = None
    second = _payload()
    second["event_id"] = "evt-2"
    await cog.on_bot_notify(second)

    assert bot.api.post_delivery_status.await_count == 2
