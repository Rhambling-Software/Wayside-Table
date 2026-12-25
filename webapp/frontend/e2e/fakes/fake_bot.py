"""A fake Wayside Table bot for the journeys harness (#726).

It stands in for ``bot/questboard_bot/main.py``: the same HTTP routes with
the same ``X-Bot-Key`` check and response shapes, **and** the same Redis stream
consumer. The real bot is not started by the e2e stack because it would need a
Discord gateway connection and a real guild, which no CI runner has and no test
should depend on.

What it adds is a **record**. Everything the backend asks of it, over either
path, is appended to a list a test reads back at ``GET /__e2e/requests``. That is
how a journey asserts "and Discord was told", which is otherwise invisible: the
product's own evidence that it notified anybody is a log line in a container.

**Both paths, because there are two and the important one is not HTTP.** A
notification for a campaign with a ``guild_id`` is published to the durable Redis
stream ``qb:bot:events`` (``app/services/bot_pubsub.publish_bot_event``), which
the real bot consumes through a consumer group; HTTP ``/notify`` is a fast path
only some tasks use. A fake listening on HTTP alone would see nothing at all for
the ordinary case, and a journey asserting "the player was notified" would be
asserting against silence. So this consumes the stream too, under the group name
the real bot uses, and records each event beside the HTTP calls with a
``"path": "stream:qb:bot:events"``.

**It records, as the real bot does (lane 5, #731).** The backend never asks
the bot whether it is recording: it reads the status the bot *publishes* —
``SET qb:recording:{guild}:status`` (15-second expiry) and ``PUBLISH
recording:{guild}``, every two seconds (``cogs/recording.py``,
``_status_publisher``) — and so do the recording panel, Table mode's bar, the
live bar and the quick note's stamp. A fake that answered ``/record/start``
with ``{"started": true}`` and published nothing left every one of them saying
"Not recording" after Start. So ``/record/start`` keeps a recording per Discord
server and publishes its status on the same keys, in the shape
``services/recording_status.build_recording_status`` builds, until
``/record/stop`` publishes ``{"active": false}``. A second start on a server
already recording is the real bot's 409, with its words.

Who is "in the voice channel" is the fiction's: on J4's campaign's server its
``table.voices``, and anywhere else the two speakers of ``recording.tracks``
(``identities.json``), all there, each with ``in_channel`` — which is what the
backend counts "1 of 1 here" from (D120), through the players' verified
Discord links.

Deliberately *not* modelled: Discord itself. ``/test-channel`` always says the
channel is fine and a recording always starts, because their failure modes
belong to Discord and a journey that needs one should ask for it explicitly —
see ``POST /__e2e/next-response`` for how. And no session audio: a session's
stop hands nothing to the backend. That handoff is J5's, and the seed plays it.

**Test the bot (D124).** ``/record/test`` records a test the same way: its
status carries ``test_id`` and no ``session_id``, as the real bot's does, and it
stops by itself after its ``seconds`` or on ``/record/stop`` with its
``test_id``. Then it **hands the test over, as the real bot's
``_process_test`` does** (J4b, lane 10): one WAV per voice and a
``speakers.json`` in ``{audio_temp}/tests/{test_id}/``, then ``POST
/api/bot/recording-tests/{id}/audio``. The WAVs are written here, at run time,
by the stdlib ``wave`` module: no audio is committed and none of it is a voice
(repo ``CLAUDE.md``). They are *nearly* silence — a tone far below speech
level — because the backend drops a track with no audible sample in it (#348),
and a test of pure silence could only ever end "Nobody was heard". The fake
transcriber never listens to them; it answers from the file's name. A handoff
the backend refuses with a 404 (the GM closed the test while it recorded) has
its folder deleted, as the real bot deletes it (D150).

**The announcement (D171).** A start answers ``announced_in`` — ``"channel"``
with a campaign channel, ``"voice_chat"`` without — and the live status carries
it too, as the real bot's does. ``POST /__e2e/announce-fails`` makes the *next*
start one whose announcement landed nowhere: the real bot records anyway and
says ``announced_in: null``, which is what the recording panel warns the GM
about.

**The D226 pickers.** ``GET /discord/guilds`` and ``GET /discord/channels``
answer from a small fixed table, keyed by Discord user id
(``DISCORD_PICKER_GUILDS``/``DISCORD_PICKER_CHANNELS``) — there is no Discord
membership to compute here, so the fake just holds the answer the real bot
would compute. A guild the fixture does not list for that user 404s, the same
as the real bot's re-check of actual guild membership.

``POST /__e2e/reset`` stops every recording, handing no test over. The three Playwright projects share
one stack, so a project that died mid-recording would otherwise leave the next
one's Start refused; J4 calls it before it begins.

Runs on the backend image with the script bind mounted; fastapi, uvicorn and
redis are already there. Nothing here imports the product.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import math
import os
import secrets
import shutil
import struct
import time
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import redis.asyncio as aioredis
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

log = logging.getLogger("fake-bot")

BOT_API_KEY = os.environ.get("BOT_API_KEY", "")
PORT = int(os.environ.get("E2E_FAKEBOT_PORT", "8080"))

#: The durable notification path. Names taken from
#: ``bot/questboard_bot/services/redis_bus.py`` — the same stream and the same
#: consumer group, because this *is* the bot as far as the backend is concerned
#: and a different group would leave the real one's entries unacked forever.
REDIS_URL = os.environ.get("REDIS_URL", "redis://redis:6379/0")
BOT_EVENTS_STREAM = "qb:bot:events"
BOT_EVENTS_GROUP = "qb-bot-workers"
BOT_EVENTS_CONSUMER = "e2e-fake-bot"

#: Every request the backend has made, oldest first. Bounded so a stack left
#: running for a day cannot eat its container's memory; 2000 is far more than a
#: journey makes and small enough to stay readable.
_MAX_RECORDED = 2000
_requests: list[dict[str, Any]] = []

#: Queued overrides, by path: ``POST /__e2e/next-response`` pushes one and the
#: next matching call pops it. This is how a journey asks for "the channel is
#: gone" without the fake having to model Discord's permission system.
_queued: dict[str, list[dict[str, Any]]] = {}

#: The live status, on the real bot's keys and at its cadence
#: (``bot/questboard_bot/services/redis_bus.py``, ``cogs/recording.py``).
RECORDING_STATUS_TTL_SECONDS = 15
RECORDING_PUBLISH_EVERY_SECONDS = 2.0

#: Where the backend reads a test's audio, and how to reach the backend: the
#: shared ``audio_temp`` volume and the backend's service name (``.env.e2e``).
AUDIO_ROOT = Path(os.environ.get("AUDIO_TEMP_DIR", "/tmp/questboard-audio"))
BACKEND = os.environ.get("QUESTBOARD_API_URL", "http://backend:8000").rstrip("/")
#: What the bot writes: 16 kHz, mono, 16-bit (repo CLAUDE.md).
SAMPLE_RATE = 16_000
#: One cycle of a 400 Hz tone at an amplitude of 200 in 32767 — about -44 dBFS,
#: far below speech and still above the backend's silent-track floor (#348).
_NEAR_SILENCE = b"".join(
    struct.pack("<h", int(200 * math.sin(2 * math.pi * i / 40))) for i in range(40)
)

#: One-shot: the next start's announcement lands nowhere (D171).
_announce_fails = False

#: The fiction the issuer and the seed read, for who is in the voice channel.
IDENTITIES_PATH = Path(os.environ.get("E2E_IDENTITIES_PATH", "/e2e/identities.json"))


def recording_channel(guild_id: str) -> str:
    return f"recording:{guild_id}"


def recording_status_key(guild_id: str) -> str:
    return f"qb:recording:{guild_id}:status"


def _voices(guild_id: str) -> list[dict[str, str]]:
    """Who the voice channel holds, by Discord id: J4's campaign's ``voices``
    on its own server, and ``recording.tracks`` anywhere else.

    Read per recording rather than at import, so the dev overlay's bind mount
    picks up an edit without a restart. A fiction with no voices is an empty
    channel, which is a real state ("No audio captured yet").
    """
    try:
        fiction = json.loads(IDENTITIES_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        log.warning("no voices for the channel: %s", exc)
        return []
    table = fiction.get("table", {})
    if str(table.get("campaign", {}).get("guild_id")) == guild_id:
        voices = table.get("voices", [])
    else:
        voices = fiction.get("recording", {}).get("tracks", [])
    return [
        {"user_id": str(v["discord_user_id"]), "display_name": v["speaker_name"]}
        for v in voices
        if v.get("discord_user_id") and v.get("speaker_name")
    ]


@dataclass
class _Recording:
    """One Discord server's recording: what the real bot's ``_RecordingSession``
    carries that its status is built from."""

    session_id: str
    guild_id: str
    channel_id: str
    started_at: float = field(default_factory=time.monotonic)
    voices: list[dict[str, str]] = field(default_factory=list)
    publisher: asyncio.Task | None = None
    # Test the bot (D124): set for a test, which has no session.
    test_id: str | None = None
    started_by: str | None = None
    campaign_name: str | None = None
    seconds: int | None = None
    ender: asyncio.Task | None = None
    # "channel", "voice_chat", or None when the announcement landed nowhere
    # and the bot recorded anyway (D171).
    announced_in: str | None = None

    def __post_init__(self) -> None:
        if not self.voices:
            self.voices = _voices(self.guild_id)

    def status(self) -> dict[str, Any]:
        """``build_recording_status``'s shape. Everyone in the channel has been
        heard from the first second: the fake has no audio to be quiet in."""
        elapsed = int(time.monotonic() - self.started_at)
        if self.test_id is not None:
            # A test's shape: ``test_id`` and no ``session_id``.
            return {
                "active": True,
                "test_id": self.test_id,
                "started_by": self.started_by,
                "campaign_name": self.campaign_name,
                "seconds": self.seconds,
                "elapsed_seconds": elapsed,
                "speakers": self._speakers(elapsed),
                "uncaptured_members": [],
                "announced_in": self.announced_in,
            }
        return {
            "active": True,
            "session_id": self.session_id,
            # The real bot asks the backend for the title when it starts; the
            # backend's own start request does not carry one, and nothing a
            # journey reads needs it — the page names the session itself.
            "session_title": None,
            "elapsed_seconds": elapsed,
            "speakers": self._speakers(elapsed),
            "uncaptured_members": [],
            "announced_in": self.announced_in,
        }

    def _speakers(self, elapsed: int) -> list[dict[str, Any]]:
        return [
            {
                **voice,
                "seconds_captured": elapsed,
                "track_seconds": elapsed,
                "in_channel": True,
            }
            for voice in self.voices
        ]


#: The recordings in progress, by Discord server — one each, as the real bot.
_recordings: dict[str, _Recording] = {}
_redis: aioredis.Redis | None = None


async def _publish(guild_id: str, payload: dict[str, Any]) -> None:
    """``redis_bus.publish_recording_status``: cache it, then announce it."""
    if _redis is None:
        return
    encoded = json.dumps(payload)
    try:
        await _redis.set(
            recording_status_key(guild_id), encoded, ex=RECORDING_STATUS_TTL_SECONDS
        )
        await _redis.publish(recording_channel(guild_id), encoded)
    except Exception as exc:  # the real bot logs and carries on, too
        log.warning("could not publish the recording status for %s: %s", guild_id, exc)


async def _keep_publishing(rec: _Recording) -> None:
    """Every two seconds while it records, as ``_status_publisher`` does."""
    while _recordings.get(rec.guild_id) is rec:
        await _publish(rec.guild_id, rec.status())
        await asyncio.sleep(RECORDING_PUBLISH_EVERY_SECONDS)


def _announce(channel_id: str) -> str | None:
    """Where the real bot's announcement landed: the campaign's channel, else
    the voice channel's own chat — or nowhere, once, if a spec asked (D171)."""
    global _announce_fails
    if _announce_fails:
        _announce_fails = False
        return None
    return "channel" if channel_id else "voice_chat"


