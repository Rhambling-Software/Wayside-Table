"""Linking cog — /link and /unlink slash commands.

Lets Discord users connect their Discord identity to Wayside Table so that
emoji reactions are recorded as votes against their Wayside Table account.

Flow for /link:
  1. Bot generates a one-time token and registers it in Wayside Table's Redis
     via POST /api/bot/linking-tokens (TTL 10 min).
  2. User is sent a DM with a link to {questboard_public_url}/auth/link?token=<token>.
  3. Bot polls GET /api/bot/link-status/{token} every 30 s for up to 10 min.
  4. The poll's ``state`` decides what is said, and when (#392):
       linked   — confirmation, immediately.
       conflict — that Discord account is already on another Wayside Table
                  account; names `/unlink`, immediately. This used to be
                  indistinguishable from "not clicked yet", so the player was
                  told after ten minutes that their link had expired, ran
                  `/link` again, and went round the same loop for ever.
       expired  — the token is gone unused; said as soon as it is known rather
                  than only at the end of the window.
       pending  — keep waiting.

Every message the poller sends falls back to a short, self-deleting note in the
channel the command was run in if the player's DMs are closed. A DM that cannot
be delivered used to be swallowed whole, which left the flow silent exactly
where it had most to say.

Flow for /unlink:
  Calls DELETE /api/bot/platform-links/discord/{discord_user_id}.
  On 200: ephemeral confirmation.  On 404: tells the user they were not linked.
"""

import asyncio
import logging
import secrets

import discord
from discord import app_commands
from discord.ext import commands

log = logging.getLogger(__name__)

# Total time to wait for the user to click the link (matches the token TTL set
# in Wayside Table's Redis by POST /api/bot/linking-tokens).
_LINK_TIMEOUT_SECONDS = 600  # 10 minutes
_POLL_INTERVAL_SECONDS = 30

# How long the channel fallback stays up when a DM could not be delivered. Long
# enough to read and act on, short enough that a linking message does not sit in
# the middle of a campaign channel for ever.
_FALLBACK_DELETE_AFTER = 120

LINKED_MESSAGE = (
    "✅ Your Discord account is linked to Wayside Table. "
    "Your reactions on session messages now count as votes."
)
EXPIRED_MESSAGE = (
    "The link expired before you used it. Run `/link` again."
)
CONFLICT_MESSAGE = (
    "This Discord account is **already linked to a different Wayside Table account**, so I couldn't link it to this one.\n\n"
    "To move it: sign in to Wayside Table as that other account, run `/unlink` "
    "here in Discord, then run `/link` again."
)


