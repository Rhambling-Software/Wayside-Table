"""Notification DMs (lane 10, #736; D152).

A ``notification_dm`` event is one person's notification, not a channel post:
the bell's line, the link and, for session news, the time. These pin down that
it reaches the person and says only that; that it is exempt from the channel
check (an empty channel is not a failure, and the campaign page is never told
the channel failed because a DM did); and that Discord refusing it is recorded
against the person, and cleared by the next DM that lands.
"""

from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from questboard_bot import faces
from questboard_bot.cogs.notifications import NotificationsCog
from tests.embeds import link_in

_dm_embed = faces.notification_dm

DISCORD_ID = "222333444555666777"
CAMPAIGN_ID = "11111111-2222-3333-4444-555555555555"
SESSION_URL = "https://quest.example/sessions/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
WHEN = "2026-10-05T19:00:00+00:00"


def _payload(*, channel_id: str = "", event_id: str = "notification_dm:n1", **extra):
    body = {
        "discord_user_id": DISCORD_ID,
        "kind": "session_confirmed",
        "line": "Session 14 is on: Mon 5 Oct, 8:00 PM",
        "url": SESSION_URL,
        "campaign_name": "The Amberwake Accord",
        "when": WHEN,
        "number": 14,
    }
    body.update(extra)
    return {
        "event_id": event_id,
        "event_type": "notification_dm",
        "session_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        "campaign_id": CAMPAIGN_ID,
        "guild_id": "",
        "channel_id": channel_id,
        "extra": body,
    }


@pytest.fixture
def cog(bot):
    return NotificationsCog(bot)


@pytest.fixture
def person(bot):
    user = MagicMock()
    user.send = AsyncMock()
    bot.get_user.return_value = user
    return user


def _forbidden() -> discord.Forbidden:
    return discord.Forbidden(MagicMock(status=403), "Cannot send messages to this user")


# ── It reaches the person ─────────────────────────────────────────────────────


async def test_a_dm_goes_to_the_person_it_names(cog, bot, person):
    await cog.on_bot_notify(_payload())

    bot.get_user.assert_called_once_with(int(DISCORD_ID))
    person.send.assert_awaited_once()
    embed = person.send.call_args.kwargs["embed"]
    # The one shape (lane 10): the bell's line, then the campaign; the link is
    # the post's one link line rather than the title.
    assert embed.title == "Session 14 is on: Mon 5 Oct, 8:00 PM · The Amberwake Accord"
    assert link_in(embed) == f"[Open in Wayside Table]({SESSION_URL})"


async def test_a_person_not_in_the_cache_is_fetched(cog, bot):
    user = MagicMock()
    user.send = AsyncMock()
    bot.get_user.return_value = None
    bot.fetch_user.return_value = user

    await cog.on_bot_notify(_payload())

    bot.fetch_user.assert_awaited_once_with(int(DISCORD_ID))
    user.send.assert_awaited_once()


async def test_an_empty_channel_is_not_a_failure(cog, bot, person):
    """The channel check is for posts. A DM for a campaign with no channel is
    the ordinary case, and must not raise the campaign page's banner."""
    await cog.on_bot_notify(_payload(channel_id=""))

    person.send.assert_awaited_once()
    bot.api.post_delivery_status.assert_not_awaited()
    bot.fetch_channel.assert_not_awaited()


async def test_it_never_posts_in_the_campaign_channel(cog, bot, person, channel):
    bot.get_channel.return_value = channel

    await cog.on_bot_notify(_payload(channel_id="999888777666555444"))

    person.send.assert_awaited_once()
    channel.send.assert_not_awaited()
    bot.api.post_delivery_status.assert_not_awaited()


async def test_the_same_event_twice_is_one_dm(cog, bot, person):
    """At least once on the stream, at most once in Discord (event_id)."""
    await cog.on_bot_notify(_payload())
    await cog.on_bot_notify(_payload())

    person.send.assert_awaited_once()


# ── What it says (D152) ───────────────────────────────────────────────────────


def _field(embed: discord.Embed, name: str):
    return next((f for f in embed.fields if f.name == name), None)


def test_the_time_is_a_discord_timestamp_in_the_readers_own_zone():
    embed = _dm_embed(_payload()["extra"])
    when = _field(embed, "When")
    assert when is not None
    assert "<t:1791226800:F>" in when.value


def test_no_time_for_news_that_has_none():
    extra = _payload()["extra"]
    del extra["when"]
    assert _field(_dm_embed(extra), "When") is None


