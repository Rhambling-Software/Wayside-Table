# Quest Board

Quest Board is a tabletop RPG session management web app with a Discord companion bot.
Both components are always deployed together on the same Docker host.

## Repository structure

```
questboard/
├── webapp/                  FastAPI web application + React frontend (Python 3.12)
│   ├── backend/             FastAPI app, Celery tasks, Alembic migrations
│   ├── frontend/            React SPA (Vite, Tailwind)
│   └── postgres/            PostgreSQL init scripts
├── bot/                     Discord bot (Python 3.12, discord.py)
│   └── questboard_bot/      Python package (cogs/, services/, utils/)
├── docs/                    Architecture, API, and improvement docs
├── Dockerfile               Unified multi-stage (backend-dev/prod, frontend-dev/prod, bot-dev/prod)
├── docker-compose.yml       Development stack
├── docker-compose.prod.yml  Production overrides
├── docker-compose.override.yml  Dev port bindings (auto-loaded)
├── .env.example             Canonical env template (webapp + bot combined)
└── CLAUDE.md                ← you are here
```

Changes that touch the API contract between `webapp/` and `bot/` should update
both sides in the same commit. The canonical contract is `webapp/backend/app/routers/bot.py`
and `bot/questboard_bot/api_client.py` — keep these in sync.

## Shared infrastructure

| Service | Purpose |
|---------|---------|
| PostgreSQL | Application database |
| Redis DB 0 | Sessions, OIDC state, linking tokens (`discord_link:<token>`) |
| Redis DB 1 | Celery broker |
| Redis DB 2 | Celery result backend |
| `audio_temp` volume | Bot writes MP3s here; backend worker reads them for transcription |

Never use Redis DB 1 or 2 directly — those belong to Celery.

Whisper ASR and Ollama run on a **separate GPU server** and are not part of this
Docker Compose stack. Configure their URLs in Admin → Bot Settings.

## Cross-component authentication

Backend → Bot and Bot → Backend both use `X-Bot-Key: <BOT_API_KEY>`.
- Backend validates with the `require_bot_auth` FastAPI dependency (`webapp/app/auth/dependencies.py`)
- Bot validates with `secrets.compare_digest` in its HTTP request handler

`BOT_API_KEY` is in `.env` and must be set identically for both components.
Generate with `openssl rand -hex 32`. Rotate independently of all other secrets.
Never log this value.

## Error response format

All HTTP error responses across both components use:
```json
{"detail": "Human-readable message"}
```
No stack traces in responses. 4xx for client errors, 5xx for server errors.

## Recording architecture
**Status: not yet implemented.** The current implementation has the bot upload a
finished transcript and summary directly via POST `/api/bot/sessions/{session_id}/transcript`.
The architecture below is the target design. Required work:

- Backend: new `POST /api/bot/sessions/{session_id}/audio` endpoint + Celery task that reads from the volume, calls remote Whisper, summarises, saves, and notifies the bot
- Bot: write MP3 to `audio_temp` volume and call the new `/audio` endpoint instead of uploading a finished transcript

The bot captures Discord voice audio and mixes it to a mono MP3.
It writes the MP3 to the shared `audio_temp` Docker volume and notifies the backend via `POST /api/bot/sessions/{session_id}/audio`.

The backend queues a Celery task that:

1. Reads the MP3 from audio_temp
2. POSTs it to the configured remote Whisper endpoint for transcription
3. Summarises with the configured LLM (Ollama or API)
4. Saves transcript + summary to the session record
5. Deletes the MP3 from the volume
6. Fires a session_summarised notification back to the bot

All Whisper and LLM configuration belongs to the backend (`Admin → Bot Settings`).
The bot only owns FFmpeg mixing and the volume write.

## Consent model
All members of each group have given standing consent to be recorded. There is no
per-session individual opt-in flow. The only requirement is a channel announcement
when recording begins. Do not add consent gates.

## What NOT to do
- Do not call the Discord API from the backend — route all Discord actions through the bot
- Do not hardcode reminder timing values — read reminder_offsets_minutes from the campaign
- Do not expose Redis, PostgreSQL, or the bot's internal HTTP server on public ports
- Do not commit .env or audio files
- Do not split a cross-component change (bot API + backend endpoint) across separate PRs