async def _start(session_id: str, guild_id: str, channel_id: str) -> _Recording:
    rec = _Recording(
        session_id=session_id,
        guild_id=guild_id,
        channel_id=channel_id,
        announced_in=_announce(channel_id),
    )
    _recordings[guild_id] = rec
    # Published before the answer goes back, not two seconds after it: the
    # backend moves the session on (D116) the moment Start returns, and the
    # page reads the status straight after.
    await _publish(guild_id, rec.status())
    rec.publisher = asyncio.create_task(_keep_publishing(rec))
    return rec


async def _start_test(
    test_id: str,
    guild_id: str,
    channel_id: str,
    *,
    seconds: int,
    campaign_name: str | None,
    started_by: str | None,
) -> _Recording:
    rec = _Recording(
        session_id="",
        guild_id=guild_id,
        channel_id=channel_id,
        test_id=test_id,
        started_by=started_by,
        campaign_name=campaign_name,
        seconds=seconds,
        announced_in=_announce(channel_id),
    )
    _recordings[guild_id] = rec
    await _publish(guild_id, rec.status())
    rec.publisher = asyncio.create_task(_keep_publishing(rec))
    rec.ender = asyncio.create_task(_end_test_after(rec))
    return rec


async def _end_test_after(rec: _Recording) -> None:
    """The real bot's ``_end_test``: stop after its seconds, if still running."""
    await asyncio.sleep(rec.seconds or 30)
    if _recordings.get(rec.guild_id) is rec:
        rec.ender = None  # this task is the one finishing; do not cancel it
        await _stop(rec.guild_id)


