"""Voting cog — reaction add/remove → Quest Board vote and attendance APIs.

Handles three types of reaction messages, distinguished by the "type" field in
the message mapping stored by NotificationsCog:

  "voting"              (session_proposed embeds)
    🇦–🇪 emojis map to time slots.
    Add → availability="yes", Remove → availability="no"
    Calls PUT /api/bot/sessions/{id}/timeslots/{slot_id}/vote

  "attendance"          (session_confirmed embeds)
    ✅ → attended=True, ❌ → attended=False
    Calls PUT /api/bot/sessions/{id}/attendance/{discord_user_id}
    All other emojis are ignored.

  "transcript_feedback" (session_summarised embeds)
    👍 → "accurate", ⚠️ → "issues", ❌ → "wrong"
    Add → PUT /api/bot/sessions/{id}/transcript-feedback
    Remove → DELETE /api/bot/sessions/{id}/transcript-feedback/{discord_user_id}
    All other emojis are ignored.

Old message mappings without a "type" key default to "voting" for
backwards-compatibility with Redis entries written before v0.8.0.

If the reacting user has no Quest Board platform link, they receive a DM
prompting them to run /link.

Every other failure used to be logged server-side and swallowed (#409). The
reaction stays on the message either way, so a player whose vote never reached
the backend had every reason to believe it landed — and `auto_close_voting`
would later confirm a time from the votes that *did* arrive, with nothing to
say the tally was incomplete. Failures now tell the reacting player, so they
can retry while it still matters.
"""

import logging
import uuid

import discord
from discord.ext import commands

log = logging.getLogger(__name__)

# Must match _SLOT_EMOJIS in notifications.py.
_SLOT_EMOJIS = ["🇦", "🇧", "🇨", "🇩", "🇪"]
_EMOJI_TO_INDEX: dict[str, int] = {e: i for i, e in enumerate(_SLOT_EMOJIS)}

# Must match _ATTENDANCE_EMOJIS in notifications.py.
_ATTEND_YES = "✅"
_ATTEND_NO = "❌"

# Must match _FEEDBACK_EMOJIS in notifications.py.
_FEEDBACK_EMOJI_TO_RATING: dict[str, str] = {
    "👍": "accurate",
    "⚠️": "issues",
    "❌": "wrong",
}

# Every emoji this cog acts on. Used to tell "the mapping for a poll has
# expired" apart from "someone reacted to an unrelated bot message" (#409):
# the bot posts reminders and summaries too, and a 👍 on one of those must not
# produce a "your vote failed" DM. A slot emoji on a bot message we have no
# mapping for is a different matter — that was a poll.
_TRACKED_EMOJIS: frozenset[str] = frozenset(
    _SLOT_EMOJIS + [_ATTEND_YES, _ATTEND_NO] + list(_FEEDBACK_EMOJI_TO_RATING)
)

# Shown when the reaction is on a bot message whose mapping is gone — the
# 30-day Redis TTL expired, or the bot restarted while on its in-memory
# fallback. Distinct from a backend failure because the remedy is different:
# nothing will make this poll work again.
_LOST_MAPPING_MSG = (
    "Your reaction couldn't be matched to a poll in Quest Board, so **it wasn't "
    "recorded**.\n\nThis usually means the poll is old enough that Quest Board "
    "has stopped tracking it, or the bot restarted since it was posted. Ask "
    "your GM to re-post the poll, or vote in Quest Board directly."
)


# Shown to someone whose reaction cannot be counted because their Discord
# account is not linked. Named at module level so the channel fallback and the
# DM say exactly the same thing.
_LINK_PROMPT = (
    "Your reaction was noted, but your Discord account isn't linked to "
    "Quest Board yet, so your vote wasn't recorded.\n\n"
    "Run `/link` in the server to connect your accounts — it only takes "
    "a moment!"
)

# The channel copy is a private matter posted in public, so it goes away again.
_LINK_PROMPT_DELETE_AFTER = 120


