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
    # "Next: Session 14 · The Amberwake Accord" (EX-002, D86): the number and
    # campaign, not the session's own title.
    assert embed.title == "Next: Session 14 · Test Campaign"
    fields = {f.name: f.value for f in embed.fields}
    assert "3 yes" in fields["Who's in"]
    assert "1 maybe" in fields["Who's in"]
    assert "1 no" in fields["Who's in"]


async def test_next_api_error_sends_ephemeral_error(cog, bot, interaction):
    bot.api.get_next_session.side_effect = Exception("timeout")
    await cog.next_session(interaction)
    interaction.followup.send.assert_called_once()
    assert interaction.followup.send.call_args.kwargs.get("ephemeral") is True


async def test_next_defers_before_api_call(cog, bot, interaction, next_session_response):
    bot.api.get_next_session.return_value = next_session_response
    await cog.next_session(interaction)
    interaction.response.defer.assert_called_once()


async def test_next_passes_the_channel_for_campaign_resolution(cog, bot, interaction, next_session_response):
    bot.api.get_next_session.return_value = next_session_response
    await cog.next_session(interaction)
    bot.api.get_next_session.assert_called_once_with(
        str(interaction.guild.id),
        channel_id=str(interaction.channel_id),
        campaign_id=None,
    )


async def test_next_reports_an_ambiguous_campaign(cog, bot, interaction):
    from questboard_bot.api_client import AmbiguousCampaignError

    resp = MagicMock()
    resp.status_code = 409
    resp.json = MagicMock(return_value={"detail": "Which campaign?"})
    resp.request = MagicMock()
    bot.api.get_next_session.side_effect = AmbiguousCampaignError(resp, "Which campaign?")

    await cog.next_session(interaction)

    msg = interaction.followup.send.call_args.args[0]
    assert "campaign:" in msg


async def test_quests_reports_an_ambiguous_campaign(cog, bot, interaction):
    from questboard_bot.api_client import AmbiguousCampaignError

    resp = MagicMock()
    resp.status_code = 409
    resp.json = MagicMock(return_value={"detail": "Which campaign?"})
    resp.request = MagicMock()
    bot.api.get_guild_quests = AsyncMock(
        side_effect=AmbiguousCampaignError(resp, "Which campaign?")
    )

    await cog.quests(interaction)

    msg = interaction.followup.send.call_args.args[0]
    assert "campaign:" in msg


async def test_quests_with_long_names_still_fit_and_say_how_many(cog, bot, interaction):
    quest = MagicMock(title="Q" * 300, player_summary="S" * 5000)
    bot.api.get_guild_quests = AsyncMock(return_value=[quest] * 26)
    await cog.quests(interaction)
    embed = interaction.followup.send.call_args.kwargs["embed"]
    assert len(embed) <= 6000
    assert all(len(f.name) <= 256 for f in embed.fields)
    assert embed.footer.text == f"Showing {len(embed.fields)} of 26 active quests."


async def test_quests_that_all_fit_say_nothing_about_how_many(cog, bot, interaction):
    quest = MagicMock(title="The boats", player_summary="Count them.")
    bot.api.get_guild_quests = AsyncMock(return_value=[quest])
    await cog.quests(interaction)
    assert interaction.followup.send.call_args.kwargs["embed"].footer.text is None


async def test_a_private_answer_takes_the_public_wait_away_first(cog, bot, interaction):
    """The first followup is as public as the defer it replaces (#843)."""
    order = []
    interaction.delete_original_response = AsyncMock(
        side_effect=lambda: order.append("deleted")
    )
    interaction.followup.send = AsyncMock(side_effect=lambda *a, **k: order.append(k))
    bot.api.get_guild_quests = AsyncMock(return_value=[])
    await cog.quests(interaction)
    assert order == ["deleted", {"ephemeral": True}]

    gone = discord.HTTPException(MagicMock(status=404), "gone")
    interaction.delete_original_response.side_effect = gone
    await cog.quests(interaction)
    assert order[-1] == {"ephemeral": True}


# ── campaign_autocomplete (O9, #736) ───────────────────────────────────────────


