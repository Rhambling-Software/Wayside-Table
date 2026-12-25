"""Voting cog — reaction add/remove → Wayside Table vote and attendance APIs.

Handles three types of reaction messages, distinguished by the "type" field in
the message mapping stored by NotificationsCog:

  "voting"              (session_proposed embeds)
    🇦–🇪 emojis map to time slots.
    Add → availability="yes", Remove → availability="no"
    Calls PUT /api/bot/sessions/{id}/timeslots/{slot_id}/vote

  "attendance"          (session_confirmed embeds)
    ✅ → attended=True, ❌ → attended=False, ❔ → a soft "maybe"
    Calls PUT /api/bot/sessions/{id}/attendance/{discord_user_id}
    All other emojis are ignored.

  "transcript_feedback" (draft summaries posted before D96; none are now)
    👍 → "accurate", ⚠️ → "issues", ❌ → "wrong"
    Add → PUT /api/bot/sessions/{id}/transcript-feedback
    Remove → DELETE /api/bot/sessions/{id}/transcript-feedback/{discord_user_id}
    All other emojis are ignored.

Old message mappings without a "type" key default to "voting" for
backwards-compatibility with Redis entries written before v0.8.0.

Every failure used to be logged server-side and swallowed (#409). The reaction
stays on the message either way, so a player whose vote never reached the
backend had every reason to believe it landed — and `auto_close_voting` would
later confirm a time from the votes that *did* arrive, with nothing to say the
tally was incomplete.

#409 answered that with a DM. #371 finishes the job and moves the answer into
the channel, for two reasons. Success needed acknowledging too — a recorded
vote and a lost one looked identical, and DMing on every successful reaction
would be unusable — and DMs are closed for a large share of users, which is the
lesson of #392: a channel the bot can already post in is the one place a reply
is guaranteed to arrive. Every acknowledgement is therefore a short message in
the same channel, mentioning the reacting user and deleting itself (15 s on
success, 30 s on failure) so a busy poll does not turn into a wall of receipts.
A DM is no longer used at all; if the channel message cannot be sent, the
fallback is still an ❗ on the message itself. That includes the "you need to
link your account" prompt, which #392 had just given a DM-first path with a
channel fallback: it takes the channel directly now, so this cog has one shape
for every answer it gives. Naming an unlinked account in public costs little
here — the vote reminder's "Not linked in Discord" field lists exactly these
people by name, in the same channel — and the note removes itself.

Reactions are not interactions, so there is no ephemeral reply available here —
that is why this is a real message with a delete timer rather than something
only the reacting player can see.
"""

import logging
import uuid

import discord
from discord.ext import commands

from questboard_bot.api_client import QuestBoardApiError, user_message_for

log = logging.getLogger(__name__)

# How long an acknowledgement stays in the channel. Success is a receipt and
# can go quickly; a failure asks the player to do something, so it gets longer.
_ACK_TTL_OK = 15
_ACK_TTL_FAIL = 30

# Must match _SLOT_EMOJIS in notifications.py.
_SLOT_EMOJIS = ["🇦", "🇧", "🇨", "🇩", "🇪"]
_EMOJI_TO_INDEX: dict[str, int] = {e: i for i, e in enumerate(_SLOT_EMOJIS)}

# Must match _ATTENDANCE_EMOJIS in notifications.py. ❔ (EX-023, D50) is a soft
# "maybe"; mutual exclusion between all three is enforced below.
_ATTEND_YES = "✅"
_ATTEND_NO = "❌"
_ATTEND_MAYBE = "❔"
_ATTENDANCE_EMOJIS = (_ATTEND_YES, _ATTEND_NO, _ATTEND_MAYBE)

# The accuracy check on a draft summary posted before D96. Nothing posts one now.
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
    _SLOT_EMOJIS + list(_ATTENDANCE_EMOJIS) + list(_FEEDBACK_EMOJI_TO_RATING)
)

# What each kind of post asks for. Anything else pressed on it is just an emoji.
_EMOJIS_BY_TYPE: dict[str, frozenset[str]] = {
    "attendance": frozenset(_ATTENDANCE_EMOJIS),
    "transcript_feedback": frozenset(_FEEDBACK_EMOJI_TO_RATING),
}

