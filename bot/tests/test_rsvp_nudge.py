"""The "who hasn't answered" nudge (#1158, D302, D303).

One post in the campaign's channel naming only the people who have not answered
a confirmed session, which then counts reactions as answers the way the
confirmed post does.
"""

from datetime import datetime, timezone
from unittest.mock import AsyncMock

import discord

from questboard_bot import faces
from questboard_bot.cogs.notifications import NotificationsCog
from questboard_bot.main import BOT_FEATURES

SESSION_ID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
SESSION_URL = f"https://questboard.example.com/sessions/{SESSION_ID}"
AT = "2026-09-22T19:00:00+00:00"
STAMP = int(datetime(2026, 9, 22, 19, 0, tzinfo=timezone.utc).timestamp())


def _extra(**over) -> dict:
    return {
        "number": 14,
        "title": "The Amberwake Council",
        "campaign_name": "Westmarch",
        "confirmed_time": AT,
        "discord_user_ids": ["101", "102", "103"],
        "unlinked_names": ["Ines"],
        "unanswered_count": 4,
        "session_url": SESSION_URL,
        **over,
    }


def _payload(extra: dict) -> dict:
    return {
        "event_type": "rsvp_nudge",
        "event_id": "evt-1",
        "session_id": SESSION_ID,
        "campaign_id": "11111111-2222-3333-4444-555555555555",
        "guild_id": "777666555444333222",
        "channel_id": "999888777666555444",
        "extra": extra,
    }


def test_the_bot_says_it_can_post_the_nudge():
    assert "rsvp_nudge" in BOT_FEATURES


def test_the_text_mentions_the_linked_and_names_the_unlinked():
    text = faces.rsvp_nudge(_extra())
    assert text == (
        f"<@101> <@102> <@103> Are you in for Session 14, <t:{STAMP}:F>? "
        "React ✅ if you are in, ❌ if you are not, ❔ if you might. "
        f"Session page: <{SESSION_URL}>\n"
        "Not linked yet: Ines. `/link` connects your account, so your reaction counts."
    )
    assert "!" not in text


def test_with_nobody_linked_there_are_no_mentions_and_the_names_remain():
    text = faces.rsvp_nudge(_extra(discord_user_ids=[], unlinked_names=["Ines", "Wes"]))
    assert "<@" not in text
    assert text.startswith("Are you in for Session 14")
    assert "Not linked yet: Ines, Wes." in text


def test_with_no_link_or_time_it_still_asks_and_says_how():
    text = faces.rsvp_nudge(
        {"discord_user_ids": ["7"], "unlinked_names": [], "title": "Untitled Session"}
    )
    assert text.startswith("<@7> Are you in for the session? React ✅")
    assert "](" not in text


def test_a_long_list_is_capped_and_stays_under_the_limit():
    ids = [str(1000 + i) for i in range(60)]
    text = faces.rsvp_nudge(_extra(discord_user_ids=ids, unlinked_names=[]))
    assert text.count("<@") == 40
    assert "and 20 more" in text
    assert len(text) <= 2000


async def test_the_post_pings_only_users_and_seeds_the_three_answers(
    bot, channel, message
):
    cog = NotificationsCog(bot)
    cog._resolve_channel = AsyncMock(return_value=(channel, None))

    await cog.on_bot_notify(_payload(_extra()))

    channel.send.assert_called_once()
    kwargs = channel.send.call_args.kwargs
    assert kwargs.get("embed") is None
    assert kwargs["content"] == faces.rsvp_nudge(_extra())
    mentions = kwargs["allowed_mentions"]
    assert mentions.everyone is False and mentions.roles is False
    assert [u.id for u in mentions.users] == [101, 102, 103]
    seeded = [call.args[0] for call in message.add_reaction.call_args_list]
    assert seeded == ["✅", "❌", "❔"]