async def test_campaign_autocomplete_lists_the_guilds_campaigns(bot, interaction):
    from questboard_bot.api_client import GuildCampaignItem
    from questboard_bot.cogs.sessions import campaign_autocomplete

    bot.api.get_guild_campaigns.return_value = [
        GuildCampaignItem(campaign_id=uuid.uuid4(), name="The Amberwake Accord"),
        GuildCampaignItem(campaign_id=uuid.uuid4(), name="Hollow & Ash"),
    ]
    interaction.client = bot

    choices = await campaign_autocomplete(interaction, "")

    assert {c.name for c in choices} == {"The Amberwake Accord", "Hollow & Ash"}


async def test_campaign_autocomplete_filters_on_what_has_been_typed(bot, interaction):
    from questboard_bot.api_client import GuildCampaignItem
    from questboard_bot.cogs.sessions import campaign_autocomplete

    bot.api.get_guild_campaigns.return_value = [
        GuildCampaignItem(campaign_id=uuid.uuid4(), name="The Amberwake Accord"),
        GuildCampaignItem(campaign_id=uuid.uuid4(), name="Hollow & Ash"),
    ]
    interaction.client = bot

    choices = await campaign_autocomplete(interaction, "amber")

    assert [c.name for c in choices] == ["The Amberwake Accord"]


async def test_campaign_autocomplete_is_empty_in_a_dm(bot, interaction):
    from questboard_bot.cogs.sessions import campaign_autocomplete

    interaction.guild = None
    interaction.client = bot

    assert await campaign_autocomplete(interaction, "") == []


# ── /recap ────────────────────────────────────────────────────────────────────


async def test_recap_invalid_uuid(cog, interaction):
    await cog.recap(interaction, session_id="not-a-uuid")
    interaction.response.send_message.assert_called_once()
    assert interaction.response.send_message.call_args.kwargs.get("ephemeral") is True


async def test_recap_shows_summary_embed(cog, bot, interaction, session_summary_response):
    bot.api.get_session_summary.return_value = session_summary_response
    session_id = str(session_summary_response.session_id)
    await cog.recap(interaction, session_id=session_id)
    interaction.followup.send.assert_called_once()
    embed = interaction.followup.send.call_args.kwargs.get("embed")
    assert embed is not None
    # "Session 13 · Epic Session" (EX-004, D86): the number leads.
    assert embed.title == "Session 13 · Epic Session"


async def test_recap_no_summary_no_notes_returns_ephemeral(
    cog, bot, interaction, session_summary_response
):
    session_summary_response.summary = None
    session_summary_response.session_notes = None
    bot.api.get_session_summary.return_value = session_summary_response
    await cog.recap(interaction, session_id=str(session_summary_response.session_id))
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
    await cog.recap(interaction, session_id=str(session_summary_response.session_id))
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
    await cog.recap(interaction, session_id=str(session_summary_response.session_id))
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
    await cog.recap(interaction, session_id=str(session_summary_response.session_id))
    embed = interaction.followup.send.call_args.kwargs["embed"]
    assert embed.description == "The party defeated the dragon."
    assert "Summary" not in {f.name for f in embed.fields}


async def test_recap_api_error_sends_ephemeral_error(cog, bot, interaction):
    bot.api.get_session_summary.side_effect = Exception("not found")
    await cog.recap(interaction, session_id=str(uuid.uuid4()))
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
    # D97/D106: a player's notes are "just me and the GM" — the reply says so,
    # naming the session by number (EX-006).
    assert "Saved on Session 14" in msg
    assert "Just me and the GM" in msg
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
    await cog.recap(interaction, session_id=str(session_summary_response.session_id))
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


async def test_ask_says_who_asked_and_shows_the_daily_limits_words(
    cog, bot, interaction
):
    words = "You've asked 20 questions in the last day, which is the limit here."
    bot.api.ask_question.side_effect = QuestBoardApiError(
        MagicMock(status_code=429), words
    )
    await cog.ask(interaction, "What happened?")
    sent = bot.api.ask_question.call_args.kwargs["discord_user_id"]
    assert sent == str(interaction.user.id)
    assert interaction.followup.send.call_args.args[0] == words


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
        "sources": [{"number": 12, "title": "The Sunken Tower"}, {"number": 13, "title": "The Drowned Halls"}],
    }
    await cog.ask(interaction, "What happened last session?")
    interaction.followup.send.assert_called_once()
    assert interaction.followup.send.call_args.kwargs.get("ephemeral") is True
    embed = interaction.followup.send.call_args.kwargs.get("embed")
    assert embed is not None
    assert "What happened" in embed.title
    assert "The party defeated Tiamat." in embed.description
    # "From Sessions 12 and 13. It can be wrong: check the session if it
    # matters." (EX-007, O16) — worked out by Wayside Table, not the AI.
    assert "From Sessions 12 and 13." in embed.footer.text
    assert "It can be wrong" in embed.footer.text