class VotingCog(commands.Cog, name="Voting"):
    """Translates Discord emoji reactions into Quest Board availability votes."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _notifications_cog(self):
        """Return the NotificationsCog, or None if it is not loaded."""
        return self.bot.get_cog("Notifications")

    async def _handle_reaction(
        self,
        payload: discord.RawReactionActionEvent,
        reaction_added: bool,
    ) -> None:
        """Core logic shared by add and remove handlers.

        reaction_added=True when a reaction was added; False when removed.
        """
        # Ignore the bot's own seed reactions.
        if payload.user_id == self.bot.user.id:
            return

        notifications = self._notifications_cog()
        if notifications is None:
            log.warning("VotingCog: NotificationsCog not loaded, cannot resolve message mapping.")
            return

        mapping = await notifications.get_message_mapping(payload.message_id)
        if mapping is None:
            # Two very different situations reach here, and they used to share
            # one bare `return` (#409). A reaction on someone else's message,
            # or a casual 👍 on a reminder, is genuinely not ours. A *tracked*
            # emoji on a message this bot posted was a poll whose mapping is
            # gone — expired TTL, or a restart while on the in-memory
            # fallback — and that player's vote is being dropped in silence.
            #
            # message_author_id is only populated on reaction *add*; on remove
            # it is None, so an un-vote against a lost mapping stays silent.
            # Acceptable: removing a vote that was never recorded changes
            # nothing, and guessing would mean DMing people who reacted to
            # anything at all.
            if (
                payload.message_author_id == self.bot.user.id
                and str(payload.emoji) in _TRACKED_EMOJIS
            ):
                log.warning(
                    "Lost message mapping for message_id=%s (user=%s, emoji=%s) — "
                    "reaction not recorded.",
                    payload.message_id, payload.user_id, payload.emoji,
                )
                await self._notify_failure(payload, _LOST_MAPPING_MSG)
            return

        try:
            session_id_str: str = mapping["session_id"]
            map_type: str = mapping.get("type", "voting")
        except (KeyError, TypeError) as exc:
            log.warning(
                "Malformed message mapping for message_id=%s: %s", payload.message_id, exc
            )
            return

        try:
            session_uuid = uuid.UUID(session_id_str)
        except ValueError as exc:
            log.warning(
                "Invalid session UUID in mapping for message_id=%s: %s", payload.message_id, exc
            )
            return

        discord_user_id = str(payload.user_id)

        # Check platform link — required for both voting and attendance.
        try:
            link = await self.bot.api.get_platform_link("discord", discord_user_id)
        except Exception as exc:
            log.warning("Could not check platform link for user %s: %s", discord_user_id, exc)
            return

        if link is None:
            await self._prompt_link(payload)
            return

        if map_type == "attendance":
            await self._handle_attendance_reaction(
                payload, session_uuid, discord_user_id, reaction_added
            )
        elif map_type == "transcript_feedback":
            await self._handle_feedback_reaction(
                payload, session_uuid, discord_user_id, reaction_added
            )
        else:
            availability = "yes" if reaction_added else "no"
            await self._handle_vote_reaction(
                payload, session_uuid, discord_user_id, availability, mapping
            )

    async def _handle_attendance_reaction(
        self,
        payload: discord.RawReactionActionEvent,
        session_uuid: uuid.UUID,
        discord_user_id: str,
        reaction_added: bool,
    ) -> None:
        """Record an attendance RSVP when a user reacts to a session_confirmed embed."""
        emoji_str = str(payload.emoji)
        if emoji_str == _ATTEND_YES:
            attended = True
        elif emoji_str == _ATTEND_NO:
            attended = False
        else:
            return  # Ignore emojis other than ✅ / ❌

        try:
            await self.bot.api.put_attendance(
                session_id=session_uuid,
                discord_user_id=discord_user_id,
                attended=attended,
            )
            log.info(
                "Attendance recorded: user=%s session=%s attended=%s",
                discord_user_id, session_uuid, attended,
            )
        except Exception as exc:
            log.warning(
                "Failed to record attendance for user %s session %s: %s",
                discord_user_id, session_uuid, exc,
            )
            await self._notify_failure(
                payload,
                "Quest Board couldn't record your RSVP just now, so **it wasn't "
                "saved** — your reaction on the message doesn't reflect it.\n\n"
                "Try reacting again in a minute, or set it in Quest Board.",
            )

    async def _handle_vote_reaction(
        self,
        payload: discord.RawReactionActionEvent,
        session_uuid: uuid.UUID,
        discord_user_id: str,
        availability: str,
        mapping: dict,
    ) -> None:
        """Record a time-slot vote when a user reacts to a session_proposed embed."""
        emoji_str = str(payload.emoji)
        slot_index = _EMOJI_TO_INDEX.get(emoji_str)
        if slot_index is None:
            return  # Not one of our voting emojis — ignore.

        try:
            slot_order: list[str] = mapping["slot_order"]
        except (KeyError, TypeError) as exc:
            log.warning("Malformed slot_order in mapping for message_id=%s: %s",
                        payload.message_id, exc)
            return

        if slot_index >= len(slot_order):
            log.warning(
                "Reaction index %d out of range for session %s (slots=%d).",
                slot_index, session_uuid, len(slot_order),
            )
            return

        slot_id_str = slot_order[slot_index]
        try:
            slot_uuid = uuid.UUID(slot_id_str)
        except ValueError as exc:
            log.warning(
                "Invalid slot UUID in mapping for message_id=%s: %s", payload.message_id, exc
            )
            return

        try:
            await self.bot.api.put_vote(
                session_id=session_uuid,
                slot_id=slot_uuid,
                discord_user_id=discord_user_id,
                availability=availability,
            )
            log.info(
                "Vote recorded: user=%s session=%s slot=%s availability=%s",
                discord_user_id, session_uuid, slot_id_str, availability,
            )
        except Exception as exc:
            log.warning(
                "Failed to record vote for user %s session %s slot %s: %s",
                discord_user_id, session_uuid, slot_id_str, exc,
            )
            # The sharpest case: voting auto-closes on the tally that arrived,
            # so a vote lost here can decide the session time without anyone
            # knowing a vote was missing.
            await self._notify_failure(
                payload,
                "Quest Board couldn't record your vote just now, so **it wasn't "
                "counted** — your reaction on the poll doesn't reflect it.\n\n"
                "Try reacting again in a minute, or vote in Quest Board "
                "directly, before voting closes.",
            )

    async def _handle_feedback_reaction(
        self,
        payload: discord.RawReactionActionEvent,
        session_uuid: uuid.UUID,
        discord_user_id: str,
        reaction_added: bool,
    ) -> None:
        """Record or remove a transcript accuracy rating on a session_summarised embed."""
        emoji_str = str(payload.emoji)

        if reaction_added:
            rating = _FEEDBACK_EMOJI_TO_RATING.get(emoji_str)
            if rating is None:
                return  # Not one of our feedback emojis — ignore.
            try:
                await self.bot.api.put_transcript_feedback(
                    session_id=session_uuid,
                    discord_user_id=discord_user_id,
                    rating=rating,
                )
                log.info(
                    "Transcript feedback recorded: user=%s session=%s rating=%s",
                    discord_user_id, session_uuid, rating,
                )
            except Exception as exc:
                log.warning(
                    "Failed to record transcript feedback for user %s session %s: %s",
                    discord_user_id, session_uuid, exc,
                )
                await self._notify_failure(
                    payload,
                    "Quest Board couldn't record your feedback on that summary, "
                    "so **it wasn't saved**. Try reacting again in a minute.",
                )
        else:
            # Remove feedback regardless of which emoji was un-reacted.
            if emoji_str not in _FEEDBACK_EMOJI_TO_RATING:
                return
            try:
                await self.bot.api.delete_transcript_feedback(
                    session_id=session_uuid,
                    discord_user_id=discord_user_id,
                )
                log.info(
                    "Transcript feedback removed: user=%s session=%s",
                    discord_user_id, session_uuid,
                )
            except Exception as exc:
                log.warning(
                    "Failed to remove transcript feedback for user %s session %s: %s",
                    discord_user_id, session_uuid, exc,
                )
                await self._notify_failure(
                    payload,
                    "Quest Board couldn't withdraw your feedback on that summary, "
                    "so **it is still recorded**. Try again in a minute.",
                )

    async def _notify_failure(
        self, payload: discord.RawReactionActionEvent, message: str
    ) -> None:
        """Tell the reacting player their reaction did not register (#409).

        DM first: the failure is theirs, and a channel-wide notice on a shared
        poll would confuse everyone else. If DMs are closed there is no private
        channel to use, so fall back to an ❗ on the message — worse, but the
        alternative is the silence this exists to remove.
        """
        try:
            user = self.bot.get_user(payload.user_id) or await self.bot.fetch_user(
                payload.user_id
            )
            await user.send(message)
            return
        except discord.Forbidden:
            log.debug("Cannot DM user %s (DMs disabled); marking the message.",
                      payload.user_id)
        except Exception as exc:
            log.warning("Failed to DM user %s about a failed reaction: %s",
                        payload.user_id, exc)

        try:
            channel = self.bot.get_channel(payload.channel_id)
            if channel is None:
                return
            msg = await channel.fetch_message(payload.message_id)
            await msg.add_reaction("❗")
        except Exception as exc:
            # Nothing left to try. Logged so the silence is at least on record.
            log.warning(
                "Could not surface a failed reaction for user %s on message %s: %s",
                payload.user_id, payload.message_id, exc,
            )

    async def _prompt_link(self, payload: discord.RawReactionActionEvent) -> None:
        """Tell an unlinked user to run /link, in the channel if DMs are shut.

        This was `except discord.Forbidden: pass` (#392), so a player with DMs
        closed reacted to a poll, saw their reaction sit there, and was never
        told it had not counted — the exact silence #409 set out to remove,
        surviving in the one branch that fires before any vote is attempted.
        """
        user_id = payload.user_id
        try:
            user = self.bot.get_user(user_id) or await self.bot.fetch_user(user_id)
        except Exception as exc:
            log.warning("Could not resolve unlinked user %s: %s", user_id, exc)
            return

        try:
            await user.send(_LINK_PROMPT)
            return
        except discord.Forbidden:
            log.info("Cannot DM user %s (DMs closed); using the channel.", user_id)
        except Exception as exc:
            log.warning("Failed to DM unlinked user %s: %s", user_id, exc)

        try:
            channel = self.bot.get_channel(payload.channel_id)
            if channel is None:
                return
            await channel.send(
                f"{user.mention} {_LINK_PROMPT}",
                delete_after=_LINK_PROMPT_DELETE_AFTER,
            )
        except Exception as exc:
            log.warning(
                "Could not tell user %s their reaction was not counted: %s",
                user_id,
                exc,
            )

    # ── Event listeners ───────────────────────────────────────────────────────

    @commands.Cog.listener()
    async def on_raw_reaction_add(
        self, payload: discord.RawReactionActionEvent
    ) -> None:
        """Handle a reaction being added (vote yes / attendance confirmed)."""
        await self._handle_reaction(payload, reaction_added=True)

    @commands.Cog.listener()
    async def on_raw_reaction_remove(
        self, payload: discord.RawReactionActionEvent
    ) -> None:
        """Handle a reaction being removed (vote no / attendance withdrawn)."""
        await self._handle_reaction(payload, reaction_added=False)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(VotingCog(bot))
