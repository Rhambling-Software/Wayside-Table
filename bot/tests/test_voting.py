"""Tests for VotingCog — reaction routing, API calls, and acknowledgements.

Acknowledgements are channel messages that delete themselves, not DMs (#371):
a reaction is not an interaction so there is no ephemeral reply, success needed
acknowledging as well as failure, and DMs are closed for a large share of users
(#392). `_ack_channel` below is what every one of these asserts against.
"""

import uuid
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from questboard_bot.cogs.voting import VotingCog, _yes_slate


# ── Fixtures ──────────────────────────────────────────────────────────────────


SESSION_ID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
SLOT_ID_A = "aaaaaaaa-0000-0000-0000-000000000001"
SLOT_ID_B = "aaaaaaaa-0000-0000-0000-000000000002"
USER_ID = 444333222111000999
BOT_USER_ID = 111111111111111111
MESSAGE_ID = 123456789012345678


@pytest.fixture
def notifications_cog():
    nc = MagicMock()
    nc.get_message_mapping = AsyncMock()
    return nc


@pytest.fixture
def cog(bot, notifications_cog):
    c = VotingCog(bot)
    bot.get_cog.return_value = notifications_cog
    return c


def _make_payload(
    user_id: int,
    message_id: int,
    emoji_str: str,
) -> discord.RawReactionActionEvent:
    payload = MagicMock(spec=discord.RawReactionActionEvent)
    payload.user_id = user_id
    payload.message_id = message_id
    payload.emoji = MagicMock()
    payload.emoji.__str__ = MagicMock(return_value=emoji_str)
    return payload


def _ack_channel(bot) -> MagicMock:
    """Wire up the channel the cog will acknowledge into, and return it."""
    channel = MagicMock()
    channel.send = AsyncMock()
    bot.get_channel.return_value = channel
    return channel


def _said(channel) -> str:
    """Everything the cog said in the channel, joined."""
    return " ".join(str(c.args[0]) for c in channel.send.call_args_list)


def _voting_mapping(slot_ids: list[str]) -> dict:
    return {"session_id": SESSION_ID, "slot_order": slot_ids, "type": "voting"}


def _attendance_mapping() -> dict:
    return {"session_id": SESSION_ID, "slot_order": [], "type": "attendance"}


def _feedback_mapping() -> dict:
    return {"session_id": SESSION_ID, "slot_order": [], "type": "transcript_feedback"}


# ── Bot's own reactions are ignored ───────────────────────────────────────────


async def test_bot_own_reaction_is_ignored(cog, bot, notifications_cog):
    payload = _make_payload(BOT_USER_ID, MESSAGE_ID, "🇦")
    await cog._handle_reaction(payload, reaction_added=True)
    notifications_cog.get_message_mapping.assert_not_called()
    bot.api.put_vote.assert_not_called()


# ── Unknown message is ignored ────────────────────────────────────────────────


async def test_untracked_message_is_ignored(cog, bot, notifications_cog):
    notifications_cog.get_message_mapping.return_value = None
    payload = _make_payload(USER_ID, MESSAGE_ID, "🇦")
    await cog._handle_reaction(payload, reaction_added=True)
    bot.api.get_platform_link.assert_not_called()


# ── Notifications cog not loaded ──────────────────────────────────────────────


async def test_notifications_cog_not_loaded(cog, bot):
    bot.get_cog.return_value = None
    payload = _make_payload(USER_ID, MESSAGE_ID, "🇦")
    await cog._handle_reaction(payload, reaction_added=True)
    bot.api.get_platform_link.assert_not_called()


# ── Unlinked user is told, in the channel ─────────────────────────────────────


async def test_unlinked_user_is_told_why_nothing_happened(
    cog, bot, notifications_cog, platform_link_response
):
    notifications_cog.get_message_mapping.return_value = _voting_mapping([SLOT_ID_A])
    bot.api.get_platform_link.return_value = None  # not linked
    channel = _ack_channel(bot)

    payload = _make_payload(USER_ID, MESSAGE_ID, "🇦")
    await cog._handle_reaction(payload, reaction_added=True)

    channel.send.assert_called_once()
    said = _said(channel)
    assert f"<@{USER_ID}>" in said
    assert "/link" in said
    bot.api.put_vote.assert_not_called()


async def test_an_unsendable_channel_message_is_swallowed(cog, bot, notifications_cog):
    notifications_cog.get_message_mapping.return_value = _voting_mapping([SLOT_ID_A])
    bot.api.get_platform_link.return_value = None
    channel = _ack_channel(bot)
    channel.send.side_effect = discord.Forbidden(MagicMock(), "Missing Permissions")
    channel.fetch_message = AsyncMock(return_value=AsyncMock())

    payload = _make_payload(USER_ID, MESSAGE_ID, "🇦")
    await cog._handle_reaction(payload, reaction_added=True)
    # Should not raise.


