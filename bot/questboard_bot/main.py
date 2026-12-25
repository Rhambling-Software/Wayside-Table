"""Wayside Table Bot — entry point.

Starts two concurrent services:
  1. Discord gateway client (discord.py) — handles reactions, slash commands,
     voice recording.
  2. aiohttp HTTP server — handles direct recording commands and compatibility
     /notify calls while Redis pub/sub carries normal bot notifications.
"""

import asyncio
import logging
import os
import secrets
import shutil
import time
import uuid
from pathlib import Path

import aiohttp.web as web
import discord
import httpx
from discord.ext import commands

from questboard_bot.api_client import (
    BOT_CONTRACT_VERSION,
    BOT_EXPECTED_APP_VERSION,
    QuestBoardClient,
)
from questboard_bot.cogs.notifications import CHANNEL_FAILURE_MESSAGES
from questboard_bot.cogs.recording import (
    HANDOFF_MARKER,
    RAW_TRACK_FORMATS,
    RECORDING_MANIFEST,
    TESTS_DIRNAME,
    announce_interrupted_recordings,
    clear_abandoned_tests,
    has_captured_audio,
    read_recording_manifest,
    recover_interrupted_recordings,
    update_recording_manifest,
)
from questboard_bot.config import Settings
from questboard_bot import faces
from questboard_bot.services.recording_status import build_recording_status
from questboard_bot.services.redis_bus import listen_for_bot_notifications

log = logging.getLogger(__name__)

_COGS = [
    "questboard_bot.cogs.notifications",
    "questboard_bot.cogs.linking",
    "questboard_bot.cogs.voting",
    "questboard_bot.cogs.recording",
    "questboard_bot.cogs.sessions",
    "questboard_bot.cogs.help",
    "questboard_bot.cogs.safety",
]

# What Discord shows under the bot's name in the member list. The only place
# the bot could introduce itself without being asked, and it was empty (#373):
# a member who wondered what this account was had nothing to click and no
# command to guess at. While a recording runs it reads "Recording · /help"
# instead (D158); the recording cog switches it, from faces.STATUS_*.
PRESENCE_TEXT = faces.STATUS_IDLE

#: What this build can do beyond the contract, listed on ``GET /identity``
#: (#736). The backend offers a kind of work only to a bot that lists it, so an
#: older bot — which has no list — is never sent an event it would drop.
#: ``dm``: it delivers ``notification_dm`` events.
#: ``record_test``: it runs Test the bot's ``POST /record/test`` (D124, #824),
#: so page 7a can tell a bot too old for it before anyone presses the button.
#: ``rsvp_nudge``: it posts the ``rsvp_nudge`` event (#1158, D302, D303). The
#: backend sends it to a bot that lists this, so an older one is never sent a
#: reminder it would log as an unknown event and drop.
BOT_FEATURES: tuple[str, ...] = ("dm", "record_test", "rsvp_nudge")

_PLACEHOLDER_DISCORD_TOKENS = {
    "",
    "your-bot-token-here",
}


async def run_version_handshake(api: QuestBoardClient) -> None:
    """Verify the bot and backend speak a compatible API contract at startup.

    Decision table:

    * contract versions match, app versions match → log info, proceed.
    * contract versions match, backend app_version differs → log a prominent
      warning, proceed (a differing app_version alone is never fatal).
    * contract versions differ → log an error naming both versions and tell the
      operator to upgrade the other component, then ``raise SystemExit(1)``.
    * backend returns 404 (predates the handshake endpoint) → warn, proceed.
    * network / other error reaching the backend → warn, proceed (a briefly
      unreachable backend must not make the bot un-startable).

    Only a genuine contract-version mismatch aborts startup.
    """
    try:
        meta = await api.get_meta()
    except httpx.HTTPStatusError as exc:
        if exc.response is not None and exc.response.status_code == 404:
            log.warning(
                "Backend predates the version handshake (no /api/bot/meta "
                "endpoint) — skipping the compatibility check and proceeding."
            )
            return
        log.warning(
            "Version handshake request failed (HTTP %s) — proceeding without a "
            "compatibility check.",
            exc.response.status_code if exc.response is not None else "unknown",
        )
        return
    except Exception as exc:
        log.warning(
            "Could not reach the backend for the version handshake at startup "
            "(%s) — proceeding without a compatibility check.",
            exc,
        )
        return

    if meta.bot_contract_version != BOT_CONTRACT_VERSION:
        log.error(
            "Bot/backend API contract version mismatch: this bot expects "
            "contract v%d but the backend speaks contract v%d. Upgrade the "
            "other component so both match. Refusing to start.",
            BOT_CONTRACT_VERSION,
            meta.bot_contract_version,
        )
        raise SystemExit(1)

    if meta.app_version != BOT_EXPECTED_APP_VERSION:
        log.warning(
            "Backend app version %s differs from the bot's expected %s, but the "
            "bot API contract (v%d) matches — proceeding.",
            meta.app_version,
            BOT_EXPECTED_APP_VERSION,
            BOT_CONTRACT_VERSION,
        )
    else:
        log.info(
            "Version handshake OK: backend %s, bot API contract v%d.",
            meta.app_version,
            BOT_CONTRACT_VERSION,
        )


