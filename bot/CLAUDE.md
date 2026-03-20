# Quest Board Bot — Component Context

This directory (`bot/`) contains the Discord bot for Quest Board. It lives
alongside `webapp/` in the monorepo. See the root `CLAUDE.md` for shared
infrastructure, the cross-component auth model, and the recording pipeline.

## What this component does

A Discord bot that acts as the Discord-facing layer for Quest Board:

- Sends rich interactive notifications to Discord when session events fire
- Handles emoji reaction voting, writing votes back to Quest Board
- Manages Discord account linking (`/link`, `/unlink`)
- Records voice sessions, mixes audio, and uploads to the backend for transcription
- Provides slash commands: `/next`, `/recap`, `/note`, `/ask`

The bot is a **thin Discord I/O layer**. Business logic, transcription, and
summarisation live in the backend. The bot's job is Discord in/out and audio capture.

## Stack

- Python 3.12
- **py-cord 2.6.1** — fork of discord.py with better voice sink support.
  The package is `py-cord`; imports still use `import discord`. Do not confuse
  with `discord.py` — they diverged and are not interchangeable.
- aiohttp — HTTP server for incoming calls from Quest Board
- httpx — async HTTP client for outgoing Quest Board API calls
- Pydantic Settings v2 — configuration
- FFmpeg — audio mixing via subprocess (`utils/audio.py`)

## Directory layout

```
bot/                          ← bot/ subdirectory in monorepo
├── questboard_bot/           ← Python package (python -m questboard_bot.main)
│   ├── main.py               Entry point; Discord client + aiohttp HTTP server
│   ├── config.py             Pydantic Settings (all env vars documented here)
│   ├── api_client.py         Typed async httpx wrapper for all Quest Board endpoints
│   ├── cogs/
│   │   ├── notifications.py  Handles /notify payloads; sends embeds; seeds reactions
│   │   ├── voting.py         on_raw_reaction_add/remove → votes + attendance API
│   │   ├── linking.py        /link, /unlink slash commands
│   │   ├── recording.py      /record start|stop; voice capture; audio upload
│   │   └── sessions.py       /next, /recap, /note, /ask slash commands
│   ├── services/
│   │   ├── transcription.py  Whisper local + API modes  ← MOVING TO BACKEND
│   │   ├── summarisation.py  Ollama + Anthropic/OpenAI  ← MOVING TO BACKEND
│   │   └── qa.py             LLM Q&A over session summaries  ← MOVING TO BACKEND
│   └── utils/
│       └── audio.py          FFmpeg WAV→MP3 mixer (stays here — Discord-side work)
├── requirements.txt
└── requirements-dev.txt
# No per-component Dockerfile — see root Dockerfile (bot-dev / bot-prod targets)
```

## HTTP server endpoints

The bot exposes an aiohttp server (default port 8080) for calls from Quest Board:

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/health` | Liveness check |
| POST | `/notify` | Session event notifications from Celery tasks |
| POST | `/record/start` | Quest Board instructs bot to join voice and begin recording |
| POST | `/record/stop` | Quest Board instructs bot to stop recording and upload audio |

All write endpoints validate `X-Bot-Key` header with `secrets.compare_digest`.

## Recording pipeline — planned refactor

**Current (v0.9.0):**
bot records → mixes WAV→MP3 → calls Whisper → summarises with LLM → uploads transcript

**Target:**
bot records → mixes WAV→MP3 → writes MP3 to shared `audio_temp` volume →
POSTs file path to `POST /api/bot/sessions/{id}/audio` on backend →
backend Celery task runs Whisper + summarisation →
backend calls `POST <bot_url>/notify` with `event_type: "session_summarised"` →
bot posts summary embed

After this refactor, `services/transcription.py`, `services/summarisation.py`,
and `services/qa.py` move to the backend. `utils/audio.py` stays.
The bot's `config.py` loses all Whisper/LLM/Ollama settings.

The `/record start` and `/record stop` slash commands remain, but they delegate
to the backend (`POST /api/sessions/{id}/recording/start`) which then calls
back to the bot via the HTTP server. Quest Board becomes the authoritative
trigger, so GMs can start recordings from the web UI too.

## Bot → backend authentication

Every API call uses `X-Bot-Key: <BOT_API_KEY>` header (see `questboard_bot/api_client.py`).
Never log this value — use a placeholder string in any log lines that reference it.

## Key conventions

- Full async/await — no blocking I/O on the event loop
- Never log transcript text, summaries, or audio content — metadata only
  (session ID, word count, duration, file size)
- Never log `DISCORD_BOT_TOKEN` or `BOT_API_KEY`
- Slash command responses: ephemeral for private info, public for shared embeds
- One active recording per guild — enforced via `_active` dict in `RecordingCog`
- Redis is optional — all cogs fall back to in-memory state if `REDIS_URL` is blank

## What NOT to do

- Do not import from `discord.py` — the installed package is `py-cord`
- Do not add business logic that belongs in the backend
- Do not store transcripts or summaries persistently on the bot
- Do not add per-session individual consent flows — group consent is pre-agreed;
  only a channel announcement when recording starts is required
- Do not expose Whisper or Ollama on public ports
- Do not call the Quest Board database directly — only via the API
