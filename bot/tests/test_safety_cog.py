"""Tests for SafetyCog — `/concern` (O13, D160, IS-211, #736).

The command itself only opens a modal; the actual submission happens in the
modal's ``on_submit``, so that is what most of these exercise directly (the
conftest shim strips ``discord.ui`` decorators the way it strips
``app_commands``', so ``ConcernModal`` is built and driven like a plain
object — see ``test_recording.py``'s equivalent pattern for views).
"""

from unittest.mock import AsyncMock, MagicMock

import pytest

from questboard_bot.api_client import QuestBoardApiError
from questboard_bot.cogs.safety import SENT_MESSAGE, ConcernModal, SafetyCog


@pytest.fixture
def cog(bot):
    return SafetyCog(bot)


def _api_error(status_code: int, detail: str):
    resp = MagicMock()
    resp.status_code = status_code
    resp.json = MagicMock(return_value={"detail": detail})
    resp.request = MagicMock()
    return QuestBoardApiError(resp, detail)


# ── /concern opens the modal, and nothing else ─────────────────────────────────


async def test_concern_opens_a_modal_in_a_server(cog, bot, interaction):
    bot.api.post_safety_submission = AsyncMock()

    await cog.concern(interaction)

    interaction.response.send_modal.assert_called_once()
    modal = interaction.response.send_modal.call_args.args[0]
    assert isinstance(modal, ConcernModal)
    assert modal._guild_id == str(interaction.guild.id)
    bot.api.post_safety_submission.assert_not_called()


async def test_concern_works_in_a_dm(cog, bot, interaction):
    interaction.guild = None

    await cog.concern(interaction)

    interaction.response.send_modal.assert_called_once()
    modal = interaction.response.send_modal.call_args.args[0]
    assert modal._guild_id is None


async def test_concern_passes_campaign_and_session_number(cog, bot, interaction):
    await cog.concern(interaction, campaign="campaign-uuid", session_number=13)

    modal = interaction.response.send_modal.call_args.args[0]
    assert modal._campaign_id == "campaign-uuid"
    assert modal._session_number == 13


# ── The modal's submission (the actual send) ───────────────────────────────────


def _submitted_modal(bot, *, guild_id=None, campaign_id=None, session_number=None, text="Something happened"):
    modal = ConcernModal(
        bot, guild_id=guild_id, campaign_id=campaign_id, session_number=session_number
    )
    modal.text = MagicMock()
    modal.text.value = text
    return modal


async def test_submitting_sends_it_to_the_gms_anonymously(bot, interaction):
    bot.api.post_safety_submission = AsyncMock()
    modal = _submitted_modal(bot, guild_id=str(interaction.guild.id))

    await modal.on_submit(interaction)

    bot.api.post_safety_submission.assert_called_once_with(
        str(interaction.user.id),
        "Something happened",
        guild_id=str(interaction.guild.id),
        campaign_id=None,
        session_number=None,
    )
    interaction.followup.send.assert_called_once_with(SENT_MESSAGE, ephemeral=True)


async def test_submitting_from_a_dm_carries_no_guild(bot, interaction):
    bot.api.post_safety_submission = AsyncMock()
    modal = _submitted_modal(bot, guild_id=None, campaign_id="campaign-uuid")

    await modal.on_submit(interaction)

    bot.api.post_safety_submission.assert_called_once_with(
        str(interaction.user.id),
        "Something happened",
        guild_id=None,
        campaign_id="campaign-uuid",
        session_number=None,
    )


async def test_submitting_is_ephemeral_and_deferred_first(bot, interaction):
    bot.api.post_safety_submission = AsyncMock()
    modal = _submitted_modal(bot)

    await modal.on_submit(interaction)

    interaction.response.defer.assert_called_once_with(ephemeral=True)
    assert interaction.followup.send.call_args.kwargs.get("ephemeral") is True


async def test_a_backends_refusal_reaches_the_player_verbatim(bot, interaction):
    """An ambiguous-campaign 409, or "not a member", is worth showing as-is."""
    bot.api.post_safety_submission = AsyncMock(
        side_effect=_api_error(409, "Which campaign? You are in more than one: A, B.")
    )
    modal = _submitted_modal(bot)

    await modal.on_submit(interaction)

    msg = interaction.followup.send.call_args.args[0]
    assert msg == "Which campaign? You are in more than one: A, B."


async def test_an_outage_gets_the_generic_retry_message(bot, interaction):
    bot.api.post_safety_submission = AsyncMock(side_effect=Exception("timeout"))
    modal = _submitted_modal(bot)

    await modal.on_submit(interaction)

    msg = interaction.followup.send.call_args.args[0]
    assert "try again" in msg.lower()


async def test_the_sent_message_names_no_sender():
    """D160: the reply says the concern reaches the GMs without a name."""
    assert "without your name" in SENT_MESSAGE


def test_setup_registers_the_cog():
    from questboard_bot.cogs import safety

    assert hasattr(safety, "setup")


def test_the_safety_cog_is_loaded():
    from questboard_bot.main import _COGS

    assert "questboard_bot.cogs.safety" in _COGS
