# Wayside Table Bot — Component Context

This directory (`bot/`) contains the Discord bot for Wayside Table. It lives
alongside `webapp/` in the monorepo. See the root `CLAUDE.md` for shared
infrastructure, the cross-component auth model, and the recording pipeline.

## What this component does

A Discord bot that acts as the Discord-facing layer for Wayside Table:

- Sends rich interactive notifications to Discord when session events fire
- Handles emoji reaction voting, writing votes back to Wayside Table
- Manages Discord account linking (`/link`, `/unlink`)
- Records voice sessions, one track per speaker, and hands them to the backend for transcription
- Provides slash commands: `/next`, `/recap`, `/note`, `/ask`

The bot is a **thin Discord I/O layer**. Business logic, transcription, and
summarisation live in the backend. The bot's job is Discord in/out and audio capture.

## Stack

- Python 3.12 (base image pinned to match CI; 3.13+ removed the stdlib `audioop`
  module discord.py voice needs — see #87)
- **discord.py 2.7.1** — the standard Discord Python library. Import as `import discord`.
- **discord-ext-voice-recv 0.5.2a179** — voice receiving extension for discord.py.
  Provides `VoiceRecvClient` and `AudioSink`. Used for per-speaker PCM capture in
  `recording.py` via the custom `PerUserPCMSink` class.
- **numpy** — the anti-aliasing low-pass and 3:1 decimation that convert
  Discord's 48 kHz stereo to Whisper's 16 kHz mono during capture
  (`utils/resample.py`, #176). Not optional and not replaceable with
  `audioop.ratecv`, which has no anti-aliasing filter: measured, it turned a
  12 kHz tone into a 4 kHz one at full amplitude. A proper FIR at 50 frames per
  second per speaker is also not something pure Python can do on the event loop
  — numpy makes it 0.4% of a core per speaker.
- aiohttp — HTTP server for incoming calls from Wayside Table
- httpx — async HTTP client for outgoing Wayside Table API calls
- Pydantic Settings v2 — configuration
- FFmpeg — resampling legacy 48 kHz capture tracks left by a
  pre-#176 build (`utils/audio.py`). No longer on the normal recording path:
  the sink emits 16 kHz mono itself (`utils/resample.py`)

## Directory layout

```
bot/                          ← bot/ subdirectory in monorepo
├── questboard_bot/           ← Python package (python -m questboard_bot.main)
│   ├── main.py               Entry point; Discord client + aiohttp HTTP server
│   ├── config.py             Pydantic Settings (all env vars documented here)
│   ├── api_client.py         Typed async httpx wrapper for all Wayside Table endpoints
│   ├── faces.py              The one shape every Discord post takes (lane 10, EXT-2):
│   │                         six tones, kind-first titles, fields, one link. Every
│   │                         channel post, recording post and DM is built here
│   ├── face_fixtures.py      Every drawn post as an invented example (tests + preview)
│   ├── preview.py            `python -m questboard_bot.preview --channel <id> --yes`:
│   │                         posts every face into YOUR OWN test server (D164)
│   ├── cogs/
│   │   ├── notifications.py  Handles /notify payloads; sends embeds; seeds reactions
│   │   ├── voting.py         on_raw_reaction_add/remove → votes + attendance API
│   │   ├── linking.py        /link, /unlink slash commands
│   │   ├── recording.py      /record start|stop; voice capture; audio upload
│   │   └── sessions.py       /next, /recap, /note, /ask slash commands
│   ├── services/             Discord-side helpers (the voice link, recording status,
│   │                         Redis bus); all AI/ML work is in the backend
│   └── utils/
│       └── audio.py          WAV headers for the tracks, and FFmpeg for legacy ones
├── requirements.txt
└── requirements-dev.txt
# No per-component Dockerfile — see root Dockerfile (bot-dev / bot-prod targets)
```

## HTTP server endpoints

The bot exposes an aiohttp server (default port 8080) for calls from Wayside Table:

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/health` | Liveness check |
| POST | `/notify` | Session event notifications from Celery tasks |
| GET | `/identity` | The bot's Discord name and application id |
| POST | `/test-channel` | A test post in a campaign's channel |
| GET | `/record/status` | Active recording state for a guild |
| POST | `/record/start`, `/record/stop`, `/record/test` | Start, stop, and "Test the bot" |
| GET | `/discord/guilds`, `/discord/channels` | The servers and channels the bot can post in |

Every endpoint except `/health` checks the `X-Bot-Key` header with
`secrets.compare_digest`.

## Recording pipeline

bot joins voice with `RecordingVoiceClient` (`services/voice_link.py`, which also
holds the rules for losing the channel and going back, D411) →
`PerUserPCMSink` converts each speaker's frames from Discord's 48 kHz stereo to
Whisper's 16 kHz mono as they arrive (`utils/resample.py`) and streams the
result **straight to disk**, one headerless
`{session_id}_{take_id}_{user_id}_raw.16k-mono.s16le` per speaker in the
`audio_temp` root (#82 streaming, #321 headerless, #176 in-capture conversion) →
on stop: each raw track gets a WAV header written around it — no re-encoding,
it is already in the target format — into
`{audio_temp}/{session_id}/{user_id}.wav`, and the raw track is deleted →
bot writes `speakers.json` + `.recording.json` manifest to the session dir →
bot POSTs session directory path to `POST /api/bot/sessions/{id}/audio` →
bot writes a `.handed-off` marker once the backend acks →
backend Celery task runs Whisper + summarisation →
the GMs are told in Wayside Table; **nothing is posted to Discord yet** (D96) →
when a GM approves, the backend sends a `session_summary_approved` event →
bot posts the approved summary embed (deleting an older draft first, if one was
posted before D96). The 👍/⚠️/❌ accuracy check now lives in Wayside Table;
`session_summarised` is no longer sent, and its handler is kept only for events
queued before the upgrade.

Memory is bounded: nothing is buffered for the length of the session. The
description above said "accumulates … in memory" until #176 — that was true
before #82 and has been wrong since, which matters because the whole reason a
crash is now survivable is that the audio was already on disk.

**Placement is absolute, not incremental.** Before appending a packet the sink
computes where it belongs from `clock() - t0` and pads that speaker's file with
silence to close any gap, so byte offset N is always `N / BYTES_PER_SECOND`
seconds from the session start, for every speaker. That is what makes the
tracks mutually aligned without a mixing step, and what lets
`recover_interrupted_recordings` finalise a crashed session (#399). Per-speaker
private clocks are the whole of #320 — do not reintroduce them.

Transcription, summarisation, and Q&A all live in the backend's services
(`audio_service.py`, `summary_writer.py` and `ask_service.py` in `webapp/backend/app/services/`).
The bot owns only Discord voice capture (`cogs/recording.py`) and the in-capture
48 kHz stereo → 16 kHz mono conversion (`utils/resample.py`).
Whisper/LLM configuration lives in the Wayside Table admin panel (Admin → AI models).

## Bot → backend authentication

Every API call uses `X-Bot-Key: <BOT_API_KEY>` header (see `questboard_bot/api_client.py`).
Never log this value — use a placeholder string in any log lines that reference it.

## Bot API contract version

`api_client.py` defines `BOT_CONTRACT_VERSION` (an int). It must equal the
backend's `BOT_CONTRACT_VERSION` in `webapp/backend/app/version.py`, and must be
bumped on **both sides together, in the same commit**, whenever the bot API
(`/api/bot/*`) changes in a backwards-incompatible way. Purely additive changes
do not need a bump. At startup the bot calls `GET /api/bot/meta` and refuses to
start (exits non-zero) if the backend reports a different contract version; a
differing backend `app_version` alone only logs a warning. A 404 (older backend
without the endpoint) or a briefly unreachable backend logs a warning and
proceeds.

`BOT_EXPECTED_APP_VERSION` (same file) is the backend release this bot build was
cut alongside. It never blocks startup, but it must be set to the backend's
`APP_VERSION` in every release commit — it silently drifted across six releases
when nothing checked it (#268).

**CI enforces both**, via `scripts/check_version_sync.py` ("Bot/backend version
sync" job). Run `make check-versions` from the repo root before a release commit.

## Key conventions

- Full async/await — no blocking I/O on the event loop
- Never log transcript text, summaries, or audio content — metadata only
  (session ID, word count, duration, file size)
- Never log `DISCORD_BOT_TOKEN` or `BOT_API_KEY`
- Slash command responses: ephemeral for private info, public for shared embeds
- One active recording per guild — enforced via `_active` dict in `RecordingCog`
- Redis is optional — all cogs fall back to in-memory state if `REDIS_URL` is blank
- **Every post goes through `faces.py`** (lane 10). A new kind of post is a new
  builder there, a specimen in `face_fixtures.py` and a row in
  `tests/test_faces.py` — never a `discord.Embed(...)` built in a cog. Titles
  put the kind first and name the session by number; times are Discord
  timestamps; the one link is left off when the backend sent none.

## What NOT to do

- Do not add py-cord as a dependency — the installed package is `discord.py`
- Do not add business logic that belongs in the backend
- Do not store transcripts or summaries persistently on the bot
- Do not add per-session individual consent flows — group consent is pre-agreed;
  only a channel announcement when recording starts is required
- Do not expose Whisper or Ollama on public ports
- Do not call the Wayside Table database directly — only via the API
