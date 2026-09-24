"""Tests for SessionsCog — /next, /recap, /note, /ask slash commands."""

import uuid
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from questboard_bot.api_client import API_UNREACHABLE, QuestBoardApiError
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


async def test_recap_of_a_summary_awaiting_approval_says_so(
    cog, bot, interaction, session_summary_response
):
    """D96: the backend withholds the text. "Nothing was recorded" would be
    false and would send someone to record the session again."""
    session_summary_response.summary = None
    session_summary_response.session_notes = None
    session_summary_response.summary_status = "awaiting_approval"
    bot.api.get_session_summary.return_value = session_summary_response
    await cog.recap(interaction, str(session_summary_response.session_id))
    args = interaction.followup.send.call_args
    assert args.kwargs.get("ephemeral") is True
    message = args.args[0]
    assert "waiting for the GM's approval" in message
    assert "/record start" not in message


async def test_recap_with_notes_and_an_unapproved_summary_shows_no_summary_text(
    cog, bot, interaction, session_summary_response
):
    session_summary_response.summary = None
    session_summary_response.summary_status = "awaiting_approval"
    bot.api.get_session_summary.return_value = session_summary_response
    await cog.recap(interaction, str(session_summary_response.session_id))
    embed = interaction.followup.send.call_args.kwargs["embed"]
    assert embed.description is None
    fields = {f.name: f.value for f in embed.fields}
    assert fields["Summary"] == "Waiting for the GM's approval."
    assert fields["Table notes"] == "GM notes here."


async def test_recap_of_an_approved_summary_shows_it(
    cog, bot, interaction, session_summary_response
):
    session_summary_response.summary_status = "approved"
    bot.api.get_session_summary.return_value = session_summary_response
    await cog.recap(interaction, str(session_summary_response.session_id))
    embed = interaction.followup.send.call_args.kwargs["embed"]
    assert embed.description == "The party defeated the dragon."
    assert "Summary" not in {f.name for f in embed.fields}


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
    # D97: a player's notes are "just me and the GM" — the reply says so.
    assert "Saved to your notes for" in msg
    assert "Your GM can read them." in msg
    assert "private" not in msg.lower()


def test_note_never_calls_the_note_private():
    """Every GM of the campaign can read a player's notes (D97, D106), so the
    command's description and the /help line must not promise privacy."""
    import inspect
    import re

    from questboard_bot.cogs import sessions
    from questboard_bot.cogs.help import COMMANDS

    # The shim in conftest drops app_commands' arguments, so the description
    # is read from the source.
    source = inspect.getsource(sessions)
    [description] = re.findall(
        r'name="note",\s*description="([^"]+)"', source
    )
    assert "private" not in description.lower()
    assert "Your GM can read them." in description
    assert len(description) <= 100  # Discord's limit for a command description
    assert "private" not in dict(COMMANDS)["/note <text>"].lower()


async def test_recap_calls_the_session_notes_table_notes(
    cog, bot, interaction, session_summary_response
):
    """The recap's notes are the table note, which anyone at the table writes."""
    bot.api.get_session_summary.return_value = session_summary_response
    await cog.recap(interaction, str(session_summary_response.session_id))
    embed = interaction.followup.send.call_args.kwargs.get("embed")
    names = [field.name for field in embed.fields]
    assert "Table notes" in names
    assert "GM Notes" not in names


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


async def test_ask_with_only_unapproved_summaries_says_they_await_the_gm(
    cog, bot, interaction
):
    """D96: the backend answers from approved summaries only, and says when
    there are summaries but none approved — not "record a session"."""
    bot.api.ask_question.return_value = {
        "answer": "This campaign's session summaries are waiting for the GM to approve them.",
        "sessions_searched": 0,
        "reason": "awaiting_approval",
    }
    await cog.ask(interaction, "What happened?")
    interaction.followup.send.assert_called_once()
    assert "embed" not in (interaction.followup.send.call_args.kwargs or {})
    message = interaction.followup.send.call_args.args[0]
    assert "waiting for the GM's approval" in message
    assert "/record start" not in message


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


# ── /ask truncation notice (#426) ─────────────────────────────────────────────
#
# A truncated answer is prose that simply stops, so nothing about it looks
# incomplete. The backend now says so and the embed has to show it — otherwise
# "return the half-answer rather than raising" (#338) quietly becomes "present a
# half-answer as whole", which is the bug rather than the policy.


async def test_ask_marks_a_truncated_answer(cog, bot, interaction):
    bot.api.ask_question.return_value = {
        "answer": "The party defeated Tiamat and then",
        "sessions_searched": 5,
        "truncated": True,
    }
    await cog.ask(interaction, "What happened last session?")

    embed = interaction.followup.send.call_args.kwargs.get("embed")
    assert "The party defeated Tiamat and then" in embed.description
    assert "cut off" in embed.description
    # In the description, not the footer — footer text is small grey print and
    # this is a correctness warning the GM may act on.
    assert "cut off" not in (embed.footer.text or "")


async def test_ask_does_not_mark_a_complete_answer(cog, bot, interaction):
    """The notice has to mean "cut off", not "we checked"."""
    bot.api.ask_question.return_value = {
        "answer": "The party defeated Tiamat.",
        "sessions_searched": 5,
        "truncated": False,
    }
    await cog.ask(interaction, "What happened?")

    embed = interaction.followup.send.call_args.kwargs.get("embed")
    assert "cut off" not in embed.description


