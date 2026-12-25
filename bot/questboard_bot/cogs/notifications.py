"""Notifications cog — receives POST /notify events from Quest Board.

The aiohttp /notify endpoint in main.py validates the X-Bot-Key header and
dispatches on_bot_notify with the parsed payload dict. This cog handles that
event, formats a rich Discord embed, and posts it to the campaign's channel.

For session_proposed events, seed emoji reactions (🇦–🇪) are added immediately
after posting, and the message_id → session mapping is stored in Redis (with an
in-memory dict as fallback) so the voting cog can resolve reactions back to
time slots without a round-trip to Quest Board.

Payload shape from Quest Board (all events):
    {
        "event_id": "<UUID>",   # stamped by the backend; used for idempotency
        "event_type": "session_proposed" | "session_confirmed"
                     | "session_reminder" | "session_vote_reminder"
                     | "rsvp_nudge"
                     | "session_cancelled" | "vote_update",
        "session_id": "<UUID>",
        "campaign_id": "<UUID>",
        "guild_id": "<snowflake string>",
        "channel_id": "<snowflake string>",
        "extra": { ... event-specific fields ... }
    }

Events reach this cog two ways: the durable Redis stream (see
services/redis_bus.py) and the HTTP /notify fast path. Both dispatch
on_bot_notify, which deduplicates on event_id so an event delivered by both
routes (or redelivered after a crash) posts to Discord at most once.

A call to Discord or Quest Board that fails for a moment is tried again for
about 40 seconds (``utils/retry.py``, #1617). The retry is per call, so a
handler never runs twice and nothing already posted is posted again. What still
fails after that is recorded against the campaign like a bad channel, and the
event is done: the stream does not bring it back.

When the configured channel cannot be reached, the outcome is *recorded*, not
just logged (#369). A wrong `notification_channel_id` — a typo, a deleted
channel, one the bot cannot see or cannot post in — used to swallow every
notification that campaign would ever send, for ever, with nothing visible
anywhere: the stream consumer acked the entry as delivered and the only trace
was a warning in the bot's log. `_resolve_channel` now returns *why* it failed,
and `_report_delivery` posts that to `POST /api/bot/campaigns/{id}/delivery-status`
before the caller acks, so the campaign page can say so. The first successful
post after a failure clears it again.

Every session-scoped event also carries `session_url` in `extra` (#391) — the
absolute URL of that session's page in Quest Board, which each template renders
as an "Open in Quest Board" link. The backend omits the key when the instance
has no APP_URL configured rather than sending one that goes nowhere, so every
template must render without it.

Every post is built by ``questboard_bot.faces`` in the one shape (lane 10,
EXT-2): a tone, a title with the kind first and the session by number, the
facts as fields, one link. Since lane 10 every session event may also carry,
additively — an older backend omits them and every face renders without:
``number`` (the session's number in its campaign, D86) and ``voice_channel_id``
(the campaign's voice channel, for "Where", D159).

extra fields by event_type:
    session_proposed    — slot_ids: list[str], title: str, campaign_name: str,
                          closes_at: ISO-8601 str (optional; when the vote
                          auto-closes, if the campaign closes votes itself)
    session_slate_changed — title: str, campaign_name: str. The GM added or
                          removed one time slot on an *open* vote (#371); the
                          existing poll message is rebuilt in place from the
                          current slate rather than re-posted, so the votes
                          already cast on it survive. No slot_ids: the current
                          slate is read from the API, and the previous mapping
                          supplies the order the surviving letters keep.
                          Optional change: "added" | "removed", added_slot_id,
                          added_by — an added time is also posted on its own
                          (EX-020).
    session_confirmed   — confirmed_time: ISO-8601 str, title: str, campaign_name: str
    session_reminder    — confirmed_time: ISO-8601 str, hours_until: float,
                          title: str, campaign_name: str,
                          rsvp: {yes: [names], maybe: [names], no: [names]}
                          (optional, "Who's in"),
                          recap_excerpt: str (optional, final reminder only),
                          open_threads: list[str] (optional, final reminder only)
    session_vote_reminder — title, campaign_name, discord_user_ids,
                          unlinked_names, nonresponder_count
    rsvp_nudge          — confirmed_time: ISO-8601 str, discord_user_ids,
                          unanswered_count, unlinked_count (D302, D303: who
                          has not answered "Are you in?"; the post gets the
                          confirmed post's RSVP reactions; no title or name is
                          read; unlinked_count is how many unanswered players
                          could not be pinged, a non-negative int, never
                          names, optional)
    session_cancelled   — title: str, campaign_name: str, reason: str | None,
                          cancelled_by: str (optional), confirmed_time (optional)
    session_completed   — title: str, campaign_name: str,
                          attended: list[str], absent: list[str] (no longer
                          shown), duration_s: int (optional, the recording's
                          length), stars_wishes: {url, closes_at, gm_name}
                          (optional, #1255: Home is asking the players for one
                          star and one wish; absent when it asks nobody)
    session_at_risk     — title: str, campaign_name: str,
                          confirmed_time: ISO-8601 str, likely_attendance: int,
                          quorum: int
    session_summarised      — retired (D96): dropped, never posted. Kept only so
                              an event queued before the upgrade is not "unknown".
    session_summary_approved — title: str, campaign_name: str, summary: str,
                               summary_discord_message_id: str | None,
                               top_quote: {speaker, text, is_best?} | None,
                               approved_by: str (optional)
    vote_update             — (no extra fields required; bot fetches from API)
    shelf_reveal            — title: str, campaign_name: str, player_text: str
                              (the card's player-safe layer only — the GM-only
                              side of a shelf card never leaves Quest Board),
                              reveal_id: str (optional; echoed back on
                              `POST /api/bot/reveals/{id}/message` once posted)
    reveal_taken_back        — messages: list of {channel_id, message_id}
                              (#896), plus message_id: str when there was a
                              channel post (top-level channel_id is that
                              post's own channel, not necessarily the
                              campaign's current one; empty when the reveal
                              was DMs only). O10/D157: the GM took a shelf
                              card or a handout back down in Quest Board;
                              this deletes every post or DM it made — a
                              channel post is one entry, a chosen audience's
                              DMs one per person. With ``messages`` it is
                              exempt from the channel check (a DM has no
                              guild channel); a payload without it (lane
                              10's original shape) deletes the one post.
                              Best-effort, silent on a message already gone.
                              No embed, nothing rendered.
    handout_shown           — title: str, file_id: str | None, url: str
                              (optional), reveal_id: str (optional; echoed
                              back on `POST /api/bot/reveals/{id}/message`
                              for a channel post, or `.../dm-message` once
                              per DM — how "take back" later knows what to
                              delete, #896). ``to`` decides the shape: a
                              plain channel post when it names none of these
                              three (channel_id is set, as for every other
                              channel event), or a DM to each id in a list of
                              Discord user ids (channel_id empty, exempt from
                              the channel check like notification_dm). The
                              file is fetched from `GET /api/bot/files/{file_id}`;
                              a missing or over-cap file is announced without
                              an attachment rather than failing the event
                              (lane 8 PR 5, #734, §3.8, D61).
    audio_deletion_pending  — title, campaign_name, deletion_at: ISO-8601 str,
                              processing_failed: bool
    test                    — sent_by: str, campaign_name: str (both optional)
    notification_dm         — discord_user_id: str, kind: str, line: str,
                              url: str, campaign_name: str, when: ISO-8601 str
                              (optional, session news only), number: int
                              (optional). A DM to one person, not a channel
                              post (#736): exempt from the channel check, and
                              the outcome is reported per person to
                              `POST /api/bot/users/discord/{id}/dm-status`.
                              Sent only to a bot whose `/identity` lists "dm".
"""

import asyncio
import json
import logging
import time
import uuid
from collections.abc import Callable
from typing import Literal, NamedTuple

import aiohttp
import discord
import httpx
from discord.ext import commands

from questboard_bot import faces
from questboard_bot.utils.retry import again, is_transient

log = logging.getLogger(__name__)

# ── Constants ─────────────────────────────────────────────────────────────────