# ── Voting reactions (session_proposed) ──────────────────────────────────────


async def test_vote_add_calls_put_vote_yes(cog, bot, notifications_cog, platform_link_response):
    notifications_cog.get_message_mapping.return_value = _voting_mapping([SLOT_ID_A, SLOT_ID_B])
    bot.api.get_platform_link.return_value = platform_link_response

    payload = _make_payload(USER_ID, MESSAGE_ID, "🇦")
    await cog._handle_reaction(payload, reaction_added=True)

    bot.api.put_vote.assert_called_once_with(
        session_id=uuid.UUID(SESSION_ID),
        slot_id=uuid.UUID(SLOT_ID_A),
        discord_user_id=str(USER_ID),
        availability="yes",
    )


async def test_vote_remove_calls_put_vote_no(cog, bot, notifications_cog, platform_link_response):
    notifications_cog.get_message_mapping.return_value = _voting_mapping([SLOT_ID_A])
    bot.api.get_platform_link.return_value = platform_link_response

    payload = _make_payload(USER_ID, MESSAGE_ID, "🇦")
    await cog._handle_reaction(payload, reaction_added=False)

    bot.api.put_vote.assert_called_once_with(
        session_id=uuid.UUID(SESSION_ID),
        slot_id=uuid.UUID(SLOT_ID_A),
        discord_user_id=str(USER_ID),
        availability="no",
    )


async def test_vote_second_slot(cog, bot, notifications_cog, platform_link_response):
    notifications_cog.get_message_mapping.return_value = _voting_mapping([SLOT_ID_A, SLOT_ID_B])
    bot.api.get_platform_link.return_value = platform_link_response

    payload = _make_payload(USER_ID, MESSAGE_ID, "🇧")
    await cog._handle_reaction(payload, reaction_added=True)

    bot.api.put_vote.assert_called_once_with(
        session_id=uuid.UUID(SESSION_ID),
        slot_id=uuid.UUID(SLOT_ID_B),
        discord_user_id=str(USER_ID),
        availability="yes",
    )


async def test_vote_unknown_emoji_is_ignored(cog, bot, notifications_cog, platform_link_response):
    notifications_cog.get_message_mapping.return_value = _voting_mapping([SLOT_ID_A])
    bot.api.get_platform_link.return_value = platform_link_response

    payload = _make_payload(USER_ID, MESSAGE_ID, "👍")  # not a slot emoji
    await cog._handle_reaction(payload, reaction_added=True)

    bot.api.put_vote.assert_not_called()


async def test_vote_emoji_out_of_range_is_ignored(cog, bot, notifications_cog, platform_link_response):
    # Only 1 slot but 🇧 (index 1) reacted.
    notifications_cog.get_message_mapping.return_value = _voting_mapping([SLOT_ID_A])
    bot.api.get_platform_link.return_value = platform_link_response

    payload = _make_payload(USER_ID, MESSAGE_ID, "🇧")
    await cog._handle_reaction(payload, reaction_added=True)

    bot.api.put_vote.assert_not_called()


async def test_vote_api_error_is_swallowed(cog, bot, notifications_cog, platform_link_response):
    notifications_cog.get_message_mapping.return_value = _voting_mapping([SLOT_ID_A])
    bot.api.get_platform_link.return_value = platform_link_response
    bot.api.put_vote.side_effect = Exception("API error")

    payload = _make_payload(USER_ID, MESSAGE_ID, "🇦")
    await cog._handle_reaction(payload, reaction_added=True)
    # Should not raise.


# ── _yes_slate (EX-024) ────────────────────────────────────────────────────────


def test_yes_slate_one_letter():
    assert _yes_slate({SLOT_ID_A: "yes"}, [SLOT_ID_A, SLOT_ID_B]) == "A works for you."


def test_yes_slate_two_letters():
    assert (
        _yes_slate({SLOT_ID_A: "yes", SLOT_ID_B: "yes"}, [SLOT_ID_A, SLOT_ID_B])
        == "A and B work for you."
    )


def test_yes_slate_ignores_no_and_maybe():
    assert (
        _yes_slate({SLOT_ID_A: "no", SLOT_ID_B: "maybe"}, [SLOT_ID_A, SLOT_ID_B]) == ""
    )


def test_yes_slate_empty_when_nothing_is_yes():
    assert _yes_slate({}, [SLOT_ID_A, SLOT_ID_B]) == ""


# ── Attendance reactions (session_confirmed) ──────────────────────────────────


