"""Help cog — `/help`, and the welcome the bot posts when it joins a server.

Until #373 the bot arrived in a server and said nothing, ever. There was no
`/help`, no message on join, and no presence text, so the only way to discover
that `/next` existed was to be told by somebody who already knew — and the only
way to discover that a campaign has to be bound to the server before anything
works was to run a command and get "No upcoming sessions are scheduled".

The three surfaces here are deliberately the three places a person looks:

* **`/help`** — the list, one line per command, with the two that need a linked
  account and the two that need GM rights marked as such.
* **`on_guild_join`** — the setup steps, posted once, in the channel the bot can
  actually speak in. It names the campaign-linking step first because nothing
  else works until it is done, and it warns that slash commands are registered
  globally and can take up to an hour to appear — otherwise the first
  impression of the bot is a server where `/help` does not exist.
* **the presence string** (set in ``main.py``) — points at `/help` from the
  member list, which is where somebody wondering "what is this bot" looks.
"""

import logging

import discord
from discord import app_commands
from discord.ext import commands

log = logging.getLogger(__name__)

_COLOR_HELP = 0x5865F2  # Blurple — neutral info

#: (command, one-line description). Order is the order a table meets them:
#: what's next, what's going on, what happened, then the account and recording
#: plumbing. Keep the descriptions to one line — a wall of text is the thing
#: this replaces.
COMMANDS: list[tuple[str, str]] = [
    ("/help", "Show this list of commands."),
    ("/next", "The next confirmed session for this server, with a countdown."),
    ("/quests", "The campaign's active quests, as the players see them."),
    ("/history", "The last ten completed sessions, with their session IDs."),
    ("/recap <session_id>", "The summary and table notes for one session."),
    ("/ask <question>", "Ask a question about the campaign's history."),
    (
        "/note <text>",
        "Add to your notes on the next session. Your GM can read them. Needs `/link`.",
    ),
    ("/link", "Connect your Discord account to Quest Board."),
    ("/unlink", "Disconnect your Discord account from Quest Board."),
    (
        "/record start <session>",
        "Start recording your voice channel for transcription. GM only.",
    ),
    ("/record stop", "Stop recording and send the audio for transcription. GM only."),
]

_HELP_FOOTER = (
    "Reactions on a session poll are votes — link your account with /link so "
    "they count."
)


def build_help_embed() -> discord.Embed:
    """The command list, one line each."""
    embed = discord.Embed(
        title="Quest Board — commands",
        description="\n".join(f"**{name}** — {desc}" for name, desc in COMMANDS),
        color=_COLOR_HELP,
    )
    embed.set_footer(text=_HELP_FOOTER)
    return embed


def build_welcome_embed(guild_id: int) -> discord.Embed:
    """What a server needs to do before any of this works.

    The guild's own id is quoted rather than described, because the setup step
    is to paste it into a field in Quest Board and a GM should not have to go
    and look up how to copy a Discord server ID.
    """
    embed = discord.Embed(
        title="Quest Board is here",
        description=(
            "I schedule your sessions, remind the table, and — if you want it — "
            "record and summarise them."
        ),
        color=_COLOR_HELP,
    )
    embed.add_field(
        name="1. Link a campaign to this server",
        value=(
            "In Quest Board, open the campaign, choose **Edit**, and put this "
            f"server's ID into **Discord Server ID / Guild ID**:\n`{guild_id}`\n"
            "Until that is done, every command here will say it has nothing to show."
        ),
        inline=False,
    )
    embed.add_field(
        name="2. Everyone runs /link",
        value=(
            "It connects a Discord account to a Quest Board account, which is "
            "what makes reaction votes, RSVPs and personal notes count."
        ),
        inline=False,
    )
    embed.add_field(
        name="3. Try /help",
        value=(
            "It lists every command. **New commands can take up to an hour to "
            "appear in Discord** — they are registered globally, and Discord "
            "rolls them out on its own schedule. If `/help` is not there yet, "
            "it is not broken; give it a while."
        ),
        inline=False,
    )
    return embed


def _welcome_channel(guild: discord.Guild):
    """The channel to post the welcome in, or None if we may not speak anywhere.

    Prefers the server's system channel (where Discord itself posts joins),
    then the first text channel we can actually send to. Never guesses at
    permissions — a welcome that raises Forbidden is worse than no welcome,
    because it happens on join and there is nobody to see the traceback.
    """
    me = guild.me
    candidates = []
    if guild.system_channel is not None:
        candidates.append(guild.system_channel)
    candidates.extend(guild.text_channels or [])
    for channel in candidates:
        try:
            if me is None or channel.permissions_for(me).send_messages:
                return channel
        except Exception:  # pragma: no cover - permissions_for on an odd channel
            continue
    return None


class HelpCog(commands.Cog, name="Help"):
    """`/help` and the on-join welcome."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @app_commands.command(
        name="help",
        description="List every Quest Board command.",
    )
    async def help_command(self, interaction: discord.Interaction) -> None:
        """Post the command list, visible only to whoever asked."""
        await interaction.response.send_message(
            embed=build_help_embed(), ephemeral=True
        )

    @commands.Cog.listener()
    async def on_guild_join(self, guild: discord.Guild) -> None:
        """Introduce the bot and name the campaign-linking step."""
        channel = _welcome_channel(guild)
        if channel is None:
            log.info(
                "Joined guild %s but there is no channel I can post in; "
                "no welcome sent.",
                guild.id,
            )
            return
        try:
            await channel.send(embed=build_welcome_embed(guild.id))
            log.info("Posted the welcome in guild %s (#%s).", guild.id, channel.id)
        except discord.Forbidden:
            log.info(
                "Joined guild %s but was refused permission to post the welcome "
                "in #%s.",
                guild.id,
                channel.id,
            )
        except Exception as exc:
            log.warning("Could not post the welcome in guild %s: %s", guild.id, exc)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(HelpCog(bot))