class LinkingCog(commands.Cog, name="Linking"):
    """Slash commands for linking Discord accounts to Wayside Table."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        # user_id → active polling task (at most one per user at a time)
        self._pending: dict[int, asyncio.Task] = {}

    # ── /link ─────────────────────────────────────────────────────────────────

    @app_commands.command(
        name="link",
        description="Link your Discord account to Wayside Table.",
    )
    async def link(self, interaction: discord.Interaction) -> None:
        """Generate a one-time link token and guide the user through linking."""
        # Acknowledge immediately — the DM send may take a moment.
        await interaction.response.send_message(
            "Check your DMs for a Wayside Table link.", ephemeral=True
        )

        user = interaction.user
        token = secrets.token_hex(32)

        # Register the token in Wayside Table's Redis so /auth/link can consume it.
        try:
            await self.bot.api.post_linking_token(token, str(user.id), user.name)
        except Exception as exc:
            log.warning("Failed to register linking token for user %s: %s", user.id, exc)
            try:
                await user.send(
                    "⚠️ I couldn't reach Wayside Table. Try `/link` again in a few minutes."
                )
            except discord.Forbidden:
                pass
            return

        link_url = (
            f"{self.bot.settings.questboard_public_url.rstrip('/')}"
            f"/auth/link?token={token}"
        )

        try:
            await user.send(
                f"**Link your Wayside Table account**\n\n"
                f"Use this link to connect your Discord account:\n"
                f"{link_url}\n\n"
                f"It's only for you, so don't share it. It expires in **10 minutes**; "
                f"after that, run `/link` again."
            )
        except discord.Forbidden:
            log.warning(
                "Cannot DM user %s — they have DMs disabled.", user.id
            )
            await interaction.followup.send(
                "I couldn't DM you. Allow DMs from server members and try again.",
                ephemeral=True,
            )
            return

        # Cancel any previous pending link for this user before starting a new one.
        existing = self._pending.get(user.id)
        if existing and not existing.done():
            existing.cancel()

        # Poll for confirmation in the background so we don't block the gateway.
        # The interaction's channel comes along so a player whose DMs close
        # mid-flow still hears the outcome (#392).
        task = asyncio.create_task(
            self._poll_link_status(user, token, interaction.channel),
            name=f"link-poll-{user.id}",
        )
        self._pending[user.id] = task

        def forget(done: asyncio.Task) -> None:
            # A later /link may have put its own task here already.
            if self._pending.get(user.id) is done:
                del self._pending[user.id]

        task.add_done_callback(forget)

    async def _poll_link_status(
        self, user: discord.User, token: str, channel=None
    ) -> None:
        """Poll Wayside Table until the attempt resolves or the window closes.

        Branches on the backend's ``state`` rather than on ``linked`` alone
        (#392). The difference that matters is *conflict*: it used to look
        exactly like "has not clicked yet", so the only message it could ever
        produce was the expiry one, ten minutes later — telling a player to run
        `/link` again when running `/link` again could not possibly work.
        """
        try:
            elapsed = 0
            while elapsed < _LINK_TIMEOUT_SECONDS:
                await asyncio.sleep(_POLL_INTERVAL_SECONDS)
                elapsed += _POLL_INTERVAL_SECONDS

                try:
                    status = await self.bot.api.get_link_status(token)
                except Exception as exc:
                    log.warning(
                        "Error polling link-status for user %s (elapsed=%ds): %s",
                        user.id, elapsed, exc,
                    )
                    # Transient error — keep trying until the window closes.
                    continue

                state = getattr(status, "state", "") or ""

                if status.linked:
                    log.info("Discord user %s successfully linked (elapsed=%ds).", user.id, elapsed)
                    await self._tell(user, channel, LINKED_MESSAGE)
                    return

                if state == "conflict":
                    log.info(
                        "Link refused for user %s: already linked to another "
                        "Wayside Table account.",
                        user.id,
                    )
                    await self._tell(user, channel, CONFLICT_MESSAGE)
                    return

                if state == "expired":
                    # Said as soon as it is known, rather than at the end of a
                    # window the token has already fallen out of.
                    log.info("Link token for user %s is gone unused.", user.id)
                    await self._tell(user, channel, EXPIRED_MESSAGE)
                    return

            # Window closed without a successful link.
            log.info("Link token expired for user %s after %ds.", user.id, elapsed)
            await self._tell(user, channel, EXPIRED_MESSAGE)

        except asyncio.CancelledError:
            # A new /link invocation cancelled this task — exit silently.
            log.debug("Link polling task cancelled for user %s.", user.id)

    async def _tell(self, user: discord.User, channel, message: str) -> None:
        """DM *message*, falling back to a self-deleting channel note (#392).

        A closed DM used to be `except discord.Forbidden: pass` — the outcome
        of the whole flow, dropped in silence, in the one case where the player
        most needs to hear it. The fallback is deliberately short-lived and
        mentions them by name: it is a private matter posted in public, so it
        should say as little as possible and not linger.
        """
        try:
            await user.send(message)
            return
        except discord.Forbidden:
            log.info("Cannot DM user %s (DMs closed); using the channel.", user.id)
        except Exception as exc:
            log.warning("Could not DM user %s about linking: %s", user.id, exc)

        if channel is None:
            return
        try:
            await channel.send(
                f"{user.mention} {message}",
                delete_after=_FALLBACK_DELETE_AFTER,
            )
        except Exception as exc:
            log.warning(
                "Could not reach user %s about linking in either place: %s",
                user.id,
                exc,
            )

    # ── /unlink ───────────────────────────────────────────────────────────────

    @app_commands.command(
        name="unlink",
        description="Unlink your Discord account from Wayside Table.",
    )
    async def unlink(self, interaction: discord.Interaction) -> None:
        """Remove the Discord platform link for this user via the Wayside Table API."""
        await interaction.response.defer(ephemeral=True)
        try:
            removed = await self.bot.api.delete_platform_link(str(interaction.user.id))
        except Exception as exc:
            log.warning("Failed to unlink user %s: %s", interaction.user.id, exc)
            await interaction.followup.send(
                "⚠️ I couldn't reach Wayside Table. Try again in a few minutes.",
                ephemeral=True,
            )
            return

        if removed:
            log.info("Discord user %s unlinked from Wayside Table.", interaction.user.id)
            await interaction.followup.send(
                "✅ I unlinked your Discord account from Wayside Table.",
                ephemeral=True,
            )
        else:
            await interaction.followup.send(
                "Your Discord account wasn't linked to Wayside Table.",
                ephemeral=True,
            )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(LinkingCog(bot))
