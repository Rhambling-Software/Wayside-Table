"""Safety cog — `/concern` (O13, D160, IS-211, lane 7 #831, lane 10 #736).

What a player sends through `/concern` reaches only the GMs, anonymously —
the same queue the web's Table rules & safety flag writes to
(``app.routers.safety.send_to_the_gms``). It works in a campaign's own server
or in a DM with the bot, as a private Discord form (a modal). Nothing typed
here is ever echoed into a channel, and the reply is always ephemeral.

**Anonymous the same way the web route is.** The Discord id is sent to Quest
Board only to resolve which campaign the concern belongs to and to check the
sender is actually a member of it; the backend drops it before writing
anything (``app.routers.bot.bot_safety_submission``), the same as the web
form drops the signed-in user. Never log the id, the campaign, or the text
here — a warning on failure names the exception only.
"""

import logging

import discord
from discord import app_commands
from discord.ext import commands

from questboard_bot.api_client import user_message_for
from questboard_bot.cogs.sessions import campaign_autocomplete

log = logging.getLogger(__name__)

#: D160: the reply on a successful send. Deliberately says what it does
#: *not* do (attach a name) rather than just "Sent" — a concern is the one
#: place a player most needs to trust that.
SENT_MESSAGE = (
    "This reaches the GMs without your name. Say as much or as little as you like."
)


class ConcernModal(discord.ui.Modal, title="Raise a concern"):
    """The private form `/concern` opens (D160): one field, sent to the GMs
    alone. A modal is itself private — only the person who opened it and
    Discord ever see what is typed until it is submitted."""

    text = discord.ui.TextInput(
        label="What's on your mind?",
        style=discord.TextStyle.paragraph,
        max_length=2000,
        required=True,
    )

    def __init__(
        self,
        bot: commands.Bot,
        *,
        guild_id: str | None,
        campaign_id: str | None,
        session_number: int | None,
    ) -> None:
        super().__init__()
        self._bot = bot
        self._guild_id = guild_id
        self._campaign_id = campaign_id
        self._session_number = session_number

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        try:
            await self._bot.api.post_safety_submission(
                str(interaction.user.id),
                str(self.text.value),
                guild_id=self._guild_id,
                campaign_id=self._campaign_id,
                session_number=self._session_number,
            )
        except Exception as exc:
            # The backend's 409 ("Which campaign? You are in more than one:
            # …") and 404s ("not a member of any campaign", "no such
            # session") are all answers worth showing verbatim —
            # user_message_for already does that for 4xx/503.
            log.warning("Could not submit a concern: %s", exc)
            await interaction.followup.send(
                user_message_for(
                    exc,
                    "Could not send that to Quest Board. Please try again shortly.",
                ),
                ephemeral=True,
            )
            return
        await interaction.followup.send(SENT_MESSAGE, ephemeral=True)


class SafetyCog(commands.Cog, name="Safety"):
    """`/concern`: a private way to flag something to your GMs (IS-211)."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @app_commands.command(
        name="concern",
        description="Privately raise a concern with your GMs. Your name is never attached.",
    )
    @app_commands.describe(
        campaign="Which campaign, if this is ambiguous (autocomplete, server only).",
        session_number="The session this is about, if any.",
    )
    @app_commands.autocomplete(campaign=campaign_autocomplete)
    async def concern(
        self,
        interaction: discord.Interaction,
        campaign: str | None = None,
        session_number: int | None = None,
    ) -> None:
        """Open the private form. Nothing is sent to Quest Board until it is
        submitted — an abandoned modal sends nothing at all.

        In a server, the campaign is ordinarily the one bound to it (or the
        one bound to this channel, when the server holds more than one);
        *campaign* only needs setting when that is ambiguous. In a DM there
        is no server to infer from, so a member of more than one campaign
        must set it themselves — the backend says so if they do not.
        """
        guild_id = str(interaction.guild.id) if interaction.guild else None
        await interaction.response.send_modal(
            ConcernModal(
                self.bot,
                guild_id=guild_id,
                campaign_id=campaign,
                session_number=session_number,
            )
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(SafetyCog(bot))
