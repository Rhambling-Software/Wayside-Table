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

extra fields by event_type:
    session_proposed    — slot_ids: list[str], title: str, campaign_name: str
    session_slate_changed — title: str, campaign_name: str. The GM added or
                          removed one time slot on an *open* vote (#371); the
                          existing poll message is rebuilt in place from the
                          current slate rather than re-posted, so the votes
                          already cast on it survive. No slot_ids: the current
                          slate is read from the API, and the previous mapping
                          supplies the order the surviving letters keep.
    session_confirmed   — confirmed_time: ISO-8601 str, title: str, campaign_name: str
    session_reminder    — confirmed_time: ISO-8601 str, hours_until: float,
                          title: str, campaign_name: str,
                          recap_excerpt: str (optional, final reminder only),
                          open_threads: list[str] (optional, final reminder only)
    session_cancelled   — title: str, campaign_name: str
    session_completed   — title: str, campaign_name: str,
                          attended: list[str], absent: list[str]
    session_at_risk     — title: str, campaign_name: str,
                          confirmed_time: ISO-8601 str, likely_attendance: int,
                          quorum: int
    session_summarised      — title: str, campaign_name: str, summary: str
                              OR error: str — summarisation failed and there is
                              no summary. The two are mutually exclusive and the
                              handler must branch on `error` before reading
                              `summary` (#372).
    session_summary_approved — title: str, campaign_name: str, summary: str,
                               summary_discord_message_id: str | None
    vote_update             — (no extra fields required; bot fetches from API)
    shelf_reveal            — title: str, campaign_name: str, player_text: str
                              (the card's player-safe layer only — the GM-only
                              side of a shelf card never leaves Quest Board)
    handout_shown           — title: str, file_id: str | None, url: str
                              (optional). ``to`` decides the shape: a plain
                              channel post when it names none of these three
                              (channel_id is set, as for every other channel
                              event), or a DM to each id in a list of Discord
                              user ids (channel_id empty, exempt from the
                              channel check like notification_dm). The file
                              is fetched from `GET /api/bot/files/{file_id}`;
                              a missing or over-cap file is announced without
                              an attachment rather than failing the event
                              (lane 8 PR 5, #734, §3.8, D61).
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
from datetime import datetime, timezone
from typing import Literal, NamedTuple

import discord
from discord.ext import commands

from questboard_bot.utils.embed_budget import fit_embed

log = logging.getLogger(__name__)

# ── Constants ─────────────────────────────────────────────────────────────────

# Regional indicator letters A–E, one per time slot.
_SLOT_EMOJIS = ["🇦", "🇧", "🇨", "🇩", "🇪"]

# Attendance RSVP reactions seeded on session_confirmed embeds.
_ATTENDANCE_EMOJIS = ["✅", "❌"]

# What the reactions on a poll actually mean (#371).
#
# The scheme was never written down anywhere a player could read it: adding a
# slot's letter records "yes" for that time and *removing* it records "no" —
# not "withdraw", which is what everyone assumes and is a materially different
# vote once auto-close totals things up.
#
# There is deliberately no third reaction for "maybe", though the API supports
# it. It would mean a second emoji per slot: ten seeded reactions on a
# five-option poll, ten to clear on a rebuild, mutual exclusion to enforce
# between each pair, and five extra seconds of rate-limited seeding on every
# post — a lot of moving parts for the least decisive of the three answers.
# Saying where "maybe" lives costs one line instead.
_VOTE_LEGEND = (
    "React with the letter of each time that works for you — you can pick "
    "several.\n**Removing** a reaction records a **no** for that time, not a "
    "blank. For **maybe**, vote in Quest Board."
)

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

# Embed accent colours.
_COLOR_PROPOSED = 0x5865F2    # Discord blurple
_COLOR_CONFIRMED = 0x57F287   # Green
_COLOR_REMINDER = 0xF0A500    # Amber
_COLOR_CANCELLED = 0xED4245   # Red
_COLOR_COMPLETED = 0x99AAB5   # Grey
_COLOR_SUMMARISED = 0x57F287  # Green — summary ready
_COLOR_AT_RISK = 0xE67E22     # Orange — session at risk (below quorum)
_COLOR_REVEAL = 0x9B59B6      # Purple — shelf card revealed to the table
_COLOR_DELETION = 0xED4245    # Red — a recording is about to be deleted for good
_COLOR_FAILED = 0xED4245      # Red — a job finished without producing what it promised

# Transcript accuracy feedback reactions seeded on session_summarised embeds.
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
        "That notification channel ID isn't a Discord channel ID — it must be "
        "digits only. Turn on Developer Mode in Discord, then right-click the "
        "channel and choose Copy Channel ID."
    ),
    "not_found": (
        "Discord has no channel with that ID. It may have been deleted, the ID "
        "may be a typo, or the bot may not be in that server."
    ),
    "forbidden": (
        "The bot isn't allowed to see that channel. Give its role View Channel "
        "permission, or pick a channel it can already see."
    ),
    "not_text": (
        "That ID points at something that isn't a text channel — a voice "
        "channel or a category, most likely. Notifications need a text channel."
    ),
    "cannot_send": (
        "The bot can see that channel but can't post in it. Give its role Send "
        "Messages and Embed Links permission there."
    ),
    "unknown": "Discord refused the request for that channel.",
}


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
        self._redis = None  # lazily initialised on first use
        # campaign_id → the delivery state last successfully reported to Quest
        # Board (#369). Purely a write-suppressor for the happy path: it starts
        # empty every process, so the first success after a restart still
        # reports "ok" and clears a banner an earlier process raised.
        self._delivery_reported: dict[str, str] = {}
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
        event_type = payload.get("event_type", "")
        channel_id_str = payload.get("channel_id", "")
        session_id = payload.get("session_id", "")
        campaign_id = payload.get("campaign_id", "")
        extra = payload.get("extra") or {}
        event_id = payload.get("event_id") or ""

        if event_id and await self._already_handled(event_id):
            log.debug(
                "Skipping already-handled event %s (event_type=%s)",
                event_id,
                event_type,
            )
            return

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

        if not channel_id_str:
            log.warning("Notify payload missing channel_id (event_type=%s)", event_type)
            await self._report_delivery(
                campaign_id,
                state="failing",
                reason="invalid_id",
                channel_id="",
                event_type=event_type,
                message=(
                    "This campaign has no Discord notification channel set, so "
                    "nothing can be posted. Add the channel ID in Edit campaign."
                ),
            )
            return

        _handlers = {
            "session_proposed": self._handle_proposed,
            "session_slate_changed": self._handle_slate_changed,
            "session_confirmed": self._handle_confirmed,
            "session_reminder": self._handle_reminder,
            "session_vote_reminder": self._handle_vote_reminder,
            "session_cancelled": self._handle_cancelled,
            "session_completed": self._handle_session_completed,
            "session_at_risk": self._handle_session_at_risk,
            "session_summarised": self._handle_session_summarised,
            "session_summary_approved": self._handle_summary_approved,
            "vote_update": self._handle_vote_update,
            "shelf_reveal": self._handle_shelf_reveal,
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
            await handler(channel, session_id, extra)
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
        and retrying cannot change it. Only a transient failure (Discord
        erroring) returns False, which leaves the event unmarked so a
        redelivery tries again.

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
                user = await self.bot.fetch_user(user_id)
            except discord.NotFound:
                await self._report_dm(raw_id, "no_shared_server")
                return True
            except discord.HTTPException as exc:
                log.warning("Could not look up a DM recipient (kind=%s): %s", kind, exc)
                return False

        try:
            await user.send(embed=_dm_embed(extra))
        except discord.Forbidden:
            # Discord says the same thing for "DMs closed" and "no server in
            # common"; the member cache can tell them apart, and the fix a
            # person is told about differs.
            status = "closed" if self._shares_a_server(user_id) else "no_shared_server"
            log.info("Discord refused a DM (kind=%s status=%s)", kind, status)
            await self._report_dm(raw_id, status)
            return True
        except discord.HTTPException as exc:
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
                channel = await self.bot.fetch_channel(channel_id)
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

    # ── Event handlers ─────────────────────────────────────────────────────────

    async def _build_poll_embed(
        self, session_id: str, extra: dict, slot_ids: list[str]
    ) -> tuple[discord.Embed, list[str]]:
        """Build the poll embed and the slot order its reactions map to.

        Shared by the first post and every later rebuild (#371), because the
        reaction→slot mapping is *positional*: 🇧 means "the second entry of
        slot_order". An embed and a mapping built by two different code paths
        would eventually disagree, and the failure mode of that disagreement is
        a vote silently recorded against the wrong time.
        """
        title = extra.get("title") or "Untitled Session"
        campaign_name = extra.get("campaign_name") or "Quest Board"

        if len(slot_ids) > len(_SLOT_EMOJIS):
            log.warning(
                "Session %s has %d slots but only %d emoji reactions will be seeded "
                "(slots beyond index %d cannot receive votes).",
                session_id, len(slot_ids), len(_SLOT_EMOJIS), len(_SLOT_EMOJIS) - 1,
            )

        embed = discord.Embed(title=f"📋 New Session Proposed — {title}", color=_COLOR_PROPOSED)
        embed.set_footer(text=campaign_name)

        # Fetch slot details so we can show proposed times in the embed.
        ordered_slot_ids = slot_ids
        try:
            timeslots = await self.bot.api.get_session_timeslots(uuid.UUID(session_id))
            campaign_name = timeslots.campaign_name or campaign_name
            embed.set_footer(text=campaign_name)

            slot_map = {str(s.slot_id): s for s in timeslots.slots}
            # Anything the caller named that Quest Board no longer has is gone
            # (a GM removed it), and anything Quest Board has that the caller
            # did not name is new. Both are normal after a slate edit, so the
            # order is taken from the *caller's* list first, then extended.
            ordered_slot_ids = [sid for sid in slot_ids if sid in slot_map]
            ordered_slot_ids += [
                str(s.slot_id) for s in timeslots.slots
                if str(s.slot_id) not in ordered_slot_ids
            ]
            ordered_slot_ids = ordered_slot_ids[: len(_SLOT_EMOJIS)]

            for i, sid in enumerate(ordered_slot_ids):
                slot = slot_map[sid]
                emoji = _SLOT_EMOJIS[i]
                ts = int(slot.proposed_time.replace(tzinfo=timezone.utc).timestamp()
                         if slot.proposed_time.tzinfo is None
                         else slot.proposed_time.timestamp())
                embed.add_field(
                    name=f"{emoji} Option {chr(ord('A') + i)}",
                    value=f"<t:{ts}:F>\n<t:{ts}:R>",
                    inline=True,
                )
        except Exception as exc:
            log.warning(
                "Could not fetch timeslots for the poll (session_id=%s): %s",
                session_id, exc,
            )
            embed.description = (
                f"{len(slot_ids)} time slot(s) available — react to vote!"
                if slot_ids
                else "React to vote on the proposed times."
            )

        embed.add_field(name="How to vote", value=_VOTE_LEGEND, inline=False)
        _add_quest_board_link(embed, extra)
        return embed, ordered_slot_ids

    async def _handle_proposed(
        self, channel: discord.TextChannel, session_id: str, extra: dict
    ) -> None:
        """Post a session_proposed embed with time-slot fields and seed reactions."""
        slot_ids: list[str] = extra.get("slot_ids") or []
        embed, ordered_slot_ids = await self._build_poll_embed(
            session_id, extra, slot_ids
        )

        message = await channel.send(embed=embed)

        # Seed one reaction per slot, in order.
        for i in range(min(len(ordered_slot_ids), len(_SLOT_EMOJIS))):
            await message.add_reaction(_SLOT_EMOJIS[i])
            await asyncio.sleep(0.5)  # stay comfortably inside Discord rate limits

        await self._store_message_map(
            message.id, session_id, ordered_slot_ids, channel_id=channel.id
        )
        log.info(
            "Posted session_proposed (session_id=%s message_id=%d slots=%d)",
            session_id, message.id, len(ordered_slot_ids),
        )

    async def _handle_slate_changed(
        self, channel: discord.TextChannel, session_id: str, extra: dict
    ) -> None:
        """Rebuild an open poll after the GM added or removed one time slot (#371).

        Until now the only way to change a live slate was "Reopen for voting",
        which threw the whole thing away along with every vote already cast. A
        single-slot edit keeps the votes — but it leaves the Discord poll listing
        the old options, and the reaction→slot mapping is positional, so a
        removed slot silently shifts every letter after it onto a different time.
        Editing the message and rewriting the mapping together is what keeps the
        two halves of one poll telling the same story.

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
            message = await target.fetch_message(int(pointer["message_id"]))
        except Exception as exc:
            log.warning(
                "Could not fetch the poll message for session %s: %s", session_id, exc
            )
            return

        previous = await self.get_message_mapping(message.id) or {}
        embed, ordered_slot_ids = await self._build_poll_embed(
            session_id, extra, list(previous.get("slot_order") or [])
        )
        await message.edit(embed=embed)

        # Mapping first, reactions second. A reaction arriving between the two
        # is then read against the *new* slate, which the embed already shows;
        # the other order would resolve it against a slate nobody can see.
        await self._store_message_map(
            message.id, session_id, ordered_slot_ids, channel_id=target.id
        )

        wanted = _SLOT_EMOJIS[: len(ordered_slot_ids)]
        for emoji in wanted:
            try:
                await message.add_reaction(emoji)
                await asyncio.sleep(0.5)
            except Exception as exc:
                log.warning("Could not seed %s on the rebuilt poll: %s", emoji, exc)
        # Letters past the end of the new slate would map to nothing at all, so
        # they are cleared rather than left as dead buttons.
        for emoji in _SLOT_EMOJIS[len(ordered_slot_ids):]:
            try:
                await message.clear_reaction(emoji)
            except Exception:
                pass

        log.info(
            "Rebuilt poll for session %s (message_id=%s slots=%d)",
            session_id, message.id, len(ordered_slot_ids),
        )

    async def _close_poll_message(self, session_id: str, extra: dict) -> None:
        """Relabel a session's poll so it stops inviting reactions (#371).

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

            embed = message.embeds[0]
            embed.color = _COLOR_COMPLETED
            if embed.title and not embed.title.startswith("🔒"):
                embed.title = f"🔒 Voting closed — {embed.title.split('—', 1)[-1].strip()}"

            # The option list stays: it is the record of what the table was
            # actually asked, and the winning time means less without it. Only
            # the instructions go, because they are the part that is now false.
            kept = [
                f for f in embed.fields
                if f.name not in {"How to vote", "Quest Board"}
            ]
            embed.clear_fields()
            for field in kept:
                embed.add_field(name=field.name, value=field.value, inline=field.inline)

            when = _short_time_phrase(extra.get("confirmed_time"))
            embed.add_field(
                name="Voting is closed",
                value=(
                    f"This session is confirmed{when}. Reactions here are no "
                    "longer counted."
                ),
                inline=False,
            )
            _add_quest_board_link(embed, extra)
            await message.edit(embed=embed)
        except Exception as exc:
            log.debug("Could not close the poll for session %s: %s", session_id, exc)

    async def _handle_confirmed(
        self, channel: discord.TextChannel, session_id: str, extra: dict
    ) -> None:
        """Post a session_confirmed embed with attendance RSVP reactions."""
        title = extra.get("title") or "Untitled Session"
        campaign_name = extra.get("campaign_name") or "Quest Board"

        embed = discord.Embed(
            title=f"✅ Session Confirmed — {title}", color=_COLOR_CONFIRMED
        )
        _add_time_field(embed, extra.get("confirmed_time"), "When")
        embed.add_field(
            name="Attendance",
            value="React ✅ if you'll be there, ❌ if you can't make it.",
            inline=False,
        )
        _add_quest_board_link(embed, extra)
        embed.set_footer(text=campaign_name)

        message = await channel.send(embed=embed)

        # Seed RSVP reactions and store the message → session mapping so the
        # voting cog can call put_attendance when players react.
        for emoji in _ATTENDANCE_EMOJIS:
            await message.add_reaction(emoji)
            await asyncio.sleep(0.5)

        await self._store_message_map(
            message.id, session_id, [], map_type="attendance", channel_id=channel.id
        )
        # The poll that produced this decision is still sitting in the channel
        # looking open (#371). Say so on the message itself, so it stops asking
        # for votes the backend will now refuse.
        await self._close_poll_message(session_id, extra)
        log.info("Posted session_confirmed (session_id=%s message_id=%d)", session_id, message.id)

    async def _handle_reminder(
        self, channel: discord.TextChannel, session_id: str, extra: dict
    ) -> None:
        """Post a session_reminder embed.

        On the FINAL pre-session reminder only, the backend may attach a
        "Previously on..." recap (#110): ``recap_excerpt`` (the last approved
        session summary, already truncated server-side) and/or
        ``open_threads`` (a short list of player-visible open quest titles).
        Both are optional — when neither key is present the embed is exactly
        as before.
        """
        hours_until = extra.get("hours_until") or 0
        label = _reminder_label(hours_until)
        title = extra.get("title") or "Untitled Session"
        campaign_name = extra.get("campaign_name") or "Quest Board"

        embed = discord.Embed(
            title=f"⏰ {label} until {title}!",
            color=_COLOR_REMINDER,
        )
        _add_time_field(embed, extra.get("confirmed_time"), "When")

        recap_excerpt = extra.get("recap_excerpt")
        if recap_excerpt:
            embed.add_field(
                name="📖 Previously on…",
                value=str(recap_excerpt)[:1024],
                inline=False,
            )

        open_threads = extra.get("open_threads")
        if open_threads:
            value = "\n".join(f"• {t}" for t in open_threads)
            embed.add_field(
                name="🧵 Open threads",
                value=value[:1024],
                inline=False,
            )

        _add_quest_board_link(embed, extra)
        embed.set_footer(text=campaign_name)
        fit_embed(embed)

        await channel.send(embed=embed)
        log.info(
            "Posted session_reminder (session_id=%s hours_until=%s)", session_id, hours_until
        )

    async def _handle_vote_reminder(
        self, channel: discord.TextChannel, session_id: str, extra: dict
    ) -> None:
        """Ping linked players who have not voted on a proposed session."""
        title = extra.get("title") or "Untitled Session"
        campaign_name = extra.get("campaign_name") or "Quest Board"
        discord_user_ids = [
            str(uid) for uid in (extra.get("discord_user_ids") or []) if uid
        ]
        unlinked_names: list[str] = extra.get("unlinked_names") or []
        nonresponder_count = extra.get("nonresponder_count") or (
            len(discord_user_ids) + len(unlinked_names)
        )

        mention_ids = discord_user_ids[:40]
        mention_content = " ".join(f"<@{uid}>" for uid in mention_ids)

        embed = discord.Embed(
            title=f"Vote reminder - {title}",
            description="Please vote on the next session when you have a moment.",
            color=_COLOR_REMINDER,
        )
        # This template's bespoke link field was the only one in the cog; it is
        # now the shared helper every other template calls (#391).
        _add_quest_board_link(embed, extra)
        embed.add_field(
            name="Waiting on",
            value=f"{nonresponder_count} player{'s' if nonresponder_count != 1 else ''}",
            inline=True,
        )
        if len(discord_user_ids) > len(mention_ids):
            embed.add_field(
                name="Additional linked players",
                value=(
                    f"{len(discord_user_ids) - len(mention_ids)} more could not "
                    "be mentioned in one message."
                ),
                inline=True,
            )
        if unlinked_names:
            names = unlinked_names[:10]
            overflow = len(unlinked_names) - len(names)
            value = "\n".join(names)
            if overflow:
                value += f"\n...and {overflow} more"
            # Naming the remedy (#392): this field listed people who cannot be
            # reminded and left it at that, so the one action that would fix it
            # went unsaid to the very people who needed to take it.
            value += "\n\nRun `/link` in this server to connect your account."
            embed.add_field(name="Not linked in Discord", value=value, inline=False)
        embed.set_footer(text=campaign_name)

        await channel.send(content=mention_content or None, embed=embed)
        log.info(
            "Posted session_vote_reminder (session_id=%s linked=%d unlinked=%d)",
            session_id,
            len(discord_user_ids),
            len(unlinked_names),
        )

    async def _handle_cancelled(
        self, channel: discord.TextChannel, session_id: str, extra: dict
    ) -> None:
        """Post a session_cancelled embed."""
        title = extra.get("title") or "Untitled Session"
        campaign_name = extra.get("campaign_name") or "Quest Board"

        embed = discord.Embed(
            title=f"❌ Session Cancelled — {title}",
            color=_COLOR_CANCELLED,
        )
        _add_quest_board_link(embed, extra)
        embed.set_footer(text=campaign_name)

        await channel.send(embed=embed)
        log.info("Posted session_cancelled (session_id=%s)", session_id)

    async def _handle_session_completed(
        self, channel: discord.TextChannel, session_id: str, extra: dict
    ) -> None:
        """Post a session_completed embed; prompt GM to record if no summary exists."""
        title = extra.get("title") or "Untitled Session"
        campaign_name = extra.get("campaign_name") or "Quest Board"
        attended: list[str] = extra.get("attended") or []
        absent: list[str] = extra.get("absent") or []

        embed = discord.Embed(
            title=f"🎲 Session Complete — {title}",
            color=_COLOR_COMPLETED,
        )
        embed.set_footer(text=campaign_name)

        # Attendance summary (only shown when attendance was recorded via reactions).
        if attended:
            names = attended[:10]
            overflow = len(attended) - len(names)
            value = "\n".join(f"✅ {n}" for n in names)
            if overflow:
                value += f"\n*…and {overflow} more*"
            embed.add_field(name=f"Present ({len(attended)})", value=value, inline=True)
        if absent:
            names = absent[:10]
            overflow = len(absent) - len(names)
            value = "\n".join(f"❌ {n}" for n in names)
            if overflow:
                value += f"\n*…and {overflow} more*"
            embed.add_field(name=f"Absent ({len(absent)})", value=value, inline=True)

        # Check whether a summary already exists; if not, nudge the GM. The
        # backend sends only an approved one (D96); one awaiting approval is
        # said so, rather than nudging the GM to record a session they did.
        try:
            summary_resp = await self.bot.api.get_session_summary(uuid.UUID(session_id))
            if summary_resp.summary:
                embed.description = summary_resp.summary[:500] + (
                    "…" if len(summary_resp.summary) > 500 else ""
                )
            elif summary_resp.summary_status == "awaiting_approval":
                embed.add_field(
                    name="Recap",
                    value="Waiting for the GM's approval.",
                    inline=False,
                )
            else:
                embed.add_field(
                    name="No recap yet",
                    value="Use `/record` to upload a session recording, or `/recap` to add notes.",
                    inline=False,
                )
        except Exception as exc:
            log.warning(
                "Could not fetch summary for session_completed (session_id=%s): %s",
                session_id, exc,
            )

        _add_quest_board_link(embed, extra)

        await channel.send(embed=embed)
        log.info("Posted session_completed (session_id=%s)", session_id)

    async def _handle_session_at_risk(
        self, channel: discord.TextChannel, session_id: str, extra: dict
    ) -> None:
        """Post a GM-facing warning that a confirmed session is below quorum."""
        title = extra.get("title") or "Untitled Session"
        campaign_name = extra.get("campaign_name") or "Quest Board"
        likely = extra.get("likely_attendance")
        quorum = extra.get("quorum")

        if likely is not None and quorum is not None:
            description = (
                f"Only **{likely}** of the party are expected, "
                f"below the quorum of **{quorum}**."
            )
        else:
            description = "Expected attendance has fallen below the quorum."

        embed = discord.Embed(
            title=f"⚠️ Session at risk — {title}",
            description=description,
            color=_COLOR_AT_RISK,
        )
        _add_time_field(embed, extra.get("confirmed_time"), "When")
        embed.add_field(
            name="What now?",
            value="Consider rescheduling or rallying the party in Quest Board.",
            inline=False,
        )
        _add_quest_board_link(embed, extra)
        embed.set_footer(text=campaign_name)

        await channel.send(embed=embed)
        log.info(
            "Posted session_at_risk (session_id=%s likely=%s quorum=%s)",
            session_id,
            likely,
            quorum,
        )

    async def _handle_audio_deletion_pending(
        self, channel: discord.TextChannel, session_id: str, extra: dict
    ) -> None:
        """Warn that a recording is about to be deleted for good (#402).

        Sent once per trip through the trash, not daily — the backend holds the
        sent-marker. This is the only notice a GM gets, so it says what will go,
        when, and what to do, and it says plainly when the recording is the only
        copy of anything for that session (a failed transcription produced no
        transcript to fall back on).
        """
        title = extra.get("title") or "Untitled Session"
        campaign_name = extra.get("campaign_name") or "Quest Board"
        failed = bool(extra.get("processing_failed"))

        description = (
            "This session's **recording** is scheduled for permanent deletion."
        )
        if failed:
            description += (
                "\n\nTranscription failed for this session, so there is **no "
                "transcript** — the recording is the only copy of it."
            )

        embed = discord.Embed(
            title=f"🗑️ Recording about to be deleted — {title}",
            description=description,
            color=_COLOR_DELETION,
        )
        _add_time_field(embed, extra.get("deletion_at"), "Deleted after")
        embed.add_field(
            name="Keep it?",
            value=(
                "Open the session in Quest Board and restore the audio, or ask "
                "an admin to. Doing nothing lets it be removed."
            ),
            inline=False,
        )
        _add_quest_board_link(embed, extra)
        embed.set_footer(text=campaign_name)

        await channel.send(embed=embed)
        log.info(
            "Posted audio_deletion_pending (session_id=%s failed=%s)",
            session_id,
            failed,
        )

    async def _handle_shelf_reveal(
        self, channel: discord.TextChannel, session_id: str, extra: dict
    ) -> None:
        """Post a shelf card the GM has revealed to the table (#245).

        The backend sends only the card's player-safe layer — the GM-only side of
        the card never leaves Quest Board — so this handler posts `player_text`
        verbatim and must not try to enrich it from any other source.
        """
        title = extra.get("title") or "Untitled"
        player_text = extra.get("player_text") or ""
        campaign_name = extra.get("campaign_name") or "Quest Board"

        if not player_text:
            log.warning(
                "Skipping shelf_reveal with empty player_text (session_id=%s)",
                session_id,
            )
            return

        embed = discord.Embed(
            title=f"🔎 {title}",
            description=player_text,
            color=_COLOR_REVEAL,
        )
        # A link is not an enrichment of player_text: the card's GM-only side
        # stays in Quest Board, and this points at the session, not the card.
        _add_quest_board_link(embed, extra)
        embed.set_footer(text=campaign_name)

        await channel.send(embed=embed)
        # Never log the revealed text itself — same rule as transcripts/summaries.
        log.info(
            "Posted shelf_reveal (session_id=%s chars=%d)",
            session_id,
            len(player_text),
        )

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
            return await self.bot.api.get_file(uuid.UUID(file_id))
        except Exception as exc:  # noqa: BLE001 — network/HTTP, told plainly
            log.warning("Could not fetch handout file %s: %s", file_id, exc)
            return "failed"

    def _handout_discord_file(self, data: bytes, filename: str) -> discord.File | None:
        """A Discord attachment for *data*, or ``None`` when it is over
        Discord's own upload cap — the caller then says where to read it
        instead of trying to attach it."""
        if len(data) > self._DISCORD_UPLOAD_LIMIT:
            return None
        import io

        return discord.File(io.BytesIO(data), filename=filename)

    async def _handle_handout_shown(
        self, channel: discord.TextChannel, session_id: str, extra: dict
    ) -> None:
        """Post a handout to the campaign's channel (D61, §3.8).

        Fetches the file from Quest Board rather than trusting anything in
        the payload to be the file itself — the backend already decided this
        reveal is live; this only carries an id to fetch. A file over
        Discord's upload cap is announced with a link instead of attached.
        """
        title = extra.get("title") or "A handout"
        url = extra.get("url")
        file_id = extra.get("file_id") or ""

        fetched = await self._fetch_handout_file(file_id)
        if fetched == "failed":
            # Transient — the main dispatcher's `except Exception` (in
            # on_bot_notify) leaves this event unmarked, so a redelivery
            # tries again, the same as a channel lookup failure would.
            raise RuntimeError(f"Could not fetch handout file {file_id!r}")
        embed = discord.Embed(title=f"📎 {title}", color=_COLOR_REVEAL)
        if url:
            embed.add_field(name="Read it in Quest Board", value=url, inline=False)

        discord_file = None
        if fetched is not None:
            data, filename = fetched
            discord_file = self._handout_discord_file(data, filename)
            if discord_file is None:
                embed.description = (
                    "This file is too large to attach here — read it in "
                    "Quest Board."
                )
        else:
            embed.description = "This handout is no longer available."

        if discord_file is not None:
            await channel.send(embed=embed, file=discord_file)
        else:
            await channel.send(embed=embed)
        log.info("Posted handout_shown to channel (title=%r)", title)

    async def _handle_handout_dm(self, extra: dict) -> bool:
        """DM a handout to each named person instead of posting it to the
        channel ("a handout for one player is posted to them, not the
        channel", 6d:644). Returns whether it is done, the same true/false
        meaning as ``_handle_notification_dm``.
        """
        title = extra.get("title") or "A handout"
        url = extra.get("url")
        file_id = extra.get("file_id") or ""
        raw_ids = [str(i) for i in (extra.get("to") or []) if str(i).isdigit()]
        if not raw_ids:
            return True

        fetched = await self._fetch_handout_file(file_id)
        if fetched == "failed":
            return False  # transient — try again on redelivery

        embed = discord.Embed(title=f"📎 {title}", color=_COLOR_REVEAL)
        if url:
            embed.add_field(name="Read it in Quest Board", value=url, inline=False)
        if fetched is None:
            embed.description = "This handout is no longer available."

        ok = True
        for raw_id in raw_ids:
            user_id = int(raw_id)
            user = self.bot.get_user(user_id)
            if user is None:
                try:
                    user = await self.bot.fetch_user(user_id)
                except discord.NotFound:
                    await self._report_dm(raw_id, "no_shared_server")
                    continue
                except discord.HTTPException as exc:
                    log.warning("Could not look up a handout DM recipient: %s", exc)
                    ok = False
                    continue

            discord_file = None
            if fetched is not None:
                data, filename = fetched
                discord_file = self._handout_discord_file(data, filename)

            try:
                if discord_file is not None:
                    await user.send(embed=embed, file=discord_file)
                else:
                    await user.send(embed=embed)
            except discord.Forbidden:
                status = (
                    "closed" if self._shares_a_server(user_id) else "no_shared_server"
                )
                await self._report_dm(raw_id, status)
                continue
            except discord.HTTPException as exc:
                log.warning("Could not send a handout DM: %s", exc)
                ok = False
                continue

            if self._dm_reported.get(raw_id) != "ok":
                await self._report_dm(raw_id, "ok")

        log.info("Sent handout_shown DMs (title=%r recipients=%d)", title, len(raw_ids))
        return ok

    async def _handle_session_summarised(
        self, channel: discord.TextChannel, session_id: str, extra: dict
    ) -> None:
        """Post a session_summarised embed with transcript accuracy feedback reactions.

        Party members react 👍/⚠️/❌ to signal whether the AI summary is
        accurate. The voting cog maps those reactions to put_transcript_feedback
        / delete_transcript_feedback API calls. The GM sees the tally on Quest
        Board before approving the transcript.

        The backend also sends this event when summarisation *failed*, with an
        ``error`` in extra and no summary (#372). That is a different message —
        it must not be announced as "Session Summary Ready", and it must not
        seed feedback reactions, because there is nothing to rate.
        """
        if extra.get("error"):
            await self._post_summary_failed(channel, session_id, extra)
            return

        title = extra.get("title") or "Untitled Session"
        campaign_name = extra.get("campaign_name") or "Quest Board"
        summary = extra.get("summary") or ""

        embed = discord.Embed(
            title=f"📜 Session Summary Ready — {title}",
            description=summary or "No summary was generated.",
            color=_COLOR_SUMMARISED,
        )
        embed.add_field(
            name="Accuracy feedback",
            value="👍 Accurate  •  ⚠️ Minor issues  •  ❌ Inaccurate\n"
                  "React to let the GM know how well the AI captured the session.",
            inline=False,
        )
        # The footer used to end "Full transcript available to GMs on Quest
        # Board" — a signpost with no link, and Discord embed footers cannot
        # hold one. The sentence moves into a field where it can be clicked
        # (#391), and only falls back to the footer when there is no URL.
        linked = _add_quest_board_link(
            embed, extra, label="Full transcript available to GMs on Quest Board"
        )
        embed.set_footer(
            text=campaign_name
            if linked
            else f"{campaign_name} • Full transcript available to GMs on Quest Board"
        )
        fit_embed(embed)

        message = await channel.send(embed=embed)

        for emoji in _FEEDBACK_EMOJIS:
            await message.add_reaction(emoji)
            await asyncio.sleep(0.5)

        await self._store_message_map(
            message.id, session_id, [], map_type="transcript_feedback"
        )
        log.info(
            "Posted session_summarised (session_id=%s message_id=%d)", session_id, message.id
        )

        # Store the message ID on the backend so it can be deleted+reposted on approval.
        try:
            import uuid as _uuid
            await self.bot.api.post_summary_message_id(
                _uuid.UUID(session_id), message.id
            )
        except Exception as exc:
            log.warning(
                "Failed to store summary_message_id for session %s: %s", session_id, exc
            )

    async def _post_summary_failed(
        self, channel: discord.TextChannel, session_id: str, extra: dict
    ) -> None:
        """Post the failure counterpart of session_summarised (#372).

        Announcing a failed transcription as "Session Summary Ready" with the
        body "No summary was generated." told the table nothing was wrong and
        then asked them to rate an empty summary. This says what happened, that
        the recording survived it, and who can do something about it.

        The raw error is logged, never posted: it is an internal exception
        string (endpoint URLs, provider messages) and the channel is the whole
        party.
        """
        error = str(extra.get("error") or "")
        campaign_name = extra.get("campaign_name") or "Quest Board"
        session_url = extra.get("session_url") or ""

        embed = discord.Embed(
            title=f"⚠️ Summary Failed — {_session_label(extra)}",
            description=(
                "Quest Board could not generate a summary for this session.\n\n"
                "The recording has **not** been deleted — a failed session keeps "
                "its audio so it can be run again."
            ),
            color=_COLOR_FAILED,
        )
        embed.add_field(
            name="What now?",
            value=(
                f"A GM can retry from the [session page]({session_url})."
                if session_url
                else "A GM can retry from the session page in Quest Board."
            ),
            inline=False,
        )
        embed.set_footer(text=campaign_name)
        fit_embed(embed)

        await channel.send(embed=embed)
        # No feedback reactions and no message mapping: there is nothing to rate,
        # and a transcript_feedback mapping would attach votes to a non-summary.
        log.warning(
            "Posted session_summarised failure (session_id=%s): %s",
            session_id,
            error,
        )

    async def _handle_summary_approved(
        self, channel: discord.TextChannel, session_id: str, extra: dict
    ) -> None:
        """Delete the draft session_summarised embed and repost the approved summary.

        The approved post has no feedback reactions — the GM has already reviewed it.
        """
        title = extra.get("title") or "Untitled Session"
        campaign_name = extra.get("campaign_name") or "Quest Board"
        summary = extra.get("summary") or ""
        old_message_id = extra.get("summary_discord_message_id")

        # Delete the original draft embed if we have its message ID.
        if old_message_id:
            try:
                old_message = await channel.fetch_message(int(old_message_id))
                await old_message.delete()
            except (discord.NotFound, discord.Forbidden, ValueError) as exc:
                log.warning(
                    "Could not delete draft summary message %s for session %s: %s",
                    old_message_id, session_id, exc,
                )

        embed = discord.Embed(
            title=f"✅ Session Summary Approved — {title}",
            description=summary or "No summary was generated.",
            color=_COLOR_SUMMARISED,
        )
        # Quote board (#116): optional top approved quote. Absent/null when the
        # campaign has highlights_in_discord off or has no quotes — additive, so
        # the embed is unchanged in that case.
        top_quote = extra.get("top_quote")
        if isinstance(top_quote, dict) and top_quote.get("text"):
            quote_speaker = top_quote.get("speaker") or "Unknown"
            embed.add_field(
                name="💬 Quote of the session",
                value=f'"{top_quote["text"]}" — {quote_speaker}',
                inline=False,
            )
        _add_quest_board_link(embed, extra)
        embed.set_footer(text=f"{campaign_name} • Approved by the GM")
        fit_embed(embed)

        await channel.send(embed=embed)
        log.info("Posted approved summary (session_id=%s)", session_id)

    async def _handle_test(
        self, channel: discord.TextChannel, session_id: str, extra: dict
    ) -> None:
        """Post a test embed to confirm the bot is connected to this channel."""
        embed = discord.Embed(
            title="✅ Quest Board is connected",
            description="This channel is correctly configured to receive Quest Board notifications.",
            color=_COLOR_CONFIRMED,
        )
        embed.set_footer(text="Quest Board • Test notification")
        await channel.send(embed=embed)
        log.info("Posted test notification (channel_id=%s)", channel.id)

    async def _handle_vote_update(
        self, channel: discord.TextChannel, session_id: str, extra: dict
    ) -> None:
        """Post a vote_update embed showing current counts for all slots."""
        try:
            timeslots = await self.bot.api.get_session_timeslots(uuid.UUID(session_id))
        except Exception as exc:
            log.warning(
                "Could not fetch timeslots for vote_update (session_id=%s): %s",
                session_id, exc,
            )
            return

        embed = discord.Embed(title="🗳️ Vote Update", color=_COLOR_PROPOSED)
        embed.set_footer(text=timeslots.campaign_name)

        for i, slot in enumerate(timeslots.slots):
            emoji = _SLOT_EMOJIS[i] if i < len(_SLOT_EMOJIS) else f"Option {i + 1}"
            ts = int(slot.proposed_time.replace(tzinfo=timezone.utc).timestamp()
                     if slot.proposed_time.tzinfo is None
                     else slot.proposed_time.timestamp())
            vc = slot.vote_counts
            embed.add_field(
                name=f"{emoji}  <t:{ts}:F>",
                value=f"✅ {vc.yes}  🤔 {vc.maybe}  ❌ {vc.no}",
                inline=True,
            )

        _add_quest_board_link(embed, extra)

        await channel.send(embed=embed)
        log.info("Posted vote_update (session_id=%s slots=%d)", session_id, len(timeslots.slots))


# ── Module-level helpers ───────────────────────────────────────────────────────


def _reminder_label(hours_until: float) -> str:
    """Return a human-readable label for a reminder offset, e.g. '24 hours', '7 days'."""
    if hours_until >= 48:
        days = round(hours_until / 24)
        return f"{days} day{'s' if days != 1 else ''}"
    if hours_until >= 1:
        h = round(hours_until)
        return f"{h} hour{'s' if h != 1 else ''}"
    minutes = round(hours_until * 60)
    return f"{minutes} minute{'s' if minutes != 1 else ''}"


def _add_quest_board_link(
    embed: discord.Embed, extra: dict, *, label: str = "Open in Quest Board"
) -> bool:
    """Add a deep link back to Quest Board, and say whether one was added (#391).

    Every event the backend sends is about something with a page in the web app,
    and until now only the vote reminder said where — leaving the reader of a
    reminder, a vote post or a summary to go and find it. The backend now puts a
    ``session_url`` in ``extra`` for all of them.

    It omits the key when the instance has no ``APP_URL`` configured, rather
    than sending a URL that goes nowhere, so every caller here is unconditional
    and this is the one place that decides what "no link" looks like.
    """
    url = extra.get("session_url") or extra.get("campaign_url")
    if not url:
        return False
    embed.add_field(name="Quest Board", value=f"[{label}]({url})", inline=False)
    return True


def _session_label(extra: dict) -> str:
    """Name a session for a message that has to make sense on its own (#372).

    The happy-path templates fall back to the literal "Untitled Session", which
    is fine next to a summary the reader can recognise. On a failure notice it
    is the worst possible answer: the GM has to work out *which* session broke
    before they can retry it. So an absent title falls through to the campaign,
    then to the session's date, and only then to a generic phrase.
    """
    title = str(extra.get("title") or "").strip()
    if title and title != "Untitled Session":
        return title

    campaign_name = str(extra.get("campaign_name") or "").strip()
    when = _short_date(extra.get("confirmed_time"))
    if campaign_name and when:
        return f"{campaign_name}, {when}"
    if campaign_name:
        return campaign_name
    if when:
        return f"the session on {when}"
    return "your latest session"


def _short_date(iso_str: str | None) -> str:
    """Return an unambiguous, locale-free date for *iso_str*, or "" if unusable."""
    if not iso_str:
        return ""
    try:
        return datetime.fromisoformat(str(iso_str)).strftime("%d %b %Y")
    except (ValueError, TypeError):
        return ""


def _short_time_phrase(iso_str: str | None) -> str:
    """Return " for <t:…:F>" for a confirmed time, or "" when there isn't one.

    Rendered as a Discord timestamp so every reader sees it in their own zone —
    the poll may be read by a table spread across four of them.
    """
    if not iso_str:
        return ""
    try:
        return f" for <t:{int(datetime.fromisoformat(str(iso_str)).timestamp())}:F>"
    except (ValueError, TypeError, OSError):
        return ""


def _add_time_field(embed: discord.Embed, iso_str: str | None, name: str) -> None:
    """Add a Discord-timestamp field to an embed, or skip if the time is missing/invalid."""
    if not iso_str:
        return
    try:
        dt = datetime.fromisoformat(iso_str)
        ts = int(dt.timestamp())
        embed.add_field(name=name, value=f"<t:{ts}:F>\n<t:{ts}:R>", inline=False)
    except (ValueError, OSError):
        embed.add_field(name=name, value=iso_str, inline=False)


#: Why a notification arrived here, on every DM. The drawing's footer (EXT-4).
_DM_FOOTER = (
    "You get these here because you chose Discord in Quest Board's "
    "notification settings."
)


def _dm_embed(extra: dict) -> discord.Embed:
    """A notification DM: the bell's line, the time, a link (D152, #736).

    Deliberately thin. The same line the bell shows, the session's time for
    session news — as a Discord timestamp, so it reads in the reader's own
    zone — and a way back. Never a summary, a transcript or a wiki suggestion:
    a DM is a place nobody chose to keep campaign content.
    """
    line = str(extra.get("line") or "Something new in Quest Board")
    url = str(extra.get("url") or "")
    # An embed link must be absolute; an instance without APP_URL sends a path.
    link = url if url.startswith(("https://", "http://")) else None
    embed = discord.Embed(title=line[:256], url=link, color=_COLOR_PROPOSED)
    _add_time_field(embed, extra.get("when"), "When")
    if link:
        embed.add_field(
            name="Quest Board", value=f"[Open in Quest Board]({link})", inline=False
        )
    campaign_name = str(extra.get("campaign_name") or "").strip()
    footer = f"{campaign_name} · {_DM_FOOTER}" if campaign_name else _DM_FOOTER
    embed.set_footer(text=footer[:2048])
    return embed


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(NotificationsCog(bot))
