"""Tests for HelpCog — /help and the on-join welcome (#373).

The bot used to arrive in a server silently: no command list, no welcome, no
presence. These lock in the three things a new server now gets told, and in
particular that the welcome names the one setup step (binding a campaign to
the guild) without which every other command reports an empty result.
"""

from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from questboard_bot.cogs.help import (
    COMMANDS,
    HelpCog,
    _welcome_channel,
    build_help_embed,
    build_welcome_embed,
)


@pytest.fixture
def cog(bot):
    return HelpCog(bot)


# ── /help ─────────────────────────────────────────────────────────────────────


async def test_help_lists_every_command(cog, interaction):
    await cog.help_command(interaction)

    interaction.response.send_message.assert_called_once()
    embed = interaction.response.send_message.call_args.kwargs["embed"]
    for name, _description in COMMANDS:
        assert name in embed.description


async def test_help_covers_every_command_the_bot_registers():
    """The list is hand-maintained; this is the check that it stays complete."""
    listed = {name.split()[0] for name, _ in COMMANDS}
    assert listed == {
        "/help",
        "/next",
        "/quests",
        "/history",
        "/recap",
        "/ask",
        "/note",
        "/link",
        "/unlink",
        "/record",
    }


async def test_every_command_has_a_one_line_description():
    for name, description in COMMANDS:
        assert description, name
        assert "\n" not in description, name


def test_the_integrations_doc_lists_the_same_commands():
    """docs/INTEGRATIONS.md is hand-maintained too, and drifted once (#390).

    It documented six commands long after there were eleven, which is worse
    than no list: a self-hoster reading it concludes the other five do not
    exist. `COMMANDS` above is already the single source of truth the `/help`
    embed is built from, so the doc is checked against it rather than against
    a second hand-written list.
    """
    import re
    from pathlib import Path

    doc = Path(__file__).resolve().parents[2] / "docs" / "INTEGRATIONS.md"
    if not doc.is_file():  # pragma: no cover - bot image without the repo docs
        pytest.skip("docs/INTEGRATIONS.md is not present in this checkout")

    text = doc.read_text(encoding="utf-8")
    section = text.split("## Discord commands", 1)[1].split("\n## ", 1)[0]
    documented = set(re.findall(r"^\|\s*`(/[a-z]+)", section, flags=re.MULTILINE))

    assert documented == {name.split()[0] for name, _ in COMMANDS}


async def test_help_is_ephemeral(cog, interaction):
    await cog.help_command(interaction)
    assert interaction.response.send_message.call_args.kwargs.get("ephemeral") is True


# ── on_guild_join ─────────────────────────────────────────────────────────────


def _guild_with_channel(*, can_send: bool = True, system: bool = True):
    guild = MagicMock(spec=discord.Guild)
    guild.id = 777666555444333222
    guild.me = MagicMock()
    channel = AsyncMock(spec=discord.TextChannel)
    channel.id = 1234
    channel.permissions_for = MagicMock(
        return_value=MagicMock(send_messages=can_send)
    )
    guild.system_channel = channel if system else None
    guild.text_channels = [channel]
    return guild, channel


async def test_welcome_names_the_campaign_linking_step(cog):
    guild, channel = _guild_with_channel()

    await cog.on_guild_join(guild)

    channel.send.assert_awaited_once()
    embed = channel.send.await_args.kwargs["embed"]
    # EX-017, in the one shape: the drawn sentence, and the id quoted for a GM
    # who connects the campaign by typing it (D226).
    assert embed.title == "Wayside Table is here"
    assert "Settings → Discord" in embed.description
    body = " ".join(f.value for f in embed.fields)
    assert str(guild.id) in body


async def test_welcome_warns_that_commands_take_time_to_appear(cog):
    guild, channel = _guild_with_channel()

    await cog.on_guild_join(guild)

    embed = channel.send.await_args.kwargs["embed"]
    assert "up to 1 hour" in embed.footer.text


async def test_welcome_tells_players_to_link(cog):
    guild, channel = _guild_with_channel()

    await cog.on_guild_join(guild)

    embed = channel.send.await_args.kwargs["embed"]
    assert "/link" in embed.footer.text


async def test_welcome_is_skipped_when_the_bot_cannot_post_anywhere(cog):
    guild, channel = _guild_with_channel(can_send=False)

    await cog.on_guild_join(guild)

    channel.send.assert_not_awaited()


async def test_welcome_falls_back_to_a_text_channel_without_a_system_channel(cog):
    guild, channel = _guild_with_channel(system=False)

    await cog.on_guild_join(guild)

    channel.send.assert_awaited_once()


async def test_a_forbidden_welcome_does_not_raise(cog):
    """on_guild_join has nobody to report to; it must never raise."""
    guild, channel = _guild_with_channel()
    channel.send.side_effect = discord.Forbidden(MagicMock(status=403), "nope")

    await cog.on_guild_join(guild)  # must not raise


def test_welcome_channel_prefers_the_system_channel():
    guild, channel = _guild_with_channel()
    other = MagicMock(spec=discord.TextChannel)
    other.permissions_for = MagicMock(return_value=MagicMock(send_messages=True))
    guild.text_channels = [other, channel]

    assert _welcome_channel(guild) is channel


def test_help_and_welcome_embeds_build_without_a_gateway():
    assert build_help_embed().description
    assert build_welcome_embed(123).fields
