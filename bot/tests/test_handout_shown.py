"""``handout_shown`` — a handout posted to the channel, or DMed to named
people instead (lane 8 PR 5, #734, §3.8, D61).
"""

from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from questboard_bot import faces
from questboard_bot.cogs.notifications import NotificationsCog
from tests.embeds import link_in

CAMPAIGN_ID = "11111111-2222-3333-4444-555555555555"
CHANNEL_ID = "999888777666555444"
FILE_ID = "aaaaaaaa-0000-0000-0000-0000000000ff"


def _channel_payload(**extra) -> dict:
    body = {"title": "A torn letter", "file_id": FILE_ID, "to": "channel"}
    body.update(extra)
    return {
        "event_id": "handout_shown:1",
        "event_type": "handout_shown",
        "session_id": "",
        "campaign_id": CAMPAIGN_ID,
        "guild_id": "777666555444333222",
        "channel_id": CHANNEL_ID,
        "extra": body,
    }


def _dm_payload(discord_ids: list[str], **extra) -> dict:
    body = {"title": "A torn letter", "file_id": FILE_ID, "to": discord_ids}
    body.update(extra)
    return {
        "event_id": "handout_shown:2",
        "event_type": "handout_shown",
        "session_id": "",
        "campaign_id": CAMPAIGN_ID,
        "guild_id": "",
        "channel_id": "",
        "extra": body,
    }


@pytest.fixture
def cog(bot, channel):
    c = NotificationsCog(bot)
    c._resolve_channel = AsyncMock(return_value=(channel, None))
    return c


# ── The channel case ─────────────────────────────────────────────────────────


async def test_it_is_posted_to_the_channel_with_the_file_attached(cog, bot, channel):
    bot.api.get_file = AsyncMock(return_value=(b"%PDF-1.4 ...", "letter.pdf"))

    await cog.on_bot_notify(_channel_payload())

    bot.api.get_file.assert_awaited_once()
    channel.send.assert_awaited_once()
    kwargs = channel.send.call_args.kwargs
    assert "A torn letter" in kwargs["embed"].title
    assert kwargs["file"].filename == "letter.pdf"


async def test_a_file_over_discords_cap_is_announced_without_an_attachment(
    cog, bot, channel
):
    huge = b"x" * (9 * 1024 * 1024)
    bot.api.get_file = AsyncMock(return_value=(huge, "map.pdf"))

    await cog.on_bot_notify(_channel_payload())

    channel.send.assert_awaited_once()
    kwargs = channel.send.call_args.kwargs
    assert "file" not in kwargs
    assert "too large" in kwargs["embed"].description


async def test_a_revoked_handout_is_announced_as_no_longer_available(
    cog, bot, channel
):
    bot.api.get_file = AsyncMock(return_value=None)

    await cog.on_bot_notify(_channel_payload())

    channel.send.assert_awaited_once()
    kwargs = channel.send.call_args.kwargs
    assert "file" not in kwargs
    assert "no longer available" in kwargs["embed"].description


async def test_a_url_is_offered_alongside_the_attachment(cog, bot, channel):
    bot.api.get_file = AsyncMock(return_value=(b"data", "x.pdf"))

    await cog.on_bot_notify(
        _channel_payload(url="https://quest.example/wiki/abc")
    )

    embed = channel.send.call_args.kwargs["embed"]
    assert link_in(embed) == "[Open in Wayside Table](https://quest.example/wiki/abc)"


async def test_the_bot_reports_the_channel_message_id_back(cog, bot, channel):
    bot.api.get_file = AsyncMock(return_value=(b"data", "x.pdf"))
    bot.api.post_reveal_message = AsyncMock()
    channel.send.return_value = MagicMock(id=999)

    await cog.on_bot_notify(_channel_payload(reveal_id="rev-1"))

    bot.api.post_reveal_message.assert_awaited_once_with(
        "rev-1", str(channel.id), 999
    )


# ── The DM case (a chosen audience, not a channel) ──────────────────────────


async def test_a_chosen_audience_is_dmed_not_posted_to_the_channel(
    cog, bot, channel
):
    person = MagicMock()
    person.send = AsyncMock()
    bot.get_user.return_value = person
    bot.api.get_file = AsyncMock(return_value=(b"data", "letter.pdf"))

    await cog.on_bot_notify(_dm_payload(["222333444555666777"]))

    channel.send.assert_not_called()
    person.send.assert_awaited_once()
    assert person.send.call_args.kwargs["file"].filename == "letter.pdf"


async def test_a_dm_says_when_the_file_is_too_large(cog, bot):
    person = MagicMock()
    person.send = AsyncMock()
    bot.get_user.return_value = person
    bot.api.get_file = AsyncMock(return_value=(b"x" * (9 * 1024 * 1024), "map.pdf"))

    await cog.on_bot_notify(_dm_payload(["222333444555666777"]))

    kwargs = person.send.call_args.kwargs
    assert "file" not in kwargs and "too large" in kwargs["embed"].description


async def test_every_named_person_is_dmed(cog, bot):
    people = {}

    def _get_user(uid):
        person = people.setdefault(uid, MagicMock())
        person.send = AsyncMock()
        return person

    bot.get_user.side_effect = _get_user
    bot.api.get_file = AsyncMock(return_value=(b"data", "letter.pdf"))

    await cog.on_bot_notify(_dm_payload(["111", "222"]))

    assert len(people) == 2
    for person in people.values():
        person.send.assert_awaited_once()