async def test_attendance_yes(cog, bot, notifications_cog, platform_link_response):
    notifications_cog.get_message_mapping.return_value = _attendance_mapping()
    bot.api.get_platform_link.return_value = platform_link_response

    payload = _make_payload(USER_ID, MESSAGE_ID, "✅")
    await cog._handle_reaction(payload, reaction_added=True)

    bot.api.put_attendance.assert_called_once_with(
        session_id=uuid.UUID(SESSION_ID),
        discord_user_id=str(USER_ID),
        attended=True,
        rsvp=None,
    )


async def test_attendance_no(cog, bot, notifications_cog, platform_link_response):
    notifications_cog.get_message_mapping.return_value = _attendance_mapping()
    bot.api.get_platform_link.return_value = platform_link_response

    payload = _make_payload(USER_ID, MESSAGE_ID, "❌")
    await cog._handle_reaction(payload, reaction_added=True)

    bot.api.put_attendance.assert_called_once_with(
        session_id=uuid.UUID(SESSION_ID),
        discord_user_id=str(USER_ID),
        attended=False,
        rsvp=None,
    )


async def test_attendance_maybe(cog, bot, notifications_cog, platform_link_response):
    """❔ (EX-023, D50): a soft answer, carried as ``rsvp`` not ``attended``."""
    notifications_cog.get_message_mapping.return_value = _attendance_mapping()
    bot.api.get_platform_link.return_value = platform_link_response

    payload = _make_payload(USER_ID, MESSAGE_ID, "❔")
    await cog._handle_reaction(payload, reaction_added=True)

    bot.api.put_attendance.assert_called_once_with(
        session_id=uuid.UUID(SESSION_ID),
        discord_user_id=str(USER_ID),
        attended=None,
        rsvp="maybe",
    )


async def test_attendance_unknown_emoji_ignored(cog, bot, notifications_cog, platform_link_response):
    notifications_cog.get_message_mapping.return_value = _attendance_mapping()
    bot.api.get_platform_link.return_value = platform_link_response

    payload = _make_payload(USER_ID, MESSAGE_ID, "🎲")
    await cog._handle_reaction(payload, reaction_added=True)

    bot.api.put_attendance.assert_not_called()


async def test_attendance_clears_the_other_two_reactions(
    cog, bot, notifications_cog, platform_link_response
):
    """Mutual exclusion (EX-023): recording ✅ removes this user's ❌ and ❔."""
    notifications_cog.get_message_mapping.return_value = _attendance_mapping()
    bot.api.get_platform_link.return_value = platform_link_response
    channel = MagicMock()
    message = AsyncMock()
    channel.fetch_message = AsyncMock(return_value=message)
    bot.get_channel.return_value = channel
    bot.get_user.return_value = MagicMock()

    payload = _make_payload(USER_ID, MESSAGE_ID, "✅")
    await cog._handle_reaction(payload, reaction_added=True)

    removed = {c.args[0] for c in message.remove_reaction.await_args_list}
    assert removed == {"❌", "❔"}


async def test_changing_an_rsvp_keeps_the_new_answer(
    cog, bot, notifications_cog, platform_link_response
):
    """#1615: the ❌ the bot clears comes back as an event of its own.

    It used to be recorded as an answer, so the player who had just said ✅ was
    marked as not coming, or the other way round.
    """
    notifications_cog.get_message_mapping.return_value = _attendance_mapping()
    bot.api.get_platform_link.return_value = platform_link_response
    bot.api.withdraw_attendance.return_value = {"withdrawn": False}
    channel = _ack_channel(bot)

    await cog._handle_reaction(
        _make_payload(USER_ID, MESSAGE_ID, "✅"), reaction_added=True
    )
    said = _said(channel)
    await cog._handle_reaction(
        _make_payload(USER_ID, MESSAGE_ID, "❌"), reaction_added=False
    )

    bot.api.put_attendance.assert_awaited_once()
    bot.api.withdraw_attendance.assert_awaited_once_with(
        session_id=uuid.UUID(SESSION_ID), discord_user_id=str(USER_ID), answer="no"
    )
    assert _said(channel) == said, "the bot's own clean-up says nothing"


@pytest.mark.parametrize("emoji,answer", [("✅", "yes"), ("❌", "no"), ("❔", "maybe")])
async def test_taking_off_a_reaction_takes_back_the_rsvp(
    cog, bot, notifications_cog, platform_link_response, emoji, answer
):
    notifications_cog.get_message_mapping.return_value = _attendance_mapping()
    bot.api.get_platform_link.return_value = platform_link_response
    channel = _ack_channel(bot)

    await cog._handle_reaction(
        _make_payload(USER_ID, MESSAGE_ID, emoji), reaction_added=False
    )

    bot.api.put_attendance.assert_not_called()
    assert bot.api.withdraw_attendance.call_args.kwargs["answer"] == answer
    assert "taken back" in _said(channel)


