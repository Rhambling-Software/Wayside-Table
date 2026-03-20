"""Tests for SessionsCog — /next, /recap, /note, /ask slash commands."""

import uuid
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from questboard_bot.cogs.sessions import SessionsCog


# ── Fixtures ──────────────────────────────────────────────────────────────────


@pytest.fixture
def cog(bot):
    return SessionsCog(bot)


# ── /next ─────────────────────────────────────────────────────────────────────


async def test_next_no_guild_returns_ephemeral(cog, interaction):
    interaction.guild = None
    await cog.next_session(interaction)
    interaction.response.send_message.assert_called_once()
    assert interaction.response.send_message.call_args.kwargs.get("ephemeral") is True


async def test_next_no_upcoming_session(cog, bot, interaction):
    bot.api.get_next_session.return_value = None
    await cog.next_session(interaction)
    interaction.followup.send.assert_called_once()
    args = interaction.followup.send.call_args
    assert "No upcoming sessions" in (args.args[0] if args.args else "")


async def test_next_shows_session_embed(cog, bot, interaction, next_session_response):
    bot.api.get_next_session.return_value = next_session_response
    await cog.next_session(interaction)
    interaction.followup.send.assert_called_once()
    embed = interaction.followup.send.call_args.kwargs.get("embed")
    assert embed is not None
    assert "Next Session" in embed.title
    assert "Next Big Adventure" in embed.title


async def test_next_api_error_sends_ephemeral_error(cog, bot, interaction):
    bot.api.get_next_session.side_effect = Exception("timeout")
    await cog.next_session(interaction)
    interaction.followup.send.assert_called_once()
    assert interaction.followup.send.call_args.kwargs.get("ephemeral") is True


async def test_next_defers_before_api_call(cog, bot, interaction, next_session_response):
    bot.api.get_next_session.return_value = next_session_response
    await cog.next_session(interaction)
    interaction.response.defer.assert_called_once()


# ── /recap ────────────────────────────────────────────────────────────────────


async def test_recap_invalid_uuid(cog, interaction):
    await cog.recap(interaction, "not-a-uuid")
    interaction.response.send_message.assert_called_once()
    assert interaction.response.send_message.call_args.kwargs.get("ephemeral") is True


async def test_recap_shows_summary_embed(cog, bot, interaction, session_summary_response):
    bot.api.get_session_summary.return_value = session_summary_response
    session_id = str(session_summary_response.session_id)
    await cog.recap(interaction, session_id)
    interaction.followup.send.assert_called_once()
    embed = interaction.followup.send.call_args.kwargs.get("embed")
    assert embed is not None
    assert "Recap" in embed.title
    assert "Epic Session" in embed.title


async def test_recap_no_summary_no_notes_returns_ephemeral(
    cog, bot, interaction, session_summary_response
):
    session_summary_response.summary = None
    session_summary_response.session_notes = None
    bot.api.get_session_summary.return_value = session_summary_response
    await cog.recap(interaction, str(session_summary_response.session_id))
    args = interaction.followup.send.call_args
    assert args.kwargs.get("ephemeral") is True


async def test_recap_api_error_sends_ephemeral_error(cog, bot, interaction):
    bot.api.get_session_summary.side_effect = Exception("not found")
    await cog.recap(interaction, str(uuid.uuid4()))
    interaction.followup.send.assert_called_once()
    assert interaction.followup.send.call_args.kwargs.get("ephemeral") is True


# ── /note ─────────────────────────────────────────────────────────────────────


async def test_note_no_guild_returns_ephemeral(cog, interaction):
    interaction.guild = None
    await cog.note(interaction, "My note")
    interaction.response.send_message.assert_called_once()
    assert interaction.response.send_message.call_args.kwargs.get("ephemeral") is True


async def test_note_unlinked_user_returns_ephemeral_link_prompt(cog, bot, interaction):
    bot.api.get_platform_link.return_value = None
    await cog.note(interaction, "My note")
    msg = interaction.followup.send.call_args.args[0]
    assert "/link" in msg
    bot.api.post_session_note.assert_not_called()


