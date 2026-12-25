# Wayside Table architecture

This document describes how Wayside Table is built: its services, data model and key design decisions. Wayside Table is a self-hosted web app for running tabletop RPG campaigns, with a Discord bot.

---

## Table of contents

1. [High-level overview](#high-level-overview)
2. [Service map](#service-map)
3. [Request lifecycle](#request-lifecycle)
4. [Authentication](#authentication)
5. [Cross-component communication](#cross-component-communication)
6. [Data model](#data-model)
7. [Session scheduling modes](#session-scheduling-modes)
8. [Notification system](#notification-system)
9. [Recording pipeline](#recording-pipeline)
10. [The shared screen and turns](#the-shared-screen-and-turns)
11. [Security design](#security-design)
12. [Key design decisions](#key-design-decisions)

---

## High-level overview

Wayside Table is a monorepo with two components that are always deployed together: a web app (a FastAPI backend and a React single-page frontend) and a Discord bot. Both run on the same Docker host and build from one root Dockerfile.

```
Browser
  │
  ▼
Nginx (port 80/443)             ← TLS terminated externally by reverse proxy
  ├── /api/*  ─────────────────► FastAPI backend (:8000)
  │     └── /api/foundry/ws ───► the Foundry module's WebSocket
  ├── /auth/*, /public/*, /calendar/*
  │                     ───────► FastAPI backend (:8000)
  └── /*      ─────────────────► React SPA (static files, including /screen)
                                        │
                                  PostgreSQL (:5432)
                                  Redis (:6379)
                                        │
                                 Celery Worker ──► POST /notify ──► Discord Bot (:8080)
                                 Celery Beat                                │
                                                                     Discord Gateway
                                                                     (voice + reactions)
```

The bot runs a small aiohttp HTTP server (default port 8080) for calls from the backend. It connects out to Discord's gateway for events and voice. Every call between the bot and the backend uses `X-Bot-Key` authentication.

---

## Service map

| Service | Dockerfile target | Purpose |
|---------|-------------------|---------|
| `db` | `postgres:18-alpine` | Primary data store |
| `redis` | `redis:7-alpine` | Session store, Celery broker and result backend, bot state, the bot's durable event stream |
| `backend` | `backend-prod` | FastAPI REST API |
| `worker` | `backend-prod` | Celery task executor (reminders, notifications, audio transcription and summaries, room recordings) |
| `beat` | `backend-prod` | Celery Beat scheduler (polls due reminders every minute, marks sessions played every 5 minutes, and runs the retention, shared-screen and other sweeps) |
| `frontend` | `frontend-prod` | Nginx: serves React SPA, proxies `/api`, `/auth`, and `/public` to backend |
| `bot` | `bot-prod` | Discord bot: aiohttp HTTP server + Discord gateway client |

A one-shot `migrate` service also runs `alembic upgrade head` before `backend`, `worker` and `beat` start. All services are built from the root `Dockerfile`. Development targets (`backend-dev`, `frontend-dev`, `bot-dev`) hot-reload and bind-mount the source. Production targets copy the source and run with multiple workers.

### Redis database allocation

| Redis DB | Usage | Owner |
|----------|-------|-------|
| `0` | User sessions, OIDC PKCE state, Discord linking tokens (`discord_link:<token>`), Foundry pairing codes (`qb:foundry:pair:<code>`), the bot's event stream (`qb:bot:events`), the active recording per server (`qb:bot:recording:<guild_id>`), bot message-to-session mappings (`qb_msg:<id>`) | Backend and bot |
| `1` | Celery broker (task queue) | Celery. Don't use it directly. |
| `2` | Celery result backend | Celery. Don't use it directly. |

### Shared Docker volumes

| Volume | Purpose |
|--------|---------|
| `postgres18_data` | PostgreSQL 18 data directory (`/var/lib/postgresql`) |
| `postgres_data` | The old PostgreSQL 16 cluster, kept as the rollback until removed (see [OPERATIONS.md](docs/OPERATIONS.md#upgrading-postgresql-16--18)) |
| `redis_data` | Redis persistence |
| `audio_temp` | The bot writes each Discord recording here, and the backend writes the pieces of a room recording here. The worker reads both for transcription (see [Recording pipeline](#recording-pipeline)). |
| `media` | Uploaded files and pictures (mounted at `/app/media` on the backend and worker) |

---

## Request lifecycle

### A typical web API request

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
  │  Reads the stored key from app_settings via settings_service
  │  secrets.compare_digest(header_key, stored_key)
  └── 401 on mismatch
  ▼
Route handler → Service layer → PostgreSQL
```

---

## Authentication

### User authentication (OIDC and session cookie)

Wayside Table uses OpenID Connect with PKCE. No passwords are stored.

```
1. User chooses Sign in on the front page
   └── Browser navigates straight to GET /auth/login (one click, #1550)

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

Because sessions live in Redis, deleting the key logs a user out at once. No JWT denylist is needed.

### Discord account linking

Players link their Discord account to Wayside Table so that emoji reactions count as votes:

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

## Cross-component communication

### Backend to bot

The backend calls the bot's HTTP server when a campaign has a `guild_id` and `QUESTBOARD_BOT_URL` is set.

| Endpoint | When called |
|----------|-------------|
| `POST /notify` | Session proposed, confirmed, canceled or played, a reminder is due, a vote is cast, a summary is approved, a card is revealed |
| `POST /record/start` | A GM starts a Discord recording from the session page |
| `POST /record/stop` | A GM stops that recording |
| `GET /record/status` | The session page polls the recording's state |
| `POST /record/test` | A GM runs "Test the bot" |
| `POST /test-channel` | A GM tests a campaign's Discord channel |
| `GET /identity` | Admin → Discord checks who the bot is signed in to Discord as, and what it can do |
| `GET /discord/guilds` | The Discord server picker in a campaign's Settings |
| `GET /health` | The container health check |

Every call includes `X-Bot-Key: <BOT_API_KEY>`, except `/health`. Events also travel over a durable Redis stream (`qb:bot:events`), so an event raised while the bot is down is delivered when it returns. If a call to the bot fails, the task falls back to the campaign's Discord webhook, so Wayside Table never drops a notification without a trace.

### Bot to backend

The bot calls the backend's REST API for all data. The table lists the main endpoints. `webapp/backend/app/routers/bot.py` has the full set.

| Endpoint | Purpose |
|----------|---------|
| `GET /api/bot/meta` | The bot's startup check that its `BOT_CONTRACT_VERSION` matches the backend's |
| `GET /api/bot/sessions/upcoming` | Upcoming confirmed sessions (next 7 days) |
| `GET /api/bot/sessions/{id}/timeslots` | Slots + vote counts + campaign metadata |
| `GET /api/bot/sessions/{id}/summary` | Session summary and GM notes for `/recap`. The summary is null until it's cleared for Discord (approved by a GM, or already posted before D96), and `summary_status` is then `"awaiting_approval"` (D96, contract 2) |
| `POST /api/bot/sessions/{id}/notes` | Create/append a private session note via `/note` |
| `GET /api/bot/guilds/{guild_id}/sessions/by-number/{number}` | A session by its number, for `/recap <number>` |
| `POST /api/bot/sessions/{id}/recording-started` | `/record start` is about to capture this session |
| `POST /api/bot/sessions/{id}/audio` | A recording stopped: the session's audio directory is ready for transcription |
| `POST /api/bot/recording-tests/{id}/audio` | The audio of a "Test the bot" run |
| `PUT /api/bot/sessions/{id}/timeslots/{slot}/vote` | Submit a reaction vote |
| `PUT /api/bot/sessions/{id}/attendance/{discord_user_id}` | Record attendance via ✅/❌ reaction |
| `GET /api/bot/campaigns/{id}/linked-users` | Discord-linked members for a campaign |
| `GET /api/bot/platform-links/{platform}/{id}` | Resolve Discord ID → Wayside Table user |
| `GET /api/bot/link-status/{token}` | Poll whether a linking token was consumed |
| `POST /api/bot/linking-tokens` | Register a one-time linking token |
| `GET /api/bot/settings` | Fetch admin-configured Whisper/LLM endpoints |
| `GET /api/bot/guilds/{guild_id}/next-session` | Next confirmed session for a guild |
| `GET /api/bot/guilds/{guild_id}/sessions/history` | Played sessions with approved summaries |
| `POST /api/bot/guilds/{guild_id}/sessions/ask` | A `/ask` question, answered by the backend from the campaign's summaries |

All calls use `X-Bot-Key: <BOT_API_KEY>`.

---

## Data model

### Core tables

These are the tables the rest of this document refers to, not all of them. `webapp/backend/app/models/` has one file per table, and is the source of truth.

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

**Owner and GM (#644).** `campaign_members.role` says who runs the game.
`campaigns.owner_id` says who is responsible for the campaign. The owner is
always a member, as a GM or a player, and owning grants **no content access**.
Owner-only (`require_owner`): setting roles, archive, trash, untrash, transfer;
un-archive is `require_owner_or_admin`. Membership management (invites, join
approval, adding members) is "GM or owner", decided by
`invite_service.can_manage_membership`. A campaign can have no GM, but it always has an owner. The owner can't leave or be removed, and Wayside Table refuses to delete an account that owns a campaign.

Every way into a campaign by invite (the dashboard Join box, `/join/<code>`, and signing up through one) goes through `invite_service.redeem_invite`. It locks the invite row, refuses a dead invite with one generic message, and uses up no invite use for someone who is already in or already waiting. Pending requesters live in their own table, so no membership check can let one in by forgetting a status filter.

### Session tables

```
sessions
  ├── id (UUID PK)
  ├── campaign_id (UUID FK → campaigns)
  ├── title, description (TEXT nullable)
  ├── scheduling_mode (ENUM: vote | direct | tentative)
  ├── status (ENUM: proposed | confirmed | in_progress | completed | cancelled)  ← `completed` is shown as "played"
  ├── confirmed_time (TIMESTAMPTZ nullable)
  ├── transcript, summary (TEXT nullable)  ← written by the backend's audio tasks
  ├── recording_source (TEXT nullable)  ← 'discord' or 'room'; NULL on rows from before room recording
  ├── voices_named_at (TIMESTAMPTZ nullable)  ← set when a GM writes a room recording's summary
  ├── celery_task_ids (JSONB nullable)   ← legacy column, no longer written (reminders are poll-based)
  ├── created_by (UUID FK → users)
  └── created_at (TIMESTAMPTZ)

time_slots
  ├── id (UUID PK)
  ├── session_id (UUID FK → sessions)
  ├── proposed_time (TIMESTAMPTZ)
  └── created_at (TIMESTAMPTZ)

votes                              ← one row per (time_slot, user), updated on change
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

room_recording_parts               ← the pieces of a room recording (#1541)
  ├── id (UUID PK), session_id (UUID FK → sessions, CASCADE)
  ├── seq (INTEGER)                ← 1, 2, ...; unique with session_id
  ├── kind (TEXT: mic | file), filename (TEXT nullable), content_type (TEXT)
  ├── bytes_received (BIGINT), seconds_received (DOUBLE PRECISION nullable)
  └── created_at, closed_at, created_by_id (UUID FK → users, SET NULL)

session_voices                     ← the voices the ASR server separated (#1541)
  ├── id (UUID PK), session_id (UUID FK → sessions, CASCADE)
  ├── number (INTEGER)             ← "Voice N"; unique with session_id
  ├── label (TEXT)                 ← the server's own speaker label
  ├── seconds, turns, spread, may_be_several, clips (JSONB, 2 short clips)
  └── assignment (TEXT nullable), user_id (UUID FK → users, SET NULL)  ← what the GM named it

table_screens                      ← a TV or tablet at the table (#1552)
  ├── id (UUID PK)
  ├── token_hash (TEXT unique)     ← sha256 of the screen's secret, never the secret
  ├── code (TEXT nullable), code_expires_at (TIMESTAMPTZ nullable)
  ├── session_id (UUID FK → sessions, CASCADE, nullable until paired)
  ├── paired_at, paired_by_id, number, last_seen_at, created_at
  └── revoked_at (TIMESTAMPTZ nullable)

session_fights                     ← the turn order, one per session while a fight runs (#1553)
  ├── id (UUID PK), session_id (UUID FK → sessions, CASCADE, unique)
  ├── source (TEXT: quest_board | foundry), foundry_combat_id (TEXT nullable)
  ├── round (INTEGER), current (TEXT nullable)
  ├── entries (JSONB)              ← [{id, name, initiative, hidden, kind, character_id?}]
  └── started_at, updated_at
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

lore_entries                      ← wiki pages (the table keeps its old name)
  ├── id (UUID PK)
  ├── campaign_id (UUID FK → campaigns)
  ├── entry_type (ENUM, see models/lore_entry.py `LoreType`)
  ├── title, body (TEXT)
  # plus many more columns: player title, pronouns, GM notes, audience and drafts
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
  # Can be rotated without a redeploy under Admin → Discord, AI models and Email.
```

All primary keys are UUIDs (`UUID(as_uuid=True)`). Foreign keys use `ON DELETE CASCADE` unless the diagram says otherwise.

---

## Session scheduling modes

### `vote`

- The GM creates a session with 2 to 5 proposed time slots.
- On bot-connected campaigns, a `session_proposed` notify fires: the bot posts a rich embed and seeds 🇦–🇪 reactions.
- Players vote by reacting (bot path) or clicking the VotingGrid in the web app (direct path).
- The GM confirms a time, usually the winner. Any proposed time can be confirmed, including a tied time or an earlier one (#1567). Reminders start from that point.

### `direct`

- The GM gives one time. The session is `confirmed` at once, and reminders start from creation.

### `tentative`

- The GM gives one time. The session stays `proposed` until the GM confirms it.

---

## Notification system

### Routing

Every Celery notification task follows this pattern:

```
1. If campaign.guild_id is set AND QUESTBOARD_BOT_URL is configured:
   └── POST {bot_url}/notify  with X-Bot-Key
       ├── 2xx → return (bot handles rich Discord embed)
       └── error → log warning, fall through to webhook (never drop silently)

2. Otherwise (or on bot failure):
   └── POST campaign.discord_webhook_url  (or nothing. There is no instance-wide
       fallback since D67; a campaign with neither a bot guild nor its own
       webhook gets no Discord post)
```

### Celery tasks

| Task | Trigger |
|------|---------|
| `send_session_confirmed` | Session status changes to `confirmed` |
| `poll_session_reminders` | Celery Beat, every minute. Delivers any reminder whose offset is due, deduplicated by `session_reminders_sent` rows |
| `send_session_proposed` | Vote-mode session created on bot-connected campaign |
| `send_session_cancelled` | Session canceled on bot-connected campaign |
| `send_session_completed` | A session is marked played (`confirmed → completed`) |
| `send_vote_notification` | Vote cast (mode=`each_vote` or all members voted in `all_voted` mode) |
| `send_recap_email` | A GM approves the session; emails opted-in attendees |
| `auto_close_voting` | Scheduled at session creation when `vote_auto_close_hours` is set |
| `auto_complete_sessions` | Celery Beat, every 5 minutes. Marks a confirmed session played when its time has passed |
| `process_audio` | The bot hands off a recording (see [Recording pipeline](#recording-pipeline)) |
| `process_room_audio` | A GM finishes a room recording |
| `summarise_session` | A GM names the voices of a room recording and writes the summary |

### Rescheduling and cancellation

The `poll_session_reminders` Beat task delivers reminders and is the single system of record. It deduplicates by `session_reminders_sent` rows (unique per session and offset). A reschedule clears those rows so the poller fires again for the new time, and sends a fresh confirmation notice the way `confirm_session` does. Cancellation stops the poller from selecting the session. There is no ETA-scheduled reminder task and no per-session task revocation (the legacy `send_session_reminder`/`celery_task_ids` path was retired in v3.3.0).

### Bot event types

When routing through the bot, the `event_type` field in the `POST /notify` payload determines which handler fires in `cogs/notifications.py`:

| `event_type` | Bot action |
|-------------|-----------|
| `session_proposed` | Post embed + seed 🇦–🇪 reactions; store message→session mapping |
| `session_confirmed` | Post confirmed embed + seed ✅/❌ attendance reactions |
| `session_reminder` | Post reminder embed |
| `session_cancelled` | Post cancellation embed |
| `session_completed` | Post the "played" embed, and ask the GM to record if there's no transcript |
| `vote_update` | Post live vote-count embed |
| `session_summarised` | No longer sent (D96). It posted a draft summary embed with 👍/⚠️/❌ feedback reactions when transcription finished. The handler stays for events queued before the upgrade |
| `session_summary_approved` | Post the approved summary. Since D96, this is the first time a summary reaches Discord. It deletes the pre-D96 draft first when the event carries its message id |
| `shelf_reveal` | Post a Session Reference Shelf card's player-safe side |
| `notification_dm` | Send one person's notification as a Discord DM |

`docs/INTEGRATIONS.md` lists every event.

---

## Recording pipeline

All AI work lives in the backend. The bot only handles Discord and captures audio. A session is recorded one of two ways, and both end in the same summary step:

- **Discord:** the bot records each speaker on a separate track.
- **A room:** one microphone or file, uploaded from the browser. The GM names the voices.

### Discord: one track per speaker

```
GM runs /record start <session_id>
  └── Authorization check (Manage Server, or verified-linked campaign GM); anyone else is denied
  └── Bot joins voice and streams each user's audio straight to disk as it arrives,
      converted to 16 kHz mono on the way in (nothing is buffered in memory)

GM runs /record stop  (or auto-stop after MAX_RECORDING_HOURS)
  └── Same authorization check
  └── Bot leaves voice
  └── Per user: write a WAV header around the raw track (no re-encode)
      at {audio_temp}/{session_id}/{discord_user_id}.wav
  └── Write speakers.json (discord_user_id → display_name) into the same dir
  └── POST /api/bot/sessions/{id}/audio  { "session_dir": "/tmp/questboard-audio/<session_id>", "guild_id": ... }
          │  (backend verifies the session's campaign belongs to guild_id, else 404)
          ▼
    Backend queues the process_audio Celery task:
      1. Read the WAV tracks + speakers.json from the audio_temp volume
      2. Transcribe each speaker's WAV via the configured remote Whisper endpoint
      3. Drop the segments Whisper made for silence, then merge the per-speaker
         segments into one attributed transcript, sorted by timestamp
      4. Summarize the merged transcript with the configured LLM
      5. Save transcript + summary to the sessions table
      6. Notify in Wayside Table: the GMs have a transcript to review, everyone
         has a recap to read (on failure: the GMs only, that it failed)
          │
          ▼
    Nothing goes to Discord yet (D96). Members answer "Does this look right?"
    in Wayside Table; the GM reviews, with the tally, and approves
          │
          ▼
    Approve → session_summary_approved → bot posts the approved summary
```

### A room: one mixed track, voices named by the GM

```
GM chooses where to record on the session's Recording panel:
Discord, this device's microphone, or a file
  └── Browser sends the audio in pieces as it records or uploads:
      POST /api/sessions/{id}/room-recording/parts            (start a part)
      PUT  /api/sessions/{id}/room-recording/parts/{seq}      (each piece, up to 8 MiB)
      POST /api/sessions/{id}/room-recording/parts/{seq}/close
      A closed page or a lost connection loses only what wasn't sent yet.

GM stops, or the upload ends:
  └── POST /api/sessions/{id}/room-recording/finish
          ▼
    Backend queues the process_room_audio Celery task:
      1. Join the parts into {audio_temp}/{session_id}/room/room.wav (16 kHz mono)
      2. Send it to the ASR server with diarize=true (WhisperX, API v3).
         A server that can't separate voices fails the run, with a message
         for an administrator
      3. Drop the segments made for silence, as for Discord
      4. Write the transcript with the labels Voice 1, Voice 2 and so on
         (Voice 1 spoke most), and keep 2 short clips of each voice.
         No summary yet
      5. Tell the GMs to name the voices
          │
          ▼
    GM names each voice on the session page (GET and PUT /api/sessions/{id}/voices):
    a member, a guest or noise. A voice that holds more than one person can be
    named line by line. Wayside Table suggests no names
          │
          ▼
    GM chooses "Write the summary" (POST /api/sessions/{id}/voices/write-summary)
      └── The summarise_session task applies the names to the transcript, then
          runs the same summary stage as process_audio, so the two paths can't drift apart
```

The summary, review, approval and retention steps that follow are the same for both paths: nothing reaches Discord until a GM approves, and the retention policy applies to the room's audio too. Room recording needs the WhisperX server with voice separation. `docs/design/room-recording.md` is the contract between the backend and the frontend.

### Keeping the audio

The per-session audio directory is **not** deleted when processing ends, so a GM can process the session again. How long it stays is the retention policy: the instance default, a campaign override and an administrator's cap (`settings_service`, `app/retention.py`). Under the usual `retain_days` mode the clock starts when the audio is first processed (`sessions.audio_processed_at`, #791), whether or not a GM approves the session. `trash_after_approval` waits for approval. Every mode reaches deletion through the audio trash and its grace period (#427), never in one step. `enforce_retention` (Celery Beat) deletes audio once its grace period is over and its GMs have been warned.

The bot's startup sweep of `audio_temp` skips any directory it marked as handed off, so it never deletes a recording the backend owns. It also never looks inside `audio_temp/tests/`, where "Test the bot" audio lives until it's transcribed.

If the bot stops during a recording, its raw tracks stay in `audio_temp`. At the next startup, `recover_interrupted_recordings` converts and hands off those tracks, and the bot tells the campaign's channel what happened to the audio (#399, #393).

Whisper and LLM configuration belong to the backend (Admin → AI models). The `/ask` slash command calls a backend endpoint, so the bot never runs inference.

---

## The shared screen and turns

Both belong to Table mode and were added in 5.4.0 (In-Person Tables).

**The shared screen (#1552).** A TV or tablet opens `/screen`, which needs no sign-in. The backend makes a screen (`POST /api/screens`) and returns a secret token and a 6-character pairing code, valid for 10 minutes. The screen sends the token in `X-Screen-Token` and polls `GET /api/screens/me`. In Table mode the GM types the code (`POST /api/sessions/{id}/screens`), which pairs the screen to that session. Only a hash of the token is stored. The screen has no controls. It shows the newest card revealed to it, the turn order, and the table's lines and veils when the GM shows them (`POST /api/sessions/{id}/screens/lines`). An hourly `sweep_screens` task deletes screens that were never paired and unpairs screens 12 hours after their session is played or canceled. The contract is `docs/design/shared-screen.md`.

**Turns (#1553).** One fight at a time for each session, stored in `session_fights`. The GM runs it in Wayside Table (`/api/sessions/{id}/turns`: start, change, next, end), or follows Foundry. When the paired Foundry world runs a combat, the module reports it over the Foundry socket as a `combat` event. Only the connection's holder is trusted. The backend writes it into `session_fights` with `source = foundry` for the session being played, and then the write routes answer 409 so the GM changes it in Foundry. A creature marked hidden is left off what players and the shared screen get (D399). The contract is `docs/design/turns-and-lines.md`.

---

## Security design

| Concern | Mechanism |
|---------|-----------|
| User authentication | OIDC PKCE, no passwords stored |
| Session management | Server-side Redis sessions, opaque cookie |
| CSRF | SameSite=Lax cookie + state parameter in OIDC flow |
| PKCE replay | Atomic `GETDEL` consumes the state token in a single Redis command |
| Authorization | FastAPI dependency chain checks campaign membership, GM role and campaign ownership (#644) on each request |
| Bot authentication | `X-Bot-Key` header + `secrets.compare_digest` (both directions) |
| Bot key storage | Stored in `app_settings` via `settings_service`; can be rotated without a redeploy |
| Invite code comparison | `hmac.compare_digest`, which takes the same time however much matches, so it prevents timing attacks |
| SSRF | `discord_webhook_url` is parsed as a real URL and checked against a Discord host allowlist when it's saved (campaign and admin settings), and again just before each server-side POST. The scheme must be `https`, the host one of discord.com, discordapp.com, ptb.discord.com or canary.discord.com, and the path `/api/webhooks/` |
| Rate limiting | slowapi: 10 req/min on `/auth/*`, keyed by remote IP |
| Security headers (API) | `SecurityHeadersMiddleware`: X-Frame-Options, X-Content-Type-Options, Referrer-Policy, CSP |
| Security headers (SPA) | Nginx `add_header` directives in `nginx.conf` and `nginx-security-headers.conf` |
| Secrets in responses | Global exception handler returns only `{"detail": "Internal server error"}` |
| SQL injection | SQLAlchemy ORM with parameterized queries |
| Dependency vulnerabilities | `pip-audit` pre-commit hooks for the backend and bot requirements |
| Audio and transcript data | Never logged. Only metadata is logged (session ID, word count, file size, duration) |
| Shared screen | A random token, stored only as a hash. The screen can read one session's player-safe content and nothing else. Hidden creatures are never sent to it (D399) |
| TLS | Terminated by an external reverse proxy, not by this codebase |

---

## Key design decisions

### Why deploy the bot with the web app?

The bot and web app are tightly coupled. They share a `BOT_API_KEY`, talk over the same Docker network, and share the `audio_temp` volume for recordings. Deploying them apart would mean exposing the bot's HTTP server publicly and managing two sets of secrets. Deploying them together keeps the network boundary internal, key rotation simple and the surface small.

### Why does the bot have its own HTTP server?

Discord's gateway is outbound-only. The backend needs to push events (a session is confirmed, a reminder is due) to Discord as they happen. A small aiohttp server on the bot is the simplest way to receive them. Polling from the bot would add delay and extra API traffic. For events that must not be lost, the backend also writes to a durable Redis stream, which the bot reads when it's back.

### Why do transcription and summaries live in the backend?

The bot handles Discord. Running Whisper and LLM summaries in the bot process would put heavy CPU and memory work on the Discord event loop, and would force the AI settings (model endpoints, API keys) to live on the bot. Backend Celery workers fit better. They scale on their own, the admin pages already manage the AI settings, and a room recording, which has no bot, uses the same code. The bot stays a thin layer for capturing audio and posting to Discord.

### Why async SQLAlchemy?

FastAPI is built on Starlette and asyncio. With `asyncpg` and async SQLAlchemy, database I/O doesn't block the event loop, so one worker process can handle many requests at once.

### Why poll for reminders instead of scheduling them?

Reminders fire at offsets up to 7 days before a session. An earlier design used Celery ETA tasks (`apply_async(eta=...)`) with task IDs stored on the session for revocation. It kept its own Redis dedup store apart from the database, so a rescheduled session could be reminded twice, and in-flight ETA tasks survived deploys unpredictably. Reminders are now delivered by one `poll_session_reminders` Beat task that runs every minute. It's deduplicated by `session_reminders_sent` rows in Postgres, so each offset fires exactly once, even across broker and worker restarts. A reschedule clears those rows, and a cancellation stops selecting the session.

### Why pass all data as Celery task arguments?

Celery workers don't share memory with the web server. Passing everything a task needs (campaign name, session title, webhook URL and so on) as arguments when it's scheduled avoids async database access inside synchronous Celery tasks, and makes each task self-contained and safe to run again. Newer tasks, such as the audio tasks, take only an ID and read the database themselves.

### Why Redis for sessions instead of JWTs?

- **Instant revocation:** deleting a Redis key logs the user out at once, with no denylist.
- **Low latency:** a key lookup takes under a millisecond, and a database query on every request would add load.
- **Simplicity:** no JWT library, no key rotation and no claim validation.

### Why a NotificationBackend Protocol?

The `runtime_checkable` Protocol lets another implementation (email, Slack and so on) replace the Discord backend without changing any service or task code. The bot integration follows the same principle. The Celery task tries the bot first and falls back to the webhook, and the service layer never knows which path was taken.

### Why UUIDs for all primary keys?

Sequential integer primary keys can be enumerated: an attacker who knows one record ID can probe the next ones. UUIDs make resource IDs unguessable, which adds a layer of defense on top of the authorization checks.
