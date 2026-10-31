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
| `db` | `postgres:18-alpine` | Primary data store |
| `redis` | `redis:7-alpine` | Session store, Celery broker & result backend, bot state |
| `backend` | `backend-prod` | FastAPI REST API |
| `worker` | `backend-prod` | Celery task executor (reminders, notifications, audio transcription/summarisation) |
| `beat` | `backend-prod` | Celery Beat scheduler (polls due reminders every minute; auto-completes sessions every 5 min) |
| `frontend` | `frontend-prod` | Nginx: serves React SPA, proxies `/api`, `/auth`, and `/public` to backend |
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
| `postgres18_data` | PostgreSQL 18 data directory (`/var/lib/postgresql`) |
| `postgres_data` | The old PostgreSQL 16 cluster, kept as the rollback until removed (see [OPERATIONS.md](docs/OPERATIONS.md#upgrading-postgresql-16--18)) |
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
   ├── New user + INVITE_CODE set: admitted only by the instance code, or by
   │   the campaign invite in a /join/<code> `next` if it is redeemable now
   │   (the user row and the invite redemption share one transaction, so a
   │   refusal creates no account). Refusal is a 302 to /auth-error (#643)
   ├── Upserts User record in PostgreSQL (keyed on oidc_issuer + oidc_sub)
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
| `GET /api/bot/sessions/{id}/summary` | Session summary and GM notes for `/recap`. The summary is null until it is cleared for Discord — approved by a GM, or already posted before D96 — with `summary_status: "awaiting_approval"` (D96, contract 2) |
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
  ├── owner_id (UUID FK → users, RESTRICT, NOT NULL) ← always a member; not a role (#644)
  ├── discord_webhook_url (TEXT nullable)
  ├── join_requires_approval (BOOLEAN)          ← invite use queues a join request (#643)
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

campaign_invites                  ← one row per invite link a GM issued (#643)
  ├── campaign_id (UUID FK → campaigns, CASCADE)
  ├── code (TEXT unique)          ← plaintext on purpose: a GM re-copies live links
  ├── label (TEXT nullable)       ← e.g. "for Sam"; never shown to the link holder
  ├── created_by (UUID FK → users, SET NULL), created_at
  ├── expires_at (TIMESTAMPTZ nullable)
  ├── max_uses (INTEGER nullable) ← NULL = unlimited
  ├── use_count (INTEGER)
  └── revoked_at (TIMESTAMPTZ nullable)

invite_redemptions                ← audit trail: who arrived through which link
  ├── invite_id, user_id, campaign_id (UUID FKs, CASCADE)
  ├── redeemed_at (TIMESTAMPTZ)
  └── outcome (TEXT CHECK: joined | requested)

campaign_join_requests            ← waiting for approval; NOT a campaign_members status
  ├── campaign_id, user_id (UUID FKs, CASCADE; unique together)
  ├── invite_id (UUID FK → campaign_invites, SET NULL)
  └── created_at (TIMESTAMPTZ)

campaign_ownership_offers         ← transfer needs the recipient's acceptance (#644)
  ├── campaign_id, from_user_id, to_user_id (UUID FKs, CASCADE)
  ├── created_at, expires_at (TIMESTAMPTZ) ← 7 days; expiry is lazy, resolved on read
  ├── resolved_at (TIMESTAMPTZ nullable)
  └── outcome (TEXT CHECK: accepted | declined | cancelled | expired)
                                    partial unique index: one open offer per campaign
```

**Owner and GM (#644).** `campaign_members.role` says who runs the game;
`campaigns.owner_id` says who is responsible for the campaign. The owner is
always a member, as a GM or a player, and owning grants **no content access**.
Owner-only (`require_owner`): setting roles, archive, trash, untrash, transfer;
un-archive is `require_owner_or_admin`. Membership management (invites, join
approval, adding members) is "GM or owner", decided by
`invite_service.can_manage_membership`. A campaign may have no GM; it can never
have no owner — the owner cannot leave or be removed, and account deletion is
refused while the user owns a campaign.

Every way into a campaign by invite — the dashboard Join box, `/join/<code>`,
and signing up through one — goes through `invite_service.redeem_invite`, which
locks the invite row, refuses dead invites with one generic message, and
consumes no use for someone already in (or already waiting). Pending requesters
live in their own table so that no membership check anywhere can let them in
by forgetting a status filter.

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
  ├── celery_task_ids (JSONB nullable)   ← legacy column; no longer written (reminders are poll-based)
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
   └── POST campaign.discord_webhook_url  (or nothing — no instance-wide
       fallback since D67; a campaign with neither a bot guild nor its own
       webhook gets no Discord post)
```

### Celery tasks

| Task | Trigger |
|------|---------|
| `send_session_confirmed` | Session status changes to `confirmed` |
| `poll_session_reminders` | Celery Beat, every minute — delivers any reminder whose offset is due, deduplicated by `session_reminders_sent` rows |
| `send_session_proposed` | Vote-mode session created on bot-connected campaign |
| `send_session_cancelled` | Session cancelled on bot-connected campaign |
| `send_session_completed` | Session auto-transitions `confirmed → completed` |
| `send_vote_notification` | Vote cast (mode=`each_vote` or all members voted in `all_voted` mode) |
| `send_recap_email` | Bot uploads a transcript; emails opted-in attendees |
| `auto_close_voting` | Scheduled at session creation when `vote_auto_close_hours` is set |
| `auto_complete_sessions` | Celery Beat, every 5 min — transitions confirmed → completed when time passes |

### Rescheduling / cancellation

Reminders are delivered by the `poll_session_reminders` Beat task, which is the single system of record — deduplicated by `session_reminders_sent` rows (unique per session/offset). On reschedule, those rows are cleared so the poller re-fires for the new time; a fresh confirmation notice is sent the same way `confirm_session` does. Cancellation simply stops the session from being selected by the poller. There is no ETA-scheduled reminder task and no per-session task revocation (the legacy `send_session_reminder`/`celery_task_ids` path was retired in v3.3.0).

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
| `session_summarised` | No longer sent (D96). Posted a draft summary embed with 👍/⚠️/❌ feedback reactions when transcription finished; the handler stays for events queued before the upgrade |
| `session_summary_approved` | Post the approved summary — since D96 the first time a summary reaches Discord. Deletes the pre-D96 draft first when the event carries its message id |

---

## Recording Pipeline

All AI/ML work lives in the backend; the bot is a pure Discord I/O and audio-capture layer.

```
GM runs /record start <session_id>
  └── Authorization check (Manage Server, or verified-linked campaign GM) — denied otherwise
  └── Bot joins voice channel, captures per-user 48 kHz stereo PCM (VoiceRecvClient)

GM runs /record stop  (or auto-stop after MAX_RECORDING_HOURS)
  └── Same authorization check
  └── Bot leaves voice
  └── Per user: flush PCM → WAV, then FFmpeg-resample to 16 kHz mono
      at {audio_temp}/{session_id}/{discord_user_id}.wav
  └── Write speakers.json (discord_user_id → display_name) into the same dir
  └── POST /api/bot/sessions/{id}/audio  { "session_dir": "/tmp/questboard-audio/<session_id>", "guild_id": ... }
          │  (backend verifies the session's campaign belongs to guild_id, else 404)
          ▼
    Backend queues the process_audio Celery task:
      1. Read the WAV tracks + speakers.json from the audio_temp volume
      2. Transcribe each speaker's WAV via the configured remote Whisper endpoint
      3. Merge per-speaker segments into one attributed transcript, sorted by timestamp
      4. Summarise the merged transcript with the configured LLM
      5. Save transcript + summary to the sessions table
      6. Notify in Quest Board: the GMs have a transcript to review, everyone
         has a recap to read (on failure: the GMs only, that it failed)
          │
          ▼
    Nothing goes to Discord yet (D96). Members answer "Does this look right?"
    in Quest Board; the GM reviews, with the tally, and approves
          │
          ▼
    Approve → session_summary_approved → bot posts the approved summary
```

The per-session audio directory is **not** deleted when processing completes — it is kept until a GM approves the session, so it can be re-processed if transcription fails; `cleanup_trashed_audio` (Celery Beat) removes it after a retention window once the GM trashes it. The bot's own startup sweep of `audio_temp` skips any directory it has marked as handed off, so it never deletes recordings the backend owns.

Whisper and LLM configuration belongs entirely to the backend (Admin → Bot Settings). The `/ask` slash command calls a backend endpoint rather than running inference on the bot.

---

## Security Design

| Concern | Mechanism |
|---------|-----------|
| User authentication | OIDC PKCE — no passwords stored |
| Session management | Server-side Redis sessions, opaque cookie |
| CSRF | SameSite=Lax cookie + state parameter in OIDC flow |
| PKCE replay | Atomic `GETDEL` — state token consumed in a single Redis command |
| Authorisation | FastAPI dependency chain checks campaign membership / GM role / campaign ownership (#644) per request |
| Bot authentication | `X-Bot-Key` header + `secrets.compare_digest` (both directions) |
| Bot key storage | Stored in `app_settings` via `settings_service`; rotatable without redeploy |
| Invite code comparison | `hmac.compare_digest` — constant-time, prevents timing attacks |
| SSRF | `discord_webhook_url` validated (real URL parsing) against a Discord host allowlist — scheme `https`, host in {discord.com, discordapp.com, ptb.discord.com, canary.discord.com}, path `/api/webhooks/` — at write time (campaign + admin settings) and re-checked immediately before each server-side POST |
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

The bot and webapp are tightly coupled: they share a `BOT_API_KEY`, communicate on the same Docker network, and share the `audio_temp` Docker volume for the recording pipeline. Separate deployment would require exposing the bot's HTTP server publicly and managing two sets of secrets. Co-deployment keeps the network boundary internal, the secret rotation simple, and the operational surface small.

### Why does the bot have its own HTTP server?

Discord's gateway is outbound-only. The backend needs to push events (session confirmed, reminder) to Discord in real time as Celery tasks fire. A lightweight aiohttp server on the bot is the simplest way to receive these pushes. The alternative — polling from the bot — would add latency and unnecessary API traffic.

### Why does transcription/summarisation live in the backend?

The bot is a Discord I/O layer. Running Whisper inference and LLM summarisation on the bot process would tie heavy CPU/memory work to the Discord event loop and force AI configuration (model endpoints, API keys) to live on the bot. The backend Celery worker model is a better fit: workers scale independently, the admin panel already manages AI settings, and the bot stays a thin audio-capture and Discord-posting layer.

### Why async SQLAlchemy?

FastAPI is built on Starlette/asyncio. Using `asyncpg` + async SQLAlchemy means database I/O does not block the event loop, allowing a single worker process to handle concurrent requests efficiently.

### Why poll for reminders instead of scheduling them?

Reminders fire at offsets up to 7 days before a session. An earlier design used Celery ETA tasks (`apply_async(eta=...)`) with task IDs stored on the session for revocation, but that path kept its own Redis dedup store separate from the database, so a rescheduled session could be reminded twice, and in-flight ETA tasks survived deploys unpredictably. Reminders are now delivered by a single `poll_session_reminders` Beat task that runs every minute and is deduplicated by `session_reminders_sent` rows in Postgres — exactly-once per offset, surviving broker/worker restarts, with reschedule and cancellation handled by clearing or no longer selecting those rows.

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