async def test_a_failed_account_lookup_is_said(cog, bot, notifications_cog):
    """#1615: the reaction stays on the post, so silence reads as recorded."""
    notifications_cog.get_message_mapping.return_value = _voting_mapping([SLOT_ID_A])
    bot.api.get_platform_link.side_effect = RuntimeError("backend down")
    channel = _ack_channel(bot)

    await cog._handle_reaction(
        _make_payload(USER_ID, MESSAGE_ID, "🎲"), reaction_added=True
    )
    channel.send.assert_not_called()

    await cog._handle_reaction(
        _make_payload(USER_ID, MESSAGE_ID, "🇦"), reaction_added=True
    )
    assert "couldn't record that" in _said(channel)


async def test_a_retired_letter_records_nothing(
    cog, bot, notifications_cog, platform_link_response
):
    notifications_cog.get_message_mapping.return_value = _voting_mapping(
        ["", SLOT_ID_A]
    )
    bot.api.get_platform_link.return_value = platform_link_response
    _ack_channel(bot)

    await cog._handle_reaction(
        _make_payload(USER_ID, MESSAGE_ID, "🇦"), reaction_added=True
    )
    bot.api.put_vote.assert_not_called()


# ── Transcript feedback reactions (session_summarised) ───────────────────────


async def test_feedback_add_thumbs_up(cog, bot, notifications_cog, platform_link_response):
    notifications_cog.get_message_mapping.return_value = _feedback_mapping()
    bot.api.get_platform_link.return_value = platform_link_response

    payload = _make_payload(USER_ID, MESSAGE_ID, "👍")
    await cog._handle_reaction(payload, reaction_added=True)

    bot.api.put_transcript_feedback.assert_called_once_with(
        session_id=uuid.UUID(SESSION_ID),
        discord_user_id=str(USER_ID),
        rating="accurate",
    )


async def test_feedback_add_issues(cog, bot, notifications_cog, platform_link_response):
    notifications_cog.get_message_mapping.return_value = _feedback_mapping()
    bot.api.get_platform_link.return_value = platform_link_response

    payload = _make_payload(USER_ID, MESSAGE_ID, "⚠️")
    await cog._handle_reaction(payload, reaction_added=True)

    bot.api.put_transcript_feedback.assert_called_once_with(
        session_id=uuid.UUID(SESSION_ID),
        discord_user_id=str(USER_ID),
        rating="issues",
    )


async def test_feedback_remove_deletes_feedback(cog, bot, notifications_cog, platform_link_response):
    notifications_cog.get_message_mapping.return_value = _feedback_mapping()
    bot.api.get_platform_link.return_value = platform_link_response

    payload = _make_payload(USER_ID, MESSAGE_ID, "👍")
    await cog._handle_reaction(payload, reaction_added=False)

    bot.api.delete_transcript_feedback.assert_called_once_with(
        session_id=uuid.UUID(SESSION_ID),
        discord_user_id=str(USER_ID),
    )


async def test_feedback_unknown_emoji_on_remove_ignored(cog, bot, notifications_cog, platform_link_response):
    notifications_cog.get_message_mapping.return_value = _feedback_mapping()
    bot.api.get_platform_link.return_value = platform_link_response

    payload = _make_payload(USER_ID, MESSAGE_ID, "🎲")
    await cog._handle_reaction(payload, reaction_added=False)

    bot.api.delete_transcript_feedback.assert_not_called()


# ── Legacy mapping without "type" key defaults to voting ─────────────────────


async def test_legacy_mapping_without_type_defaults_to_voting(
    cog, bot, notifications_cog, platform_link_response
):
    # Mapping from before v0.8.0 — no "type" key.
    notifications_cog.get_message_mapping.return_value = {
        "session_id": SESSION_ID,
        "slot_order": [SLOT_ID_A],
    }
    bot.api.get_platform_link.return_value = platform_link_response

    payload = _make_payload(USER_ID, MESSAGE_ID, "🇦")
    await cog._handle_reaction(payload, reaction_added=True)

    bot.api.put_vote.assert_called_once()


# ── on_raw_reaction_add / remove listeners ────────────────────────────────────


async def test_on_raw_reaction_add_delegates(cog, bot, notifications_cog, platform_link_response):
    notifications_cog.get_message_mapping.return_value = _voting_mapping([SLOT_ID_A])
    bot.api.get_platform_link.return_value = platform_link_response

    payload = _make_payload(USER_ID, MESSAGE_ID, "🇦")
    await cog.on_raw_reaction_add(payload)

    bot.api.put_vote.assert_called_once()
    assert bot.api.put_vote.call_args.kwargs["availability"] == "yes"