# Shown when the reaction is on a bot message whose mapping is gone — the
# 30-day Redis TTL expired, or the bot restarted while on its in-memory
# fallback. Distinct from a backend failure because the remedy is different:
# nothing will make this poll work again.
_LOST_MAPPING_MSG = (
    "Wayside Table couldn't match that reaction to a poll, so **it didn't record it**. The poll is probably old enough that Wayside Table has stopped tracking it, or the bot restarted after it posted the poll. Ask your GM to "
    "re-post it, or vote in Wayside Table directly."
)


# Shown to someone whose reaction cannot be counted because their Discord
# account is not linked. Wording from #392, which introduced it; it now goes
# straight to the channel rather than being tried as a DM first (#371).
_LINK_PROMPT = (
    "I saw your reaction, but your Discord account isn't linked to Wayside Table, so Wayside Table didn't record your vote.\n\n"
    "Run `/link` in the server to connect your accounts."
)

# Longer than an ordinary failure receipt: this one asks the reader to go and
# run a command, not just to react again. It still goes away.
_LINK_PROMPT_DELETE_AFTER = 120


def _refused(exc: Exception) -> bool:
    """Wayside Table answered, and the answer is no: trying again won't help."""
    return isinstance(exc, QuestBoardApiError) and exc.status_code in (403, 404, 409)


def _join_words(words: list[str]) -> str:
    """"A", "A and B", "A, B and C" — the drawn "and", never an Oxford comma."""
    if not words:
        return ""
    if len(words) == 1:
        return words[0]
    return f"{', '.join(words[:-1])} and {words[-1]}"


def _yes_slate(your_answers: dict, slot_order: list[str]) -> str:
    """"A and C work for you." from every slot the voter is currently down for.

    EX-024: after any vote change, the whole slate — not only the option that
    changed, since an earlier "yes" elsewhere still counts. Empty when nothing
    is a "yes" yet, so the caller adds nothing to the receipt rather than a
    sentence saying so.
    """
    letters = [
        chr(ord("A") + i)
        for i, slot_id in enumerate(slot_order)
        if your_answers.get(slot_id) == "yes"
    ]
    if not letters:
        return ""
    verb = "works" if len(letters) == 1 else "work"
    return f"{_join_words(letters)} {verb} for you."