def test_the_line_the_link_the_campaign_and_nothing_else():
    """No description: nothing of the session's content rides along (D152).
    In the one shape (lane 10): the campaign follows the line in the title,
    and the footer says why this arrived here."""
    embed = _dm_embed(_payload()["extra"])
    assert embed.description is None
    assert embed.title.endswith(" · The Amberwake Accord")
    assert {f.name for f in embed.fields} == {"When", faces.LINK_FIELD_NAME}
    assert SESSION_URL in link_in(embed)
    assert embed.footer.text == faces.DM_FOOTER
    assert "Notifications" in embed.footer.text


def test_a_relative_link_is_left_out():
    """An instance with no APP_URL sends a path; an embed link must be absolute."""
    embed = _dm_embed(_payload(url="/sessions/abc")["extra"])
    assert embed.url is None
    assert link_in(embed) is None


# ── When Discord refuses ──────────────────────────────────────────────────────


async def test_closed_dms_are_recorded_against_the_person(cog, bot, person):
    person.send.side_effect = _forbidden()
    guild = MagicMock()
    guild.get_member.return_value = MagicMock()  # they share a server
    bot.guilds = [guild]

    await cog.on_bot_notify(_payload())

    bot.api.post_dm_status.assert_awaited_once_with(DISCORD_ID, status="closed")
    bot.api.post_delivery_status.assert_not_awaited()


async def test_no_shared_server_is_its_own_reason(cog, bot, person):
    person.send.side_effect = _forbidden()
    guild = MagicMock()
    guild.get_member.return_value = None
    bot.guilds = [guild]

    await cog.on_bot_notify(_payload())

    bot.api.post_dm_status.assert_awaited_once_with(
        DISCORD_ID, status="no_shared_server"
    )


async def test_an_unknown_account_is_no_shared_server(cog, bot):
    bot.get_user.return_value = None
    bot.fetch_user.side_effect = discord.NotFound(MagicMock(status=404), "Unknown User")

    await cog.on_bot_notify(_payload())

    bot.api.post_dm_status.assert_awaited_once_with(
        DISCORD_ID, status="no_shared_server"
    )


async def test_the_next_dm_that_lands_clears_it(cog, bot, person):
    person.send.side_effect = [_forbidden(), None]
    bot.guilds = []

    await cog.on_bot_notify(_payload(event_id="e1"))
    await cog.on_bot_notify(_payload(event_id="e2"))

    statuses = [c.kwargs["status"] for c in bot.api.post_dm_status.await_args_list]
    assert statuses == ["no_shared_server", "ok"]


async def test_a_run_of_successes_reports_once(cog, bot, person):
    """The first success in a process reports (it may clear an older
    failure); the ones after it are not news."""
    await cog.on_bot_notify(_payload(event_id="e1"))
    await cog.on_bot_notify(_payload(event_id="e2"))
    await cog.on_bot_notify(_payload(event_id="e3"))

    bot.api.post_dm_status.assert_awaited_once_with(DISCORD_ID, status="ok")


async def test_a_quest_board_that_cannot_record_it_is_logged_not_raised(
    cog, bot, person, caplog
):
    person.send.side_effect = _forbidden()
    bot.guilds = []
    bot.api.post_dm_status.side_effect = RuntimeError("Wayside Table unreachable")

    await cog.on_bot_notify(_payload())

    assert "Could not record a DM outcome" in caplog.text


async def test_a_discord_error_leaves_it_to_be_tried_again(cog, bot, person):
    """Not refused, just failed: the event is not marked handled, so a
    redelivery of it sends it."""
    person.send.side_effect = [
        discord.HTTPException(MagicMock(status=500), "Internal Server Error"),
        None,
    ]

    await cog.on_bot_notify(_payload())
    await cog.on_bot_notify(_payload())

    assert person.send.await_count == 2
    bot.api.post_dm_status.assert_awaited_once_with(DISCORD_ID, status="ok")


async def test_a_payload_with_no_person_is_dropped(cog, bot, person, caplog):
    await cog.on_bot_notify(_payload(discord_user_id=""))

    person.send.assert_not_awaited()
    bot.api.post_dm_status.assert_not_awaited()
    assert "no usable discord_user_id" in caplog.text


async def test_the_line_is_never_logged(cog, bot, person, caplog):
    import logging

    caplog.set_level(logging.DEBUG)
    await cog.on_bot_notify(_payload())

    assert "Session 14 is on" not in caplog.text