async def test_ask_tolerates_a_backend_without_the_field(cog, bot, interaction):
    """`truncated` is additive and carries no contract bump, so an older backend
    omits it entirely — that must read as "not truncated", not blow up."""
    bot.api.ask_question.return_value = {
        "answer": "The party defeated Tiamat.",
        "sessions_searched": 5,
    }
    await cog.ask(interaction, "What happened?")

    embed = interaction.followup.send.call_args.kwargs.get("embed")
    assert "cut off" not in embed.description


async def test_a_truncated_answer_stays_inside_discords_embed_limit(
    cog, bot, interaction
):
    """The notice is appended, so the answer budget has to shrink to make room —
    4000 + the notice would exceed Discord's 4096-character description cap and
    the send would fail outright, turning a degraded answer into no answer."""
    bot.api.ask_question.return_value = {
        "answer": "x" * 8000,
        "sessions_searched": 5,
        "truncated": True,
    }
    await cog.ask(interaction, "What happened?")

    embed = interaction.followup.send.call_args.kwargs.get("embed")
    assert len(embed.description) <= 4096
    assert "cut off" in embed.description


# ── "No campaign is linked here" vs "nothing is scheduled" (#373) ─────────────
#
# Every guild endpoint answers both states with the same emptiness, so a server
# nobody had finished setting up was told "No upcoming sessions are scheduled"
# and left with nothing to fix. The cog now asks whether a campaign is bound
# before it settles on the wording.


def _api_error(status_code: int, detail: str):
    resp = MagicMock()
    resp.status_code = status_code
    resp.json = MagicMock(return_value={"detail": detail})
    resp.request = MagicMock()
    return QuestBoardApiError(resp, detail)


async def test_next_names_the_missing_campaign_binding(cog, bot, interaction):
    bot.api.get_next_session.return_value = None
    bot.api.get_guild_campaigns.return_value = []

    await cog.next_session(interaction)

    msg = interaction.followup.send.call_args.args[0]
    assert "No Quest Board campaign is linked" in msg
    assert "Discord Server ID / Guild ID" in msg
    assert str(interaction.guild.id) in msg


async def test_quests_names_the_missing_campaign_binding(cog, bot, interaction):
    bot.api.get_guild_quests = AsyncMock(return_value=[])
    bot.api.get_guild_campaigns.return_value = []

    await cog.quests(interaction)

    msg = interaction.followup.send.call_args.args[0]
    assert "No Quest Board campaign is linked" in msg


async def test_history_names_the_missing_campaign_binding(cog, bot, interaction):
    bot.api.get_session_list = AsyncMock(return_value=[])
    bot.api.get_guild_campaigns.return_value = []

    await cog.history(interaction)

    msg = interaction.followup.send.call_args.args[0]
    assert "No Quest Board campaign is linked" in msg


async def test_a_linked_campaign_still_says_nothing_is_scheduled(cog, bot, interaction):
    bot.api.get_next_session.return_value = None  # campaign bound (fixture default)

    await cog.next_session(interaction)

    msg = interaction.followup.send.call_args.args[0]
    assert "No upcoming sessions" in msg


async def test_a_failed_binding_check_keeps_the_old_wording(cog, bot, interaction):
    """Cannot tell is not the same as "not configured" — never accuse a working server."""
    bot.api.get_next_session.return_value = None
    bot.api.get_guild_campaigns.side_effect = Exception("older backend: 404")

    await cog.next_session(interaction)

    msg = interaction.followup.send.call_args.args[0]
    assert "No upcoming sessions" in msg


async def test_the_binding_check_is_skipped_on_the_happy_path(
    cog, bot, interaction, next_session_response
):
    bot.api.get_next_session.return_value = next_session_response

    await cog.next_session(interaction)

    bot.api.get_guild_campaigns.assert_not_called()


# ── The backend's own words reach the user (#373) ─────────────────────────────


async def test_ask_surfaces_the_llm_not_configured_detail(cog, bot, interaction):
    detail = "LLM endpoint not configured. Set it in Admin → Bot Settings."
    bot.api.ask_question.side_effect = _api_error(503, detail)

    await cog.ask(interaction, "What happened?")

    assert interaction.followup.send.call_args.args[0] == detail


async def test_recap_surfaces_a_404_detail(cog, bot, interaction):
    bot.api.get_session_summary.side_effect = _api_error(404, "Session not found")

    await cog.recap(interaction, str(uuid.uuid4()))

    assert interaction.followup.send.call_args.args[0] == "Session not found"


async def test_a_500_stays_generic(cog, bot, interaction):
    """A 500's detail is FastAPI's own boilerplate, and may not be for players."""
    bot.api.get_next_session.side_effect = _api_error(500, "Internal Server Error")

    await cog.next_session(interaction)

    assert interaction.followup.send.call_args.args[0] == API_UNREACHABLE


# ── /ask has nothing to search yet (#373) ─────────────────────────────────────


async def test_ask_explains_an_unrecorded_campaign(cog, bot, interaction):
    """The backend answers this case with prose, so the bot needs the reason field.

    Before #373 the "no recordings yet" branch was unreachable: it tested for an
    empty answer, and the backend has always returned a sentence.
    """
    bot.api.ask_question.return_value = {
        "answer": "No session summaries are available yet for this campaign.",
        "sessions_searched": 0,
        "reason": "no_transcripts",
    }

    await cog.ask(interaction, "What happened?")

    msg = interaction.followup.send.call_args.args[0]
    assert "/record start" in msg
    assert "embed" not in (interaction.followup.send.call_args.kwargs or {})