async def _recover_and_announce(bot) -> None:
    """Finish what a crash interrupted, then say so in the channel (#399, #393).

    Order matters: the announcement reports what recovery actually achieved —
    "the audio was recovered and is being transcribed" is a different message
    from "it is safe but has not reached Wayside Table yet", and only the second
    pass can tell which is true.

    Neither call raises by contract; both are wrapped anyway because this runs
    fire-and-forget from ``on_ready`` and an exception here would be logged by
    asyncio as an unhandled task error and nothing else.
    """
    audio_temp_dir = bot.settings.audio_temp_dir
    try:
        await recover_interrupted_recordings(bot, audio_temp_dir)
    except Exception:
        log.exception("Recovery of interrupted recordings failed.")
    try:
        await announce_interrupted_recordings(bot, audio_temp_dir)
    except Exception:
        log.exception("Could not announce interrupted recordings.")


class QuestBoardBot(commands.Bot):
    """Discord bot client with Wayside Table API client attached."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        # Links in posts must point at Wayside Table's own host (#1166). The
        # placeholder default is not an address anyone chose, so it is no rule.
        public = str(settings.questboard_public_url or "")
        faces.set_app_host(None if "questboard.example.com" in public else public)
        self.api = QuestBoardClient(settings.questboard_api_url, settings.bot_api_key)
        self._redis_listener_task: asyncio.Task | None = None
        # Recovery of interrupted recordings runs once per process (#399).
        # on_ready fires again on every gateway reconnect, and converting a
        # four-hour session repeatedly would be pointless work at best.
        self._recovery_started = False
        self._recovery_task: asyncio.Task | None = None
        # Set by `_main` when Discord connectivity never gets past the
        # obvious, non-retryable failures (IS-394): "no token" if it was never
        # attempted, "token refused" if discord.py rejected it. `/identity`
        # reads this to explain "disabled" rather than just leaving the
        # backend to time out guessing why.
        self.discord_disabled_reason: str | None = None

        # MEMBERS is the only privileged intent this bot needs, and it needs it:
        # voice-recv resolves an SSRC to a user through the member cache, so
        # without it a recording cannot be attributed to anyone.
        #
        # MESSAGE_CONTENT was requested until #394 and never read. Every command
        # is a slash command and there is no on_message handler, so it bought
        # nothing — but a self-hoster who missed the Developer Portal toggle got
        # PrivilegedIntentsRequired at startup and, under Compose's restart
        # policy, a crash loop. Do not add it back without a handler that reads
        # message text.
        intents = discord.Intents.default()
        intents.members = True
        # command_prefix is a required argument of commands.Bot even for a bot
        # with no prefix commands — every command here is a slash command.
        # when_mentioned rather than "!": discord.py warns at every startup
        # ("Privileged message content intent is missing, commands may not work
        # as expected") for any prefix it cannot match without MESSAGE_CONTENT,
        # and when_mentioned is the one it exempts, because a mention is
        # readable without the intent. The warning was noise — there are no
        # prefix commands to break — but a warning nobody can act on is exactly
        # what makes a real one easy to miss.
        #
        # The activity is passed here rather than set from on_ready because
        # discord.py sends it in the IDENTIFY payload: it is therefore correct
        # from the first moment the bot appears online, and it survives every
        # reconnect without a handler having to remember to reapply it.
        super().__init__(
            command_prefix=commands.when_mentioned,
            intents=intents,
            activity=discord.Activity(
                type=discord.ActivityType.watching, name=PRESENCE_TEXT
            ),
        )

    async def setup_hook(self) -> None:
        # Verify bot/backend contract compatibility before doing anything else.
        # A contract-version mismatch raises SystemExit(1) and aborts startup.
        await run_version_handshake(self.api)
        for cog in _COGS:
            await self.load_extension(cog)
        await self.tree.sync()
        # Retry before sweeping, never the other way round (#399). A recording
        # whose upload failed is exactly what the sweep used to destroy, so the
        # attempt to rescue it has to come first.
        await _retry_pending_handoffs(self.settings.audio_temp_dir, self.api)
        # Runs exactly once per process (unlike on_ready, which fires on every
        # gateway reconnect/resume) — see _cleanup_audio_temp for why that matters.
        _cleanup_audio_temp(self.settings.audio_temp_dir)
        # Say the quiet part in the log too (#373). The sync is global, and
        # Discord propagates a global command set on its own schedule — up to
        # an hour. An operator watching a brand-new install had no way to tell
        # "the commands have not arrived yet" from "the bot is broken".
        log.info(
            "Cogs loaded and slash commands synced globally. New or changed "
            "commands can take up to an hour to appear in Discord."
        )

    async def on_ready(self) -> None:
        log.info("Logged in as %s (id=%s)", self.user, self.user.id)
        await self._apply_remote_settings()
        if self._redis_listener_task is None or self._redis_listener_task.done():
            self._redis_listener_task = asyncio.create_task(
                listen_for_bot_notifications(self, self.settings.redis_url),
                name="redis-bot-notifications",
            )
        # Deliberately here and not in setup_hook (#399): resolving a speaker's
        # guild nickname needs a warm member cache, which only exists once the
        # gateway is ready, and re-encoding hours of audio must not sit in front
        # of the bot answering commands. Fire-and-forget for the same reason —
        # the task logs its own failures and never raises into on_ready.
        if not self._recovery_started:
            self._recovery_started = True
            self._recovery_task = asyncio.create_task(
                _recover_and_announce(self),
                name="recover-interrupted-recordings",
            )

    async def _apply_remote_settings(self) -> None:
        """Confirm connectivity to Wayside Table at startup.

        Whisper/LLM configuration is managed entirely by the backend; the bot
        has no local AI settings to override.  This call is retained so we get
        an early log warning if the API is unreachable.
        """
        try:
            await self.api.get_bot_settings()
            log.info("Wayside Table API reachable — bot settings confirmed.")
        except Exception as exc:
            log.warning(
                "Could not fetch bot settings from Wayside Table at startup: %s", exc
            )

    async def close(self) -> None:
        # Cancelling mid-recovery is safe: a raw track is only unlinked after
        # its handoff is acked, so an interrupted run finds the same work again
        # on the next start (#399).
        if self._recovery_task is not None:
            self._recovery_task.cancel()
            try:
                await self._recovery_task
            except (asyncio.CancelledError, Exception):
                pass
        if self._redis_listener_task is not None:
            self._redis_listener_task.cancel()
            try:
                await self._redis_listener_task
            except asyncio.CancelledError:
                pass
        await self.api.close()
        await super().close()


# ── HTTP server ────────────────────────────────────────────────────────────────


async def _build_web_app(bot: QuestBoardBot) -> web.Application:
    """Build the aiohttp app that receives incoming calls from Wayside Table."""

    # Pin the request body cap explicitly (this matches aiohttp's own default)
    # so a future aiohttp default change or refactor can't silently drop it —
    # /notify payloads are small JSON events, never audio uploads.
    app = web.Application(client_max_size=1024**2)
    app["bot"] = bot

    async def health(_: web.Request) -> web.Response:
        return web.json_response({"status": "ok"})

    async def identity(request: web.Request) -> web.Response:
        """Report whether this bot is actually signed in to Discord (IS-394).

        Authenticated exactly as /notify is — `/health` answers anyone, which
        is how Admin's old "Connected" check could say so for a bot whose key
        had already been rotated out from under it (headline 3). Never logs
        the key, on the failure path or any other.
        """
        key = request.headers.get("X-Bot-Key", "")
        stored = bot.settings.bot_api_key
        if not stored or not secrets.compare_digest(key, stored):
            return web.json_response({"detail": "Unauthorized"}, status=401)

        # What this build can do, whatever state Discord is in (#736). The
        # backend offers a kind of work only to a bot that lists it here.
        features = list(BOT_FEATURES)

        if bot.is_ready():
            user = bot.user
            return web.json_response(
                {
                    "discord": "ready",
                    "user": str(user) if user is not None else "",
                    "user_id": str(user.id) if user is not None else "",
                    "guild_count": len(bot.guilds),
                    "features": features,
                }
            )

        reason = bot.discord_disabled_reason
        if reason is not None:
            return web.json_response(
                {"discord": "disabled", "reason": reason, "features": features}
            )

        return web.json_response({"discord": "starting", "features": features})

    async def notify(request: web.Request) -> web.Response:
        """Receive a notification event from Wayside Table's Celery tasks.

        Validates the X-Bot-Key header, then dispatches an on_bot_notify
        event on the Discord bot so the notifications cog can handle it.
        """
        key = request.headers.get("X-Bot-Key", "")
        stored = bot.settings.bot_api_key
        if not stored or not secrets.compare_digest(key, stored):
            return web.json_response({"detail": "Unauthorized"}, status=401)

        try:
            payload = await request.json()
        except Exception:
            return web.json_response({"detail": "Invalid JSON"}, status=400)

        bot.dispatch("bot_notify", payload)
        return web.json_response({"detail": "ok"})

    async def record_status(request: web.Request) -> web.Response:
        """Return the active recording state for a guild (GM dashboard polling)."""
        key = request.headers.get("X-Bot-Key", "")
        stored = bot.settings.bot_api_key
        if not stored or not secrets.compare_digest(key, stored):
            return web.json_response({"detail": "Unauthorized"}, status=401)

        guild_id_str = request.rel_url.query.get("guild_id", "")
        if not guild_id_str:
            return web.json_response({"detail": "guild_id is required"}, status=400)

        try:
            guild_id = int(guild_id_str)
        except ValueError:
            return web.json_response({"detail": "Invalid guild_id"}, status=400)

        recording_cog = bot.get_cog("Recording")
        if recording_cog is None or guild_id not in recording_cog._active:
            return web.json_response({"active": False})

        rec = recording_cog._active[guild_id]
        return web.json_response(build_recording_status(bot, rec))

    async def record_start(request: web.Request) -> web.Response:
        """Start a recording from the webapp for a specific session."""
        key = request.headers.get("X-Bot-Key", "")
        stored = bot.settings.bot_api_key
        if not stored or not secrets.compare_digest(key, stored):
            return web.json_response({"detail": "Unauthorized"}, status=401)

        try:
            body = await request.json()
        except Exception:
            return web.json_response({"detail": "Invalid JSON"}, status=400)

        session_id_str = body.get("session_id", "")
        guild_id_str = body.get("guild_id", "")
        # The campaign's channel, for the announcement. A backend since #839
        # leaves it out when the campaign has none, and an older one sends
        # "0": both mean no channel, and start_from_api announces in the voice
        # channel's chat instead.
        channel_id_raw = body.get("channel_id")

        try:
            session_id = uuid.UUID(session_id_str)
            guild_id = int(guild_id_str)
            channel_id = int(channel_id_raw) if channel_id_raw not in (None, "") else None
        except (ValueError, TypeError):
            return web.json_response({"detail": "Invalid session_id, guild_id, or channel_id"}, status=400)
        channel_id = channel_id or None

        recording_cog = bot.get_cog("Recording")
        if recording_cog is None:
            return web.json_response({"detail": "Recording cog not loaded"}, status=503)

        try:
            # started_by: the GM's name for the announcement, from a backend
            # that sends it (lane 10); optional, internal HTTP only.
            started_by = str(body.get("started_by") or "").strip() or None
            # chime: the campaign's chime setting (#1502), from a backend that
            # sends it; absent, the cog reads it from the session's timeslots.
            chime_raw = body.get("chime")
            result = await recording_cog.start_from_api(
                session_id,
                guild_id,
                channel_id,
                started_by=started_by,
                chime_on=None if chime_raw is None else chime_raw is not False,
            )
            return web.json_response({"started": True, **result})
        except RuntimeError as exc:
            return web.json_response({"detail": str(exc)}, status=409)
        except Exception as exc:
            log.exception("Unexpected error starting recording via API: %s", exc)
            return web.json_response({"detail": "Internal error starting recording"}, status=500)

    async def record_stop(request: web.Request) -> web.Response:
        """Stop the active recording for a guild."""
        key = request.headers.get("X-Bot-Key", "")
        stored = bot.settings.bot_api_key
        if not stored or not secrets.compare_digest(key, stored):
            return web.json_response({"detail": "Unauthorized"}, status=401)

        try:
            body = await request.json()
        except Exception:
            return web.json_response({"detail": "Invalid JSON"}, status=400)

        try:
            guild_id = int(body.get("guild_id", ""))
            # Test the bot (D124): stop only that test, never a session.
            test_id = uuid.UUID(body["test_id"]) if body.get("test_id") else None
        except (ValueError, TypeError):
            return web.json_response({"detail": "Invalid guild_id or test_id"}, status=400)

        recording_cog = bot.get_cog("Recording")
        if recording_cog is None:
            return web.json_response({"detail": "Recording cog not loaded"}, status=503)

        try:
            if test_id is None:
                await recording_cog.stop_from_api(guild_id)
            else:
                await recording_cog.stop_from_api(guild_id, test_id)
            return web.json_response({"stopped": True})
        except RuntimeError as exc:
            return web.json_response({"detail": str(exc)}, status=409)
        except Exception as exc:
            log.exception("Unexpected error stopping recording via API: %s", exc)
            return web.json_response({"detail": "Internal error stopping recording"}, status=500)

    async def record_test(request: web.Request) -> web.Response:
        """Test the bot (D124, #824): record a short test for the backend.

        Internal HTTP, like ``/record/start``, and not governed by the bot API
        contract: a backend that finds this route missing (an older bot's 404)
        tells the GM the bot needs updating. Body: ``{test_id, guild_id,
        channel_id?, seconds, campaign_name, started_by}``.
        """
        key = request.headers.get("X-Bot-Key", "")
        stored = bot.settings.bot_api_key
        if not stored or not secrets.compare_digest(key, stored):
            return web.json_response({"detail": "Unauthorized"}, status=401)

        try:
            body = await request.json()
            test_id = uuid.UUID(str(body.get("test_id", "")))
            guild_id = int(body.get("guild_id", ""))
            channel_raw = body.get("channel_id")
            channel_id = int(channel_raw) if channel_raw not in (None, "") else None
            seconds = int(body.get("seconds") or 30)
        except Exception:
            return web.json_response(
                {"detail": "Invalid test_id, guild_id, channel_id or seconds"}, status=400
            )

        recording_cog = bot.get_cog("Recording")
        if recording_cog is None:
            return web.json_response({"detail": "Recording cog not loaded"}, status=503)

        try:
            result = await recording_cog.start_test_from_api(
                test_id,
                guild_id,
                channel_id or None,
                seconds=seconds,
                campaign_name=str(body.get("campaign_name") or "Wayside Table"),
                started_by=str(body.get("started_by") or ""),
                chime_on=body.get("chime") is not False,
            )
            return web.json_response({"started": True, **result})
        except RuntimeError as exc:
            return web.json_response({"detail": str(exc)}, status=409)
        except Exception as exc:
            log.exception("Unexpected error starting a test via API: %s", exc)
            return web.json_response({"detail": "Internal error starting the test"}, status=500)

    async def test_channel(request: web.Request) -> web.Response:
        """Try to post a test message and report what actually happened (#369).

        The GM's "Send test message" button used to publish an event to Redis
        and report success on the *publish* — which is exactly the lie this
        issue is about, since a wrong channel ID fails after that point and
        nobody ever hears. This path is synchronous end to end: it resolves the
        channel, posts, and answers with the outcome, so the button can say
        "sent" only when something was.

        Always 200 on a reachable bot; the verdict is in the body. A transport
        error is Wayside Table's to describe, and a Discord-side failure is not
        the caller's fault, so neither is worth an HTTP error code here.
        """
        key = request.headers.get("X-Bot-Key", "")
        stored = bot.settings.bot_api_key
        if not stored or not secrets.compare_digest(key, stored):
            return web.json_response({"detail": "Unauthorized"}, status=401)

        try:
            body = await request.json()
        except Exception:
            return web.json_response({"detail": "Invalid JSON"}, status=400)

        channel_id_str = str(body.get("channel_id") or "").strip()
        if not channel_id_str:
            return web.json_response({"detail": "channel_id is required"}, status=400)

        cog = bot.get_cog("Notifications")
        if cog is None:
            return web.json_response({"detail": "Notifications cog not loaded"}, status=503)

        channel, failure = await cog._resolve_channel(channel_id_str)
        if channel is None:
            return web.json_response(
                {
                    "ok": False,
                    "reason": failure.reason if failure else "unknown",
                    "message": failure.message if failure else "",
                }
            )

        try:
            # Who pressed it and which campaign, for "Dana sent this test.
            # Posts for The Amberwake Accord will arrive in this channel."
            # (EX-036). Both optional: an older backend sends neither.
            await cog._handle_test(
                channel,
                "",
                {
                    "sent_by": str(body.get("sent_by") or ""),
                    "campaign_name": str(body.get("campaign_name") or ""),
                },
            )
        except discord.Forbidden:
            return web.json_response(
                {
                    "ok": False,
                    "reason": "cannot_send",
                    "message": CHANNEL_FAILURE_MESSAGES["cannot_send"],
                }
            )
        except Exception as exc:
            log.warning("Test message to channel %s failed: %s", channel_id_str, exc)
            return web.json_response(
                {
                    "ok": False,
                    "reason": "unknown",
                    "message": (
                        f"{CHANNEL_FAILURE_MESSAGES['unknown']} "
                        f"({type(exc).__name__})"
                    ),
                }
            )

        return web.json_response({"ok": True, "reason": None, "message": ""})

    async def discord_guilds(request: web.Request) -> web.Response:
        """List the Discord servers the bot shares with a linked user (D226).

        Internal HTTP, like ``/test-channel``: this backs Settings → Discord's
        server picker. The backend resolves *its own* signed-in user's
        verified Discord link before ever calling this — ``user_id`` is never
        taken from Wayside Table's client, only from that link — so the only
        question left here is which of the bot's guilds that Discord account
        is actually in. Never a guild the bot is in but this user isn't: that
        would be handing one group's server list to another group's GM.
        """
        key = request.headers.get("X-Bot-Key", "")
        stored = bot.settings.bot_api_key
        if not stored or not secrets.compare_digest(key, stored):
            return web.json_response({"detail": "Unauthorized"}, status=401)

        try:
            user_id = int(request.rel_url.query.get("user_id", ""))
        except ValueError:
            return web.json_response({"detail": "Invalid user_id"}, status=400)

        guilds = []
        for guild in bot.guilds:
            if guild.get_member(user_id) is None:
                continue
            guilds.append(
                {
                    "id": str(guild.id),
                    "name": guild.name,
                    "member_count": guild.member_count,
                }
            )
        return web.json_response({"guilds": guilds})

    async def discord_channels(request: web.Request) -> web.Response:
        """List the text and voice channels the bot can see in one of a
        linked user's servers (D226).

        Takes the same ``user_id`` the guild list did, and re-checks that this
        user is actually a member of ``guild_id`` — the backend passes
        through whatever ``guild_id`` the picker's client sent, and without
        this re-check a GM could ask about a server that only *looks* like it
        came from their own list. A guild the bot is not in, or that this
        user is not in, answers the same 404: neither is any of this caller's
        business.
        """
        key = request.headers.get("X-Bot-Key", "")
        stored = bot.settings.bot_api_key
        if not stored or not secrets.compare_digest(key, stored):
            return web.json_response({"detail": "Unauthorized"}, status=401)

        try:
            user_id = int(request.rel_url.query.get("user_id", ""))
            guild_id = int(request.rel_url.query.get("guild_id", ""))
        except ValueError:
            return web.json_response({"detail": "Invalid user_id or guild_id"}, status=400)

        guild = bot.get_guild(guild_id)
        if guild is None or guild.get_member(user_id) is None:
            return web.json_response({"detail": "Guild not found"}, status=404)

        me = guild.me
        text_channels = [
            {"id": str(channel.id), "name": channel.name}
            for channel in sorted(guild.text_channels, key=lambda c: c.position)
            if me is None or channel.permissions_for(me).view_channel
        ]
        voice_channels = [
            {"id": str(channel.id), "name": channel.name}
            for channel in sorted(guild.voice_channels, key=lambda c: c.position)
            if me is None or channel.permissions_for(me).view_channel
        ]
        return web.json_response(
            {"text_channels": text_channels, "voice_channels": voice_channels}
        )

    app.router.add_get("/health", health)
    app.router.add_get("/identity", identity)
    app.router.add_post("/notify", notify)
    app.router.add_post("/test-channel", test_channel)
    app.router.add_get("/record/status", record_status)
    app.router.add_post("/record/start", record_start)
    app.router.add_post("/record/stop", record_stop)
    app.router.add_post("/record/test", record_test)
    app.router.add_get("/discord/guilds", discord_guilds)
    app.router.add_get("/discord/channels", discord_channels)

    return app


# ── Audio cleanup ──────────────────────────────────────────────────────────────


_DEFAULT_MIN_ORPHAN_AGE_MINUTES = 60


async def _retry_pending_handoffs(audio_temp_dir: str, api) -> int:
    """Re-submit recordings whose upload failed, before anything sweeps (#399).

    A recording only reaches the backend if one HTTP call succeeds at exactly
    the moment the session ends. A backend restart, a deploy, or a few seconds
    of network trouble was enough to strand it — the GM was told an admin could
    retry from the console, and nothing retried on its own.

    Runs once per process, ahead of :func:`_cleanup_audio_temp`, and is
    deliberately forgiving: a directory that fails again keeps its audio and is
    tried again next start. Nothing here deletes anything.

    Returns the number of directories successfully handed off.
    """

    p = Path(audio_temp_dir)
    if not p.exists():
        return 0

    recovered = 0
    for d in sorted(x for x in p.iterdir() if x.is_dir()):
        if (d / HANDOFF_MARKER).exists():
            continue  # already the backend's
        manifest = read_recording_manifest(d)
        if not manifest or manifest.get("handed_off"):
            continue
        if not manifest.get("retry", True):
            continue  # terminal, e.g. the session already has a transcript
        if not has_captured_audio(d):
            continue  # nothing worth submitting

        try:
            await api.post_audio_tracks(
                session_id=uuid.UUID(manifest["session_id"]),
                session_dir=str(d),
                guild_id=manifest.get("guild_id", ""),
                channel_id=manifest.get("channel_id", ""),
                duration_seconds=int(manifest.get("duration_seconds") or 0),
                uncaptured_member_ids=manifest.get("uncaptured_member_ids") or [],
                t0_utc=manifest.get("t0_utc"),
            )
        except Exception as exc:
            # Including AudioAlreadySubmittedError: the backend declining to
            # overwrite is a final answer, not a transient one, so stop asking.
            terminal = type(exc).__name__ == "AudioAlreadySubmittedError"
            update_recording_manifest(
                d,
                attempts=int(manifest.get("attempts") or 0) + 1,
                last_error=str(exc)[:500],
                retry=not terminal,
            )
            log.warning(
                "Retry of pending handoff for %s failed (%s). Audio kept.",
                d.name,
                type(exc).__name__,
            )
            continue

        try:
            (d / HANDOFF_MARKER).write_text(manifest["session_id"])
        except OSError as exc:
            # setup_hook awaits this, so a full disk must not escape it (#1619):
            # the bot would exit, restart and submit the same session again.
            log.warning("Could not mark %s as handed off: %s", d.name, exc)
        update_recording_manifest(d, handed_off=True, last_error=None)
        recovered += 1
        log.info("Recovered pending recording %s on startup.", d.name)

    if recovered:
        log.info("Handed off %d recording(s) that a previous run could not.", recovered)
    return recovered


# Written beside the tracks to describe them. They are nothing without the audio
# they describe, so they don't keep a directory alive by themselves.
_SESSION_DIR_NOTES = frozenset({"speakers.json", RECORDING_MANIFEST})


def _holds_nothing(session_dir: Path, cutoff: float) -> bool:
    """Can *session_dir* be proved to have nothing in it to lose?

    The volume is shared. The backend keeps an in-person recording in
    ``{session_id}/room/``, in parts and in formats this process never writes,
    and marks nothing (#1580). So this looks at every depth and at every kind
    of file, and any it does not recognise as empty is a reason to keep the lot.
    Something changed since *cutoff* is one too: adding to a folder inside
    leaves the session directory's own time as it was.
    """

    def unreadable(exc: OSError) -> None:
        raise exc

    try:
        # os.walk rather than rglob, which skips what it may not read and would
        # call an unreadable folder an empty one.
        for root, dirs, files in os.walk(session_dir, onerror=unreadable):
            folder = Path(root)
            for name in (*dirs, *files):
                if (folder / name).lstat().st_mtime >= cutoff:
                    return False
            for name in files:
                if folder == session_dir and name in _SESSION_DIR_NOTES:
                    continue
                if (folder / name).lstat().st_size > 0:
                    return False
    except OSError:
        return False
    return True


def _cleanup_audio_temp(
    audio_temp_dir: str, min_age_minutes: float = _DEFAULT_MIN_ORPHAN_AGE_MINUTES
) -> None:
    """Delete audio scratch that provably holds nothing, and only that.

    The recording architecture writes per-speaker WAVs into per-session
    subdirectories ({audio_temp}/{session_id}/*.wav) alongside a speakers.json.
    The backend keeps an in-person recording in the same place, under
    {audio_temp}/{session_id}/room/; that one was never the bot's to mark or
    to hand off, and it is never the bot's to delete.

    A crash can leave those behind, and clearing genuinely empty ones keeps the
    volume tidy.

    **This function used to reason that "the backend never received the upload
    so there is nothing to preserve", and that sentence was wrong in the way
    that costs a session (#399).** An upload the backend never received is
    exactly the case where the bot holds the *only* copy. Four ordinary
    situations produced a real, non-empty recording that had never been handed
    off — a failed POST, a crash between the ack and the marker write, a crash
    mid-recording, and #397's branch that declines to overwrite an existing
    transcript — and this swept all of them an hour later. In two of those the
    bot had just told the GM in the channel that the recording was safe.

    So the test is no longer "is it marked and old" but **"can I prove there is
    nothing here to lose"**. A directory with any non-empty file in it, at any
    depth, stays, marked or not, and is reported instead (:func:`_holds_nothing`). Disk growth is recoverable; a deleted
    session is not — the same standard #427 settled on for the backend.

    Ownership rule: once RecordingCog._process gets a successful ack from
    POST /audio, it writes a HANDOFF_MARKER file into the session dir — from
    that point the backend owns the directory (process_audio does NOT delete
    it on success; per its own docstring it stays on the volume until a GM
    approves/trashes the session, with the backend's retention
    sweep handling it afterwards). A marked directory is skipped here regardless of
    age — it may legitimately sit for days awaiting Whisper/Celery or GM
    review, and there is no age at which deleting it would be safe.

    Unmarked directories are subject to an age gate (*min_age_minutes*,
    default 60): a directory younger than that at process start may belong
    to a recording still being written, or one that was just handed off and
    hasn't been marked yet — deleting it out from under either would destroy
    real audio. Only an unmarked directory older than the threshold is a
    genuine orphan (the bot crashed before ever reaching the backend).

    Raw intermediate capture tracks (every suffix in RAW_TRACK_FORMATS, and
    *_raw.wav from pre-#321 builds) from an incomplete conversion are also
    removed, subject to the same age gate — but only when they hold no audio.
    Ones that do are left for :func:`recover_interrupted_recordings`, which
    runs after on_ready and finishes the handoff the crash interrupted.

    MP3 files are intentionally left in place — their lifecycle is managed
    by the backend (its retention sweep).
    """
    p = Path(audio_temp_dir)
    if not p.exists():
        return

    removed_files = 0
    removed_dirs = 0
    kept = 0
    cutoff = time.time() - (min_age_minutes * 60)

    # Orphaned raw intermediate capture tracks in the root temp dir. Every
    # suffix a build has ever written is swept, since an upgraded volume may
    # still hold them. The sink's own name was missing here (#1613), so its
    # empty tracks stayed for ever.
    #
    # Age alone is not enough to delete one (#399). The sink writes these
    # incrementally in binary mode, so a bot that died mid-session leaves hours
    # of already-captured speech here — and the previous rule destroyed it on
    # the next restart, calling it an "incomplete conversion". Only a file with
    # nothing in it is genuinely an orphan.
    for pattern in (*(f"*_raw{suffix}" for suffix in RAW_TRACK_FORMATS), "*_raw.wav"):
        for f in p.glob(pattern):
            if f.stat().st_mtime >= cutoff:
                continue
            if has_captured_audio(f):
                kept += 1
                log.warning(
                    "AUDIO_ORPHAN keeping %s (%d bytes) — captured audio from an "
                    "interrupted recording, never handed off. Not deleting; "
                    "recover_interrupted_recordings finalises it once the "
                    "gateway is ready.",
                    f,
                    f.stat().st_size,
                )
                continue
            f.unlink(missing_ok=True)
            removed_files += 1

    # Test the bot's audio (D124) is never a session's: it has its own rule —
    # deleted unless the backend has taken it (D150) — and must not reach the
    # loop below, which would sweep the whole tests/ directory, handed-off
    # tests included, as one empty "session dir".
    removed_dirs += clear_abandoned_tests(audio_temp_dir)

    # Orphaned session subdirectories: UUID-named, holding the bot's per-speaker
    # WAVs, the backend's room/ recording, or both.
    for d in p.iterdir():
        if not d.is_dir() or d.name == TESTS_DIRNAME:
            continue
        if (d / HANDOFF_MARKER).exists():
            continue  # Backend-owned — never swept, regardless of age.
        if d.stat().st_mtime >= cutoff:
            continue

        # The rule that matters (#399): a directory holding audio is never
        # deleted here, marked or not. The marker was only ever written after a
        # successful ack, so four ordinary situations — a failed upload, a crash
        # between the ack and the marker, a crash mid-recording, and #397's
        # "this session already has a transcript" branch — all left a real
        # recording unmarked. Every one of them was swept an hour later, in at
        # least two cases directly after telling the GM the audio was safe.
        #
        # Deletion now requires positive evidence there is nothing to lose,
        # which is the same standard #427 applied on the backend side.
        if not _holds_nothing(d, cutoff):
            kept += 1
            manifest = read_recording_manifest(d)
            log.warning(
                "AUDIO_ORPHAN keeping %s — it isn't empty and was never handed "
                "off by the bot (last error: %s). Not deleting.",
                d,
                (manifest or {}).get("last_error", "unknown"),
            )
            continue

        shutil.rmtree(d, ignore_errors=True)
        removed_dirs += 1

    if removed_files or removed_dirs or kept:
        log.info(
            "Audio sweep: removed %d empty capture file(s) and %d empty session "
            "dir(s) from %s; kept %d item(s) holding real audio",
            removed_files,
            removed_dirs,
            audio_temp_dir,
            kept,
        )


def _discord_bot_enabled(token: str | None) -> bool:
    """Return whether Discord connectivity should be started."""
    normalized = (token or "").strip()
    return normalized.lower() not in _PLACEHOLDER_DISCORD_TOKENS


async def _run_discord_bot(bot: commands.Bot, token: str) -> bool:
    """Run the gateway client; return False if it could not start at all.

    Both failures caught here are configuration mistakes in the Discord
    Developer Portal, and neither is retryable: reconnecting with the same bad
    token or the same missing intent fails identically, for ever. Letting the
    exception escape would end the process, and Compose restarts the container
    regardless of exit code — so the operator's log fills with identical
    tracebacks and the one line that says what to fix scrolls away. Returning
    False instead lets the caller park with the HTTP server still serving
    /health.

    PrivilegedIntentsRequired cannot be raised by the intents this bot requests
    today — MESSAGE_CONTENT was dropped in #394 and MEMBERS is genuinely
    needed — so this is here for the next intent someone adds, and to make the
    failure legible rather than a crash loop if a portal toggle is ever
    switched off under a running deployment.
    """
    try:
        async with bot:
            await bot.start(token)
    except discord.LoginFailure:
        log.exception("Discord bot disabled because DISCORD_BOT_TOKEN is invalid.")
        return False
    except discord.PrivilegedIntentsRequired:
        log.error(
            "Discord bot disabled: this bot's application is missing a "
            "privileged gateway intent. Enable it in the Discord Developer "
            "Portal under Applications → your app → Bot → Privileged Gateway "
            "Intents (this bot needs SERVER MEMBERS INTENT; it does not need "
            "MESSAGE CONTENT INTENT), then restart the bot container. The "
            "rest of Wayside Table is unaffected."
        )
        return False
    return True


# ── Entrypoint ─────────────────────────────────────────────────────────────────


async def _main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s — %(message)s",
    )

    settings = Settings()

    bot = QuestBoardBot(settings)
    app = await _build_web_app(bot)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, settings.http_host, settings.http_port)

    log.info(
        "Starting HTTP server on %s:%d", settings.http_host, settings.http_port
    )
    try:
        await site.start()

        if not _discord_bot_enabled(settings.discord_bot_token):
            log.warning(
                "Discord bot disabled because DISCORD_BOT_TOKEN is not configured."
            )
            bot.discord_disabled_reason = "no token"
            await asyncio.Event().wait()
            return

        if not await _run_discord_bot(bot, settings.discord_bot_token):
            # Keep the HTTP server up so /health still answers and the one
            # useful log line stays at the tail of the log, rather than exiting
            # into Compose's restart policy and a loop of identical tracebacks.
            bot.discord_disabled_reason = "token refused"
            await asyncio.Event().wait()
    finally:
        await runner.cleanup()


def main() -> None:
    asyncio.run(_main())


if __name__ == "__main__":
    main()
