"""Tests for VotingCog — reaction routing, API calls, unlinked-user DM."""

import uuid
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from questboard_bot.cogs.voting import VotingCog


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


# ── Unlinked user gets DM ─────────────────────────────────────────────────────


async def test_unlinked_user_receives_dm(cog, bot, notifications_cog, platform_link_response):
    notifications_cog.get_message_mapping.return_value = _voting_mapping([SLOT_ID_A])
    bot.api.get_platform_link.return_value = None  # not linked
    mock_user = AsyncMock()
    bot.get_user.return_value = mock_user

    payload = _make_payload(USER_ID, MESSAGE_ID, "🇦")
    await cog._handle_reaction(payload, reaction_added=True)

    mock_user.send.assert_called_once()
    bot.api.put_vote.assert_not_called()


async def test_unlinked_user_dm_forbidden_is_swallowed(cog, bot, notifications_cog):
    notifications_cog.get_message_mapping.return_value = _voting_mapping([SLOT_ID_A])
    bot.api.get_platform_link.return_value = None
    mock_user = AsyncMock()
    mock_user.send.side_effect = discord.Forbidden(MagicMock(), "Cannot send DMs")
    bot.get_user.return_value = mock_user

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
    )


async def test_attendance_unknown_emoji_ignored(cog, bot, notifications_cog, platform_link_response):
    notifications_cog.get_message_mapping.return_value = _attendance_mapping()
    bot.api.get_platform_link.return_value = platform_link_response

    payload = _make_payload(USER_ID, MESSAGE_ID, "🎲")
    await cog._handle_reaction(payload, reaction_added=True)

    bot.api.put_attendance.assert_not_called()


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
