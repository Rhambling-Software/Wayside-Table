# Quest Board — Architecture

This document describes the system architecture, data model, and key design decisions for Quest Board: a self-hosted TTRPG session scheduling web application with an integrated Discord bot.

---

## Table of Contents

1. [High-Level Overview](#high-level-overview)
2. [Service Map](#service-map)
3. [Request Lifecycle](#request-lifecycle)
4. [Authentication](#authentication)
5. [Cross-Component Communication](#cross-component-communication)
6. [Data Model](#data-model)
7. [Session Scheduling Modes](#session-scheduling-modes)
8. [Notification System](#notification-system)
9. [Recording Pipeline](#recording-pipeline)
10. [Security Design](#security-design)
11. [Key Design Decisions](#key-design-decisions)

---

## High-Level Overview

Quest Board is a monorepo containing two co-deployed components: a web application (FastAPI backend + React SPA frontend) and a Discord bot. Both always run on the same Docker host and are built from a single root Dockerfile.

```
Browser
  │
  ▼
Nginx (port 80/443)             ← TLS terminated externally by reverse proxy
  ├── /api/*  ─────────────────► FastAPI backend (:8000)
  ├── /auth/* ─────────────────► FastAPI backend (:8000)
  └── /*      ─────────────────► React SPA (static files)
                                        │
                                  PostgreSQL (:5432)
                                  Redis (:6379)
                                        │
                                 Celery Worker ──► POST /notify ──► Discord Bot (:8080)
                                 Celery Beat                                │
                                                                     Discord Gateway
                                                                     (voice + reactions)
```

The bot exposes a small aiohttp HTTP server (default port 8080) for inbound calls from the backend's Celery tasks. It connects outbound to Discord's gateway for events and voice. All bot ↔ backend calls use `X-Bot-Key` authentication.

---

## Service Map

| Service | Dockerfile target | Purpose |
|---------|-------------------|---------|
| `db` | `postgres:16-alpine` | Primary data store |
| `redis` | `redis:7-alpine` | Session store, Celery broker & result backend, bot state |
| `backend` | `backend-prod` | FastAPI REST API |
| `worker` | `backend-prod` | Celery task executor (reminders, notifications, future: transcription) |
| `beat` | `backend-prod` | Celery ETA scheduler (auto-complete sessions every 5 min) |
| `frontend` | `frontend-prod` | Nginx: serves React SPA, proxies `/api` and `/auth` to backend |
| `bot` | `bot-prod` | Discord bot: aiohttp HTTP server + Discord gateway client |

All services are built from the root `Dockerfile`. Development targets (`backend-dev`, `frontend-dev`, `bot-dev`) use hot-reload and source bind-mounts. Production targets copy source and run with multiple workers.

### Redis Database Allocation

| Redis DB | Usage | Owner |
|----------|-------|-------|
| `0` | User sessions, OIDC PKCE state, Discord linking tokens (`discord_link:<token>`), bot message→session mappings (`qb_msg:<id>`) | Backend + Bot |
| `1` | Celery broker (task queue) | Celery — do not use directly |
| `2` | Celery result backend | Celery — do not use directly |

### Shared Docker Volumes

| Volume | Purpose |
|--------|---------|
| `postgres_data` | PostgreSQL data directory |
| `redis_data` | Redis persistence |
| `audio_temp` | Bot writes MP3s here; backend worker reads them for transcription (planned — see [Recording Pipeline](#recording-pipeline)) |

---

## Request Lifecycle

### Typical web API request

```
Browser
  │  Cookie: qb_session=<opaque_token>
  ▼
Nginx
  │  proxy_pass http://backend:8000
  ▼
SecurityHeadersMiddleware   ← adds X-Frame-Options, CSP, etc.
  ▼
CORSMiddleware              ← validates Origin against APP_URL
  ▼
Route handler
  │
  ├── get_current_user dependency
  │     ├── Read qb_session cookie
  │     ├── Redis GET session:<token> → user_id
  │     └── PostgreSQL SELECT users WHERE id = user_id
  │
  ├── Authorization dependency (require_campaign_member / require_gm)
  │     └── PostgreSQL SELECT campaign_members WHERE ...
  │
  └── Service layer → PostgreSQL (SQLAlchemy async)
```

### Bot API request

```
Bot (httpx)
  │  Header: X-Bot-Key: <BOT_API_KEY>
  ▼
Nginx (proxied to backend)
  ▼
require_bot_auth dependency
  │  Fetches stored key from app_settings via settings_service
  │  secrets.compare_digest(header_key, stored_key)
  └── 401 on mismatch
  ▼
Route handler → Service layer → PostgreSQL
```

---

## Authentication

### User Authentication (OIDC + session cookie)

Quest Board uses OpenID Connect with PKCE. No passwords are stored.

```
1. User clicks "Sign in with SSO"
   └── Browser navigates to GET /auth/login

2. /auth/login
   ├── Generates code_verifier + code_challenge (PKCE S256)
   ├── Generates random state token (CSRF protection)
   ├── Stores {code_verifier} in Redis: oidc_state:<state>  TTL=10min
   └── Redirects browser to provider's authorization_endpoint

3. User authenticates with OIDC provider

4. Provider redirects to GET /auth/callback?code=...&state=...

5. /auth/callback
   ├── Validates & atomically consumes PKCE state (Redis GETDEL)
   ├── Exchanges authorization code + code_verifier for tokens
   ├── Fetches user profile from provider's userinfo_endpoint
   ├── Upserts User record in PostgreSQL (keyed on oidc_issuer + oidc_sub)
   ├── Checks invite code gate (if INVITE_CODE env var is set)
   ├── Creates server-side session in Redis  TTL=8h sliding window
   └── Sets HttpOnly Secure SameSite=Lax cookie: qb_session=<token>

6. Browser redirects to /dashboard
```

Server-side Redis sessions allow instant logout by deleting the key, without needing a JWT denylist.

### Discord Account Linking

Players link their Discord identity to Quest Board so emoji reactions are recorded as votes:

```
1. Player runs /link in Discord
2. Bot generates a one-time token, calls POST /api/bot/linking-tokens
   └── Backend stores discord_link:<token> → discord_user_id in Redis  TTL=10min
3. Bot DMs the player: {QUESTBOARD_PUBLIC_URL}/auth/link?token=<token>
4. Player clicks the link, logs in if needed
5. /auth/link endpoint:
   └── Reads & deletes discord_link:<token> (GETDEL)
   └── Creates PlatformLink(platform=discord, platform_user_id=...) for the logged-in user
6. Bot polls GET /api/bot/link-status/{token} every 30s (up to 10 min)
   └── Sends confirmation DM when linked
```

---

## Cross-Component Communication

### Backend → Bot

Celery tasks call the bot's HTTP server when a campaign has a `guild_id` configured and `QUESTBOARD_BOT_URL` is set.

| Endpoint | When called |
|----------|-------------|
| `POST /notify` | Session confirmed, reminder fires, session proposed/cancelled/completed, vote cast |
| `POST /record/start` | _(planned)_ Backend instructs bot to join voice |
| `POST /record/stop` | _(planned)_ Backend instructs bot to stop recording |

All calls include `X-Bot-Key: <BOT_API_KEY>`. On HTTP failure the task falls through to the plain Discord webhook so notifications are never silently dropped.

### Bot → Backend

The bot calls the backend REST API for all data operations.

| Endpoint | Purpose |
|----------|---------|
| `GET /api/bot/sessions/upcoming` | Upcoming confirmed sessions (next 7 days) |
| `GET /api/bot/sessions/{id}/timeslots` | Slots + vote counts + campaign metadata |
| `GET /api/bot/sessions/{id}/summary` | Session summary and GM notes for `/recap` |
| `POST /api/bot/sessions/{id}/notes` | Create/append a private session note via `/note` |
| `POST /api/bot/sessions/{id}/transcript` | Upload transcript + summary (current recording flow) |
| `PUT /api/bot/sessions/{id}/timeslots/{slot}/vote` | Submit a reaction vote |
| `PUT /api/bot/sessions/{id}/attendance/{discord_user_id}` | Record attendance via ✅/❌ reaction |
| `GET /api/bot/campaigns/{id}/linked-users` | Discord-linked members for a campaign |
| `GET /api/bot/platform-links/{platform}/{id}` | Resolve Discord ID → Quest Board user |
| `GET /api/bot/link-status/{token}` | Poll whether a linking token was consumed |
| `POST /api/bot/linking-tokens` | Register a one-time linking token |
| `GET /api/bot/settings` | Fetch admin-configured Whisper/LLM endpoints |
| `GET /api/bot/guilds/{guild_id}/next-session` | Next confirmed session for a guild |
| `GET /api/bot/guilds/{guild_id}/sessions/history` | Completed sessions with summaries (for `/ask`) |

All calls use `X-Bot-Key: <BOT_API_KEY>`.

---

## Data Model

### Core tables

```
users
  ├── id (UUID PK)
  ├── oidc_sub + oidc_issuer (TEXT, unique together)
  ├── display_name_override (TEXT nullable)
  ├── email (TEXT nullable)
  ├── timezone (TEXT)
  ├── is_admin (BOOLEAN)
  └── recap_email_opt_in (BOOLEAN)   ← user opt-in for post-session recap emails

campaigns
  ├── id (UUID PK)
  ├── name, game_system, description (TEXT)
  ├── discord_webhook_url (TEXT nullable)
  ├── invite_code (TEXT unique nullable)
  ├── guild_id (TEXT nullable)                  ← Discord server ID for bot routing
  ├── notification_channel_id (TEXT nullable)   ← Discord channel for bot embeds
  ├── reminder_offsets_minutes (JSONB)          ← e.g. [10080, 1440, 60] for 7d/24h/1h
  ├── vote_notification_mode (TEXT)             ← 'each_vote' | 'all_voted' | 'none'
  ├── vote_auto_close_hours (INTEGER nullable)  ← auto-confirm top slot after N hours
  ├── recap_email_enabled (BOOLEAN)             ← campaign-level opt-in for recap emails
  └── created_at (TIMESTAMPTZ)

campaign_members                  ← PK is (campaign_id, user_id)
  ├── campaign_id (UUID FK → campaigns)
  ├── user_id (UUID FK → users)
  ├── role (ENUM: gm | player)
  ├── character_name (TEXT nullable)
  ├── character_sheet_url (TEXT nullable)
  ├── character_sheet_notes (TEXT nullable)
  └── joined_at (TIMESTAMPTZ)
```

### Session tables

```
sessions
  ├── id (UUID PK)
  ├── campaign_id (UUID FK → campaigns)
  ├── title, description (TEXT nullable)
  ├── scheduling_mode (ENUM: vote | direct | tentative)
  ├── status (ENUM: proposed | confirmed | completed | cancelled)
  ├── confirmed_time (TIMESTAMPTZ nullable)
  ├── recording_url, transcript, summary (TEXT nullable)  ← populated by bot
  ├── celery_task_ids (JSONB nullable)   ← IDs of pending reminder tasks; revoked on reschedule
  ├── created_by (UUID FK → users)
  └── created_at (TIMESTAMPTZ)

time_slots
  ├── id (UUID PK)
  ├── session_id (UUID FK → sessions)
  ├── proposed_time (TIMESTAMPTZ)
  └── created_at (TIMESTAMPTZ)

votes                              ← one row per (time_slot, user) — upserted on change
  ├── id (UUID PK)
  ├── time_slot_id (UUID FK → time_slots)
  ├── user_id (UUID FK → users)
  ├── availability (ENUM: yes | maybe | no)
  └── updated_at (TIMESTAMPTZ)     ← no server_default; set manually on UPDATE

session_notes                      ← unique on (session_id, user_id, visibility)
  ├── id (UUID PK)
  ├── session_id (UUID FK → sessions)
  ├── user_id (UUID FK → users)
  ├── body (TEXT)
  ├── visibility (ENUM: private | public)
  └── updated_at (TIMESTAMPTZ)

session_attendance                 ← PK is (session_id, user_id)
  ├── session_id (UUID FK → sessions)
  ├── user_id (UUID FK → users)
  └── attended (BOOLEAN, default true)
```

### Campaign enrichment tables

```
milestones
  ├── id (UUID PK)
  ├── campaign_id (UUID FK → campaigns)
  ├── title, description (TEXT)
  ├── linked_session_id (UUID FK → sessions, nullable)
  ├── milestone_date (DATE nullable)
  └── created_at (TIMESTAMPTZ)

lore_entries
  ├── id (UUID PK)
  ├── campaign_id (UUID FK → campaigns)
  ├── entry_type (ENUM: location | faction | npc | item | event | other)
  ├── title, body (TEXT)
  ├── linked_session_id (UUID FK → sessions, nullable)
  ├── created_by (UUID FK → users, nullable)
  └── created_at / updated_at (TIMESTAMPTZ)
```

### Infrastructure tables

```
platform_links                     ← links a user to a Discord/Matrix account
  ├── id (UUID PK)
  ├── user_id (UUID FK → users)
  ├── platform (ENUM: discord | matrix)
  ├── platform_user_id (TEXT)       ← unique on (platform, platform_user_id)
  └── created_at (TIMESTAMPTZ)

app_settings                       ← key-value store for admin-configurable runtime config
  ├── key (TEXT PK)                 ← e.g. 'bot_api_key', 'smtp_host', 'whisper_endpoint_url'
  └── value (TEXT)
  # Keys with sensitive values (passwords, API keys) are never logged.
  # Rotatable without a redeploy via Admin → Bot Settings / Notification Settings.
```

All PKs are UUIDs (`UUID(as_uuid=True)`). All foreign keys use `ON DELETE CASCADE`.

---

## Session Scheduling Modes

### `vote`

- GM creates a session with 2–5 proposed time slots.
- On bot-connected campaigns, a `session_proposed` notify fires: the bot posts a rich embed and seeds 🇦–🇪 reactions.
- Players vote by reacting (bot path) or clicking the VotingGrid in the web app (direct path).
- GM confirms the winner; reminders are scheduled from that point.

### `direct`

- GM provides one time. The session is immediately `confirmed`. Reminders fire at creation time.

### `tentative`

- GM provides one time. The session stays `proposed` until the GM explicitly confirms it.

---

## Notification System

### Routing logic

Every Celery notification task follows this pattern:

```
1. If campaign.guild_id is set AND QUESTBOARD_BOT_URL is configured:
   └── POST {bot_url}/notify  with X-Bot-Key
       ├── 2xx → return (bot handles rich Discord embed)
       └── error → log warning, fall through to webhook (never silently drop)

2. Otherwise (or on bot failure):
   └── POST campaign.discord_webhook_url  (or DEFAULT_DISCORD_WEBHOOK_URL)
```

### Celery tasks

| Task | Trigger |
|------|---------|
| `send_session_confirmed` | Session status changes to `confirmed` |
| `send_session_reminder` | Scheduled at each `reminder_offsets_minutes` offset |
| `send_session_proposed` | Vote-mode session created on bot-connected campaign |
| `send_session_cancelled` | Session cancelled on bot-connected campaign |
| `send_session_completed` | Session auto-transitions `confirmed → completed` |
| `send_vote_notification` | Vote cast (mode=`each_vote` or all members voted in `all_voted` mode) |
| `send_recap_email` | Bot uploads a transcript; emails opted-in attendees |
| `auto_close_voting` | Scheduled at session creation when `vote_auto_close_hours` is set |
| `auto_complete_sessions` | Celery Beat, every 5 min — transitions confirmed → completed when time passes |

### Rescheduling / cancellation

When a session is confirmed a second time or cancelled, `celery_app.control.revoke(task_id, terminate=True)` is called for each ID stored in `session.celery_task_ids` before new tasks are scheduled.

### Bot event types

When routing through the bot, the `event_type` field in the `POST /notify` payload determines which handler fires in `cogs/notifications.py`:

| `event_type` | Bot action |
|-------------|-----------|
| `session_proposed` | Post embed + seed 🇦–🇪 reactions; store message→session mapping |
| `session_confirmed` | Post confirmed embed + seed ✅/❌ attendance reactions |
| `session_reminder` | Post reminder embed |
| `session_cancelled` | Post cancellation embed |
| `session_completed` | Post completion embed; prompt GM to record if no transcript |
| `vote_update` | Post live vote-count embed |
| `session_summarised` | _(planned)_ Post summary embed after backend completes transcription |

---

## Recording Pipeline

### Current state

The bot owns the full pipeline end-to-end:

```
GM runs /record start <session_id>
  └── Bot joins voice channel, starts WaveSink per user

GM runs /record stop  (or auto-stop after MAX_RECORDING_HOURS)
  └── Bot leaves voice
  └── utils/audio.py: mix per-user WAV files → mono MP3 (FFmpeg subprocess)
  └── services/transcription.py: POST MP3 to Whisper (local container or OpenAI API)
  └── services/summarisation.py: send transcript to LLM (Ollama or Anthropic/OpenAI)
  └── POST /api/bot/sessions/{id}/transcript → saves transcript + summary to DB
  └── Bot posts summary embed to Discord channel
```

Whisper and LLM configuration lives in the bot's `config.py` (env vars) and can be overridden by admin settings fetched from `GET /api/bot/settings` on startup.

### Planned refactor (target state)

The goal is to move all AI/ML work to the backend, making the bot a pure Discord I/O layer. This requires new backend work and a bot change:

```
GM runs /record start <session_id>
  └── Bot joins voice channel, starts WaveSink

GM runs /record stop
  └── Bot mixes WAV → MP3 (stays in bot — Discord-side work)
  └── Bot writes MP3 to shared audio_temp Docker volume
  └── POST /api/bot/sessions/{id}/audio  { "file_path": "/tmp/questboard-audio/xxx.mp3" }
          │
          ▼
    Backend queues Celery task:
      1. Read MP3 from audio_temp volume
      2. POST to configured Whisper endpoint (remote GPU server)
      3. Summarise transcript with configured LLM
      4. Save transcript + summary to sessions table
      5. Delete MP3 from volume
      6. POST {bot_url}/notify  { event_type: "session_summarised", ... }
          │
          ▼
    Bot posts summary embed to Discord channel
```

**Work required:**
- Backend: `POST /api/bot/sessions/{id}/audio` endpoint + Celery task (steps 1–6 above)
- Bot: write to `audio_temp` volume, call `/audio` endpoint instead of uploading a finished transcript; remove `services/transcription.py`, `services/summarisation.py`, `services/qa.py`; remove Whisper/LLM settings from `config.py`

After this refactor, Whisper and LLM configuration belongs entirely to the backend (Admin → Bot Settings). The `/ask` slash command will call a backend endpoint rather than running inference on the bot.

---

## Security Design

| Concern | Mechanism |
|---------|-----------|
| User authentication | OIDC PKCE — no passwords stored |
| Session management | Server-side Redis sessions, opaque cookie |
| CSRF | SameSite=Lax cookie + state parameter in OIDC flow |
| PKCE replay | Atomic `GETDEL` — state token consumed in a single Redis command |
| Authorisation | FastAPI dependency chain checks campaign membership / GM role per request |
| Bot authentication | `X-Bot-Key` header + `secrets.compare_digest` (both directions) |
| Bot key storage | Stored in `app_settings` via `settings_service`; rotatable without redeploy |
| Invite code comparison | `hmac.compare_digest` — constant-time, prevents timing attacks |
| SSRF | `discord_webhook_url` validated against `https://discord.com/api/webhooks/` |
| Rate limiting | slowapi: 10 req/min on `/auth/*`, keyed by remote IP |
| Security headers (API) | `SecurityHeadersMiddleware`: X-Frame-Options, X-Content-Type-Options, Referrer-Policy, CSP |
| Security headers (SPA) | Nginx `add_header` directives in `nginx.conf` |
| Secrets in responses | Global exception handler returns only `{"detail": "Internal server error"}` |
| SQL injection | SQLAlchemy ORM with parameterised queries — no raw SQL in application code |
| Dependency vulnerabilities | `pip-audit` pre-commit hooks for both backend and bot requirements |
| Audio / transcript data | Never logged; only metadata (session ID, word count, file size, duration) |
| TLS | Terminated externally by reverse proxy — not implemented in this codebase |

---

## Key Design Decisions

### Why co-deploy the bot with the webapp?

The bot and webapp are tightly coupled: they share a `BOT_API_KEY`, communicate on the same Docker network, and in the planned recording refactor will share a Docker volume. Separate deployment would require exposing the bot's HTTP server publicly and managing two sets of secrets. Co-deployment keeps the network boundary internal, the secret rotation simple, and the operational surface small.

### Why does the bot have its own HTTP server?

Discord's gateway is outbound-only. The backend needs to push events (session confirmed, reminder) to Discord in real time as Celery tasks fire. A lightweight aiohttp server on the bot is the simplest way to receive these pushes. The alternative — polling from the bot — would add latency and unnecessary API traffic.

### Why is transcription/summarisation moving to the backend?

The bot is a Discord I/O layer. Running Whisper inference and LLM summarisation on the bot process ties heavy CPU/memory work to the Discord event loop and forces AI configuration (model endpoints, API keys) to live on the bot. The backend Celery worker model is a better fit: workers scale independently, the admin panel already manages AI settings, and the bot simplifies to a thin audio-capture and Discord-posting layer.

### Why async SQLAlchemy?

FastAPI is built on Starlette/asyncio. Using `asyncpg` + async SQLAlchemy means database I/O does not block the event loop, allowing a single worker process to handle concurrent requests efficiently.

### Why Celery for reminders?

Reminders fire at precise times up to 7 days in the future. Celery's `apply_async(eta=...)` combined with Celery Beat handles this reliably without polling. Task IDs are stored on the `Session` record so pending reminders can be revoked atomically when a session is rescheduled or cancelled.

### Why pass all data as Celery task arguments?

Celery workers don't share memory with the web server. Passing everything the task needs (campaign name, session title, webhook URL, etc.) as arguments at schedule time avoids async database access inside synchronous Celery tasks and makes tasks self-contained and re-runnable.

### Why Redis for sessions instead of JWTs?

- **Instant revocation**: deleting a Redis key logs the user out immediately with no denylist needed.
- **Low latency**: sub-millisecond key lookups; a database query on every request would add unnecessary load.
- **Simplicity**: no JWT library, no key rotation, no claim validation logic.

### Why a NotificationBackend Protocol?

The `runtime_checkable` Protocol allows the Discord backend to be swapped for another implementation (email, Slack, etc.) without changing any service or task code. The bot integration follows the same principle: the Celery task tries the bot first, falls back to the webhook, and the service layer is unaware of which path was taken.

### Why UUIDs for all primary keys?

Sequential integer PKs are enumerable — an attacker who knows one record ID can trivially probe adjacent IDs. UUIDs make resource IDs unguessable, providing a defence-in-depth layer on top of the authorisation checks.
