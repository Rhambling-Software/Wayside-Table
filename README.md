# Quest Board

A self-hosted TTRPG session scheduling tool with a Discord companion bot. The GM proposes time slots, players vote on availability, and the group gets notified via Discord before every session. The Discord bot enables reaction-based voting, attendance tracking, and voice session recording with AI transcription and summarisation.

### AI Usage Disclaimer

This project has been created with the assistance of Claude Code, which is an AI coding tool, and may contain errors or vulnerabilities. Review the code before running it to ensure you are comfortable with the risks.

---

## Features

### Web Application

- **OIDC authentication** — works with Authentik, Keycloak, Google, or any compliant provider; no passwords stored
- **Three scheduling modes** — vote (2–5 proposed slots with player voting), direct (auto-confirmed), tentative (pending GM confirmation)
- **Voting grid** — yes/maybe/no availability per slot, scored and highlighted in real time
- **Vote auto-close** — automatically confirm the top-voted slot after a configurable number of hours
- **Customizable reminders** — up to three reminders per campaign with configurable offsets (minutes, hours, or days before the session)
- **Discord notifications** — confirmation + timed reminders via per-campaign or global webhook; Discord bot integration for reaction-based voting
- **Calendar exports** — `.ics` download, Apple Calendar (`webcal://`), and Google Calendar deep-links on confirmed sessions
- **Session notes** — per-user private notes and GM public notes per session; public notes appear in all players' campaign journals
- **Campaign journal** — aggregated view of all sessions with notes, ordered chronologically
- **Attendance tracking** — GM marks who attended on completed sessions
- **Campaign milestones** — GM-managed milestone log (level-ups, major events) with optional session links and dates
- **Campaign wiki** — Wikipedia-style lore encyclopedia with 13 entry types (characters, NPCs, settlements, countries, geography, organizations, deities, businesses, historical events, artifacts, creatures, concepts, documents); per-entry article pages with sidebar category browser, infobox, labelled relationship links, and session appearance history; GM notes invisible to players; `[[Entry Title]]` inline links between articles
- **Lore pipeline** — after each recording is approved the bot auto-proposes new lore entries and relationship links extracted from the transcript; GM reviews proposals in a dedicated queue; bot also proposes relationship updates between existing entries
- **Campaign storyline** — LLM-generated running narrative of the whole campaign, shown on the wiki landing page; GM can set a narrative style, append a new chapter, or trigger a full regeneration
- **Campaign journal** — auto-generated single-paragraph session summaries (GM-controlled toggle) added to the journal after each transcript is approved; players can still read the full AI summary at the top of the session page; all public GM notes aggregate into the journal view
- **Session transcripts** — recording URL, attributed transcript (per-speaker with timestamps), and AI-generated summary surfaced in session detail; party members give 👍/⚠️/❌ feedback before GM approval; approved summary reposted to Discord as a clean embed
- **Lore full-text search** — search across all lore entry titles and body text within a campaign
- **Lore version history** — every edit to a lore entry is snapshotted; GMs and players can browse history and restore any previous version
- **Campaign analytics** — player attendance rates, session frequency, vote participation rates; shareable public link for the analytics page
- **Invite-code gating** — optional `INVITE_CODE` env var controls who can register
- **User profiles** — display name override and timezone selector
- **Character names** — per-campaign character name set by each player
- **Connected accounts** — link Discord and Matrix IDs to your profile for bot integration
- **Admin panel** — user list with last-login, campaign memberships, and attendance stats; grant/revoke admin role; SMTP and webhook configuration
- **Dark / light theme toggle** — dark by default, preference stored in the browser
- **Next-session countdown** — days/hours/minutes until the next confirmed session on each campaign card

### Discord Bot

- **Rich notifications** — interactive Discord embeds with per-slot emoji reactions for vote-mode sessions
- **Reaction voting** — emoji reactions on scheduling notifications record availability votes against linked accounts
- **Attendance RSVP** — ✅/❌ reactions on confirmed-session embeds write to the attendance table
- **Account linking** — `/link` / `/unlink` slash commands connect Discord identities to Quest Board accounts
- **Session commands** — `/next`, `/recap`, `/note`, `/ask` for quick access to session info from Discord
- **Voice recording** — `/record start|stop` captures session audio, transcribes with Whisper, summarises with an LLM, and uploads to Quest Board; party members give emoji feedback on the draft embed; approved summary is reposted as a clean embed
- **Lore proposals** — bot proposes new lore entries and relationship links after each session is processed; GM reviews and approves from the wiki interface