async def test_on_raw_reaction_remove_delegates(cog, bot, notifications_cog, platform_link_response):
    notifications_cog.get_message_mapping.return_value = _voting_mapping([SLOT_ID_A])
    bot.api.get_platform_link.return_value = platform_link_response

    payload = _make_payload(USER_ID, MESSAGE_ID, "🇦")
    await cog.on_raw_reaction_remove(payload)

    bot.api.put_vote.assert_called_once()
    assert bot.api.put_vote.call_args.kwargs["availability"] == "no"


# ── A failed reaction is visible to the player (#409) ─────────────────────────
#
# Every failure below used to be a log line and nothing else. The reaction
# stays on the message either way, so the player had every reason to think it
# landed — and auto_close_voting would later confirm a time from whatever
# votes did arrive, with nothing to say the tally was short.


def _bot_authored(payload, bot_user_id: int = BOT_USER_ID):
    """Mark a payload as a reaction on one of the bot's own messages."""
    payload.message_author_id = bot_user_id
    payload.channel_id = 987654321098765432
    return payload


async def test_a_failed_vote_tells_the_player(
    cog, bot, notifications_cog, platform_link_response
):
    """The issue's scenario: a backend blip during a busy voting window."""
    notifications_cog.get_message_mapping.return_value = _voting_mapping([SLOT_ID_A])
    bot.api.get_platform_link.return_value = platform_link_response
    bot.api.put_vote.side_effect = RuntimeError("backend down")
    channel = _ack_channel(bot)

    payload = _bot_authored(_make_payload(USER_ID, MESSAGE_ID, "🇦"))
    await cog._handle_reaction(payload, reaction_added=True)

    channel.send.assert_called_once()
    said = _said(channel)
    assert f"<@{USER_ID}>" in said
    # It has to say the vote did NOT count — "something went wrong" leaves the
    # player guessing whether to redo it — and which option it was about.
    assert "couldn't record your vote" in said
    assert "Option A" in said
    assert "before voting closes" in said
    # Long enough to read and act on, unlike the success receipt.
    assert channel.send.call_args.kwargs["delete_after"] == 30


async def test_a_failed_rsvp_tells_the_player(
    cog, bot, notifications_cog, platform_link_response
):
    notifications_cog.get_message_mapping.return_value = _attendance_mapping()
    bot.api.get_platform_link.return_value = platform_link_response
    bot.api.put_attendance.side_effect = RuntimeError("backend down")
    channel = _ack_channel(bot)

    payload = _bot_authored(_make_payload(USER_ID, MESSAGE_ID, "✅"))
    await cog._handle_reaction(payload, reaction_added=True)

    assert "couldn't record your" in _said(channel)


async def test_a_failed_feedback_reaction_tells_the_player(
    cog, bot, notifications_cog, platform_link_response
):
    notifications_cog.get_message_mapping.return_value = _feedback_mapping()
    bot.api.get_platform_link.return_value = platform_link_response
    bot.api.put_transcript_feedback.side_effect = RuntimeError("backend down")
    channel = _ack_channel(bot)

    payload = _bot_authored(_make_payload(USER_ID, MESSAGE_ID, "👍"))
    await cog._handle_reaction(payload, reaction_added=True)

    assert "couldn't record your" in _said(channel)


# ── A recorded reaction says so too (#371) ────────────────────────────────────
#
# The other half of the same silence: a vote that worked and a vote that was
# dropped looked exactly alike, because neither said anything.


async def test_a_successful_vote_is_acknowledged(
    cog, bot, notifications_cog, platform_link_response
):
    notifications_cog.get_message_mapping.return_value = _voting_mapping([SLOT_ID_A])
    bot.api.get_platform_link.return_value = platform_link_response
    channel = _ack_channel(bot)

    payload = _bot_authored(_make_payload(USER_ID, MESSAGE_ID, "🇦"))
    await cog._handle_reaction(payload, reaction_added=True)

    channel.send.assert_called_once()
    said = _said(channel)
    assert f"<@{USER_ID}>" in said
    assert "Option A" in said
    assert "recorded" in said
    # Short-lived: a busy poll must not turn into a wall of receipts.
    assert channel.send.call_args.kwargs["delete_after"] == 15


async def test_a_successful_vote_names_the_voters_whole_slate(
    cog, bot, notifications_cog, platform_link_response
):
    """EX-024: "Got it" names every time that works, not only the one just cast."""
    notifications_cog.get_message_mapping.return_value = _voting_mapping(
        [SLOT_ID_A, SLOT_ID_B]
    )
    bot.api.get_platform_link.return_value = platform_link_response
    bot.api.put_vote.return_value = {
        "vote_id": "x",
        "your_answers": {SLOT_ID_A: "yes", SLOT_ID_B: "yes"},
    }
    channel = _ack_channel(bot)

    payload = _bot_authored(_make_payload(USER_ID, MESSAGE_ID, "🇧"))
    await cog._handle_reaction(payload, reaction_added=True)

    said = _said(channel)
    assert "A and B work for you" in said