async def test_ask_is_ephemeral(cog, bot, interaction):
    """Private (EX-007): campaign memory can include things a player would
    rather not surface mid-session in front of the table."""
    bot.api.ask_question.return_value = {
        "answer": "The party defeated Tiamat.",
        "sessions_searched": 1,
    }
    await cog.ask(interaction, "What happened?")
    assert interaction.response.defer.call_args.kwargs.get("ephemeral") is True
    assert interaction.followup.send.call_args.kwargs.get("ephemeral") is True


async def test_ask_without_sources_says_the_campaigns_sessions(cog, bot, interaction):
    """An older backend that predates O16 omits `sources` entirely."""
    bot.api.ask_question.return_value = {
        "answer": "The party defeated Tiamat.",
        "sessions_searched": 1,
    }
    await cog.ask(interaction, "What happened?")
    embed = interaction.followup.send.call_args.kwargs.get("embed")
    assert "From the campaign's sessions." in embed.footer.text


async def test_ask_passes_the_channel_for_campaign_resolution(cog, bot, interaction):
    bot.api.ask_question.return_value = {"answer": "x", "sessions_searched": 1}
    await cog.ask(interaction, "What happened?")
    bot.api.ask_question.assert_called_once_with(
        str(interaction.guild.id),
        "What happened?",
        channel_id=str(interaction.channel_id),
        campaign_id=None,
        discord_user_id=str(interaction.user.id),
    )


async def test_ask_reports_an_ambiguous_campaign(cog, bot, interaction):
    from questboard_bot.api_client import AmbiguousCampaignError

    resp = MagicMock()
    resp.status_code = 409
    resp.json = MagicMock(return_value={"detail": "Which campaign?"})
    resp.request = MagicMock()
    bot.api.ask_question.side_effect = AmbiguousCampaignError(resp, "Which campaign?")

    await cog.ask(interaction, "What happened?")

    msg = interaction.followup.send.call_args.args[0]
    assert "campaign:" in msg
    assert interaction.followup.send.call_args.kwargs.get("ephemeral") is True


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
    assert "isn't connected to a Wayside Table campaign" in msg
    assert "Settings → Discord" in msg


async def test_quests_names_the_missing_campaign_binding(cog, bot, interaction):
    bot.api.get_guild_quests = AsyncMock(return_value=[])
    bot.api.get_guild_campaigns.return_value = []

    await cog.quests(interaction)

    msg = interaction.followup.send.call_args.args[0]
    assert "isn't connected to a Wayside Table campaign" in msg


async def test_history_names_the_missing_campaign_binding(cog, bot, interaction):
    bot.api.get_session_list = AsyncMock(return_value=([], 0))
    bot.api.get_guild_campaigns.return_value = []

    await cog.history(interaction)

    msg = interaction.followup.send.call_args.args[0]
    assert "isn't connected to a Wayside Table campaign" in msg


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
    detail = "No LLM endpoint is set. An admin sets one in Admin → AI models."
    bot.api.ask_question.side_effect = _api_error(503, detail)

    await cog.ask(interaction, "What happened?")

    assert interaction.followup.send.call_args.args[0] == detail


async def test_recap_surfaces_a_404_detail(cog, bot, interaction):
    bot.api.get_session_summary.side_effect = _api_error(404, "Wayside Table can't find that session. Check the link and try again.")

    await cog.recap(interaction, session_id=str(uuid.uuid4()))

    assert interaction.followup.send.call_args.args[0] == "Wayside Table can't find that session. Check the link and try again."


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


# ── /history: private, numbered, "… and six more" (EX-005, O9, #736) ──────────


def _list_item(number, title, has_summary=False):
    import uuid as _uuid
    from datetime import datetime, timezone

    from questboard_bot.api_client import SessionListItem

    return SessionListItem(
        session_id=_uuid.uuid4(),
        number=number,
        title=title,
        confirmed_time=datetime(2026, 3, 8, 20, 0, tzinfo=timezone.utc),
        has_summary=has_summary,
    )