---

## Prerequisites

- [Docker](https://docs.docker.com/get-docker/) 24+
- [Docker Compose](https://docs.docker.com/compose/) v2 plugin
- An OIDC provider (Authentik, Keycloak, Google, etc.) with a configured application
- A Discord application with a bot token (see [Discord Bot Setup](#discord-bot-setup))

---

## Quick Start (Development)

> **Going straight to production?** See [Production Deployment](#production-deployment) — you do not need to run the development stack first.

### 1. Clone and configure

```bash
git clone https://github.com/10thTARDIS/Questboard quest-board
cd quest-board
cp .env.example .env
```

Edit `.env` — the minimum required fields are:

| Variable | Description |
|---|---|
| `SECRET_KEY` | Run `openssl rand -hex 32` |
| `DATABASE_URL` | Must match Postgres credentials below |
| `DATABASE_MIGRATE_URL` | Uses the migrate user (DDL privileges) |
| `OIDC_DISCOVERY_URL` | Provider's `.well-known/openid-configuration` URL |
| `OIDC_CLIENT_ID` | Client ID from your OIDC provider |
| `OIDC_CLIENT_SECRET` | Client secret from your OIDC provider |
| `OIDC_REDIRECT_URI` | Must be `http://localhost:8000/auth/callback` in dev |
| `APP_URL` | Frontend URL — `http://localhost:5173` in dev |
| `DISCORD_BOT_TOKEN` | From Discord Developer Portal (see below). Leave blank to disable Discord connectivity while keeping the bot HTTP service available in dev |
| `BOT_API_KEY` | Run `openssl rand -hex 32` — must be the same value in `.env` for both webapp and bot |

### 2. Start the development stack

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build
```

Services (default ports — override in `.env` if needed):
- **Frontend** → http://localhost:`$FRONTEND_PORT` (default 5173)
- **Backend API** → http://localhost:`$BACKEND_PORT` (default 8000)
- **API docs** → http://localhost:`$BACKEND_PORT`/docs
- **Bot HTTP server** → http://localhost:`$HTTP_PORT` (default 8080)

### 3. Run database migrations

On first start (or after pulling new migrations):

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml exec backend alembic upgrade head
```

### 4. Sign in

Navigate to http://localhost:5173 and click **Sign in with SSO**. If `INVITE_CODE` is set in your `.env`, enter it before signing in to register a new account.

The first user to register is automatically granted admin access.

### 5. Connect the bot

In Quest Board's admin panel (**Admin → Bot Settings**):
- Set **Bot URL** to `http://bot:8080` (internal Docker network address)
- Generate a **Bot API Key** — this must match `BOT_API_KEY` in `.env`

In each campaign's settings, enter the Discord **Server ID** (Guild ID) and **Notification Channel ID**.

---

## Production Deployment

### 1. Clone and configure

```bash
git clone https://github.com/10thTARDIS/Questboard quest-board
cd quest-board
cp .env.example .env
```

Edit `.env` with real secrets and your public domain. Key changes from development defaults:

- Set `APP_URL` to your public URL (e.g. `https://questboard.example.com`)
- Set `QUESTBOARD_PUBLIC_URL` to your public URL (used in Discord linking DMs)
- Set `OIDC_REDIRECT_URI` to `https://questboard.example.com/auth/callback`
- Use strong, unique values for `SECRET_KEY`, `POSTGRES_PASSWORD`, `POSTGRES_MIGRATE_PASSWORD`, and `BOT_API_KEY`
- Update `DATABASE_URL` and `DATABASE_MIGRATE_URL` to match
- Remove the dev port lines (`BACKEND_PORT`, `FRONTEND_PORT`) or leave them — they're unused in production

### 2. Start the stack

```bash
docker compose up -d
```

This now uses the production-safe defaults in `docker-compose.yml`:
pre-built frontend assets, no source bind mounts, no backend port published,
and only the frontend HTTP port exposed by default.

### 3. Run migrations

```bash
docker compose exec backend alembic upgrade head
```

For production, prefer the guarded workflow:

```bash
make migrate-safe
```

This does three things in order:
- runs a schema sanity preflight and refuses to continue if the database looks stamped-but-empty or is missing core tables
- writes an immediate `pg_dump` snapshot under `/app/backups`
- runs `alembic upgrade head`

### 4. Reverse proxy

TLS termination is handled externally. Point your reverse proxy (Caddy, Nginx, Traefik) at the single frontend container port (`HTTP_PORT`, default **80**). The Nginx container serves the React SPA and proxies all `/api/*` and `/auth/*` traffic to the backend internally — your reverse proxy only needs to talk to one port.

### 5. Configure the bot in the admin panel

Navigate to your public URL, sign in, then go to **Admin → Bot Settings**:
- Set **Bot URL** to `http://bot:8080` (internal network — not exposed publicly)
- The Bot API Key should already match `BOT_API_KEY` in your `.env`

---

## Environment Variables

See `.env.example` for the full annotated list. Key variables:

| Variable | Required | Default | Description |
|---|---|---|---|
| `BACKEND_PORT` | No | `8000` | **Dev only** — host port for the FastAPI API |
| `FRONTEND_PORT` | No | `5173` | **Dev only** — host port for the Vite dev server |
| `HTTP_PORT` | No | `8080` | Bot HTTP server port on the internal Docker network |
| `APP_URL` | Yes | — | Frontend origin URL (no trailing slash) |
| `SECRET_KEY` | Yes | — | Random hex string; `openssl rand -hex 32` |
| `INVITE_CODE` | No | `""` | If set, required to register new accounts |
| `DATABASE_URL` | Yes | — | `postgresql+asyncpg://user:pass@host/db` |
| `DATABASE_MIGRATE_URL` | Yes | — | `postgresql+asyncpg://migrate_user:pass@host/db` |
| `REDIS_URL` | No | `redis://redis:6379/0` | Redis for sessions, bot state, and task broker |
| `OIDC_DISCOVERY_URL` | Yes | — | Provider's discovery document URL |
| `OIDC_CLIENT_ID` | Yes | — | OIDC client ID |
| `OIDC_CLIENT_SECRET` | Yes | — | OIDC client secret |
| `OIDC_REDIRECT_URI` | Yes | — | Must match redirect URI in your provider |
| `DEFAULT_DISCORD_WEBHOOK_URL` | No | `""` | Fallback webhook if campaign has none |
| `QUESTBOARD_BOT_URL` | No | `http://bot:8080` | URL of the bot HTTP server; enables bot notifications |
| `BOT_API_KEY` | Yes (with bot) | `""` | Shared secret for webapp ↔ bot calls; same value used by both |
| `CELERY_BROKER_URL` | No | `redis://redis:6379/1` | Celery message broker |
| `CELERY_RESULT_BACKEND` | No | `redis://redis:6379/2` | Celery result storage |
| `DISCORD_BOT_TOKEN` | Yes (with bot) | — | From Discord Developer Portal → Bot → Token |
| `QUESTBOARD_PUBLIC_URL` | No | — | Public URL for `/link` DM links (usually same as `APP_URL`) |
| `WHISPER_MODE` | No | `local` | `local` (whisper container) or `api` (OpenAI) |
| `WHISPER_API_URL` | No | `http://whisper:9000` | Local Whisper endpoint |
| `OPENAI_API_KEY` | No | `""` | Required if `WHISPER_MODE=api` |
| `SUMMARISER_MODE` | No | `ollama` | `ollama` or `api` (Anthropic/OpenAI) |
| `OLLAMA_URL` | No | `http://ollama:11434` | Local Ollama endpoint |
| `OLLAMA_MODEL` | No | `llama3` | Ollama model name |
| `ANTHROPIC_API_KEY` | No | `""` | Required if `SUMMARISER_MODE=api` (Anthropic) |
| `MAX_RECORDING_HOURS` | No | `6` | Auto-stop after this many hours of recording |

## Operational Safety

- Before production deploys that include migrations, use `make migrate-safe` instead of calling Alembic directly.
- To take a manual snapshot at any time, run `make backup-now`.
- The production Postgres data lives in the Docker volume `quest-board_postgres_data`; do not remove or recreate that volume during routine deploys.
- If `db_preflight` reports a stamped-but-empty database, stop immediately and investigate before running any migration or login flow.

---

## OIDC Provider Setup

### Authentik

1. Create a new **OAuth2/OpenID Connect Provider** application
2. Set the redirect URI to `https://questboard.example.com/auth/callback`
3. Copy the **Client ID** and **Client Secret** to `.env`
4. Set `OIDC_DISCOVERY_URL` to `https://auth.example.com/application/o/<slug>/.well-known/openid-configuration`

### Other providers

Any compliant OIDC provider works. Use the provider's `.well-known/openid-configuration` URL and set `openid profile email` scopes.

---

## Discord Bot Setup

### Discord Developer Portal

1. Go to [discord.com/developers/applications](https://discord.com/developers/applications) → **New Application**
2. Name it (e.g. "Quest Board Bot") and click **Create**
3. **Bot** tab:
   - Click **Add Bot** → **Yes, do it!**
   - Under **Privileged Gateway Intents**, enable:
     - ✅ **Message Content Intent** (required for message content access)
   - Click **Reset Token** → copy the token to `DISCORD_BOT_TOKEN` in `.env`
4. **OAuth2 → URL Generator**:
   - Scopes: `bot` + `applications.commands`
   - Bot permissions: **Read Messages/View Channels**, **Send Messages**, **Send Messages in Threads**, **Embed Links**, **Read Message History**, **Add Reactions**, **Connect**, **Use Voice Activity**
   - Copy the generated URL and open it in a browser to invite the bot to your server

### Quest Board Admin Configuration

After starting the stack, configure the bot in Quest Board's admin panel:

1. **Admin → Bot Settings**:
   - The **Bot API Key** shown here must match `BOT_API_KEY` in `.env`
   - Set **Bot URL** to `http://bot:8080` (the internal Docker network address)
   - Optionally configure Whisper and LLM endpoints (overrides `.env` values)

2. **Campaign Settings** (per campaign):
   - **Guild ID** — your Discord server's ID (right-click server icon → Copy Server ID; requires Developer Mode in Discord Settings → Advanced)
   - **Notification Channel ID** — the text channel where session embeds appear (right-click channel → Copy Channel ID)

### Account Linking

Players connect their Discord identity to Quest Board so that reactions are recorded as votes:

1. Run `/link` in any server channel where the bot is present
2. Click the link in the DM the bot sends (expires in 10 minutes)
3. Log in to Quest Board if prompted, then confirm
4. The bot sends a confirmation DM — reactions now count as votes

### Reaction Voting

Once linked, players vote on proposed session times by reacting to the session embed with the regional indicator emojis (🇦, 🇧, 🇨 …). Adding a reaction records a **yes** vote; removing it records a **no** vote.

### Attendance RSVP

When a session is confirmed, the bot posts a confirmation embed with ✅ and ❌ reactions. Players react to indicate whether they'll attend.

### Session Commands

| Command | Description |
|---|---|
| `/next` | Show the next confirmed session with a countdown |
| `/recap <session_id>` | Show the stored summary and GM notes for a session |
| `/note <text>` | Add a private note to the next (or a specified) session |
| `/ask <question>` | Ask a natural-language question about campaign history |

`/note` and `/ask` require a linked account. The `session_id` is the UUID shown in the Quest Board session URL.

### Recording a Session

Only the GM needs to run these commands:

```
/record start <session_id>   — join your voice channel and begin recording
/record stop                 — stop, transcribe, summarise, and upload
```

The bot auto-stops after `MAX_RECORDING_HOURS` (default: 6) if `/record stop` is not run manually.

**Whisper model trade-offs** (set via `ASR_MODEL` in the whisper service environment):

| Model | Speed | Accuracy | RAM |
|---|---|---|---|
| `base` | Fastest | Good for clear audio | ~1 GB |
| `small` | Moderate | Better with accents | ~2 GB |
| `medium` | Slow | Most accurate | ~5 GB |

**Ollama model recommendations** (set via `OLLAMA_MODEL` in `.env`):

| Model | Notes |
|---|---|
| `llama3` | Good general-purpose default |
| `mistral` | Fast, good for shorter sessions |
| `mixtral` | Higher quality, needs 16 GB+ VRAM |

---

## Discord Webhook (no bot required)

For notifications without the bot:

1. In Discord, go to **Channel Settings → Integrations → Webhooks**
2. Create a new webhook and copy the URL
3. Set it as `DEFAULT_DISCORD_WEBHOOK_URL` in `.env` for a global fallback, or paste it into a campaign's settings for per-campaign routing

---

## Updating

### Development

```bash
git pull
docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build -d
docker compose -f docker-compose.yml -f docker-compose.dev.yml exec backend alembic upgrade head
```

### Production

```bash
git pull
docker compose up --build -d
docker compose exec backend alembic upgrade head
```

> `alembic upgrade head` is safe to run even when there are no new migrations — it reports "Already at head" and exits cleanly.

> Active user sessions are stored in Redis and survive container restarts. Users will not be logged out by an update unless Redis data is cleared.

---

## Development Notes

### Backend

```bash
# Run linter
docker compose -f docker-compose.yml -f docker-compose.dev.yml exec backend ruff check webapp/backend/

# Generate a new migration after model changes
docker compose -f docker-compose.yml -f docker-compose.dev.yml exec backend alembic revision --autogenerate -m "describe change"

# Apply migrations
docker compose -f docker-compose.yml -f docker-compose.dev.yml exec backend alembic upgrade head
```

### Frontend

```bash
cd webapp/frontend
npm install
npm run dev      # Vite dev server on :5173
npm run build    # Production build
```

### Bot

```bash
cd bot
pip install -r requirements.txt -r requirements-dev.txt

# Re-pin dependencies after editing requirements.in
pip-compile requirements.in --output-file requirements.txt

# Manual security audit
pip-audit -r requirements.txt

# Run tests
pytest
```

---

## Security Hardening

- All secrets are environment variables — never committed to source control
- OIDC with PKCE — no passwords stored anywhere in this application
- Sessions stored server-side in Redis; cookies contain only an opaque ID (`HttpOnly`, `SameSite=Lax`, `Secure`)
- Auth endpoints rate-limited to 10 requests/minute per IP (slowapi)
- Security headers on every response: `X-Frame-Options`, `X-Content-Type-Options`, `Referrer-Policy`, `Content-Security-Policy`
- App database user has DML-only privileges; Alembic uses a separate DDL-privileged user
- All containers run as non-root users
- `BOT_API_KEY` and `DISCORD_BOT_TOKEN` are never logged

---

## Dependency Auditing

```bash
pip install pip-audit

# Backend
pip-audit -r webapp/backend/requirements.txt

# Bot
pip-audit -r bot/requirements.txt
```

To run automatically before every commit:

```bash
pip install pre-commit
pre-commit install
```

The `.pre-commit-config.yaml` in the repo root runs `pip-audit` on both requirement files on every commit.

---

## Troubleshooting

**Bot connects but no notifications appear**
- Confirm **Bot URL** is set in Quest Board Admin → Bot Settings and points to `http://bot:8080`
- Confirm the campaign has `Guild ID` and `Notification Channel ID` set
- Check `BOT_API_KEY` in `.env` matches the key in Quest Board Admin → Bot Settings
- Check `docker compose logs bot` for any `401 Unauthorized` or connection errors

**Reactions aren't being recorded as votes**
- The user must run `/link` first — the bot will DM them a prompt if they react unlinked
- Confirm `REDIS_URL` is set if you want vote mappings to survive bot restarts

**`/record start` says "You need to be in a voice channel"**
- The GM running the command must already be connected to a voice channel in the server

**Whisper transcription times out or returns empty**
- Check `docker compose logs` on the whisper service — the container may still be loading the model
- Try a smaller `ASR_MODEL` (e.g. `base`) if RAM is limited

**`/next`, `/recap`, or `/note` returns "Could not reach Quest Board"**
- These commands require Quest Board backend endpoints added in v0.9.0 — check `docker compose logs backend`

**`/ask` returns "No session recordings found"**
- `/ask` searches sessions that have a stored summary; summaries are only created when a session is recorded and the transcript uploaded