async def test_a_reaction_on_the_nudge_counts_as_an_answer(bot, channel, message):
    """The nudge is stored as an attendance message, so the voting cog's one
    RSVP path (the confirmed post's) is what a reaction on it reaches."""
    cog = NotificationsCog(bot)
    cog._resolve_channel = AsyncMock(return_value=(channel, None))

    await cog.on_bot_notify(_payload(_extra()))

    mapping = await cog.get_message_mapping(message.id)
    assert mapping is not None
    assert mapping["type"] == "attendance"
    assert mapping["session_id"] == SESSION_ID


async def test_a_refused_reaction_does_not_lose_the_post_or_its_mapping(
    bot, channel, message
):
    message.add_reaction.side_effect = discord.Forbidden(
        AsyncMock(status=403, reason="Missing Permissions"), "Missing Permissions"
    )
    cog = NotificationsCog(bot)
    cog._resolve_channel = AsyncMock(return_value=(channel, None))

    await cog.on_bot_notify(_payload(_extra()))

    channel.send.assert_called_once()
    assert (await cog.get_message_mapping(message.id))["type"] == "attendance"
    # Handled, so a redelivery does not post it twice.
    assert await cog._already_handled("evt-1")


async def test_an_event_type_this_bot_does_not_know_is_ignored(bot, channel):
    """What an older bot does with rsvp_nudge: a warning, no post, no failure."""
    cog = NotificationsCog(bot)
    cog._resolve_channel = AsyncMock(return_value=(channel, None))
    payload = _payload(_extra())
    payload["event_type"] = "an_event_from_a_newer_backend"

    await cog.on_bot_notify(payload)

    channel.send.assert_not_called()


# ── Nothing a person typed can ping (security review) ────────────────────────

HOSTILE = "@everyone @here <@123> <@&456> [x](http://evil) **b**"


def _assert_defused(text: str) -> None:
    for live in ("@everyone", "@here", "<@123>", "<@&456>", "](http://evil)"):
        assert live not in text


def test_a_hostile_title_and_names_are_defused_in_the_nudge():
    text = faces.rsvp_nudge(
        _extra(number=None, title=HOSTILE, unlinked_names=[HOSTILE])
    )
    _assert_defused(text)


def test_a_hostile_title_and_names_are_defused_in_the_vote_nudge():
    text = faces.vote_nudge(
        {"title": HOSTILE, "unlinked_names": [HOSTILE], "discord_user_ids": ["101"]}
    )
    _assert_defused(text)


def test_only_numeric_ids_are_ever_mentioned():
    ids = ["101", "<@&456>", "@everyone", "12 34", "", "٣٣", "101"]
    assert faces.mention_ids({"discord_user_ids": ids}) == ["101"]
    text = faces.rsvp_nudge(_extra(discord_user_ids=ids, unlinked_names=[]))
    assert text.count("<@") == 1 and "<@101>" in text


async def test_the_allowed_list_is_exact_for_a_hostile_event(bot, channel, message):
    cog = NotificationsCog(bot)
    cog._resolve_channel = AsyncMock(return_value=(channel, None))
    extra = _extra(
        number=None,
        title=HOSTILE,
        campaign_name=HOSTILE,
        discord_user_ids=["101", "<@&456>", "@everyone"],
        unlinked_names=[HOSTILE],
    )
    await cog.on_bot_notify(_payload(extra))
    kwargs = channel.send.call_args.kwargs
    allowed = kwargs["allowed_mentions"]
    assert allowed.everyone is False and allowed.roles is False
    assert [u.id for u in allowed.users] == [101]
    _assert_defused(kwargs["content"])


async def test_the_vote_nudge_sends_with_an_exact_allowed_list(bot, channel):
    cog = NotificationsCog(bot)
    cog._resolve_channel = AsyncMock(return_value=(channel, None))
    payload = _payload(
        {
            "title": HOSTILE,
            "discord_user_ids": ["101", "<@&456>"],
            "unlinked_names": [HOSTILE],
            "nonresponder_count": 3,
        }
    )
    payload["event_type"] = "session_vote_reminder"
    await cog.on_bot_notify(payload)
    kwargs = channel.send.call_args.kwargs
    allowed = kwargs["allowed_mentions"]
    assert allowed.everyone is False and allowed.roles is False
    assert [u.id for u in allowed.users] == [101]
    _assert_defused(kwargs["content"])