async def test_discord_refusing_a_dm_is_recorded_against_the_person(cog, bot):
    person = MagicMock()
    person.send = AsyncMock(
        side_effect=discord.Forbidden(
            MagicMock(status=403), "Cannot send messages to this user"
        )
    )
    bot.get_user.return_value = person
    bot.api.get_file = AsyncMock(return_value=(b"data", "letter.pdf"))
    bot.guilds = []

    await cog.on_bot_notify(_dm_payload(["222333444555666777"]))

    bot.api.post_dm_status.assert_awaited_once_with(
        "222333444555666777", status="no_shared_server"
    )


async def test_the_bot_reports_each_dm_message_id_back(cog, bot):
    def _get_user(uid):
        person = MagicMock()
        person.send = AsyncMock(return_value=MagicMock(id=555, channel=MagicMock(id=777)))
        return person

    bot.get_user.side_effect = _get_user
    bot.api.get_file = AsyncMock(return_value=(b"data", "letter.pdf"))
    bot.api.post_reveal_dm_message = AsyncMock()

    await cog.on_bot_notify(_dm_payload(["111"], reveal_id="rev-2"))

    bot.api.post_reveal_dm_message.assert_awaited_once_with("rev-2", "777", 555)


# ── Taking it back down deletes what it made (D157, #896) ──────────────────
#
# One event for every reveal, shelf card or handout: ``reveal_taken_back``
# with a ``messages`` list.


async def test_taking_a_handout_back_deletes_the_channel_post(cog, bot):
    posted = AsyncMock()
    fetched_channel = MagicMock()
    fetched_channel.fetch_message = AsyncMock(return_value=posted)
    bot.get_channel.return_value = fetched_channel

    payload = {
        "event_id": "reveal_taken_back:1",
        "event_type": "reveal_taken_back",
        "session_id": "",
        "campaign_id": CAMPAIGN_ID,
        "guild_id": "777666555444333222",
        # The backend keeps lane 10's single-post shape alongside the list, so
        # an older bot still deletes the post; this one reads the list only,
        # and deletes it exactly once.
        "channel_id": CHANNEL_ID,
        "extra": {
            "message_id": "999",
            "messages": [{"channel_id": CHANNEL_ID, "message_id": "999"}],
        },
    }
    await cog.on_bot_notify(payload)

    fetched_channel.fetch_message.assert_awaited_once_with(999)
    posted.delete.assert_awaited_once()


async def test_taking_a_handout_back_deletes_every_dm(cog, bot):
    channels = {}

    def _get_channel(cid):
        ch = channels.setdefault(cid, MagicMock())
        ch.fetch_message = AsyncMock(return_value=AsyncMock())
        return ch

    bot.get_channel.side_effect = _get_channel

    payload = {
        "event_id": "reveal_taken_back:2",
        "event_type": "reveal_taken_back",
        "session_id": "",
        "campaign_id": CAMPAIGN_ID,
        "guild_id": "777666555444333222",
        "channel_id": "",
        "extra": {
            "messages": [
                {"channel_id": "111", "message_id": "222"},
                {"channel_id": "333", "message_id": "444"},
            ]
        },
    }
    await cog.on_bot_notify(payload)

    assert set(channels) == {111, 333}
    for ch in channels.values():
        ch.fetch_message.assert_awaited_once()
        ch.fetch_message.return_value.delete.assert_awaited_once()


async def test_one_dm_already_gone_does_not_stop_the_rest(cog, bot):
    gone = MagicMock()
    gone.fetch_message = AsyncMock(side_effect=discord.Forbidden(MagicMock(status=403), "no"))
    still_there = MagicMock()
    message = AsyncMock()
    still_there.fetch_message = AsyncMock(return_value=message)
    bot.get_channel.side_effect = lambda cid: {111: gone, 333: still_there}[cid]

    payload = {
        "event_id": "reveal_taken_back:4",
        "event_type": "reveal_taken_back",
        "session_id": "",
        "campaign_id": CAMPAIGN_ID,
        "guild_id": "777666555444333222",
        "channel_id": "",
        "extra": {
            "messages": [
                {"channel_id": "111", "message_id": "222"},
                {"channel_id": "333", "message_id": "444"},
            ]
        },
    }
    await cog.on_bot_notify(payload)

    message.delete.assert_awaited_once()


async def test_taking_a_handout_back_is_silent_when_already_gone(cog, bot):
    ch = MagicMock()
    ch.fetch_message = AsyncMock(
        side_effect=discord.NotFound(MagicMock(status=404), "Unknown Message")
    )
    bot.get_channel.return_value = ch

    payload = {
        "event_id": "reveal_taken_back:3",
        "event_type": "reveal_taken_back",
        "session_id": "",
        "campaign_id": CAMPAIGN_ID,
        "guild_id": "777666555444333222",
        "channel_id": "",
        "extra": {"messages": [{"channel_id": CHANNEL_ID, "message_id": "999"}]},
    }
    # Must not raise.
    await cog.on_bot_notify(payload)


async def test_a_transient_fetch_failure_is_not_marked_handled(cog, bot):
    """So a redelivery of the same event tries again."""
    bot.api.get_file = AsyncMock(side_effect=RuntimeError("network blip"))
    cog._mark_handled = AsyncMock()

    await cog.on_bot_notify(_dm_payload(["222333444555666777"]))

    cog._mark_handled.assert_not_called()
