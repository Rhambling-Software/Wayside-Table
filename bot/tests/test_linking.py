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
    assert "don't share it" in dm_text


async def test_link_registers_token_with_api(cog, bot, interaction):
    user = AsyncMock(spec=discord.User)
    user.id = USER_ID
    user.name = "sam"
    interaction.user = user

    await cog.link(interaction)

    bot.api.post_linking_token.assert_called_once()
    call_kwargs = bot.api.post_linking_token.call_args
    # First arg is token (64 hex chars), second is discord_user_id.
    token = call_kwargs.args[0]
    discord_user_id = call_kwargs.args[1]
    assert len(token) == 64
    assert discord_user_id == str(USER_ID)
    # The page asks the user to confirm this name.
    assert call_kwargs.args[2] == "sam"


async def test_link_api_error_sends_dm_error(cog, bot, interaction):
    user = AsyncMock(spec=discord.User)
    user.id = USER_ID
    interaction.user = user
    bot.api.post_linking_token.side_effect = Exception("API error")

    await cog.link(interaction)

    # Error DM sent instead of link DM.
    user.send.assert_called_once()
    dm_text = user.send.call_args.args[0]
    assert "couldn't reach" in dm_text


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


async def test_a_third_link_still_finds_the_second_ones_poller(cog, bot, interaction):
    """The first poller's end must not forget the second's (#1629)."""
    user = AsyncMock(spec=discord.User)
    user.id = USER_ID
    interaction.user = user
    tasks = []
    for _ in range(3):
        await cog.link(interaction)
        tasks.append(cog._pending[USER_ID])
        await asyncio.sleep(0)
        await asyncio.sleep(0)
    assert [t.done() for t in tasks] == [True, True, False]
    assert cog._pending == {USER_ID: tasks[2]}
    tasks[2].cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    await asyncio.sleep(0)
    assert cog._pending == {}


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
    assert "couldn't reach" in interaction.followup.send.call_args.args[0]


async def test_unlink_defers_first(cog, bot, interaction):
    bot.api.delete_platform_link.return_value = True
    await cog.unlink(interaction)
    interaction.response.defer.assert_called_once()
    assert interaction.response.defer.call_args.kwargs.get("ephemeral") is True


# ── The poller says the right thing, and says it in time (#392) ───────────────
#
# `linked` alone had two values and the flow has four outcomes, so a *conflict*
# — this Discord account already belongs to another Wayside Table account — was
# indistinguishable from "hasn't clicked yet". The player waited out the full
# ten minutes and was then told the link had expired, ran `/link` again, and
# found a loop that no amount of running `/link` could break.


async def _poll_once(cog, user, state, channel=None, linked=False):
    cog.bot.api.get_link_status.return_value = LinkStatusResponse(
        linked=linked, state=state
    )
    with (
        patch("questboard_bot.cogs.linking._LINK_TIMEOUT_SECONDS", 30),
        patch("questboard_bot.cogs.linking._POLL_INTERVAL_SECONDS", 30),
        patch("questboard_bot.cogs.linking.asyncio.sleep", new_callable=AsyncMock),
    ):
        await cog._poll_link_status(user, "test-token", channel)


async def test_a_conflict_says_so_and_names_unlink(cog, bot):
    user = AsyncMock(spec=discord.User)
    user.id = USER_ID

    await _poll_once(cog, user, "conflict")

    message = user.send.call_args.args[0]
    assert "already linked to a different Wayside Table account" in message
    assert "/unlink" in message
    assert "expired" not in message.lower()


async def test_a_conflict_is_reported_on_the_first_poll(cog, bot):
    """Not after ten minutes: nothing about it will change in the meantime."""
    user = AsyncMock(spec=discord.User)
    user.id = USER_ID
    cog.bot.api.get_link_status.return_value = LinkStatusResponse(
        linked=False, state="conflict"
    )

    with patch(
        "questboard_bot.cogs.linking.asyncio.sleep", new_callable=AsyncMock
    ) as sleep:
        await cog._poll_link_status(user, "test-token")

    assert sleep.await_count == 1
    user.send.assert_awaited_once()


async def test_an_expired_token_is_reported_as_expired(cog, bot):
    user = AsyncMock(spec=discord.User)
    user.id = USER_ID

    await _poll_once(cog, user, "expired")

    assert "expired" in user.send.call_args.args[0].lower()


async def test_pending_keeps_waiting(cog, bot):
    """The ordinary case: nothing is said until something has happened."""
    user = AsyncMock(spec=discord.User)
    user.id = USER_ID
    cog.bot.api.get_link_status.return_value = LinkStatusResponse(
        linked=False, state="pending"
    )

    with (
        patch("questboard_bot.cogs.linking._LINK_TIMEOUT_SECONDS", 90),
        patch("questboard_bot.cogs.linking._POLL_INTERVAL_SECONDS", 30),
        patch("questboard_bot.cogs.linking.asyncio.sleep", new_callable=AsyncMock),
    ):
        await cog._poll_link_status(user, "test-token")

    # Three polls, then the window closes and the expiry message goes out once.
    assert cog.bot.api.get_link_status.await_count == 3
    user.send.assert_awaited_once()


async def test_an_older_backend_without_state_still_works(cog, bot):
    """No state field means pending, which is what the old poller assumed."""
    user = AsyncMock(spec=discord.User)
    user.id = USER_ID
    cog.bot.api.get_link_status.return_value = LinkStatusResponse(linked=True)

    with patch("questboard_bot.cogs.linking.asyncio.sleep", new_callable=AsyncMock):
        await cog._poll_link_status(user, "test-token")

    assert "linked" in user.send.call_args.args[0].lower()


# ── A closed DM is not a reason to say nothing (#392) ─────────────────────────


async def test_a_closed_dm_falls_back_to_the_channel(cog, bot, channel):
    user = AsyncMock(spec=discord.User)
    user.id = USER_ID
    user.mention = f"<@{USER_ID}>"
    user.send.side_effect = discord.Forbidden(MagicMock(status=403), "DMs closed")

    await _poll_once(cog, user, "conflict", channel=channel)

    posted = channel.send.call_args.args[0]
    assert user.mention in posted
    assert "/unlink" in posted
    # A private matter posted in public should not linger.
    assert channel.send.call_args.kwargs["delete_after"] > 0


async def test_a_closed_dm_with_nowhere_to_fall_back_to_does_not_raise(cog, bot):
    user = AsyncMock(spec=discord.User)
    user.id = USER_ID
    user.send.side_effect = discord.Forbidden(MagicMock(status=403), "DMs closed")

    await _poll_once(cog, user, "expired", channel=None)  # must not raise


async def test_the_channel_is_not_used_when_the_dm_lands(cog, bot, channel):
    user = AsyncMock(spec=discord.User)
    user.id = USER_ID

    await _poll_once(cog, user, "expired", channel=channel)

    channel.send.assert_not_called()