async def test_note_invalid_session_id_returns_error(cog, bot, interaction, platform_link_response):
    bot.api.get_platform_link.return_value = platform_link_response
    await cog.note(interaction, "My note", session_id="not-a-uuid")
    assert interaction.followup.send.call_args.kwargs.get("ephemeral") is True
    bot.api.post_session_note.assert_not_called()


async def test_note_no_next_session_returns_ephemeral(cog, bot, interaction, platform_link_response):
    bot.api.get_platform_link.return_value = platform_link_response
    bot.api.get_next_session.return_value = None
    await cog.note(interaction, "My note")
    assert interaction.followup.send.call_args.kwargs.get("ephemeral") is True
    bot.api.post_session_note.assert_not_called()


async def test_note_saves_to_next_session(cog, bot, interaction, platform_link_response, next_session_response):
    bot.api.get_platform_link.return_value = platform_link_response
    bot.api.get_next_session.return_value = next_session_response
    bot.api.post_session_note.return_value = {}
    await cog.note(interaction, "My note")
    bot.api.post_session_note.assert_called_once_with(
        next_session_response.session_id,
        str(interaction.user.id),
        "My note",
    )
    msg = interaction.followup.send.call_args.args[0]
    assert "✅" in msg


async def test_note_saves_to_explicit_session_id(cog, bot, interaction, platform_link_response):
    bot.api.get_platform_link.return_value = platform_link_response
    explicit_id = uuid.uuid4()
    await cog.note(interaction, "My note", session_id=str(explicit_id))
    bot.api.post_session_note.assert_called_once_with(
        explicit_id,
        str(interaction.user.id),
        "My note",
    )


async def test_note_api_error_returns_ephemeral_error(cog, bot, interaction, platform_link_response, next_session_response):
    bot.api.get_platform_link.return_value = platform_link_response
    bot.api.get_next_session.return_value = next_session_response
    bot.api.post_session_note.side_effect = Exception("API error")
    await cog.note(interaction, "My note")
    assert interaction.followup.send.call_args.kwargs.get("ephemeral") is True


# ── /ask ──────────────────────────────────────────────────────────────────────


async def test_ask_no_guild_returns_ephemeral(cog, interaction):
    interaction.guild = None
    await cog.ask(interaction, "What happened?")
    interaction.response.send_message.assert_called_once()
    assert interaction.response.send_message.call_args.kwargs.get("ephemeral") is True


async def test_ask_empty_answer_returns_message(cog, bot, interaction):
    bot.api.ask_question.return_value = {"answer": "", "sessions_searched": 0}
    await cog.ask(interaction, "What happened?")
    interaction.followup.send.assert_called_once()
    # No embed — just a plain message explaining no data.
    assert "embed" not in (interaction.followup.send.call_args.kwargs or {})


async def test_ask_returns_embed_with_answer(cog, bot, interaction):
    bot.api.ask_question.return_value = {
        "answer": "The party defeated Tiamat.",
        "sessions_searched": 5,
    }
    await cog.ask(interaction, "What happened last session?")
    embed = interaction.followup.send.call_args.kwargs.get("embed")
    assert embed is not None
    assert "What happened" in embed.title
    assert "The party defeated Tiamat." in embed.description
    assert "5 session summaries" in embed.footer.text


async def test_ask_api_error_returns_ephemeral_error(cog, bot, interaction):
    bot.api.ask_question.side_effect = Exception("timeout")
    await cog.ask(interaction, "What happened?")
    assert interaction.followup.send.call_args.kwargs.get("ephemeral") is True


async def test_ask_defers_before_api_call(cog, bot, interaction):
    bot.api.ask_question.return_value = {"answer": "answer", "sessions_searched": 1}
    await cog.ask(interaction, "question?")
    interaction.response.defer.assert_called_once()