async def test_an_old_backends_vote_reply_has_no_slate(
    cog, bot, notifications_cog, platform_link_response
):
    """An older backend's reply carries no ``your_answers``; nothing to add."""
    notifications_cog.get_message_mapping.return_value = _voting_mapping([SLOT_ID_A])
    bot.api.get_platform_link.return_value = platform_link_response
    bot.api.put_vote.return_value = {"vote_id": "x"}
    channel = _ack_channel(bot)

    payload = _bot_authored(_make_payload(USER_ID, MESSAGE_ID, "🇦"))
    await cog._handle_reaction(payload, reaction_added=True)

    said = _said(channel)
    assert "Option A" in said
    assert "work for you" not in said


async def test_removing_a_reaction_says_it_recorded_a_no(
    cog, bot, notifications_cog, platform_link_response
):
    """The least obvious rule in the whole scheme, finally said out loud.

    Removing a reaction records a *no*, not a withdrawal, and nothing anywhere
    told the person doing it that.
    """
    notifications_cog.get_message_mapping.return_value = _voting_mapping([SLOT_ID_A])
    bot.api.get_platform_link.return_value = platform_link_response
    channel = _ack_channel(bot)

    payload = _bot_authored(_make_payload(USER_ID, MESSAGE_ID, "🇦"))
    await cog._handle_reaction(payload, reaction_added=False)

    assert "no" in _said(channel)


async def test_a_successful_rsvp_is_acknowledged(
    cog, bot, notifications_cog, platform_link_response
):
    notifications_cog.get_message_mapping.return_value = _attendance_mapping()
    bot.api.get_platform_link.return_value = platform_link_response
    channel = _ack_channel(bot)

    payload = _bot_authored(_make_payload(USER_ID, MESSAGE_ID, "✅"))
    await cog._handle_reaction(payload, reaction_added=True)

    assert "coming" in _said(channel)


async def test_a_lost_receipt_does_not_undo_a_recorded_vote(
    cog, bot, notifications_cog, platform_link_response
):
    """The vote is already in Wayside Table; a missing receipt must not raise."""
    notifications_cog.get_message_mapping.return_value = _voting_mapping([SLOT_ID_A])
    bot.api.get_platform_link.return_value = platform_link_response
    channel = _ack_channel(bot)
    channel.send.side_effect = discord.Forbidden(MagicMock(), "Missing Permissions")

    payload = _bot_authored(_make_payload(USER_ID, MESSAGE_ID, "🇦"))
    await cog._handle_reaction(payload, reaction_added=True)

    bot.api.put_vote.assert_called_once()


# ── A closed poll rejects rather than quietly upserting (#371) ────────────────


async def test_a_vote_on_a_closed_poll_is_rejected_and_the_reaction_removed(
    cog, bot, notifications_cog, platform_link_response
):
    """The backend used to accept this, and the reaction stayed as proof."""
    from questboard_bot.api_client import VotingClosedError

    notifications_cog.get_message_mapping.return_value = _voting_mapping([SLOT_ID_A])
    bot.api.get_platform_link.return_value = platform_link_response
    # Built exactly as the client builds it (#373's QuestBoardApiError shape):
    # the sentence a player reads is the response's `detail`, not str(exc),
    # which is now "HTTP 409 from Wayside Table: …".
    closed = MagicMock()
    closed.status_code = 409
    bot.api.put_vote.side_effect = VotingClosedError(
        closed,
        "Voting is closed — this session is confirmed for 01 Apr 2026 at 19:00 UTC.",
    )
    channel = _ack_channel(bot)
    poll_message = AsyncMock()
    channel.fetch_message = AsyncMock(return_value=poll_message)
    bot.get_user.return_value = MagicMock()

    payload = _bot_authored(_make_payload(USER_ID, MESSAGE_ID, "🇦"))
    await cog._handle_reaction(payload, reaction_added=True)

    # The reaction is the only visible record of the vote, so one left under a
    # rejected vote says it counted.
    poll_message.remove_reaction.assert_awaited_once()
    said = _said(channel)
    assert "closed" in said
    assert "confirmed for" in said
    # No "try again in a minute" — retrying cannot help.
    assert "minute" not in said


# ── Wayside Table says no: not a member, or closed (#1616) ─────────────────────


def _says_no(status: int, detail: str):
    from questboard_bot.api_client import QuestBoardApiError

    response = MagicMock()
    response.status_code = status
    return QuestBoardApiError(response, detail)


_REFUSALS = [
    ("put_vote", lambda: _voting_mapping([SLOT_ID_A]), "🇦"),
    ("put_attendance", _attendance_mapping, "✅"),
    ("put_transcript_feedback", _feedback_mapping, "👍"),
]