async def test_history_is_ephemeral(cog, bot, interaction):
    bot.api.get_session_list = AsyncMock(return_value=([_list_item(13, "The Drowned Halls")], 1))
    await cog.history(interaction)
    assert interaction.response.defer.call_args.kwargs.get("ephemeral") is True
    assert interaction.followup.send.call_args.kwargs.get("ephemeral") is True


async def test_history_lists_sessions_by_number(cog, bot, interaction):
    bot.api.get_session_list = AsyncMock(
        return_value=([_list_item(13, "The Drowned Halls")], 1)
    )
    await cog.history(interaction)
    embed = interaction.followup.send.call_args.kwargs.get("embed")
    assert embed.title == "The last 10 sessions"
    assert "13 · The Drowned Halls" in embed.description


async def test_history_says_how_many_more(cog, bot, interaction):
    bot.api.get_session_list = AsyncMock(
        return_value=([_list_item(13, "The Drowned Halls")], 16)
    )
    await cog.history(interaction)
    embed = interaction.followup.send.call_args.kwargs.get("embed")
    assert "… and 15 more" in embed.description


async def test_history_says_nothing_more_when_the_total_matches(cog, bot, interaction):
    bot.api.get_session_list = AsyncMock(
        return_value=([_list_item(13, "The Drowned Halls")], 1)
    )
    await cog.history(interaction)
    embed = interaction.followup.send.call_args.kwargs.get("embed")
    assert "more" not in embed.description


async def test_history_reports_an_ambiguous_campaign(cog, bot, interaction):
    from questboard_bot.api_client import AmbiguousCampaignError

    resp = MagicMock()
    resp.status_code = 409
    resp.json = MagicMock(return_value={"detail": "Which campaign?"})
    resp.request = MagicMock()
    bot.api.get_session_list = AsyncMock(
        side_effect=AmbiguousCampaignError(resp, "Which campaign?")
    )

    await cog.history(interaction)

    msg = interaction.followup.send.call_args.args[0]
    assert "campaign:" in msg
    assert interaction.followup.send.call_args.kwargs.get("ephemeral") is True


# ── /recap by number, with campaign resolution (O9, #736) ─────────────────────


async def test_recap_by_number(cog, bot, interaction, session_summary_response):
    bot.api.get_session_by_number = AsyncMock(return_value=session_summary_response)

    await cog.recap(interaction, number=13)

    bot.api.get_session_by_number.assert_called_once_with(
        str(interaction.guild.id),
        13,
        channel_id=str(interaction.channel_id),
        campaign_id=None,
    )
    embed = interaction.followup.send.call_args.kwargs.get("embed")
    assert embed.title == "Session 13 · Epic Session"


async def test_recap_with_neither_number_nor_id_asks_for_one(cog, interaction):
    await cog.recap(interaction)
    interaction.response.send_message.assert_called_once()
    assert interaction.response.send_message.call_args.kwargs.get("ephemeral") is True


async def test_recap_by_number_reports_an_ambiguous_campaign(cog, bot, interaction):
    from questboard_bot.api_client import AmbiguousCampaignError

    resp = MagicMock()
    resp.status_code = 409
    resp.json = MagicMock(return_value={"detail": "Which campaign?"})
    resp.request = MagicMock()
    bot.api.get_session_by_number = AsyncMock(
        side_effect=AmbiguousCampaignError(resp, "Which campaign?")
    )

    await cog.recap(interaction, number=13)

    msg = interaction.followup.send.call_args.args[0]
    assert "/recap 13 campaign:" in msg


async def test_recap_by_number_surfaces_no_such_session(cog, bot, interaction):
    """O9: "There is no Session 41 in The Amberwake Accord." — the backend's
    own sentence, which `user_message_for` already surfaces for a 404."""
    bot.api.get_session_by_number = AsyncMock(
        side_effect=_api_error(
            404, "There is no Session 41 in The Amberwake Accord. `/history` lists the numbers."
        )
    )

    await cog.recap(interaction, number=41)

    msg = interaction.followup.send.call_args.args[0]
    assert "There is no Session 41" in msg