# Regional indicator letters A–E, one per time slot.
_SLOT_EMOJIS = ["🇦", "🇧", "🇨", "🇩", "🇪"]

# Attendance RSVP reactions seeded on session_confirmed embeds. ❔ (EX-023,
# D50) is a soft "maybe": VotingCog enforces mutual exclusion between all
# three, so only one ever stands for a given player.
_ATTENDANCE_EMOJIS = ["✅", "❌", "❔"]

# The posts players answer by reacting. Their handlers return why the reactions
# could not be added, or None.
_REACTION_EVENTS = frozenset(
    {"session_proposed", "session_slate_changed", "session_confirmed"}
)

# What the reactions on a poll mean (#371) is written on the poll itself, in its
# footer (``faces.POLL_FOOTER``): adding a slot's letter records "yes" for that
# time and *removing* it records "no" — not "withdraw", which is what everyone
# assumes and is a materially different vote once auto-close totals things up.
#
# There is deliberately no third reaction for "maybe", though the API supports
# it. It would mean a second emoji per slot: ten seeded reactions on a
# five-option poll, ten to clear on a rebuild, mutual exclusion to enforce
# between each pair, and five extra seconds of rate-limited seeding on every
# post — a lot of moving parts for the least decisive of the three answers.
# Saying where "maybe" lives costs a few words instead.

_MSG_MAP_PREFIX = "qb_msg:"
_MSG_MAP_TTL = 30 * 24 * 3600  # 30 days — long enough to cover any voting window

# The reverse of the message map: session_id → the poll message posted for it.
# Needed since #371, because two things now start from a session and have to
# find its poll — confirming a session (which relabels the poll so it stops
# inviting reactions) and a GM editing the slate (which rebuilds it).
_POLL_PTR_PREFIX = "qb_poll:"

# Idempotency store for backend event_ids. The bot receives each event over the
# durable Redis stream and may *also* receive it over the HTTP /notify fast path
# (or as a post-crash stream redelivery). Recording each handled event_id for a
# short window lets duplicates be skipped without a second Discord post.
_HANDLED_PREFIX = "qb:bot:handled:"
_HANDLED_TTL = 3600  # 1 hour — covers reconnects and the HTTP/stream race
_HANDLED_MEM_MAX = 2048  # cap the in-memory fallback set

# Every post's colour, title and link now come from one place: faces.py (lane
# 10, EXT-2). The per-handler colours that lived here are gone with it.

# Transcript accuracy reactions, seeded on the pre-D96 draft summary post.
# Nothing seeds them since D96 (the check lives in Quest Board); the voting cog
# still reads them on drafts posted before the upgrade.
_FEEDBACK_EMOJIS = ["👍", "⚠️", "❌"]


# ── Delivery failure vocabulary (#369) ────────────────────────────────────────
#
# A wrong notification channel ID silently ate every notification a campaign
# would ever send. The reason is knowable at the point of failure and useless
# there — it belongs in front of the GM who typed the ID. These sentences are
# what the campaign page shows, so each names the fix rather than the fault.


class ChannelFailure(NamedTuple):
    """Why a configured channel could not be reached, in codes and in English."""

    reason: str
    message: str


CHANNEL_FAILURE_MESSAGES: dict[str, str] = {
    "invalid_id": (
        "That isn't a Discord channel ID: it must be digits only. Turn on "
        "Developer Mode in Discord, then right-click the channel and choose "
        "Copy Channel ID."
    ),
    "not_found": (
        "Discord has no channel with that ID. Someone may have deleted it, the ID may be a typo, or the bot may not be in that server."
    ),
    "forbidden": (
        "The bot isn't allowed to see that channel. Give its role View Channel "
        "permission, or pick a channel it can already see."
    ),
    "not_text": (
        "That ID isn't a text channel. It's probably a voice channel or a category. The bot posts notifications only to text channels."
    ),
    "cannot_send": (
        "The bot can see that channel but can't post in it. Give its role Send "
        "Messages and Embed Links permission there."
    ),
    "cannot_react": (
        "The bot can post in that channel but can't add reactions, so players "
        "have nothing to press. Give its role Add Reactions permission there. "
        "Until then, players can add the reactions themselves or answer in "
        "Quest Board."
    ),
    "unknown": "Discord refused the request for that channel.",
    "not_posted": (
        "Quest Board couldn't post its last message to this channel, because "
        "Discord or Quest Board didn't answer. The next message that gets "
        "through clears this warning."
    ),
    "not_deleted": (
        "Quest Board couldn't delete a post you took back, because Discord "
        "didn't answer. If it's still there, delete it in Discord."
    ),
}


async def _post(target, *, make_file=None, **kwargs) -> discord.Message:
    """Send one post to a channel or a person, trying again if Discord stumbles.

    The nonce is the same for every try, so a try that did land although its
    answer was lost is not posted twice: Discord returns the first message.
    ``make_file`` builds the attachment afresh for each try, because discord.py
    closes a file once it has been sent.
    """
    nonce = uuid.uuid4().hex[:25]

    async def send() -> discord.Message:
        if make_file is not None:
            return await target.send(nonce=nonce, file=make_file(), **kwargs)
        return await target.send(nonce=nonce, **kwargs)

    return await again(send, what="send a post")


#: What a call can end in once :func:`again` has given up on it.
_CALL_ERRORS = (
    discord.DiscordException,
    httpx.HTTPError,
    aiohttp.ClientError,
    asyncio.TimeoutError,
    OSError,
)


async def _delete_message(channel, message_id: int, *, delays=None) -> None:
    """Delete one of the bot's messages, trying again if Discord stumbles."""

    async def delete() -> None:
        message = await channel.fetch_message(message_id)
        await message.delete()

    await again(delete, what="delete a message", delays=delays)


# ── Cog ───────────────────────────────────────────────────────────────────────