class VotingCog(commands.Cog, name="Voting"):
    """Translates Discord emoji reactions into Wayside Table availability votes."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        # Reactions this cog is taking off itself, as (message, user, emoji).
        # Discord reports them like a player's own removal (#1616).
        self._taking_off: set[tuple[int, int, str]] = set()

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
            if str(payload.emoji) in _TRACKED_EMOJIS:
                # Logged for *any* tracked emoji, not only ones on our own
                # messages (#371). When mappings have fallen back to memory,
                # every poll in the channel drops every reaction, and the log is
                # the only place that shape is visible — one line per drop is
                # what makes "the polls look alive and are dead" diagnosable.
                log.warning(
                    "Lost message mapping for message_id=%s (user=%s, emoji=%s) — "
                    "reaction NOT recorded.",
                    payload.message_id, payload.user_id, payload.emoji,
                )
            if (
                payload.message_author_id == self.bot.user.id
                and str(payload.emoji) in _TRACKED_EMOJIS
            ):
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
            # The reaction stays on the post either way, so silence reads as
            # "recorded" (#1615). Only for an emoji this post asks for.
            if str(payload.emoji) in _EMOJIS_BY_TYPE.get(map_type, _EMOJI_TO_INDEX):
                await self._notify_failure(
                    payload,
                    "Wayside Table couldn't record that. Try again in a minute, or answer in Wayside Table.",
                )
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
        """Record an attendance RSVP when a user reacts to a session_confirmed embed.

        ✅/❌ are "coming" and "can't make it". ❔ (EX-023, D50) is a soft "maybe": it
        carries ``rsvp`` instead of ``attended``, so it says nothing about
        whether the player will actually turn up.
        """
        emoji_str = str(payload.emoji)
        if emoji_str == _ATTEND_YES:
            attended, rsvp = True, None
        elif emoji_str == _ATTEND_NO:
            attended, rsvp = False, None
        elif emoji_str == _ATTEND_MAYBE:
            attended, rsvp = None, "maybe"
        else:
            return  # Ignore emojis other than ✅ / ❌ / ❔

        if not reaction_added:
            await self._withdraw_attendance(
                payload, session_uuid, discord_user_id, rsvp or ("yes" if attended else "no")
            )
            return

        try:
            await self.bot.api.put_attendance(
                session_id=session_uuid,
                discord_user_id=discord_user_id,
                attended=attended,
                rsvp=rsvp,
            )
        except Exception as exc:
            log.warning(
                "Failed to record attendance for user %s session %s: %s",
                discord_user_id, session_uuid, exc,
            )
            if _refused(exc):
                await self._turn_down(payload, exc)
                return
            await self._notify_failure(
                payload,
                "Wayside Table couldn't record your RSVP. Try again in a minute, or set it in Wayside Table.",
            )
            return

        log.info(
            "Attendance recorded: user=%s session=%s attended=%s rsvp=%s",
            discord_user_id, session_uuid, attended, rsvp,
        )
        # Mutual exclusion (EX-023): only one of ✅ ❌ ❔ stands for a player.
        # Best-effort — Manage Messages may not be granted, in which case the
        # RSVP just recorded is still correct and only the extra reaction is
        # left sitting there.
        await self._clear_other_attendance_reactions(payload, emoji_str)

        if emoji_str == _ATTEND_MAYBE:
            await self._ack_success(payload, "noted: you **might** make it.")
        else:
            await self._ack_success(
                payload,
                "you're marked as **coming**." if attended
                else "noted: you **can't make it**.",
            )

    async def _withdraw_attendance(
        self,
        payload: discord.RawReactionActionEvent,
        session_uuid: uuid.UUID,
        discord_user_id: str,
        answer: str,
    ) -> None:
        """Take back an RSVP when its own reaction is removed (#1615).

        Discord reports the reactions the bot clears after a changed answer the
        same way as one the player took off, so the answer is named and Wayside
        Table clears it only if it is still the one standing. The bot's own
        clean-up then changes nothing and says nothing.
        """
        try:
            result = await self.bot.api.withdraw_attendance(
                session_id=session_uuid,
                discord_user_id=discord_user_id,
                answer=answer,
            )
        except Exception as exc:
            log.warning(
                "Failed to withdraw RSVP for user %s session %s: %s",
                discord_user_id, session_uuid, exc,
            )
            await self._notify_failure(
                payload,
                "Wayside Table couldn't take back your RSVP. Try again in a minute, or change it in Wayside Table.",
            )
            return
        if result.get("withdrawn"):
            log.info(
                "RSVP withdrawn: user=%s session=%s", discord_user_id, session_uuid
            )
            await self._ack_success(payload, "your RSVP is taken back.")

    async def _clear_other_attendance_reactions(
        self, payload: discord.RawReactionActionEvent, kept_emoji: str
    ) -> None:
        """Remove the reacting user's other ✅/❌/❔ reactions (EX-023).

        A player is one of "in", "out" or "might" at a time; leaving the old
        one sitting there once a new one is recorded would show two different
        answers on the same message. Needs Manage Messages; best-effort like
        ``_remove_reaction``, and for the same reason — the RSVP just recorded
        is correct either way, so a missing permission is not worth failing
        the reaction over.
        """
        try:
            channel = self.bot.get_channel(payload.channel_id)
            if channel is None:
                return
            message = await channel.fetch_message(payload.message_id)
            user = self.bot.get_user(payload.user_id) or await self.bot.fetch_user(
                payload.user_id
            )
            for emoji in _ATTENDANCE_EMOJIS:
                if emoji == kept_emoji:
                    continue
                try:
                    await message.remove_reaction(emoji, user)
                except (discord.NotFound, discord.HTTPException):
                    pass
        except Exception as exc:
            log.debug(
                "Could not clear other attendance reactions for user %s on "
                "message %s: %s",
                payload.user_id, payload.message_id, exc,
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
        if not slot_id_str:
            return  # A removed time's letter: it asks nothing any more (#1615).
        try:
            slot_uuid = uuid.UUID(slot_id_str)
        except ValueError as exc:
            log.warning(
                "Invalid slot UUID in mapping for message_id=%s: %s", payload.message_id, exc
            )
            return

        option = f"Option {chr(ord('A') + slot_index)} {emoji_str}"

        try:
            result = await self.bot.api.put_vote(
                session_id=session_uuid,
                slot_id=slot_uuid,
                discord_user_id=discord_user_id,
                availability=availability,
            )
        except Exception as exc:
            if _refused(exc):
                # Not a retry case: the poll is closed (#371), or this person
                # is not in the campaign (#1616).
                log.info(
                    "Vote refused for user %s session %s: %s",
                    discord_user_id, session_uuid, exc,
                )
                await self._turn_down(
                    payload, exc, reaction_added=availability == "yes"
                )
                return
            log.warning(
                "Failed to record vote for user %s session %s slot %s: %s",
                discord_user_id, session_uuid, slot_id_str, exc,
            )
            # The sharpest case: voting auto-closes on the tally that arrived,
            # so a vote lost here can decide the session time without anyone
            # knowing a vote was missing.
            await self._notify_failure(
                payload,
                f"Wayside Table couldn't record your vote for **{option}**. Try reacting again in a minute, or vote in Wayside Table before voting closes.",
            )
            return

        log.info(
            "Vote recorded: user=%s session=%s slot=%s availability=%s",
            discord_user_id, session_uuid, slot_id_str, availability,
        )
        # Both directions get a receipt, and each says which way it went —
        # removing a reaction records a *no*, not a withdrawal, and that has
        # never been visible to the person doing it.
        text = (
            f"your **yes** for **{option}** is recorded." if availability == "yes"
            else f"**{option}** is recorded as a **no** for you."
        )
        # The voter's full current slate (EX-024), not only the one option
        # that just changed — an earlier "yes" elsewhere still stands, and
        # this is the only place that says so. Additive: an older backend's
        # reply carries no ``your_answers`` and this simply adds nothing.
        your_answers = result.get("your_answers") if isinstance(result, dict) else None
        if your_answers:
            slate = _yes_slate(your_answers, slot_order)
            if slate:
                text += f" {slate}"
        await self._ack_success(payload, text)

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
                if _refused(exc):
                    await self._turn_down(payload, exc)
                    return
                await self._notify_failure(
                    payload,
                    "Wayside Table couldn't record your feedback on that summary. Try reacting again in a minute.",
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
                    "Wayside Table couldn't withdraw your feedback on that summary, so **it's still recorded**. Try again in a minute.",
                )

    async def _ack(
        self,
        payload: discord.RawReactionActionEvent,
        text: str,
        *,
        delete_after: int,
    ) -> None:
        """Answer a reaction in the channel it came from (#371).

        A reaction is not an interaction, so there is no ephemeral reply to give
        and nothing arrives on its own. This is a real message that mentions the
        reacting player and deletes itself, which is the closest thing available
        to "only you needed to see this" without relying on DMs being open.
        """
        try:
            channel = self.bot.get_channel(payload.channel_id)
            if channel is None:
                channel = await self.bot.fetch_channel(payload.channel_id)
            await channel.send(f"<@{payload.user_id}> {text}", delete_after=delete_after)
        except Exception as exc:
            log.warning(
                "Could not acknowledge a reaction from user %s in channel %s: %s",
                payload.user_id, payload.channel_id, exc,
            )
            raise

    async def _ack_success(
        self, payload: discord.RawReactionActionEvent, text: str
    ) -> None:
        """Confirm a reaction that *was* recorded.

        Swallows its own failure on purpose: the vote is already in Wayside Table
        by the time this runs, and turning a missing receipt into an exception
        would make a working vote look broken. ``_ack`` has already logged it.
        """
        try:
            await self._ack(payload, f"✅ {text}", delete_after=_ACK_TTL_OK)
        except Exception:
            pass

    async def _notify_failure(
        self,
        payload: discord.RawReactionActionEvent,
        message: str,
        *,
        delete_after: int = _ACK_TTL_FAIL,
    ) -> None:
        """Tell the reacting player their reaction did not register.

        #409 answered in a DM. That reached the people whose DMs are open and
        silently reached nobody else, which is the failure mode #392 is about —
        and it could never acknowledge a *success*, because a DM per vote is
        unusable. So the answer moved into the channel (#371), where the bot is
        already known to be able to post, and where the success and failure
        messages can have the same shape.

        If even that cannot be sent, fall back to an ❗ on the message: worse,
        but the alternative is the silence this exists to remove.
        """
        try:
            await self._ack(payload, f"❌ {message}", delete_after=delete_after)
            return
        except Exception:
            pass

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

    async def _turn_down(
        self,
        payload: discord.RawReactionActionEvent,
        exc: Exception,
        *,
        reaction_added: bool = True,
    ) -> None:
        """Wayside Table said no: take the reaction off and say why, in its words.

        ``user_message_for``, not ``str(exc)``: the exception's own text is
        "HTTP 409 from Wayside Table: …", and only the backend's ``detail`` is
        written for a player to read (#373).
        """
        if reaction_added:
            await self._remove_reaction(payload)
        await self._notify_failure(payload, user_message_for(exc))

    async def _remove_reaction(
        self, payload: discord.RawReactionActionEvent
    ) -> None:
        """Take a reaction Wayside Table turned down back off the post (#371).

        Leaving it there is the whole problem in miniature: the reaction is the
        only visible record of the vote, so one sitting under a rejected vote
        says it counted. Best-effort — Manage Messages may not be granted, in
        which case the ❌ message is the only correction available.
        """
        key = (payload.message_id, payload.user_id, str(payload.emoji))
        try:
            channel = self.bot.get_channel(payload.channel_id)
            if channel is None:
                return
            message = await channel.fetch_message(payload.message_id)
            user = self.bot.get_user(payload.user_id) or await self.bot.fetch_user(
                payload.user_id
            )
            # Before the call: Discord may report the removal before it returns.
            self._taking_off.add(key)
            await message.remove_reaction(payload.emoji, user)
        except Exception as exc:
            self._taking_off.discard(key)
            log.debug(
                "Could not remove user %s's reaction from message %s: %s",
                payload.user_id, payload.message_id, exc,
            )

    async def _prompt_link(self, payload: discord.RawReactionActionEvent) -> None:
        """Tell an unlinked user their reaction did nothing, and why.

        This branch fires *before* any vote is attempted, and it used to be
        `except discord.Forbidden: pass` (#392) — so a player with DMs closed
        reacted to a poll, watched their reaction sit there, and was never told
        it had not counted.

        #392 fixed that with a DM and a channel fallback. It goes straight to
        the channel now (#371), for the same reason as every other
        acknowledgement in this cog: one shape for all of them, and a DM to
        someone with DMs closed is a message nobody reads. Naming an unlinked
        account in public costs little — the vote reminder's "Not linked in
        Discord" field already lists exactly these people by name, in the same
        channel — and the note removes itself.

        Its timer is longer than an ordinary failure's: this one asks the reader
        to go and run a command, not just to react again.
        """
        await self._notify_failure(
            payload, _LINK_PROMPT, delete_after=_LINK_PROMPT_DELETE_AFTER
        )

    # ── Event listeners ───────────────────────────────────────────────────────

    @commands.Cog.listener()
    async def on_raw_reaction_add(
        self, payload: discord.RawReactionActionEvent
    ) -> None:
        """Handle a reaction being added (vote yes / attendance confirmed)."""
        self._taking_off.discard(
            (payload.message_id, payload.user_id, str(payload.emoji))
        )
        await self._handle_reaction(payload, reaction_added=True)

    @commands.Cog.listener()
    async def on_raw_reaction_remove(
        self, payload: discord.RawReactionActionEvent
    ) -> None:
        """Handle a reaction being removed (vote no / attendance withdrawn)."""
        key = (payload.message_id, payload.user_id, str(payload.emoji))
        if key in self._taking_off:
            # The bot's own doing, not the player changing their mind.
            self._taking_off.discard(key)
            return
        await self._handle_reaction(payload, reaction_added=False)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(VotingCog(bot))
