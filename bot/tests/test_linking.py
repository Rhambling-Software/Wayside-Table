"""Tests for LinkingCog — /link and /unlink slash commands."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import pytest

from questboard_bot.api_client import LinkStatusResponse
from questboard_bot.cogs.linking import LinkingCog


# ── Fixtures ──────────────────────────────────────────────────────────────────


@pytest.fixture
def cog(bot):
    return LinkingCog(bot)


USER_ID = 444333222111000999


# ── /link ─────────────────────────────────────────────────────────────────────


async def test_link_sends_dm_with_link_url(cog, bot, interaction):
    user = AsyncMock(spec=discord.User)
    user.id = USER_ID
    interaction.user = user

    await cog.link(interaction)

    # Immediate ephemeral acknowledgement.
    interaction.response.send_message.assert_called_once()
    assert interaction.response.send_message.call_args.kwargs.get("ephemeral") is True

    # DM sent to user.
    user.send.assert_called_once()
    dm_text = user.send.call_args.args[0]
    assert "questboard.example.com" in dm_text
    assert "/auth/link?token=" in dm_text


async def test_link_registers_token_with_api(cog, bot, interaction):
    user = AsyncMock(spec=discord.User)
    user.id = USER_ID
    interaction.user = user

    await cog.link(interaction)

    bot.api.post_linking_token.assert_called_once()
    call_kwargs = bot.api.post_linking_token.call_args
    # First arg is token (64 hex chars), second is discord_user_id.
    token = call_kwargs.args[0]
    discord_user_id = call_kwargs.args[1]
    assert len(token) == 64
    assert discord_user_id == str(USER_ID)


async def test_link_api_error_sends_dm_error(cog, bot, interaction):
    user = AsyncMock(spec=discord.User)
    user.id = USER_ID
    interaction.user = user
    bot.api.post_linking_token.side_effect = Exception("API error")

    await cog.link(interaction)

    # Error DM sent instead of link DM.
    user.send.assert_called_once()
    dm_text = user.send.call_args.args[0]
    assert "Could not reach" in dm_text


async def test_link_dm_forbidden_sends_followup(cog, bot, interaction):
    user = AsyncMock(spec=discord.User)
    user.id = USER_ID
    interaction.user = user
    user.send.side_effect = discord.Forbidden(MagicMock(), "DMs disabled")

    await cog.link(interaction)

    interaction.followup.send.assert_called_once()
    assert interaction.followup.send.call_args.kwargs.get("ephemeral") is True


async def test_link_starts_polling_task(cog, bot, interaction):
    user = AsyncMock(spec=discord.User)
    user.id = USER_ID
    interaction.user = user

    await cog.link(interaction)

    # A polling task should have been registered.
    assert USER_ID in cog._pending


async def test_link_cancels_previous_pending_task(cog, bot, interaction):
    user = AsyncMock(spec=discord.User)
    user.id = USER_ID
    interaction.user = user

    # Create a dummy existing task.
    existing_task = MagicMock(spec=asyncio.Task)
    existing_task.done.return_value = False
    cog._pending[USER_ID] = existing_task

    await cog.link(interaction)

    existing_task.cancel.assert_called_once()


# ── _poll_link_status ─────────────────────────────────────────────────────────


async def test_poll_sends_confirmation_dm_when_linked(cog, bot):
    user = AsyncMock(spec=discord.User)
    user.id = USER_ID

    bot.api.get_link_status.return_value = LinkStatusResponse(linked=True)

    # Patch sleep to avoid real delays.
    with patch("questboard_bot.cogs.linking.asyncio.sleep", new_callable=AsyncMock):
        await cog._poll_link_status(user, "test-token")

    user.send.assert_called_once()
    assert "linked" in user.send.call_args.args[0].lower()


async def test_poll_sends_expiry_dm_when_timeout_reached(cog, bot):
    user = AsyncMock(spec=discord.User)
    user.id = USER_ID

    bot.api.get_link_status.return_value = LinkStatusResponse(linked=False)

    # Override constants so the loop runs exactly once.
    with (
        patch("questboard_bot.cogs.linking._LINK_TIMEOUT_SECONDS", 30),
        patch("questboard_bot.cogs.linking._POLL_INTERVAL_SECONDS", 30),
        patch("questboard_bot.cogs.linking.asyncio.sleep", new_callable=AsyncMock),
    ):
        await cog._poll_link_status(user, "test-token")

    user.send.assert_called_once()
    assert "expired" in user.send.call_args.args[0].lower()


# ── /unlink ───────────────────────────────────────────────────────────────────


async def test_unlink_success_sends_confirmation(cog, bot, interaction):
    bot.api.delete_platform_link.return_value = True
    await cog.unlink(interaction)
    interaction.followup.send.assert_called_once()
    assert "unlinked" in interaction.followup.send.call_args.args[0].lower()


async def test_unlink_not_linked_informs_user(cog, bot, interaction):
    bot.api.delete_platform_link.return_value = False
    await cog.unlink(interaction)
    interaction.followup.send.assert_called_once()
    assert "wasn't linked" in interaction.followup.send.call_args.args[0].lower()


async def test_unlink_api_error_sends_ephemeral_error(cog, bot, interaction):
    bot.api.delete_platform_link.side_effect = Exception("API error")
    await cog.unlink(interaction)
    assert interaction.followup.send.call_args.kwargs.get("ephemeral") is True
    assert "Could not reach" in interaction.followup.send.call_args.args[0]


async def test_unlink_defers_first(cog, bot, interaction):
    bot.api.delete_platform_link.return_value = True
    await cog.unlink(interaction)
    interaction.response.defer.assert_called_once()
    assert interaction.response.defer.call_args.kwargs.get("ephemeral") is True