class NotificationsCog(commands.Cog, name="Notifications"):
    """Posts rich Discord embeds for Quest Board session events.

    Also exposes get_message_mapping() for the voting cog to resolve
    reaction events back to session IDs and time slot IDs.
    """

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        # In-memory fallback when Redis is not configured or unavailable.
        self._message_map: dict[int, dict] = {}
        # session_id → {message_id, channel_id} for that session's poll message.
        self._poll_pointers: dict[str, dict] = {}
        # Whether the "mappings are process-local now" warning has been said.
        self._memory_fallback_warned = False
        # event_id → monotonic expiry, used when Redis is unavailable.
        self._handled_events: dict[str, float] = {}
        # event_ids being handled now: a second copy that arrives while the
        # first is still retrying must not post as well.
        self._in_flight: set[str] = set()
        self._redis = None  # lazily initialised on first use
        # campaign_id → the delivery state last successfully reported to Quest
        # Board (#369). Purely a write-suppressor for the happy path: it starts
        # empty every process, so the first success after a restart still
        # reports "ok" and clears a banner an earlier process raised.
        self._delivery_reported: dict[str, str] = {}
        # Campaigns whose last poll or confirmation went out without reactions.
        self._cannot_react: set[str] = set()
        # discord_user_id → the DM outcome last reported (#736). The same
        # write-suppressor, per person.
        self._dm_reported: dict[str, str] = {}

    # ── Redis helpers ──────────────────────────────────────────────────────────

    def _engage_memory_fallback(self, why: str) -> None:
        """Say — once, loudly — that reaction mappings are now process-local (#371).

        The fallback is not a graceful degradation, it just looks like one. Every
        mapping written to it dies with the process, so after a restart the polls
        in the channel still show their reactions and every reaction on them
        resolves to nothing and is dropped. The channel looks alive and is dead.
        That warrants a warning at the moment it starts, not silence and a
        mystery a week later.
        """
        if self._memory_fallback_warned:
            return
        self._memory_fallback_warned = True
        log.warning(
            "Reaction mappings are being kept in memory rather than Redis (%s). "
            "They will be LOST on restart: existing polls and RSVP messages will "
            "keep their reactions but stop recording votes. Configure REDIS_URL "
            "to make them durable.",
            why,
        )

    async def _get_redis(self):
        """Return a connected Redis client, or None if unavailable."""
        if self._redis is not None:
            return self._redis
        redis_url = self.bot.settings.redis_url
        if not redis_url:
            self._engage_memory_fallback("no REDIS_URL is configured")
            return None
        try:
            import redis.asyncio as aioredis
            r = aioredis.from_url(redis_url, decode_responses=True)
            await r.ping()
            self._redis = r
            log.info("Notifications cog connected to Redis for message mapping.")
            return r
        except Exception as exc:
            self._engage_memory_fallback(f"Redis is unreachable: {exc}")
            return None

    async def _store_message_map(
        self,
        message_id: int,
        session_id: str,
        slot_order: list[str],
        map_type: str = "voting",
        channel_id: int | None = None,
    ) -> None:
        """Persist message_id → {session_id, slot_order, type, channel_id} mapping.

        map_type is "voting" for session_proposed messages and "attendance"
        for session_confirmed messages.  The voting cog reads this field to
        decide how to handle reactions on each message.

        ``channel_id`` is stored so a voting message can be found again from its
        session, which is what lets the poll be relabelled when the vote closes
        and rebuilt when the GM edits the slate (#371).
        """
        payload = json.dumps(
            {
                "session_id": session_id,
                "slot_order": slot_order,
                "type": map_type,
                "channel_id": channel_id,
            }
        )
        r = await self._get_redis()
        if r:
            try:
                await r.setex(f"{_MSG_MAP_PREFIX}{message_id}", _MSG_MAP_TTL, payload)
            except Exception as exc:
                log.warning("Redis write failed, storing in memory instead: %s", exc)
                self._message_map[message_id] = json.loads(payload)
        else:
            self._message_map[message_id] = json.loads(payload)

        if map_type == "voting":
            await self._store_poll_pointer(session_id, message_id, channel_id)

    async def _store_poll_pointer(
        self, session_id: str, message_id: int, channel_id: int | None
    ) -> None:
        """Remember which message *is* the poll for a session (#371).

        The message→session map is one-directional, which was fine while nothing
        ever went back the other way. Confirming a session now relabels its poll,
        and editing the slate rebuilds it, and both start from a session id.
        """
        payload = json.dumps({"message_id": message_id, "channel_id": channel_id})
        r = await self._get_redis()
        if r:
            try:
                await r.setex(f"{_POLL_PTR_PREFIX}{session_id}", _MSG_MAP_TTL, payload)
                return
            except Exception as exc:
                log.warning("Redis write failed for poll pointer: %s", exc)
        self._poll_pointers[session_id] = json.loads(payload)

    async def get_poll_pointer(self, session_id: str) -> dict | None:
        """Return {message_id, channel_id} for a session's poll, or None."""
        r = await self._get_redis()
        if r:
            try:
                raw = await r.get(f"{_POLL_PTR_PREFIX}{session_id}")
                if raw:
                    return json.loads(raw)
            except Exception as exc:
                log.warning("Redis read failed for poll pointer: %s", exc)
        return self._poll_pointers.get(session_id)

    async def get_message_mapping(self, message_id: int) -> dict | None:
        """Return {session_id, slot_order} for a message_id, or None if unknown.

        Called by the voting cog on every reaction event.
        """
        r = await self._get_redis()
        if r:
            try:
                raw = await r.get(f"{_MSG_MAP_PREFIX}{message_id}")
                if raw:
                    return json.loads(raw)
            except Exception as exc:
                log.warning("Redis read failed, checking in-memory fallback: %s", exc)
        return self._message_map.get(message_id)

    # ── Idempotency ────────────────────────────────────────────────────────────

    async def _already_handled(self, event_id: str) -> bool:
        """Return True if *event_id* was handled recently (so skip it)."""
        r = await self._get_redis()
        if r:
            try:
                return bool(await r.exists(f"{_HANDLED_PREFIX}{event_id}"))
            except Exception as exc:
                log.warning(
                    "Redis idempotency check failed, using in-memory set: %s", exc
                )
        now = time.monotonic()
        expiry = self._handled_events.get(event_id)
        if expiry is None:
            return False
        if expiry < now:
            self._handled_events.pop(event_id, None)
            return False
        return True

    async def _mark_handled(self, event_id: str) -> None:
        """Record *event_id* as handled with a short TTL.

        Marked *before* the stream consumer XACKs the entry (mark-before-ack):
        a crash in that window redelivers the entry, and this record makes the
        redelivery a no-op instead of a duplicate Discord post.
        """
        r = await self._get_redis()
        if r:
            try:
                await r.set(f"{_HANDLED_PREFIX}{event_id}", "1", ex=_HANDLED_TTL)
                return
            except Exception as exc:
                log.warning(
                    "Redis idempotency mark failed, using in-memory set: %s", exc
                )
        now = time.monotonic()
        if len(self._handled_events) >= _HANDLED_MEM_MAX:
            # Drop expired entries; if still full, this is a best-effort cap.
            self._handled_events = {
                k: v for k, v in self._handled_events.items() if v > now
            }
        self._handled_events[event_id] = now + _HANDLED_TTL

    # ── Main dispatcher ────────────────────────────────────────────────────────

    @commands.Cog.listener()
    async def on_bot_notify(self, payload: dict) -> None:
        """Route an incoming notify payload to the appropriate embed handler.

        Deduplicated by ``event_id``: the same event may arrive over the durable
        Redis stream and the HTTP ``/notify`` fast path, or be redelivered after
        a crash. The check-then-mark bracket ensures at most one Discord post per
        event_id in the common case. Events without an ``event_id`` (legacy or
        the admin ``test`` ping) bypass deduplication.
        """
        event_id = payload.get("event_id") or ""
        if not event_id:
            await self._route(payload, event_id)
            return
        if event_id in self._in_flight:
            log.debug("Skipping event %s: it is being handled now.", event_id)
            return
        self._in_flight.add(event_id)
        try:
            if await self._already_handled(event_id):
                log.debug("Skipping already-handled event %s.", event_id)
                return
            await self._route(payload, event_id)
        finally:
            self._in_flight.discard(event_id)

    async def _route(self, payload: dict, event_id: str) -> None:
        """Hand one event to its handler and record how it went."""
        event_type = payload.get("event_type", "")
        channel_id_str = payload.get("channel_id", "")
        session_id = payload.get("session_id", "")
        campaign_id = payload.get("campaign_id", "")
        extra = payload.get("extra") or {}

        # A DM goes to a person, not to a channel (#736). It is exempt from the
        # channel check below, and it never reports the campaign's channel as
        # failing: the campaign page's banner is about the channel, and DMs
        # closed is a fact about one person, recorded against them instead.
        if event_type == "notification_dm":
            if await self._handle_notification_dm(extra) and event_id:
                await self._mark_handled(event_id)
            return

        # A handout shown to named people is DMed to each of them, not
        # posted to a channel (§2.10, D61) — exempt from the channel check
        # below for the same reason notification_dm is.
        if event_type == "handout_shown" and isinstance(extra.get("to"), list):
            if await self._handle_handout_dm(extra) and event_id:
                await self._mark_handled(event_id)
            return

        # Taking a reveal back down (O10, D157, #896) deletes whichever posts
        # or DMs it made — a plain list, possibly spanning several channels
        # (one per DM recipient) — so there is no one channel to check here
        # either. Lane 10's original single-post shape, with no list, still
        # goes the ordinary way below.
        if event_type == "reveal_taken_back" and isinstance(
            extra.get("messages"), list
        ):
            deleted = await self._delete_taken_back(extra["messages"])
            if event_id:
                await self._mark_handled(event_id)
            if not deleted:
                await self._report_delivery(
                    campaign_id,
                    state="failing",
                    reason="unknown",
                    channel_id=channel_id_str or None,
                    event_type=event_type,
                    message=CHANNEL_FAILURE_MESSAGES["not_deleted"],
                )
            return

        if not channel_id_str:
            log.warning("Notify payload missing channel_id (event_type=%s)", event_type)
            await self._report_delivery(
                campaign_id,
                state="failing",
                reason="invalid_id",
                channel_id="",
                event_type=event_type,
                message=(
                    "This campaign has no Discord notification channel, so the bot can't post anything. Add the channel ID in Edit campaign."
                ),
            )
            return

        _handlers = {
            "session_proposed": self._handle_proposed,
            "session_slate_changed": self._handle_slate_changed,
            "session_confirmed": self._handle_confirmed,
            "session_reminder": self._handle_reminder,
            "session_vote_reminder": self._handle_vote_reminder,
            "rsvp_nudge": self._handle_rsvp_nudge,
            "session_cancelled": self._handle_cancelled,
            "session_completed": self._handle_session_completed,
            "session_at_risk": self._handle_session_at_risk,
            "session_summarised": self._handle_session_summarised,
            "session_summary_approved": self._handle_summary_approved,
            "vote_update": self._handle_vote_update,
            "shelf_reveal": self._handle_shelf_reveal,
            "reveal_taken_back": self._handle_reveal_taken_back,
            "handout_shown": self._handle_handout_shown,
            "audio_deletion_pending": self._handle_audio_deletion_pending,
            "test": self._handle_test,
        }
        handler = _handlers.get(event_type)
        if handler is None:
            log.warning("Unknown event_type received: %r", event_type)
            return

        channel, failure = await self._resolve_channel(channel_id_str)
        if channel is None:
            # The silent black hole this used to be (#369). The event is still
            # acked by the stream consumer — a poison entry must not block the
            # group — so this record is the only thing standing between a wrong
            # channel ID and a campaign that never hears from Quest Board again.
            # It is written *before* the ack because the caller awaits us.
            await self._report_delivery(
                campaign_id,
                state="failing",
                reason=failure.reason if failure else "unknown",
                channel_id=channel_id_str,
                event_type=event_type,
                message=failure.message if failure else "",
            )
            return

        try:
            problem = await handler(channel, session_id, extra)
            # Record only after the handler completed (handle-then-mark), so a
            # failure part-way does not suppress a later legitimate retry.
            if event_id:
                await self._mark_handled(event_id)
        except discord.Forbidden:
            # Resolvable but not postable: the bot can see the channel and has
            # no permission to speak in it. Indistinguishable from success in
            # the log, and the most common misconfiguration after a wrong ID.
            log.warning(
                "Not allowed to post in channel %s (event_type=%s).",
                channel_id_str,
                event_type,
            )
            await self._report_delivery(
                campaign_id,
                state="failing",
                reason="cannot_send",
                channel_id=channel_id_str,
                event_type=event_type,
                message=CHANNEL_FAILURE_MESSAGES["cannot_send"],
            )
            return
        except Exception:
            log.exception(
                "Unhandled error in %s handler (session_id=%s)", event_type, session_id
            )
            # The next post that lands clears this, whatever came before it.
            self._cannot_react.discard(campaign_id)
            await self._report_delivery(
                campaign_id,
                state="failing",
                reason="unknown",
                channel_id=channel_id_str,
                event_type=event_type,
                message=CHANNEL_FAILURE_MESSAGES[
                    "not_deleted"
                    if event_type == "reveal_taken_back"
                    else "not_posted"
                ],
            )
            return

        if event_type in _REACTION_EVENTS:
            if problem:
                # Posted, but without the reactions players answer with. The
                # mapping is stored, so an emoji they add themselves counts.
                self._cannot_react.add(campaign_id)
                await self._report_delivery(
                    campaign_id,
                    state="failing",
                    reason=problem,
                    channel_id=channel_id_str,
                    event_type=event_type,
                    message=CHANNEL_FAILURE_MESSAGES[problem],
                )
                return
            self._cannot_react.discard(campaign_id)
        elif campaign_id in self._cannot_react:
            # A post that needs no reactions landing says nothing about
            # whether the next poll will have any.
            return

        # It landed. Clear a warning left by an earlier failure — including one
        # left by a previous process, which is why the first success after a
        # restart reports too (the throttle map starts empty).
        if self._delivery_reported.get(campaign_id) != "ok":
            await self._report_delivery(
                campaign_id,
                state="ok",
                channel_id=channel_id_str,
                event_type=event_type,
                message="Quest Board posted to this channel successfully.",
            )

    # ── Direct messages (#736) ────────────────────────────────────────────────

    async def _handle_notification_dm(self, extra: dict) -> bool:
        """DM one person one notification (D152). Returns whether it is done.

        "Done" includes Discord refusing it: that is recorded in Quest Board
        and retrying cannot change it. False means Discord went on failing for
        as long as this tries.

        What it says is exactly what the backend sent — the bell's line, the
        link, and for session news the time — and nothing is added here. Never
        logs the line: it names a session, and a log is not where anybody
        chose to keep that.
        """
        raw_id = str(extra.get("discord_user_id") or "")
        kind = str(extra.get("kind") or "")
        if not raw_id.isdigit():
            log.warning("notification_dm with no usable discord_user_id (kind=%s)", kind)
            return True
        user_id = int(raw_id)

        user = self.bot.get_user(user_id)
        if user is None:
            try:
                user = await again(
                    lambda: self.bot.fetch_user(user_id), what="look up a DM recipient"
                )
            except discord.NotFound:
                await self._report_dm(raw_id, "no_shared_server")
                return True
            except _CALL_ERRORS as exc:
                log.warning("Could not look up a DM recipient (kind=%s): %s", kind, exc)
                return False

        try:
            await _post(user, embed=faces.notification_dm(extra))
        except discord.Forbidden:
            # Discord says the same thing for "DMs closed" and "no server in
            # common"; the member cache can tell them apart, and the fix a
            # person is told about differs.
            status = "closed" if self._shares_a_server(user_id) else "no_shared_server"
            log.info("Discord refused a DM (kind=%s status=%s)", kind, status)
            await self._report_dm(raw_id, status)
            return True
        except _CALL_ERRORS as exc:
            log.warning("Could not send a DM (kind=%s): %s", kind, exc)
            return False

        log.info("Sent a notification DM (kind=%s)", kind)
        if self._dm_reported.get(raw_id) != "ok":
            await self._report_dm(raw_id, "ok")
        return True

    def _shares_a_server(self, user_id: int) -> bool:
        """Whether this person is in any server the bot is in."""
        return any(
            guild.get_member(user_id) is not None for guild in (self.bot.guilds or [])
        )

    async def _report_dm(self, discord_user_id: str, status: str) -> None:
        """Tell Quest Board what Discord did with a DM to this person.

        The first success after a failure clears it; every success after that
        is not reported, the way the channel's delivery status works. Starts
        empty per process, so the first success after a restart reports too.
        """
        try:
            await self.bot.api.post_dm_status(discord_user_id, status=status)
        except Exception as exc:
            log.error(
                "Could not record a DM outcome in Quest Board (status=%s): %s",
                status,
                exc,
            )
            self._dm_reported.pop(discord_user_id, None)
            return
        self._dm_reported[discord_user_id] = status

    # ── Delivery status (#369) ────────────────────────────────────────────────

    async def _report_delivery(
        self,
        campaign_id: str,
        *,
        state: str,
        reason: str | None = None,
        channel_id: str | None = None,
        event_type: str | None = None,
        message: str = "",
    ) -> bool:
        """Record a delivery outcome against the campaign in Quest Board.

        Returns True if Quest Board accepted the record. A failure here is the
        one case that must never be quiet: the event is about to be acked, so a
        failure that is *also* unrecorded leaves no trace anywhere at all. That
        is logged at error with the campaign, reason and event type.

        Campaign-less events (the admin "test" ping) have nothing to attach a
        status to and are skipped.
        """
        if not campaign_id:
            return False
        try:
            await self.bot.api.post_delivery_status(
                campaign_id,
                state=state,
                reason=reason,
                channel_id=channel_id,
                event_type=event_type,
                message=message,
            )
        except Exception as exc:
            log.error(
                "Could not record Discord delivery status in Quest Board "
                "(campaign_id=%s state=%s reason=%s event_type=%s channel_id=%s): "
                "%s — this failure is now recorded nowhere but here.",
                campaign_id, state, reason, event_type, channel_id, exc,
            )
            self._delivery_reported.pop(campaign_id, None)
            return False

        self._delivery_reported[campaign_id] = state
        if state == "failing":
            log.warning(
                "Recorded failing Discord delivery for campaign %s "
                "(reason=%s channel_id=%s event_type=%s).",
                campaign_id, reason, channel_id, event_type,
            )
        return True

    # ── Channel resolution ─────────────────────────────────────────────────────

    async def _resolve_channel(
        self, channel_id_str: str
    ) -> tuple[discord.TextChannel | None, "ChannelFailure | None"]:
        """Fetch the TextChannel by ID, or say precisely why it cannot be reached.

        Returns ``(channel, None)`` on success and ``(None, failure)`` otherwise.
        The reason used to exist only as a log line (#369), which is no use to
        the GM who typed the ID: the caller now sends it back to Quest Board so
        the campaign page can say which of the four things went wrong.
        """
        try:
            channel_id = int(channel_id_str)
        except ValueError:
            log.warning("channel_id is not a valid integer: %r", channel_id_str)
            return None, ChannelFailure("invalid_id", CHANNEL_FAILURE_MESSAGES["invalid_id"])

        channel = self.bot.get_channel(channel_id)
        if channel is None:
            try:
                channel = await again(
                    lambda: self.bot.fetch_channel(channel_id), what="look up a channel"
                )
            except discord.NotFound:
                log.warning("Channel %s not found — bot may not be in this server.", channel_id)
                return None, ChannelFailure("not_found", CHANNEL_FAILURE_MESSAGES["not_found"])
            except discord.Forbidden:
                log.warning("No access to channel %s.", channel_id)
                return None, ChannelFailure("forbidden", CHANNEL_FAILURE_MESSAGES["forbidden"])
            except Exception as exc:
                log.warning("Could not fetch channel %s: %s", channel_id, exc)
                return None, ChannelFailure(
                    "unknown", f"{CHANNEL_FAILURE_MESSAGES['unknown']} ({type(exc).__name__})"
                )

        if not isinstance(channel, discord.TextChannel):
            log.warning("Channel %s is not a text channel (type=%s).", channel_id, type(channel))
            return None, ChannelFailure("not_text", CHANNEL_FAILURE_MESSAGES["not_text"])

        return channel, None

    async def _seed_reactions(
        self, message: discord.Message, emojis: list[str]
    ) -> str | None:
        """Add *emojis* to a post, in order. Returns why it could not, or None.

        Always called after the message map is stored (#1615): the post is
        already out, and a reaction the bot may not add must not leave it
        unanswerable for the people who add the emoji themselves.
        """
        delays = None
        for emoji in emojis:
            try:
                await again(
                    lambda emoji=emoji: message.add_reaction(emoji),
                    what="add a reaction",
                    delays=delays,
                )
            except discord.Forbidden:
                log.warning("Not allowed to add reactions to message %s.", message.id)
                return "cannot_react"
            except _CALL_ERRORS as exc:
                log.warning("Could not add %s to message %s: %s", emoji, message.id, exc)
                if is_transient(exc):
                    delays = ()  # waited long enough once: one try each from here
            await asyncio.sleep(0.5)  # stay comfortably inside Discord rate limits
        return None

    # ── Event handlers ─────────────────────────────────────────────────────────
    #
    # Every post is built by faces.py, in the one shape (lane 10, EXT-2). What
    # stays here is the Discord side: fetching what a face needs, posting it,
    # seeding reactions and remembering which message is which.

    async def _timeslots(self, session_id: str):
        """The session's times and votes, as Quest Board has them now."""
        return await again(
            lambda: self.bot.api.get_session_timeslots(uuid.UUID(session_id)),
            what="read a session's times",
        )

    async def _build_poll_embed(
        self,
        session_id: str,
        extra: dict,
        slot_ids: list[str],
        *,
        keep_letters: bool = False,
    ) -> tuple[discord.Embed, list[str], dict[str, object]]:
        """Build the poll embed, the slot order its reactions map to, and each
        slot's time.

        Shared by the first post and every later rebuild (#371), because the
        reaction→slot mapping is *positional*: 🇧 means "the second entry of
        slot_order". An embed and a mapping built by two different code paths
        would eventually disagree, and the failure mode of that disagreement is
        a vote silently recorded against the wrong time.

        ``keep_letters`` is for a poll people have already reacted to: a time
        that is gone leaves ``""`` in its place, so every other letter goes on
        meaning the time it was pressed for (#1615). An added time takes the
        next unused letter, and a retired one only when all five are used. Such
        a poll is never redrawn without its times, so a failed read is raised.
        """
        if len(slot_ids) > len(_SLOT_EMOJIS):
            log.warning(
                "Session %s has %d slots but only %d emoji reactions will be seeded "
                "(slots beyond index %d cannot receive votes).",
                session_id, len(slot_ids), len(_SLOT_EMOJIS), len(_SLOT_EMOJIS) - 1,
            )

        ordered_slot_ids = slot_ids
        times: dict[str, object] = {}
        try:
            timeslots = await self._timeslots(session_id)
        except Exception as exc:
            if keep_letters:
                raise
            log.warning(
                "Could not fetch timeslots for the poll (session_id=%s): %s",
                session_id, exc,
            )
            embed = faces.poll(extra, [], slot_count_if_unknown=sum(map(bool, slot_ids)))
            return embed, ordered_slot_ids, times

        extra = _with_session_facts(extra, timeslots)

        slot_map = {str(s.slot_id): s for s in timeslots.slots}
        # Anything the caller named that Quest Board no longer has is gone
        # (a GM removed it), and anything Quest Board has that the caller
        # did not name is new. Both are normal after a slate edit, so the
        # order is taken from the *caller's* list first, then extended.
        ordered_slot_ids = [sid if sid in slot_map else "" for sid in slot_ids]
        if not keep_letters:
            ordered_slot_ids = [sid for sid in ordered_slot_ids if sid]
        for slot in timeslots.slots:
            sid = str(slot.slot_id)
            if sid in ordered_slot_ids:
                continue
            if len(ordered_slot_ids) >= len(_SLOT_EMOJIS) and "" in ordered_slot_ids:
                ordered_slot_ids[ordered_slot_ids.index("")] = sid
            else:
                ordered_slot_ids.append(sid)
        ordered_slot_ids = ordered_slot_ids[: len(_SLOT_EMOJIS)]
        times = {sid: slot_map[sid].proposed_time for sid in ordered_slot_ids if sid}

        embed = faces.poll(
            extra,
            [
                (_SLOT_EMOJIS[i], times[sid])
                for i, sid in enumerate(ordered_slot_ids)
                if sid
            ],
        )
        return embed, ordered_slot_ids, times

    async def _handle_proposed(
        self, channel: discord.TextChannel, session_id: str, extra: dict
    ) -> str | None:
        """EX-019: the proposed session, its poll, and one reaction per time."""
        slot_ids: list[str] = extra.get("slot_ids") or []
        embed, ordered_slot_ids, _times = await self._build_poll_embed(
            session_id, extra, slot_ids
        )

        message = await _post(channel, embed=embed)

        await self._store_message_map(
            message.id, session_id, ordered_slot_ids, channel_id=channel.id
        )
        # One reaction per slot, in order.
        problem = await self._seed_reactions(
            message, _SLOT_EMOJIS[: len(ordered_slot_ids)]
        )
        log.info(
            "Posted session_proposed (session_id=%s message_id=%d slots=%d)",
            session_id, message.id, len(ordered_slot_ids),
        )
        return problem

    async def _handle_slate_changed(
        self, channel: discord.TextChannel, session_id: str, extra: dict
    ) -> str | None:
        """Rebuild an open poll after the GM added or removed one time slot (#371),
        and say so when a time was added (EX-020).

        Until #371 the only way to change a live slate was "Reopen for voting",
        which threw the whole thing away along with every vote already cast. A
        single-slot edit keeps the votes — but it leaves the Discord poll listing
        the old options. Editing the message and rewriting the mapping together
        is what keeps the two halves of one poll telling the same story. The
        reactions already on it are the third part: each letter keeps the time
        it was pressed for, and a removed time's letter is retired rather than
        passed on to the next one (#1615).

        An edit two days up the channel is read by nobody, so an *added* time
        also gets a post of its own ("A time was added · Session 14"). A removed
        one does not: nobody needs telling to stop voting for it, and the poll
        already no longer offers it.

        A campaign with no poll message for this session (never posted, or the
        pointer's TTL has passed) is a no-op, not an error.
        """
        pointer = await self.get_poll_pointer(session_id)
        if not pointer or not pointer.get("message_id"):
            log.info(
                "Slate changed for session %s but there is no poll message to "
                "update.", session_id,
            )
            return

        target = channel
        if pointer.get("channel_id") and pointer["channel_id"] != channel.id:
            found = self.bot.get_channel(int(pointer["channel_id"]))
            if isinstance(found, discord.TextChannel):
                target = found

        try:
            message = await again(
                lambda: target.fetch_message(int(pointer["message_id"])),
                what="fetch a poll",
            )
        except (discord.NotFound, discord.Forbidden, ValueError) as exc:
            log.warning(
                "Could not fetch the poll message for session %s: %s", session_id, exc
            )
            return None

        previous = await self.get_message_mapping(message.id) or {}
        before = list(previous.get("slot_order") or [])
        try:
            embed, ordered_slot_ids, times = await self._build_poll_embed(
                session_id, extra, before, keep_letters=True
            )
        except httpx.HTTPStatusError as exc:
            if is_transient(exc):
                raise
            # The session is gone or closed to the bot: its poll stays as it is.
            log.warning(
                "Left the poll for session %s as it was: %s", session_id, exc
            )
            return None
        await again(lambda: message.edit(embed=embed), what="update a poll")

        # Mapping first, reactions second. A reaction arriving between the two
        # is then read against the *new* slate, which the embed already shows;
        # the other order would resolve it against a slate nobody can see.
        await self._store_message_map(
            message.id, session_id, ordered_slot_ids, channel_id=target.id
        )

        # A letter with no time, or with a different one than it was pressed
        # for, loses its old reactions: they answer a question no longer asked.
        live: list[str] = []
        for i, emoji in enumerate(_SLOT_EMOJIS):
            now = ordered_slot_ids[i] if i < len(ordered_slot_ids) else ""
            was = before[i] if i < len(before) else ""
            if now:
                live.append(emoji)
            if not now or (i < len(before) and now != was):
                try:
                    await message.clear_reaction(emoji)
                except Exception:
                    pass
        problem = await self._seed_reactions(message, live)

        log.info(
            "Rebuilt poll for session %s (message_id=%s slots=%d)",
            session_id, message.id, len(ordered_slot_ids),
        )

        added = str(extra.get("added_slot_id") or "")
        if extra.get("change") == "added" and added in ordered_slot_ids:
            letter = _SLOT_EMOJIS[ordered_slot_ids.index(added)]
            await _post(target, embed=faces.time_added(extra, letter, times.get(added)))
            log.info("Posted time_added (session_id=%s)", session_id)
        return problem

    async def _close_poll_message(self, session_id: str, extra: dict) -> None:
        """Relabel a session's poll so it stops inviting reactions (#371, EX-021).

        A confirmed session's poll used to sit in the channel unchanged,
        indistinguishable from an open one, collecting reactions the backend now
        refuses. Anyone reacting got a rejection for reading the message exactly
        as it was written. The message says so itself now.

        Best-effort throughout: this is cosmetic next to the confirmation embed
        that is about to be posted, and must never stop it.
        """
        try:
            pointer = await self.get_poll_pointer(session_id)
            if not pointer or not pointer.get("message_id"):
                return
            channel = self.bot.get_channel(int(pointer.get("channel_id") or 0))
            if not isinstance(channel, discord.TextChannel):
                return
            message = await channel.fetch_message(int(pointer["message_id"]))
            if not message.embeds:
                return
            await message.edit(embed=faces.closed_poll(message.embeds[0], extra))
        except Exception as exc:
            log.debug("Could not close the poll for session %s: %s", session_id, exc)

    async def _handle_confirmed(
        self, channel: discord.TextChannel, session_id: str, extra: dict
    ) -> str | None:
        """EX-022: the session is on, with the RSVP reactions."""
        message = await _post(channel, embed=faces.confirmed(extra))

        # The message → session mapping is what lets the voting cog record an
        # RSVP when a player reacts.
        await self._store_message_map(
            message.id, session_id, [], map_type="attendance", channel_id=channel.id
        )
        problem = await self._seed_reactions(message, _ATTENDANCE_EMOJIS)
        # The poll that produced this decision is still sitting in the channel
        # looking open (#371). Say so on the message itself, so it stops asking
        # for votes the backend will now refuse.
        await self._close_poll_message(session_id, extra)
        log.info("Posted session_confirmed (session_id=%s message_id=%d)", session_id, message.id)
        return problem

    async def _handle_reminder(
        self, channel: discord.TextChannel, session_id: str, extra: dict
    ) -> None:
        """EX-026: a reminder, with When, Where and who is in.

        On the FINAL pre-session reminder only, the backend may attach a
        "Previously on..." recap (#110): ``recap_excerpt`` (the last approved
        session summary, already truncated server-side) and/or
        ``open_threads`` (a short list of player-visible open quest titles).
        Both are optional, and both become wide fields when present.
        """
        await _post(channel, embed=faces.reminder(extra))
        log.info(
            "Posted session_reminder (session_id=%s hours_until=%s)",
            session_id, extra.get("hours_until"),
        )

    async def _handle_vote_reminder(
        self, channel: discord.TextChannel, session_id: str, extra: dict
    ) -> None:
        """EX-027: name the linked players who have not voted, once, with a way
        to the poll.

        A line of text rather than an embed, because a mention inside an embed
        pings nobody. The link is the poll message itself when the bot still
        knows which it is, and the session page otherwise.
        """
        poll_url = None
        pointer = await self.get_poll_pointer(session_id)
        guild = getattr(channel, "guild", None)
        if pointer and pointer.get("message_id") and guild is not None:
            poll_channel = pointer.get("channel_id") or channel.id
            poll_url = (
                f"https://discord.com/channels/{guild.id}/{poll_channel}/"
                f"{pointer['message_id']}"
            )
        discord_user_ids = [
            str(uid) for uid in (extra.get("discord_user_ids") or []) if uid
        ]
        await _post(
            channel,
            content=faces.vote_nudge(extra, poll_url),
            # Exactly the ids the line mentions (vote_nudge names the first 40),
            # and only if they are all digits: a <@id> typed into a title or a
            # name is then text and pings nobody.
            allowed_mentions=discord.AllowedMentions(
                everyone=False,
                roles=False,
                users=[
                    discord.Object(id=int(u))
                    for u in discord_user_ids[:40]
                    if u.isascii() and u.isdigit()
                ],
            ),
        )
        log.info(
            "Posted session_vote_reminder (session_id=%s linked=%d unlinked=%d)",
            session_id,
            len(discord_user_ids),
            len(extra.get("unlinked_names") or []),
        )

    async def _handle_rsvp_nudge(
        self, channel: discord.TextChannel, session_id: str, extra: dict
    ) -> None:
        """D302, D303: one line asking the unanswered, once, with the RSVP reactions.

        The line holds no text a person typed (``faces.rsvp_nudge``). It pings
        only the exact ids it names. It is then an RSVP message like the
        confirmed post: the same three reactions and the same mapping, so a
        ✅ ❌ or ❔ on it becomes an answer through the voting cog's one
        attendance path.
        """
        ids: list[int] = []
        for raw in extra.get("discord_user_ids") or []:
            uid = str(raw)
            if uid.isascii() and uid.isdigit() and int(uid) not in ids:
                ids.append(int(uid))
        message = await _post(
            channel,
            content=faces.rsvp_nudge(extra),
            allowed_mentions=discord.AllowedMentions(
                everyone=False,
                roles=False,
                users=[discord.Object(id=i) for i in ids[:40]],
            ),
        )
        # The mapping first: the post is out, and a reaction that cannot be
        # seeded (Add Reactions not granted) must not leave it unanswerable
        # for people who add the emoji themselves.
        await self._store_message_map(
            message.id, session_id, [], map_type="attendance", channel_id=channel.id
        )
        await self._seed_reactions(message, _ATTENDANCE_EMOJIS)
        log.info(
            "Posted rsvp_nudge (session_id=%s message_id=%d ids=%d)",
            session_id, message.id, len(ids),
        )

    async def _handle_cancelled(
        self, channel: discord.TextChannel, session_id: str, extra: dict
    ) -> None:
        """EX-028: cancelled, and why when the GM said (D101)."""
        await _post(channel, embed=faces.cancelled(extra))
        log.info("Posted session_cancelled (session_id=%s)", session_id)

    async def _handle_session_completed(
        self, channel: discord.TextChannel, session_id: str, extra: dict
    ) -> None:
        """EX-029: played, how long, and what becomes of the summary (D96).

        The summary itself is never posted here: since D96 it reaches Discord
        only in the approved post. What this reads is whether one is waiting.
        """
        summary_status = None
        try:
            summary_resp = await again(
                lambda: self.bot.api.get_session_summary(uuid.UUID(session_id)),
                what="read a session's summary",
            )
            summary_status = summary_resp.summary_status
            if summary_status is None and summary_resp.summary:
                summary_status = "approved"
        except Exception as exc:
            log.warning(
                "Could not fetch summary for session_completed (session_id=%s): %s",
                session_id, exc,
            )

        await _post(channel, embed=faces.played(extra, summary_status))
        log.info("Posted session_completed (session_id=%s)", session_id)

    async def _handle_session_at_risk(
        self, channel: discord.TextChannel, session_id: str, extra: dict
    ) -> None:
        """EX-030: short-handed. The backend sends it to the channel only when no
        GM of the campaign can be told by DM (D151)."""
        await _post(channel, embed=faces.at_risk(extra))
        log.info(
            "Posted session_at_risk (session_id=%s likely=%s quorum=%s)",
            session_id,
            extra.get("likely_attendance"),
            extra.get("quorum"),
        )

    async def _handle_audio_deletion_pending(
        self, channel: discord.TextChannel, session_id: str, extra: dict
    ) -> None:
        """EX-031: a recording is about to be deleted for good (#402).

        Sent once per trip through the trash, not daily — the backend holds the
        sent-marker — and to the channel only when no GM can be told by DM
        (D151). It says plainly when the recording is the only copy of anything
        for that session (a failed transcription produced no transcript).
        """
        await _post(channel, embed=faces.audio_going(extra))
        log.info(
            "Posted audio_deletion_pending (session_id=%s failed=%s)",
            session_id,
            bool(extra.get("processing_failed")),
        )

    async def _handle_shelf_reveal(
        self, channel: discord.TextChannel, session_id: str, extra: dict
    ) -> None:
        """EX-032: a shelf card the GM has revealed to the table (#245).

        The backend sends only the card's player-safe layer — the GM-only side of
        the card never leaves Quest Board — so this handler posts `player_text`
        verbatim and must not try to enrich it from any other source.
        """
        player_text = extra.get("player_text") or ""
        if not player_text:
            log.warning(
                "Skipping shelf_reveal with empty player_text (session_id=%s)",
                session_id,
            )
            return

        message = await _post(channel, embed=faces.revealed(extra))
        # Never log the revealed text itself — same rule as transcripts/summaries.
        log.info(
            "Posted shelf_reveal (session_id=%s chars=%d)",
            session_id,
            len(player_text),
        )
        # So "take it back" (O10) knows which message to delete. Best-effort:
        # a reveal already reads as shown in Quest Board either way, and an
        # older backend has no such route to call (it never sends reveal_id).
        reveal_id = extra.get("reveal_id")
        if reveal_id:
            try:
                await again(
                    lambda: self.bot.api.post_reveal_message(
                        reveal_id, str(channel.id), message.id
                    ),
                    what="record a reveal's message",
                )
            except Exception as exc:
                log.warning(
                    "Could not report the reveal message id for session %s: %s",
                    session_id, exc,
                )

    async def _handle_reveal_taken_back(
        self, channel: discord.TextChannel, session_id: str, extra: dict
    ) -> None:
        """O10: the GM took a reveal back down — delete the bot's own post too.

        Silent when the message is already gone (a moderator deleted it, the
        channel was cleared): the row in Quest Board is already the record of
        the reveal having happened and having been taken back. Discord not
        answering is raised, so the GM is told the post may still be up.
        """
        message_id = extra.get("message_id")
        if not message_id:
            return
        try:
            await _delete_message(channel, int(message_id))
            log.info("Deleted a taken-back reveal (session_id=%s)", session_id)
        except (discord.NotFound, discord.Forbidden, ValueError) as exc:
            log.warning(
                "Could not delete taken-back reveal message %s for session %s: %s",
                message_id, session_id, exc,
            )

    async def _delete_taken_back(self, messages: list) -> bool:
        """O10, D157, #896: the GM took a reveal back down — delete every post
        or DM it made.

        A channel post is one entry; a chosen audience's DMs are one per
        recipient, each in its own channel (a DM channel, not a guild one), so
        every entry is resolved independently rather than through the single
        ``channel`` the ordinary dispatch would hand a handler. Silent about a
        message already gone, the same as :meth:`_handle_reveal_taken_back`.

        Returns False when Discord kept failing, so something may still be up.
        """
        everything = True
        delays = None
        for entry in messages:
            if not isinstance(entry, dict):
                continue
            channel_id = entry.get("channel_id")
            message_id = entry.get("message_id")
            if not channel_id or not message_id:
                continue
            try:
                channel = self.bot.get_channel(int(channel_id))
                if channel is None:
                    channel = await again(
                        lambda channel_id=channel_id: self.bot.fetch_channel(
                            int(channel_id)
                        ),
                        what="look up a channel",
                        delays=delays,
                    )
                await _delete_message(channel, int(message_id), delays=delays)
                log.info("Deleted a taken-back reveal message in channel %s", channel_id)
            except (discord.NotFound, discord.Forbidden, ValueError) as exc:
                log.warning(
                    "Could not delete taken-back reveal message %s in channel %s: %s",
                    message_id, channel_id, exc,
                )
            except _CALL_ERRORS as exc:
                log.warning(
                    "Could not reach channel %s for a taken-back reveal: %s",
                    channel_id, exc,
                )
                everything = False
                if is_transient(exc):
                    delays = ()  # waited long enough once: one try each from here
        return everything

    #: Discord's own upload cap without server boosts (§3.8).
    _DISCORD_UPLOAD_LIMIT = 8 * 1024 * 1024

    async def _fetch_handout_file(
        self, file_id: str
    ) -> tuple[bytes, str] | None | Literal["failed"]:
        """The handout's bytes, or ``None`` if it is gone (revoked, deleted,
        no ``file_id`` at all), or ``"failed"`` for a transient error."""
        if not file_id:
            return None
        try:
            return await again(
                lambda: self.bot.api.get_file(uuid.UUID(file_id)),
                what="fetch a handout's file",
            )
        except Exception as exc:  # noqa: BLE001 — network/HTTP, told plainly
            log.warning("Could not fetch handout file %s: %s", file_id, exc)
            return "failed"

    def _handout_discord_file(
        self, data: bytes, filename: str
    ) -> Callable[[], discord.File] | None:
        """What builds the Discord attachment for *data*, or ``None`` when it is
        over Discord's own upload cap — the caller then says where to read it
        instead of trying to attach it."""
        if len(data) > self._DISCORD_UPLOAD_LIMIT:
            return None
        import io

        return lambda: discord.File(io.BytesIO(data), filename=filename)

    def _handout_attachment(
        self, fetched: tuple[bytes, str] | None
    ) -> tuple[Callable[[], discord.File] | None, str | None]:
        """What attaches the file, or the line that says why there is none."""
        if fetched is None:
            return None, "This handout is no longer available."
        make_file = self._handout_discord_file(*fetched)
        if make_file is None:
            return None, "This file is too large to attach. Read it in Quest Board."
        return make_file, None

    async def _handle_handout_shown(
        self, channel: discord.TextChannel, session_id: str, extra: dict
    ) -> None:
        """Post a handout to the campaign's channel (D61, §3.8; EXT-2, #896).

        Fetches the file from Quest Board rather than trusting anything in
        the payload to be the file itself — the backend already decided this
        reveal is live; this only carries an id to fetch. A file over
        Discord's upload cap is announced with a link instead of attached.
        """
        title = extra.get("title") or "A handout"
        file_id = extra.get("file_id") or ""

        fetched = await self._fetch_handout_file(file_id)
        if fetched == "failed":
            # The dispatcher records it against the campaign.
            raise RuntimeError(f"Could not fetch handout file {file_id!r}")

        make_file, note = self._handout_attachment(fetched)
        embed = faces.handout(extra, note=note)

        message = await _post(channel, embed=embed, make_file=make_file)
        log.info("Posted handout_shown to channel (title=%r)", title)

        # So "take it back" (D157, #896) knows which message to delete.
        # Best-effort: the reveal already reads as shown in Quest Board
        # either way, and an older backend has no such route to call (it
        # never sends reveal_id).
        reveal_id = extra.get("reveal_id")
        if reveal_id:
            try:
                await again(
                    lambda: self.bot.api.post_reveal_message(
                        reveal_id, str(channel.id), message.id
                    ),
                    what="record a reveal's message",
                )
            except Exception as exc:
                log.warning(
                    "Could not report the handout message id (title=%r): %s",
                    title, exc,
                )

    async def _handle_handout_dm(self, extra: dict) -> bool:
        """DM a handout to each named person instead of posting it to the
        channel ("a handout for one player is posted to them, not the
        channel", 6d:644). Returns whether it is done, the same true/false
        meaning as ``_handle_notification_dm``.
        """
        title = extra.get("title") or "A handout"
        file_id = extra.get("file_id") or ""
        raw_ids = [str(i) for i in (extra.get("to") or []) if str(i).isdigit()]
        if not raw_ids:
            return True

        fetched = await self._fetch_handout_file(file_id)
        if fetched == "failed":
            return False

        make_file, note = self._handout_attachment(fetched)
        embed = faces.handout(extra, note=note)
        reveal_id = extra.get("reveal_id")

        ok = True
        for raw_id in raw_ids:
            user_id = int(raw_id)
            user = self.bot.get_user(user_id)
            if user is None:
                try:
                    user = await again(
                        lambda user_id=user_id: self.bot.fetch_user(user_id),
                        what="look up a DM recipient",
                    )
                except discord.NotFound:
                    await self._report_dm(raw_id, "no_shared_server")
                    continue
                except _CALL_ERRORS as exc:
                    log.warning("Could not look up a handout DM recipient: %s", exc)
                    ok = False
                    continue

            try:
                message = await _post(user, embed=embed, make_file=make_file)
            except discord.Forbidden:
                status = (
                    "closed" if self._shares_a_server(user_id) else "no_shared_server"
                )
                await self._report_dm(raw_id, status)
                continue
            except _CALL_ERRORS as exc:
                log.warning("Could not send a handout DM: %s", exc)
                ok = False
                continue

            if self._dm_reported.get(raw_id) != "ok":
                await self._report_dm(raw_id, "ok")

            # So "take it back" (D157, #896) knows which DM to delete.
            # Best-effort, same as the channel-post case.
            if reveal_id:
                try:
                    await again(
                        lambda message=message: self.bot.api.post_reveal_dm_message(
                            reveal_id, str(message.channel.id), message.id
                        ),
                        what="record a handout DM",
                    )
                except Exception as exc:
                    log.warning(
                        "Could not report a handout DM message id (title=%r): %s",
                        title, exc,
                    )

        log.info("Sent handout_shown DMs (title=%r recipients=%d)", title, len(raw_ids))
        return ok

    async def _handle_session_summarised(
        self, channel: discord.TextChannel, session_id: str, extra: dict
    ) -> None:
        """Retired (D96, EX-033): posts nothing, for events queued before it.

        A summary used to be posted to the channel the moment it was written,
        with 👍/⚠️/❌ for the table, and a failed one as "Summary failed". D96
        keeps every summary out of Discord until a GM approves it, and the
        backend stopped sending this event; D231 keeps a failed one out of the
        channel for good (the GMs hear it in their bell and by DM). An event
        still queued from before the upgrade is therefore dropped here rather
        than posted: posting it would be exactly the leak D96 closed.
        """
        log.info(
            "Dropped a session_summarised event queued before D96 "
            "(session_id=%s failed=%s).",
            session_id,
            bool(extra.get("error")),
        )

    async def _handle_summary_approved(
        self, channel: discord.TextChannel, session_id: str, extra: dict
    ) -> None:
        """EX-035: the approved summary — the only summary post since D96.

        A session processed before D96 may still have a draft in the channel;
        its id travels with the event and the draft is deleted first. The
        approved post has no reactions: the GM has already reviewed it.
        """
        old_message_id = extra.get("summary_discord_message_id")
        if old_message_id:
            try:
                await _delete_message(channel, int(old_message_id))
            except (*_CALL_ERRORS, ValueError) as exc:
                log.warning(
                    "Could not delete draft summary message %s for session %s: %s",
                    old_message_id, session_id, exc,
                )

        await _post(channel, embed=faces.approved(extra))
        log.info("Posted approved summary (session_id=%s)", session_id)

    async def _handle_test(
        self, channel: discord.TextChannel, session_id: str, extra: dict
    ) -> None:
        """EX-036: the campaign's "Send a test message", from its settings."""
        await _post(channel, embed=faces.connected(extra))
        log.info("Posted test notification (channel_id=%s)", channel.id)

    async def _handle_vote_update(
        self, channel: discord.TextChannel, session_id: str, extra: dict
    ) -> None:
        """EX-037: the count so far, one line per time."""
        try:
            timeslots = await self._timeslots(session_id)
        except Exception as exc:
            log.warning(
                "Could not fetch timeslots for vote_update (session_id=%s): %s",
                session_id, exc,
            )
            return

        extra = _with_session_facts(extra, timeslots)
        # The letters are the poll's own, which stop matching the read's order
        # once a time has been added or removed.
        pointer = await self.get_poll_pointer(session_id) or {}
        mapping = (
            await self.get_message_mapping(int(pointer["message_id"]))
            if pointer.get("message_id")
            else None
        ) or {}
        letters = dict(zip(mapping.get("slot_order") or [], _SLOT_EMOJIS))
        slots = [
            (
                letters.get(str(slot.slot_id))
                or (_SLOT_EMOJIS[i] if i < len(_SLOT_EMOJIS) and not letters else f"Option {i + 1}"),
                slot.proposed_time,
                slot.vote_counts.yes,
                slot.vote_counts.maybe,
            )
            for i, slot in enumerate(timeslots.slots)
        ]
        await _post(channel, embed=faces.vote_counts(extra, slots))
        log.info("Posted vote_update (session_id=%s slots=%d)", session_id, len(slots))


def _with_session_facts(extra: dict, timeslots) -> dict:
    """Fill the gaps in an event's ``extra`` from a timeslots read.

    The event's own values win; a backend that sent no number or title may
    still have them on the read, and the read's campaign name is the live one.
    """
    extra = dict(extra)
    number = getattr(timeslots, "number", None)
    if extra.get("number") is None and isinstance(number, int):
        extra["number"] = number
    title = getattr(timeslots, "title", None)
    if not extra.get("title") and isinstance(title, str) and title:
        extra["title"] = title
    campaign_name = getattr(timeslots, "campaign_name", None)
    if isinstance(campaign_name, str) and campaign_name:
        extra["campaign_name"] = campaign_name
    return extra


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(NotificationsCog(bot))
