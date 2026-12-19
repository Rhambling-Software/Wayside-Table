"""The "who hasn't answered" nudge (#1158, D302, D303).

One plain line in the campaign's channel naming only the people who have not
answered a confirmed session. It holds no text a person typed, and reactions on
it count as answers the way they do on the confirmed post.
"""

import inspect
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

HOSTILE = "@everyone <@123> <@&456> [x](http://evil) `tick` \\ \n# heading"


def _extra(**over) -> dict:
    return {
        "number": 14,
        "title": "The Amberwake Council",
        "campaign_name": "Westmarch",
        "confirmed_time": AT,
        "discord_user_ids": ["101", "102", "103"],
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


def test_the_line_is_mentions_fixed_words_the_number_a_time_and_the_link():
    text = faces.rsvp_nudge(_extra())
    assert text == (
        f"<@101> <@102> <@103> Are you in for Session 14, <t:{STAMP}:F>? "
        "React ✅ if you're in, ❌ if you're not, ❔ if you might. "
        f"Answer here: <{SESSION_URL}>"
    )
    assert "!" not in text and "\n" not in text


def test_the_function_takes_only_the_event_and_reads_no_name():
    assert list(inspect.signature(faces.rsvp_nudge).parameters) == ["extra"]
    plain = faces.rsvp_nudge(_extra())
    hostile = faces.rsvp_nudge(
        _extra(
            title=HOSTILE,
            campaign_name=HOSTILE,
            unlinked_names=[HOSTILE],
            campaign=HOSTILE,
        )
    )
    assert hostile == plain  # byte for byte
    assert "Amberwake" not in plain and "Westmarch" not in plain


def test_without_a_number_it_says_the_next_session():
    text = faces.rsvp_nudge(_extra(number=None, title=HOSTILE))
    assert "Are you in for the next session," in text
    assert "Session True" not in faces.rsvp_nudge(_extra(number=True))


def test_ids_that_are_not_all_digits_are_dropped():
    ids = ["101", "<@&456>", "@everyone", "12 34", "", "٣٣", "1e5", "-7", "101"]
    text = faces.rsvp_nudge(_extra(discord_user_ids=ids))
    assert text.count("<@") == 1 and text.startswith("<@101> Are you in")
    assert "@everyone" not in text and "&456" not in text


def test_the_mention_list_is_capped_and_the_line_fits():
    ids = [str(10**17 + i) for i in range(60)]
    text = faces.rsvp_nudge(_extra(discord_user_ids=ids))
    assert text.count("<@") == 40 and "and 20 more" in text
    assert len(text) <= 2000


def test_a_link_that_is_not_plain_http_is_left_off_and_the_line_is_still_sent():
    for bad in (
        "javascript:alert(1)",
        "ftp://questboard.example.com/x",
        "https://questboard.example.com/x y",
        "https://questboard.example.com/x>[y](http://evil)",
        "https://questboard.example.com/x\nhttp://evil",
        "https://questboard.example.com/" + "a" * 400,
        "",
        None,
    ):
        text = faces.rsvp_nudge(_extra(session_url=bad))
        assert "Answer here" not in text and "evil" not in text
        assert text.startswith("<@101> <@102> <@103> Are you in for Session 14")


def test_with_no_time_it_still_asks():
    text = faces.rsvp_nudge(_extra(confirmed_time=None))
    assert "Are you in for Session 14? React" in text


_UNLINKED_TAIL = (
    " linked Discord: `/link` connects your account, so your reactions count."
)


def test_people_without_discord_are_counted_in_the_vote_reminders_words():
    plain = faces.rsvp_nudge(_extra())
    two = faces.rsvp_nudge(_extra(unlinked_count=2))
    assert two == plain + "\n2 others haven't" + _UNLINKED_TAIL
    one = faces.rsvp_nudge(_extra(unlinked_count=1))
    assert one == plain + "\n1 other hasn't" + _UNLINKED_TAIL
    # The same sentence the vote reminder ends with.
    vote = faces.vote_nudge({"number": 14, "unlinked_names": ["a", "b"]})
    assert vote.endswith("2 others haven't" + _UNLINKED_TAIL)


def test_the_unlinked_count_is_an_int_or_it_is_ignored_and_it_stops_at_99():
    plain = faces.rsvp_nudge(_extra())
    for bad in (0, -1, True, False, "3", 2.0, None, [2], {"n": 2}, HOSTILE):
        assert faces.rsvp_nudge(_extra(unlinked_count=bad)) == plain, repr(bad)
    assert "99+ others haven't" in faces.rsvp_nudge(_extra(unlinked_count=100))
    assert "99 others haven't" in faces.rsvp_nudge(_extra(unlinked_count=99))
    assert "99+ others haven't" in faces.rsvp_nudge(_extra(unlinked_count=10**30))
    assert len(faces.rsvp_nudge(_extra(unlinked_count=10**30))) <= 2000


def test_the_count_line_still_holds_no_person_written_text():
    plain = faces.rsvp_nudge(_extra(unlinked_count=3))
    hostile = faces.rsvp_nudge(
        _extra(
            unlinked_count=3,
            title=HOSTILE,
            campaign_name=HOSTILE,
            unlinked_names=[HOSTILE, "Dev"],
        )
    )
    assert hostile == plain
    assert "Dev" not in plain


async def test_the_post_with_a_count_pings_the_same_exact_ids(bot, channel):
    cog = NotificationsCog(bot)
    cog._resolve_channel = AsyncMock(return_value=(channel, None))
    extra = _extra(discord_user_ids=["101", "102"], unlinked_count=2)

    await cog.on_bot_notify(_payload(extra))

    kwargs = channel.send.call_args.kwargs
    assert kwargs["content"].endswith("2 others haven't" + _UNLINKED_TAIL)
    allowed = kwargs["allowed_mentions"]
    assert allowed.everyone is False and allowed.roles is False
    assert [u.id for u in allowed.users] == [101, 102]


async def test_the_post_pings_exactly_the_valid_ids_and_seeds_the_answers(
    bot, channel, message
):
    cog = NotificationsCog(bot)
    cog._resolve_channel = AsyncMock(return_value=(channel, None))
    extra = _extra(discord_user_ids=["101", "<@&456>", "@everyone", "102", "101"])

    await cog.on_bot_notify(_payload(extra))

    channel.send.assert_called_once()
    kwargs = channel.send.call_args.kwargs
    assert kwargs.get("embed") is None
    assert kwargs["content"] == faces.rsvp_nudge(extra)
    allowed = kwargs["allowed_mentions"]
    assert allowed.everyone is False and allowed.roles is False
    assert [u.id for u in allowed.users] == [101, 102]
    seeded = [call.args[0] for call in message.add_reaction.call_args_list]
    assert seeded == ["✅", "❌", "❔"]


async def test_a_hostile_title_changes_nothing_that_is_posted(bot, channel):
    cog = NotificationsCog(bot)
    cog._resolve_channel = AsyncMock(return_value=(channel, None))
    await cog.on_bot_notify(_payload(_extra()))
    plain = channel.send.call_args.kwargs["content"]
    channel.send.reset_mock()

    payload = _payload(_extra(title=HOSTILE, campaign_name=HOSTILE))
    payload["event_id"] = "evt-2"
    await cog.on_bot_notify(payload)

    assert channel.send.call_args.kwargs["content"] == plain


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


async def test_the_vote_reminder_pings_only_the_ids_it_mentions(bot, channel):
    """allowed_mentions was users=True: any <@id> typed into a title or a name
    would ping. It is now the exact ids, and only digits."""
    cog = NotificationsCog(bot)
    cog._resolve_channel = AsyncMock(return_value=(channel, None))
    payload = _payload(
        {
            "number": 14,
            "title": "<@999> @everyone <@&456>",
            "discord_user_ids": ["101", "<@&456>", "102"],
            "unlinked_names": ["<@888>"],
            "nonresponder_count": 4,
        }
    )
    payload["event_type"] = "session_vote_reminder"
    await cog.on_bot_notify(payload)

    allowed = channel.send.call_args.kwargs["allowed_mentions"]
    assert allowed.everyone is False and allowed.roles is False
    assert [u.id for u in allowed.users] == [101, 102]


# ── The time carries the campaign's zone (owner, #1158) ──────────────────────


def _at(iso: str, tz) -> str:
    return faces.rsvp_nudge(_extra(confirmed_time=iso, timezone=tz))


def test_the_campaigns_zone_is_named_by_its_abbreviation_with_local_time_beside():
    iso = "2026-10-14T01:00:00+00:00"  # 8:00 pm on Tuesday 13 October in Chicago
    unix = int(datetime(2026, 10, 14, 1, 0, tzinfo=timezone.utc).timestamp())
    text = _at(iso, "America/Chicago")
    assert (
        f"Are you in for Session 14, Tuesday 13 October at 8:00 pm CDT "
        f"(<t:{unix}:t> your time)? React"
    ) in text
    assert "America" not in text and "Chicago" not in text


def test_the_same_zone_reads_cst_in_december():
    text = _at("2026-12-15T02:00:00+00:00", "America/Chicago")
    assert "Monday 14 December at 8:00 pm CST (" in text


def test_morning_and_noon_use_the_twelve_hour_clock():
    assert "at 12:05 am UTC (" in _at("2026-10-13T00:05:00+00:00", "UTC")
    assert "at 12:30 pm UTC (" in _at("2026-10-13T12:30:00+00:00", "UTC")


def test_a_zone_with_only_a_numeric_abbreviation_reads_utc_plus_hours():
    assert "at 11:00 pm UTC+3 (" in _at("2026-10-13T20:00:00+00:00", "Europe/Istanbul")
    assert "UTC+5:45 (" in _at("2026-10-13T20:00:00+00:00", "Asia/Kathmandu")


def test_a_missing_unknown_or_hostile_zone_falls_back_and_is_never_printed():
    unix = int(datetime(2026, 9, 22, 19, 0, tzinfo=timezone.utc).timestamp())
    for bad in (
        None,
        "",
        "Mars/Olympus",
        "../../etc/passwd",
        "<@&456> @everyone [x](http://evil)",
        "America/Chicago\n# heading",
        123,
    ):
        text = faces.rsvp_nudge(_extra(timezone=bad))
        assert f"Session 14, <t:{unix}:F>? React" in text, bad
        assert "your time" not in text
        assert "evil" not in text and "passwd" not in text and "Mars" not in text
        assert "everyone" not in text and "heading" not in text