@pytest.mark.parametrize(("call", "mapping", "emoji"), _REFUSALS)
async def test_a_refused_reaction_comes_off_with_the_reason(
    cog, bot, notifications_cog, platform_link_response, call, mapping, emoji
):
    notifications_cog.get_message_mapping.return_value = mapping()
    bot.api.get_platform_link.return_value = platform_link_response
    getattr(bot.api, call).side_effect = _says_no(
        403, "You aren't a member of that campaign."
    )
    channel = _ack_channel(bot)
    post = AsyncMock()
    channel.fetch_message = AsyncMock(return_value=post)
    bot.get_user.return_value = MagicMock()

    payload = _bot_authored(_make_payload(USER_ID, MESSAGE_ID, emoji))
    await cog.on_raw_reaction_add(payload)

    post.remove_reaction.assert_awaited_once()
    channel.send.assert_called_once()
    assert "aren't a member of that campaign" in _said(channel)
    assert "minute" not in _said(channel)

    # Discord reports the bot's removal like the player's own. It is not a
    # changed answer, so nothing more is sent anywhere.
    getattr(bot.api, call).reset_mock()
    await cog.on_raw_reaction_remove(payload)
    getattr(bot.api, call).assert_not_called()
    channel.send.assert_called_once()


@pytest.mark.parametrize("status", [429, 500, 503])
async def test_a_passing_failure_leaves_the_reaction(
    cog, bot, notifications_cog, platform_link_response, status
):
    notifications_cog.get_message_mapping.return_value = _attendance_mapping()
    bot.api.get_platform_link.return_value = platform_link_response
    bot.api.put_attendance.side_effect = _says_no(status, "Busy.")
    channel = _ack_channel(bot)
    channel.fetch_message = AsyncMock()

    payload = _bot_authored(_make_payload(USER_ID, MESSAGE_ID, "✅"))
    await cog.on_raw_reaction_add(payload)

    channel.fetch_message.assert_not_called()
    assert "couldn't record your" in _said(channel)


async def test_a_removal_the_bot_could_not_make_is_still_the_players(
    cog, bot, notifications_cog, platform_link_response
):
    """Without Manage Messages the reaction stays; removing it later counts."""
    notifications_cog.get_message_mapping.return_value = _voting_mapping([SLOT_ID_A])
    bot.api.get_platform_link.return_value = platform_link_response
    bot.api.put_vote.side_effect = _says_no(409, "Voting is closed.")
    channel = _ack_channel(bot)
    post = AsyncMock()
    post.remove_reaction.side_effect = discord.Forbidden(MagicMock(), "no")
    channel.fetch_message = AsyncMock(return_value=post)
    bot.get_user.return_value = MagicMock()

    payload = _bot_authored(_make_payload(USER_ID, MESSAGE_ID, "🇦"))
    await cog.on_raw_reaction_add(payload)
    bot.api.put_vote.reset_mock()
    await cog.on_raw_reaction_remove(payload)

    bot.api.put_vote.assert_called_once()


# ── A lost mapping is not the same as "not ours" ──────────────────────────────


async def test_a_lost_poll_mapping_tells_the_player(cog, bot, notifications_cog):
    """The Redis TTL expired, or the bot restarted on its in-memory fallback.

    Previously identical to "not one of our messages": a bare return, and a
    vote dropped in silence.
    """
    notifications_cog.get_message_mapping.return_value = None
    channel = _ack_channel(bot)

    payload = _bot_authored(_make_payload(USER_ID, MESSAGE_ID, "🇦"))
    await cog._handle_reaction(payload, reaction_added=True)

    channel.send.assert_called_once()
    assert "didn't record it" in _said(channel)


async def test_every_dropped_reaction_is_logged_with_its_message_id(
    cog, bot, notifications_cog, caplog
):
    """The in-memory fallback drops *everything*, and it has to be diagnosable.

    Logged even on a remove, where there is no message_author_id to tell "ours"
    from "not ours" and so no message is posted: the operator still needs to see
    that the polls in the channel have gone dead (#371).
    """
    import logging

    notifications_cog.get_message_mapping.return_value = None
    _ack_channel(bot)

    payload = _make_payload(USER_ID, MESSAGE_ID, "🇦")
    payload.message_author_id = None
    payload.channel_id = 987654321098765432
    with caplog.at_level(logging.WARNING):
        await cog._handle_reaction(payload, reaction_added=False)

    warned = " ".join(r.getMessage() for r in caplog.records)
    assert str(MESSAGE_ID) in warned
    assert "NOT recorded" in warned


async def test_an_unrelated_reaction_on_a_bot_message_stays_quiet(
    cog, bot, notifications_cog
):
    """The bot posts reminders and summaries too.

    A 🎉 on a reminder is not a lost vote, and announcing it would train
    people to ignore the message that matters.
    """
    notifications_cog.get_message_mapping.return_value = None
    channel = _ack_channel(bot)

    payload = _bot_authored(_make_payload(USER_ID, MESSAGE_ID, "🎉"))
    await cog._handle_reaction(payload, reaction_added=True)

    channel.send.assert_not_called()