#: Handoffs in flight, held so the event loop cannot drop one half way.
_handoffs: set[asyncio.Task] = set()


async def _stop(guild_id: str, *, hand_over: bool = True) -> _Recording | None:
    rec = _recordings.pop(guild_id, None)
    if rec is None:
        return None
    if rec.ender is not None:
        rec.ender.cancel()
    if rec.publisher is not None:
        rec.publisher.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await rec.publisher
    await _publish(guild_id, {"active": False})
    if rec.test_id is not None and hand_over:
        task = asyncio.create_task(_hand_over_test(rec))
        _handoffs.add(task)
        task.add_done_callback(_handoffs.discard)
    return rec


def _write_track(path: Path, seconds: int) -> None:
    """One voice's track: generated near-silence, *seconds* long."""
    count = SAMPLE_RATE * max(1, seconds)
    frames = (_NEAR_SILENCE * (count // 40 + 1))[: count * 2]
    with wave.open(str(path), "wb") as track:
        track.setnchannels(1)
        track.setsampwidth(2)
        track.setframerate(SAMPLE_RATE)
        track.writeframes(frames)


def _write_test_audio(rec: _Recording, seconds: int) -> Path:
    """The folder the real bot's ``_process_test`` leaves: a WAV per voice,
    named by Discord id, and ``speakers.json``. Blocking, so on a thread."""
    folder = AUDIO_ROOT / "tests" / str(rec.test_id)
    folder.mkdir(parents=True, exist_ok=True)
    names: dict[str, str] = {}
    for voice in rec.voices:
        _write_track(folder / f"{voice['user_id']}.wav", seconds)
        names[voice["user_id"]] = voice["display_name"]
    (folder / "speakers.json").write_text(json.dumps(names), encoding="utf-8")
    return folder


async def _hand_over_test(rec: _Recording) -> None:
    """``post_recording_test_audio``, as the real bot calls it after a test."""
    seconds = max(1, int(time.monotonic() - rec.started_at))
    try:
        folder = await asyncio.to_thread(_write_test_audio, rec, seconds)
    except OSError as exc:
        log.warning("could not write test %s's audio: %s", rec.test_id, exc)
        return
    body = {
        "path": str(folder),
        "guild_id": rec.guild_id,
        "duration_seconds": seconds,
        "stopped_early": seconds < (rec.seconds or 0) - 1,
        "heard": {
            "speakers": [
                {
                    "discord_user_id": voice["user_id"],
                    "name": voice["display_name"],
                    "seconds": float(seconds),
                }
                for voice in rec.voices
            ],
            "silent": [],
        },
    }
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.post(
                f"{BACKEND}/api/bot/recording-tests/{rec.test_id}/audio",
                json=body,
                headers={"X-Bot-Key": BOT_API_KEY},
            )
    except httpx.HTTPError as exc:
        log.warning("could not hand test %s over: %s", rec.test_id, exc)
        return
    # In the log beside everything the backend asked, so a spec can see the
    # handoff happened and what the backend said to it.
    _record_event(
        "handoff:/api/bot/recording-tests/audio",
        {"test_id": rec.test_id, "answered": response.status_code, **body},
    )
    if response.status_code == 404:
        # The GM closed it while it recorded: the real bot deletes what it
        # captured rather than keep it for nothing (D150).
        shutil.rmtree(folder, ignore_errors=True)


@contextlib.asynccontextmanager
async def lifespan(application: FastAPI):
    """Run the stream consumer alongside the HTTP server, for its whole life."""
    global _redis
    _redis = aioredis.from_url(REDIS_URL, decode_responses=True)
    consumer = asyncio.create_task(_consume_bot_events())
    try:
        yield
    finally:
        consumer.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await consumer
        for guild_id in list(_recordings):
            await _stop(guild_id)
        await _redis.aclose()


app = FastAPI(
    title="Wayside Table e2e fake bot",
    docs_url=None,
    redoc_url=None,
    lifespan=lifespan,
)


def _authorised(request: Request) -> bool:
    """Exactly the check the real bot makes (bot/questboard_bot/main.py)."""
    key = request.headers.get("X-Bot-Key", "")
    if not BOT_API_KEY:
        return False
    return secrets.compare_digest(key, BOT_API_KEY)


async def _record(request: Request) -> dict[str, Any]:
    """Append this request to the log and return its parsed body."""
    body: Any = None
    if request.method != "GET":
        try:
            body = await request.json()
        except Exception:
            body = None
    entry = {
        "at": time.time(),
        "method": request.method,
        "path": request.url.path,
        "query": dict(request.query_params),
        "body": body,
        # The key itself is never recorded — only whether it was right. A fake
        # that logs the shared secret is a fake that leaks it into CI artefacts.
        "authorised": _authorised(request),
    }
    _requests.append(entry)
    del _requests[:-_MAX_RECORDED]
    return entry


def _record_event(path: str, body: Any) -> None:
    """Append something that did not arrive over HTTP — a stream entry."""
    _requests.append(
        {
            "at": time.time(),
            "method": "STREAM",
            "path": path,
            "query": {},
            "body": body,
            # The stream is authenticated by reaching Redis at all; there is no
            # per-entry key. Recorded as True so a spec can filter the log the
            # same way whichever path an event took.
            "authorised": True,
        }
    )
    del _requests[:-_MAX_RECORDED]


def _override(path: str) -> dict[str, Any] | None:
    queue = _queued.get(path)
    return queue.pop(0) if queue else None


def _unauthorised() -> JSONResponse:
    return JSONResponse({"detail": "Unauthorized"}, status_code=401)


# ── The bot's real surface ────────────────────────────────────────────────────


@app.get("/health")
async def health(request: Request) -> Any:
    # Recorded only when it carries the key, and that is a real distinction
    # rather than a convenience: the container's own healthcheck probes this
    # every five seconds with no key, and logging those would bury the events a
    # journey cares about and roll the buffer over within an hour. Wayside Table's
    # admin "ping the bot" button *does* send the key, so the one /health worth
    # asserting on is still recorded.
    if _authorised(request):
        await _record(request)
    # The real bot's /health does not reject an unauthenticated probe; matched
    # here so the admin panel's reachability check behaves the same.
    return {"status": "ok"}


@app.get("/identity")
async def identity(request: Request) -> Any:
    """IS-394: the fake is always ready, under an invented name and guild
    count — Discord itself is not modelled, so there is no "disabled" or
    "starting" state to fake here.

    ``features`` is the real bot's ``BOT_FEATURES`` (``bot/questboard_bot/
    main.py``, lane 10, #736): the backend offers the Discord DM column and
    sends ``notification_dm`` events only to a bot that lists ``dm``, and
    without it this stack would be an instance whose bot predates DMs — the
    grid would say "The bot needs updating to send DMs" to everybody."""
    entry = await _record(request)
    if not entry["authorised"]:
        return _unauthorised()
    return {
        "discord": "ready",
        "user": "QuestBoard Dev#0000",
        "user_id": "000000000000000000",
        "guild_count": 1,
        "features": ["dm"],
    }


@app.post("/notify")
async def notify(request: Request) -> Any:
    entry = await _record(request)
    if not entry["authorised"]:
        return _unauthorised()
    if entry["body"] is None:
        return JSONResponse({"detail": "Invalid JSON"}, status_code=400)
    override = _override("/notify")
    if override:
        return JSONResponse(override["body"], status_code=override["status"])
    return {"detail": "ok"}


@app.post("/test-channel")
async def test_channel(request: Request) -> Any:
    entry = await _record(request)
    if not entry["authorised"]:
        return _unauthorised()
    override = _override("/test-channel")
    if override:
        return JSONResponse(override["body"], status_code=override["status"])
    return {"ok": True, "reason": None, "message": ""}


@app.get("/record/status")
async def record_status(request: Request) -> Any:
    entry = await _record(request)
    if not entry["authorised"]:
        return _unauthorised()
    override = _override("/record/status")
    if override:
        return JSONResponse(override["body"], status_code=override["status"])
    guild_id = str(request.query_params.get("guild_id") or "")
    if not guild_id:
        return JSONResponse({"detail": "guild_id is required"}, status_code=400)
    rec = _recordings.get(guild_id)
    return rec.status() if rec else {"active": False}


@app.post("/record/start")
async def record_start(request: Request) -> Any:
    entry = await _record(request)
    if not entry["authorised"]:
        return _unauthorised()
    override = _override("/record/start")
    if override:
        return JSONResponse(override["body"], status_code=override["status"])
    body = entry["body"] or {}
    session_id = str(body.get("session_id") or "")
    guild_id = str(body.get("guild_id") or "")
    # Absent when the campaign has no channel (#839): the real bot announces
    # in the voice channel's chat instead, and so says ``announced_in``.
    channel_id = str(body.get("channel_id") or "")
    if not (session_id and guild_id):
        return JSONResponse(
            {"detail": "Invalid session_id, guild_id, or channel_id"}, status_code=400
        )
    if guild_id in _recordings:
        # `start_from_api`'s RuntimeError, as `main.record_start` returns it.
        return JSONResponse(
            {"detail": "A recording is already in progress for this server."},
            status_code=409,
        )
    rec = await _start(session_id, guild_id, channel_id)
    return {
        "started": True,
        # What `start_from_api` adds: the channel it joined. The fake's is
        # invented, like its guild.
        "voice_channel": "The Lantern Room",
        "announced_in": rec.announced_in,
        "session_id": session_id,
        "guild_id": guild_id,
        "channel_id": channel_id,
    }


@app.post("/record/stop")
async def record_stop(request: Request) -> Any:
    entry = await _record(request)
    if not entry["authorised"]:
        return _unauthorised()
    override = _override("/record/stop")
    if override:
        return JSONResponse(override["body"], status_code=override["status"])
    body = entry["body"] or {}
    guild_id = str(body.get("guild_id") or "")
    if not guild_id:
        return JSONResponse({"detail": "Invalid guild_id"}, status_code=400)
    test_id = str(body.get("test_id") or "")
    rec = _recordings.get(guild_id)
    if test_id and rec is not None and rec.test_id != test_id:
        # `stop_from_api(guild_id, test_id)`: a test's stop never stops a session.
        return JSONResponse({"detail": "That test is not running."}, status_code=409)
    if await _stop(guild_id) is None:
        # `stop_from_api`'s RuntimeError.
        return JSONResponse(
            {"detail": "No recording is currently active in this server."},
            status_code=409,
        )
    return {"stopped": True}


#: D226's picker fixture (Settings -> Discord's server/channel/voice-channel
#: pickers). Keyed by Discord user id, so "nothing for anyone else" is simply
#: a missing key -- the same shape the real bot answers, built from
#: ``guild.get_member`` rather than a fixed table, but a fixed table is all a
#: journey needs: the seeded people never change which Discord account they
#: hold. No identity in ``identities.json`` owns this id on purpose (see
#: ``e2e/README.md``'s picker note) -- it is given to whichever GM a spec or
#: an operator links, one operation outside the seed itself.
DISCORD_PICKER_GUILDS: dict[str, list[dict[str, Any]]] = {
    "900000000000000201": [
        {"id": "900000000000000301", "name": "Amberwake & Friends", "member_count": 6},
        {"id": "900000000000000302", "name": "Hollow & Ash table", "member_count": 4},
    ],
}
DISCORD_PICKER_CHANNELS: dict[str, dict[str, list[dict[str, str]]]] = {
    "900000000000000301": {
        "text_channels": [
            {"id": "900000000000000401", "name": "the-accord"},
            {"id": "900000000000000402", "name": "general"},
        ],
        "voice_channels": [
            {"id": "900000000000000403", "name": "The Accord (voice)"},
        ],
    },
    "900000000000000302": {
        "text_channels": [{"id": "900000000000000404", "name": "table-talk"}],
        "voice_channels": [],
    },
}


@app.get("/discord/guilds")
async def discord_guilds(request: Request) -> Any:
    entry = await _record(request)
    if not entry["authorised"]:
        return _unauthorised()
    override = _override("/discord/guilds")
    if override:
        return JSONResponse(override["body"], status_code=override["status"])
    user_id = str(request.query_params.get("user_id") or "")
    return {"guilds": DISCORD_PICKER_GUILDS.get(user_id, [])}


@app.get("/discord/channels")
async def discord_channels(request: Request) -> Any:
    entry = await _record(request)
    if not entry["authorised"]:
        return _unauthorised()
    override = _override("/discord/channels")
    if override:
        return JSONResponse(override["body"], status_code=override["status"])
    user_id = str(request.query_params.get("user_id") or "")
    guild_id = str(request.query_params.get("guild_id") or "")
    # The real bot's re-check: a guild it knows, that this particular Discord
    # user is not a member of, answers exactly as one it has never heard of.
    guilds = DISCORD_PICKER_GUILDS.get(user_id, [])
    if not any(g["id"] == guild_id for g in guilds):
        return JSONResponse({"detail": "Guild not found"}, status_code=404)
    return DISCORD_PICKER_CHANNELS.get(
        guild_id, {"text_channels": [], "voice_channels": []}
    )


@app.post("/record/test")
async def record_test(request: Request) -> Any:
    """Test the bot (D124): ``start_test_from_api``'s answers, with no audio."""
    entry = await _record(request)
    if not entry["authorised"]:
        return _unauthorised()
    override = _override("/record/test")
    if override:
        return JSONResponse(override["body"], status_code=override["status"])
    body = entry["body"] or {}
    test_id = str(body.get("test_id") or "")
    guild_id = str(body.get("guild_id") or "")
    channel_id = str(body.get("channel_id") or "")
    try:
        seconds = max(5, min(int(body.get("seconds") or 30), 120))
    except (TypeError, ValueError):
        seconds = 0
    if not (test_id and guild_id and seconds):
        return JSONResponse(
            {"detail": "Invalid test_id, guild_id, channel_id or seconds"},
            status_code=400,
        )
    running = _recordings.get(guild_id)
    if running is not None:
        detail = (
            f"{running.started_by or 'Someone'} is already testing the bot in this server."
            if running.test_id
            else "A recording is already in progress for this server."
        )
        return JSONResponse({"detail": detail}, status_code=409)
    rec = await _start_test(
        test_id,
        guild_id,
        channel_id,
        seconds=seconds,
        campaign_name=body.get("campaign_name"),
        started_by=body.get("started_by"),
    )
    return {
        "started": True,
        "voice_channel": "The Lantern Room",
        "announced_in": rec.announced_in,
    }


# ── The harness's own surface ─────────────────────────────────────────────────
#
# Under /__e2e/ so it is obvious at a glance which routes are the bot's contract
# and which are the harness's. Unauthenticated: this service is not published to
# the host except on its own inspection port, it holds nothing sensitive, and
# making a test carry the bot key to read a log would only tempt somebody to put
# the key in a spec file.


@app.get("/__e2e/requests")
async def list_requests(path: str = "", since: float = 0.0) -> dict:
    """Everything the backend has asked this bot to do.

    ``path`` filters (``/notify``), ``since`` takes a timestamp from an earlier
    read so a test can ask "what happened after I clicked".
    """
    items = [
        entry
        for entry in _requests
        if (not path or entry["path"] == path) and entry["at"] > since
    ]
    return {"now": time.time(), "count": len(items), "requests": items}


@app.delete("/__e2e/requests")
async def clear_requests() -> dict:
    """Forget everything. A spec that wants a clean slate calls this first."""
    count = len(_requests)
    _requests.clear()
    return {"cleared": count}


@app.post("/__e2e/next-response")
async def queue_response(payload: dict) -> dict:
    """Make the next call to *path* answer with *body* and *status*.

    ``{"path": "/test-channel", "status": 200,
       "body": {"ok": false, "reason": "not_found", "message": "..."}}``
    """
    path = payload.get("path") or ""
    if not path:
        return {"queued": False, "detail": "path is required"}
    _queued.setdefault(path, []).append(
        {"status": int(payload.get("status", 200)), "body": payload.get("body") or {}}
    )
    return {"queued": True, "path": path, "depth": len(_queued[path])}


@app.get("/__e2e/recordings")
async def list_recordings() -> dict:
    """What is being recorded now, by Discord server, with its live status."""
    return {"recordings": {guild: rec.status() for guild, rec in _recordings.items()}}


@app.post("/__e2e/reset")
async def reset() -> dict:
    """Stop every recording and drop every queued answer.

    The request log is left alone: it is what a journey reads back, and every
    spec that reads it filters by its own session. Each stop publishes
    ``{"active": false}``, so a page that was watching sees the recording end
    rather than hearing it go quiet.
    """
    global _announce_fails
    stopped = [
        guild for guild in list(_recordings) if await _stop(guild, hand_over=False)
    ]
    _queued.clear()
    _announce_fails = False
    return {"stopped": stopped}


@app.post("/__e2e/announce-fails")
async def announce_fails() -> dict:
    """Make the next start's announcement land nowhere (D171).

    The real bot then records anyway and reports ``announced_in: null``, in
    its answer and in its status, for the page to warn the GM. One start
    only; ``/__e2e/reset`` disarms it.
    """
    global _announce_fails
    _announce_fails = True
    return {"armed": True}


# ── The durable path: the Redis bot-event stream ──────────────────────────────


async def _consume_bot_events() -> None:
    """Read ``qb:bot:events`` forever, recording and acking every entry.

    Mirrors ``bot/questboard_bot/services/redis_bus.listen_for_bot_notifications``
    in the two respects that matter here — the consumer group is created if
    absent (``mkstream``), and every entry is acked, so the pending list does not
    grow and ``detect_unread_trim`` keeps reporting what it should. The real
    bot's dedup on ``event_id`` is not reproduced: this fake has no side effects
    to make idempotent, and a test that wants to see a redelivery should see it.
    """
    client = aioredis.from_url(REDIS_URL, decode_responses=True)
    try:
        await client.xgroup_create(
            BOT_EVENTS_STREAM, BOT_EVENTS_GROUP, id="0", mkstream=True
        )
    except Exception as exc:  # BUSYGROUP — the group is already there
        if "BUSYGROUP" not in str(exc):
            log.warning("could not create the bot-events group: %s", exc)

    while True:
        try:
            response = await client.xreadgroup(
                BOT_EVENTS_GROUP,
                BOT_EVENTS_CONSUMER,
                {BOT_EVENTS_STREAM: ">"},
                count=50,
                block=2000,
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("bot-events read failed: %s", exc)
            await asyncio.sleep(1)
            continue

        for _stream, entries in response or []:
            for entry_id, fields in entries:
                raw = fields.get("data") or "{}"
                try:
                    payload = json.loads(raw)
                except ValueError:
                    payload = {"unparsed": raw}
                _record_event(f"stream:{BOT_EVENTS_STREAM}", payload)
                await client.xack(BOT_EVENTS_STREAM, BOT_EVENTS_GROUP, entry_id)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    uvicorn.run(app, host="0.0.0.0", port=PORT, log_level="warning")