async def test_a_reaction_on_someone_elses_message_stays_quiet(
    cog, bot, notifications_cog
):
    """Not our message at all — even with an emoji we happen to use."""
    notifications_cog.get_message_mapping.return_value = None
    channel = _ack_channel(bot)

    payload = _make_payload(USER_ID, MESSAGE_ID, "🇦")
    payload.message_author_id = 999000999000999000  # some human
    payload.channel_id = 987654321098765432
    await cog._handle_reaction(payload, reaction_added=True)

    channel.send.assert_not_called()


async def test_a_channel_it_cannot_post_in_falls_back_to_marking_the_message(
    cog, bot, notifications_cog, platform_link_response
):
    """Without a fallback the failure is silent again."""
    notifications_cog.get_message_mapping.return_value = _voting_mapping([SLOT_ID_A])
    bot.api.get_platform_link.return_value = platform_link_response
    bot.api.put_vote.side_effect = RuntimeError("backend down")

    mock_message = AsyncMock()
    mock_channel = MagicMock()
    mock_channel.send = AsyncMock(
        side_effect=discord.Forbidden(MagicMock(), "Missing Permissions")
    )
    mock_channel.fetch_message = AsyncMock(return_value=mock_message)
    bot.get_channel.return_value = mock_channel

    payload = _bot_authored(_make_payload(USER_ID, MESSAGE_ID, "🇦"))
    await cog._handle_reaction(payload, reaction_added=True)

    mock_message.add_reaction.assert_called_once_with("❗")


# ── The "you need to link" prompt reaches everyone (#392, #371) ───────────────
#
# This branch fires *before* any vote is attempted, and it was
# `except discord.Forbidden: pass` — so a player with DMs closed reacted to a
# poll, watched their reaction sit there, and was never told it had not counted.
# Exactly the silence #409 set out to remove, surviving in the one path that
# runs first.
#
# #392 fixed it with a DM and a channel fallback. #371 removed DMs from this cog
# entirely, so the fallback became the only path — which makes the guarantee
# unconditional rather than dependent on a privacy setting the bot cannot see.


async def test_an_unlinked_user_is_told_in_the_channel(cog, bot):
    """No DM attempt at all: the channel is where every answer here goes."""
    user = AsyncMock()
    user.id = 555
    user.mention = "<@555>"
    bot.get_user = MagicMock(return_value=user)
    channel = AsyncMock()
    bot.get_channel = MagicMock(return_value=channel)

    payload = MagicMock()
    payload.user_id = 555
    payload.channel_id = 999

    await cog._prompt_link(payload)

    posted = channel.send.call_args.args[0]
    assert "<@555>" in posted
    assert "/link" in posted
    user.send.assert_not_awaited()


async def test_an_unlinked_user_is_told_even_with_dms_closed(cog, bot):
    """The #392 guarantee, now free of the setting it used to depend on."""
    user = AsyncMock()
    user.id = 555
    user.mention = "<@555>"
    user.send.side_effect = discord.Forbidden(MagicMock(status=403), "DMs closed")
    bot.get_user = MagicMock(return_value=user)
    channel = AsyncMock()
    bot.get_channel = MagicMock(return_value=channel)

    payload = MagicMock()
    payload.user_id = 555
    payload.channel_id = 999

    await cog._prompt_link(payload)

    posted = channel.send.call_args.args[0]
    assert "/link" in posted


async def test_the_public_link_note_removes_itself(cog, bot):
    """Naming someone's unlinked account in public is fine only if it passes.

    Longer than an ordinary failure receipt, because this one asks the reader to
    go and run a command rather than just react again.
    """
    user = AsyncMock()
    user.id = 555
    user.mention = "<@555>"
    bot.get_user = MagicMock(return_value=user)
    channel = AsyncMock()
    bot.get_channel = MagicMock(return_value=channel)

    payload = MagicMock()
    payload.user_id = 555
    payload.channel_id = 999

    await cog._prompt_link(payload)

    assert channel.send.call_args.kwargs["delete_after"] > 30


async def test_the_prompt_never_raises_into_the_reaction_handler(cog, bot):
    user = AsyncMock()
    user.id = 555
    user.mention = "<@555>"
    bot.get_user = MagicMock(return_value=user)
    channel = AsyncMock()
    channel.send.side_effect = Exception("cannot post here either")
    bot.get_channel = MagicMock(return_value=channel)

    payload = MagicMock()
    payload.user_id = 555
    payload.channel_id = 999

    await cog._prompt_link(payload)  # must not raise
