# Quest Board — Developer Guide

This guide covers everything you need to get a local development environment running, make changes, run tests, and understand the project conventions.

For production deployment and update workflows, use [../README.md](../README.md) and [OPERATIONS.md](OPERATIONS.md).

---

## Table of Contents

1. [Prerequisites](#prerequisites)
2. [First-time Setup](#first-time-setup)
3. [Running in Development](#running-in-development)
4. [Environment Variables](#environment-variables)
5. [Database Migrations](#database-migrations)
6. [Project Structure](#project-structure)
7. [Backend Conventions](#backend-conventions)
8. [Frontend Conventions](#frontend-conventions)
9. [Bot Conventions](#bot-conventions)
10. [Testing](#testing)
11. [Pre-commit Hooks](#pre-commit-hooks)
12. [Adding a New Feature — End-to-End Walkthrough](#adding-a-new-feature--end-to-end-walkthrough)
13. [Troubleshooting](#troubleshooting)

---

## Prerequisites

| Tool | Minimum version | Install |
|------|----------------|---------|
| Docker Desktop | 24+ | https://docs.docker.com/get-docker/ |
| Docker Compose | v2 (bundled with Docker Desktop) | — |
| Node.js | 20+ | https://nodejs.org/ (for local JS tooling only; not required if using Docker) |
| Python | 3.12+ | https://python.org/ (for local Python tooling only) |
| pre-commit | any | `pip install pre-commit` |

---

## First-time Setup

```bash
# 1. Clone the repository
git clone <your-repo-url> quest-board
cd quest-board

# 2. Copy and edit the environment file
cp .env.example .env
# Edit .env — at minimum set OIDC_* and change database passwords

# 3. Install pre-commit hooks
pre-commit install

# 4. Start all services
docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build

# 5. Run database migrations (first time only)
docker compose -f docker-compose.yml -f docker-compose.dev.yml exec backend alembic upgrade head
```

The app is now available at:
- **Frontend (Vite dev server):** http://localhost:5173
- **Backend API:** http://localhost:8000
- **Interactive API docs:** http://localhost:8000/docs

---

## Running in Development

```bash
# Start all services (detached)
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d

# View logs for a specific service
docker compose -f docker-compose.yml -f docker-compose.dev.yml logs -f backend
docker compose -f docker-compose.yml -f docker-compose.dev.yml logs -f worker
docker compose -f docker-compose.yml -f docker-compose.dev.yml logs -f bot

# Stop all services
docker compose -f docker-compose.yml -f docker-compose.dev.yml down

# Rebuild after changing requirements.txt or package.json
docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build
```

### Hot-reload

- **Backend** — Uvicorn runs with `--reload`, so Python file changes are picked up automatically.
- **Frontend** — Vite's HMR updates the browser instantly on `.jsx`/`.css` changes.
- **Bot** — Does **not** hot-reload. Restart after code changes:
  ```bash
  docker compose -f docker-compose.yml -f docker-compose.dev.yml restart bot
  ```
- **Celery worker/beat** — Does **not** hot-reload. Restart after task code changes:
  ```bash
  docker compose -f docker-compose.yml -f docker-compose.dev.yml restart worker beat
  ```

---

## Environment Variables

Copy `.env.example` to `.env` and fill in the values. The complete reference is in `.env.example`, but the most important settings are:

| Variable | Description |
|----------|-------------|
| `APP_URL` | Public URL of the frontend (e.g. `http://localhost:5173` in dev) |
| `SECRET_KEY` | Random secret — generate with `openssl rand -hex 32` |
| `INVITE_CODE` | Optional registration gate. Leave blank for open registration. When set, a new account needs this code or a working campaign invite link (#643) |
| `DATABASE_URL` | asyncpg connection string for FastAPI |
| `DATABASE_MIGRATE_URL` | asyncpg connection string for Alembic (uses the privileged migrate user) |
| `OIDC_DISCOVERY_URL` | URL of the OIDC provider's `.well-known/openid-configuration` |
| `OIDC_CLIENT_ID` | OAuth 2.0 client ID |
| `OIDC_CLIENT_SECRET` | OAuth 2.0 client secret |
| `OIDC_REDIRECT_URI` | Must match the callback URL registered with the provider: `{APP_URL}/auth/callback` |
| `QUESTBOARD_API_URL` | URL the bot uses to call the webapp API (e.g. `http://backend:8000` in Docker) |
| `QUESTBOARD_BOT_URL` | URL the webapp uses to call the bot (e.g. `http://bot:8080` in Docker) |
| `BOT_API_KEY` | Shared secret for webapp ↔ bot calls. Must be identical on both sides |

> **Note:** Whisper/LLM configuration (URLs, API keys, model names) is managed through the
> **Admin → Bot Settings** panel at runtime, not via environment variables.

---

## Database Migrations

Migrations use [Alembic](https://alembic.sqlalchemy.org/).

```bash
# Apply all pending migrations
docker compose -f docker-compose.yml -f docker-compose.dev.yml exec backend alembic upgrade head

# Roll back the last migration
docker compose -f docker-compose.yml -f docker-compose.dev.yml exec backend alembic downgrade -1

# Check current revision
docker compose -f docker-compose.yml -f docker-compose.dev.yml exec backend alembic current

# Generate a new migration after changing a model
docker compose -f docker-compose.yml -f docker-compose.dev.yml exec backend alembic revision --autogenerate -m "add xyz column"
```

> **Note:** Always review autogenerated migrations before applying them. Alembic cannot detect all changes (e.g. column type changes may need manual adjustment).

### Migration conventions

- All ENUM types are created with raw `op.execute("CREATE TYPE ...")` before the tables that use them.
- The `server_default` for PostgreSQL ENUM columns must use `sa.text("'value'")` (with quotes inside the string), not a plain string.
- Drop in the reverse order of creation in `downgrade()`.

---

## Project Structure

```
quest-board/
├── .env.example              # Environment variable template (webapp + bot combined)
├── .pre-commit-config.yaml   # Pre-commit hooks (ruff, pip-audit)
├── docker-compose.yml        # Production-safe default stack
├── docker-compose.dev.yml    # Explicit development overlay
├── docker-compose.prod.yml   # Compatibility no-op for older prod commands
├── docker-compose.override.yml  # Intentionally empty; avoids auto-enabling dev mode
├── Dockerfile                # Unified multi-stage (backend/frontend/bot × dev/prod)
├── docs/
│   ├── API.md                # API endpoint reference
│   ├── DEVELOPMENT.md        # This file
│   └── ROADMAP-COMPLETED.md  # Condensed archive of shipped roadmap items
│
├── webapp/
│   ├── backend/              # FastAPI application + Celery tasks
│   │   ├── alembic.ini
│   │   ├── requirements.txt
│   │   ├── requirements-dev.txt
│   │   ├── pytest.ini
│   │   ├── alembic/
│   │   │   └── versions/     # Migration scripts
│   │   └── app/
│   │       ├── main.py       # FastAPI app factory, middleware, routers
│   │       ├── config.py     # Pydantic settings (reads .env)
│   │       ├── database.py   # SQLAlchemy engine + session factory
│   │       ├── auth/         # OIDC flow, Redis sessions, auth dependencies
│   │       ├── middleware/   # Security headers middleware
│   │       ├── models/       # SQLAlchemy ORM models (one file per table)
│   │       ├── routers/      # FastAPI route handlers (one file per resource)
│   │       ├── schemas/      # Pydantic request/response models
│   │       ├── services/     # Business logic (no HTTP concerns)
│   │       ├── notifications/ # Discord webhook + email backends
│   │       └── tasks/        # Celery app + reminder/audio tasks
│   │
│   ├── frontend/             # React SPA
│   │   ├── nginx.conf        # Production: serves SPA + proxies /api and /auth
│   │   ├── vite.config.js
│   │   └── src/
│   │       ├── main.jsx      # React entry point
│   │       ├── App.jsx       # Router + AuthProvider setup
│   │       ├── api/          # Fetch wrappers (one file per resource)
│   │       ├── components/   # Shared components (AuthGuard, VotingGrid, etc.)
│   │       ├── hooks/        # useAuth, useTheme context hooks
│   │       └── pages/        # Full-page route components
│   │
│   └── postgres/
│       └── init.sh           # Creates questboard_migrate (DDL) + questboard (DML-only) roles
│
└── bot/                      # Discord bot (discord.py 2.x)
    ├── pytest.ini
    ├── requirements.txt
    ├── requirements-dev.txt
    └── questboard_bot/
        ├── main.py           # Entry point: Discord client + aiohttp HTTP server
        ├── config.py         # Pydantic Settings (reads .env)
        ├── api_client.py     # Typed async httpx wrapper for all Quest Board endpoints
        ├── cogs/             # Discord cogs (notifications, voting, linking, recording, sessions)
        └── utils/
            └── audio.py      # FFmpeg WAV→MP3 mixer
```

---

## Backend Conventions

### Layer separation

The backend follows a strict three-layer architecture:

```
Router (HTTP) → Service (business logic) → Database (SQLAlchemy)
```

- **Routers** (`app/routers/`) handle HTTP specifics: request parsing, response codes, `HTTPException`. They call services and translate `ValueError` → `HTTPException(400)`.
- **Services** (`app/services/`) contain all business logic. They take `AsyncSession` and domain objects; they raise `ValueError` for invalid operations. No `HTTPException` here.
- **Models** (`app/models/`) are pure SQLAlchemy ORM definitions.
- **Schemas** (`app/schemas/`) are Pydantic models for API input validation and output serialisation.

### Database sessions

The `get_db` dependency (in `database.py`) provides a session per request, commits on success, and rolls back on exception. Always declare it as `Depends(get_db, scope="function")`: at FastAPI's default scope its commit would run after the response had been sent (#851), and `tests/test_commit_before_response.py` fails the build on one that is not function-scoped. Services should call `await db.flush()` to get auto-generated IDs before creating related rows, then `await db.commit()` at the end of a logical operation.

### Adding a new model

1. Create `app/models/your_model.py` with the SQLAlchemy class.
2. Import it in `app/models/__init__.py` so Alembic autogenerate picks it up.
3. Generate a migration: `alembic revision --autogenerate -m "add your_model table"`.
4. Review and apply: `alembic upgrade head`.

### Adding a new endpoint

1. Add the route to the relevant router in `app/routers/`.
2. Create or extend the schema in `app/schemas/`.
3. Implement business logic in `app/services/`.
4. Register the router in `app/main.py` if it's a new file.

### Adding a provider adapter

Quest Board must run on self-hosted CPU, self-hosted GPU, or any of several
managed APIs without a rewrite. `app/providers/` is what makes that true, and
**`webapp/backend/tests/conformance/` is the bar** — an adapter is finished
when it passes that suite, not when it works once against your endpoint.

1. Write the adapter in `app/providers/`. ASR adapters implement `submit` /
   `poll` and declare an `AsrCapabilities`; LLM adapters declare an
   `LlmCapabilities`, spell a JSON schema, and read their own usage shape.
   Declare honestly: a capability you overstate becomes a silent wrong answer,
   which is the failure this package exists to prevent.
2. Register it in `app/providers/registry.py` (`ASR_PROVIDERS` /
   `LLM_PROVIDERS`). The name you use there is what an admin selects in
   Admin → Bot Settings. **Name it for the wire shape, not the vendor** — the
   ASR `openai` entry is OpenAI, Groq and every self-hostable server speaking
   `POST /v1/audio/transcriptions`, and three registry entries pointing at one
   class would imply differences that do not exist and need a fourth the next
   time somebody ships a clone.
3. Add a **case** to `tests/conformance/cases.py` — a factory for your adapter
   and, if it speaks HTTP, a fake for its wire format in
   `tests/conformance/stubs.py`. You do not write new tests: every existing
   conformance test now runs against your adapter too.
4. Run the suite. Anything your adapter genuinely cannot do should *skip with a
   reason* (the case's `require_*` guards do this), never be deleted.

What the suite asserts, and why each one is there, is documented in the test
docstrings. In short: an ASR result comes back under the exact `track_id` it
was submitted with and carries no speaker field (speaker identity is ours, from
Discord track ownership — #342); word spans are monotonic and inside their
segment; an adapter that interpolates word timings says so; declared vocabulary
and size limits are actually applied client-side; and a 429 is a distinct,
typed, non-swallowed error. On the LLM side: a positive declared context
window, the schema spelled the way the transport spells it, usage normalised
from that provider's own shape, and the deliberate asymmetry where a truncated
*structured* response raises while truncated *prose* returns flagged.

```bash
cd webapp/backend

# CI mode — deterministic, no network, no database. This is what runs on every
# push as part of the ordinary backend job.
pytest tests/conformance -q

# See which properties are untested for which adapter, and why.
pytest tests/conformance -q -rs
```

**Live mode** runs the same suite against a real endpoint. Cases that need a
scripted response (a 429, a `max_tokens` stop) or that would send a large
prompt to a metered provider skip themselves with a reason; the rest make real
requests. It never runs in CI — the flag is opt-in and the suite refuses it
outright when `CI` is set.

```bash
export QB_CONFORMANCE_ASR_URL=https://whisper.example.net
export QB_CONFORMANCE_ASR_PROVIDER=local      # or `openai`; unset sniffs the URL
export QB_CONFORMANCE_ASR_MODEL=              # blank on the bundled server
export QB_CONFORMANCE_LLM_URL=https://llm.example.net
export QB_CONFORMANCE_LLM_MODEL=qwen3-8b
export QB_CONFORMANCE_LLM_PROVIDER=llamacpp   # or leave unset to sniff the URL
export QB_CONFORMANCE_API_KEY=...             # optional

make conformance-live
```

Both live cases build their adapter through `app.providers.registry`, exactly
as the pipeline does, so `--live` can drive the **managed** ASR adapter as well
as the bundled server — which is the configuration whose wire format Quest
Board has only ever checked against a fake built from the vendors' docs. To put
a real Groq or OpenAI response through it:

```bash
export QB_CONFORMANCE_ASR_URL=https://api.groq.com/openai/v1
export QB_CONFORMANCE_ASR_PROVIDER=openai     # the wire shape, not the vendor
export QB_CONFORMANCE_ASR_MODEL=whisper-large-v3-turbo
export QB_CONFORMANCE_API_KEY=gsk_...
```

`QB_CONFORMANCE_ASR_PROVIDER` takes the names the settings form stores —
`local_whisper` for the bundled server and `openai` for anything speaking
`POST /v1/audio/transcriptions` — and accepts `local` as a shorthand for the
first. The model may be left blank on OpenAI and Groq, which have per-host
defaults; on any other host the case skips and says so rather than failing
mid-suite.

Unset variables *skip* rather than fail, and the skip names the variable — a
live run that silently tested nothing is the outcome worth avoiding.

**The monthly canary** (`app/tasks/canary_tasks.py`, Celery beat entry
`provider-canary`) is the deployed half of the same idea. Once every 30 days it
transcribes one second of synthesized silence through the configured ASR
adapter and asks the configured LLM to reply with "OK", then writes
`{ran_at, asr_ok, llm_ok, asr_provider, llm_provider, error}` to the
`provider_canary` key in `app_settings` and logs at WARNING on failure. It
grades nothing and retries nothing: it exists so that an endpoint which quietly
stopped answering in April is not discovered by a GM in July.

---

## Frontend Conventions

### State management

There is no global state library. State is managed with React's `useState` and `useEffect`:

- Authentication state is provided by `AuthProvider` / `useAuth` (context).
- Page-local state (campaign data, form fields, errors) is co-located in the page component.
- Optimistic updates are used where appropriate: new items are prepended to lists immediately without waiting for a re-fetch.

### API client

Each resource has a dedicated file in `src/api/`:

- `auth.js` — `/api/me`, `PATCH /api/me`, admin user management
- `campaigns.js` — campaign CRUD, members, joining by invite, milestones, lore entries
- `invites.js` — the public invite preview, and a GM's invite links and join requests (#643)
- `sessions.js` — sessions, time slots, votes, attendance, notes, audio pipeline
- `users.js` — platform links, bot settings (admin)

All files use a private `request()` helper that:
- Sends credentials (the cookie) with every request
- Throws an `Error` with the backend's `detail` message on non-OK responses
- Returns `null` for `204 No Content`

### Route structure

```
/login                        → Login.jsx           (public)
/auth-error                   → AuthError.jsx       (public)
/dashboard                    → Dashboard.jsx       (protected)
/profile                      → Profile.jsx         (protected)
/admin                        → Admin.jsx           (protected, admin only)
/campaigns/:id                → CampaignDetail.jsx  (protected)
/campaigns/:id/notes          → CampaignNotes.jsx   (protected)
/campaigns/:id/analytics      → CampaignAnalytics.jsx (protected)
/campaigns/:id/wiki           → CampaignStoryline.jsx (protected)
/campaigns/:id/wiki/entries   → redirect to /campaigns/:id/wiki (legacy)
/campaigns/:id/wiki/:entryId/edit → WikiArticle.jsx (protected, edit mode)
/campaigns/:id/wiki/:entryId  → WikiArticle.jsx     (protected)
/sessions/:id                 → session/SessionPage.jsx (protected; drawn by status, Read tab once played)
/sessions/:id/review          → session/SessionPage.jsx (protected; the GM's Review tab)
/sessions/:id/recording       → redirect to /sessions/:id#recording (legacy)
*                             → redirect to /dashboard
```

All protected routes are wrapped in `<AuthGuard>` which redirects unauthenticated users to `/login`.

### Styling

Tailwind CSS (v3) with JIT mode. All classes are applied directly in JSX — no separate CSS files except `index.css` which imports Tailwind's base layers.

---

## Bot Conventions

The bot is a thin Discord I/O layer. All business logic, transcription, and summarisation live in the backend. The bot owns Discord in/out and audio capture only.

### Key patterns

- Full async/await — no blocking I/O on the event loop.
- All outbound API calls go through `api_client.py` (`QuestBoardClient`).
- Inbound calls from Quest Board arrive via the aiohttp HTTP server (`main.py`) and are dispatched as bot events (e.g. `bot.dispatch("bot_notify", payload)`).
- Slash command responses: ephemeral for private/error messages, public for shared embeds.
- One active voice recording per guild — enforced via `_active` dict in `RecordingCog`.
- Redis is optional — all cogs fall back to in-memory state if `REDIS_URL` is blank.

### Adding a new slash command

1. Add the handler to the appropriate cog in `cogs/` (or create a new cog).
2. Decorate with `@app_commands.command()` and `@app_commands.describe()`.
3. Register the cog in `main.py`.

### Adding a new notification event

1. Add a handler method `_handle_<event_type>` in `cogs/notifications.py`, taking `(channel, session_id, extra)`.
2. Register it in the `_handlers` dispatch dict inside `NotificationsCog.on_bot_notify`.
3. Publish from the backend with `publish_bot_event` (sync, from Celery tasks) or `publish_bot_event_async` (from async handlers), both in `app/services/bot_pubsub.py`. The payload is `{event_type, session_id, campaign_id, guild_id, channel_id, extra}`.
4. If the event is about a session, splat `**session_url_extra(session_id)` into its `extra` (also `app/services/bot_pubsub.py`) and call `_add_quest_board_link(embed, extra)` in the handler, so the embed carries a link back to Quest Board. The helper omits the field when `APP_URL` is unset, so the handler needs no condition of its own.
5. Document it in the event table in `docs/INTEGRATIONS.md`.

Events go onto a **durable Redis stream** (`qb:bot:events`), with the HTTP `/notify` endpoint as an optional fast path — both are deduplicated by `event_id`, so an event raised while the bot is down is delivered on restart rather than lost. Do not write a new event as a direct `POST <bot_url>/notify` only; that path alone is lossy.

Adding an event is **additive** and does not need a `BOT_CONTRACT_VERSION` bump — that governs `/api/bot/*` request/response shapes, not the event vocabulary. An older bot logs and ignores an unknown event type.

---

## Testing

### Backend

The backend test suite uses `pytest-asyncio` with a real PostgreSQL database (asyncpg). Tests run inside per-test transactions that are rolled back on teardown — no data persists between tests.

```bash
# Run all backend tests (inside the container)
docker compose -f docker-compose.yml -f docker-compose.dev.yml exec backend pytest

# Or run directly against the test database
cd webapp/backend
TEST_DATABASE_URL=postgresql+asyncpg://<user>:<pass>@<host>:<port>/<db> pytest

# Run with coverage
pytest --cov=app --cov-report=term-missing

# Run a specific test file
pytest tests/test_campaigns.py -v

# The provider conformance suite on its own (no database, no network)
pytest tests/conformance -q -rs
```

> **Important:** The backend tests require a live PostgreSQL instance. `TEST_DATABASE_URL` must be
> set if the default `postgresql+asyncpg://questboard:questboard@localhost:5432/questboard_test`
> doesn't match your setup.

### Bot

The bot test suite is pure unit tests — no Discord gateway, no real HTTP connections. All Discord objects and the Quest Board API client are mocked.

```bash
# Run all bot tests (inside the container)
docker compose -f docker-compose.yml -f docker-compose.dev.yml exec bot pytest

# Or run directly
cd bot
pytest
```

### Frontend

Vitest with jsdom and Testing Library. Setup lives in `src/test/setup.js`; config is the `test` block in `vite.config.js`.

```bash
# Full suite (what CI runs)
npm test

# Watch mode
npm run test:watch

# A single file
npx vitest run src/pages/SessionShelf.test.jsx
```

Tests sit next to the code they cover as `*.test.jsx`. Page tests mock the `src/api/*` modules and `react-router-dom`'s `useParams`/`useNavigate` rather than hitting a server — see `src/pages/SessionShelf.test.jsx` for the pattern.

Lint runs separately and is gated in CI:

```bash
npm run lint
```

### Synthetic session harness (transcription end to end)

`webapp/backend/evals/synthetic_session/` holds a fully invented 30-minute
session — six speaker tracks of committed TTS audio, a manifest that is the
ground truth for every scoreable thing in it, and an assembler that turns the
two into exactly the directory the bot hands the backend. It is how the
per-speaker transcription pipeline gets tested end to end without a GPU, a real
recording, or anybody's voice. Read
[`evals/synthetic_session/README.md`](../webapp/backend/evals/synthetic_session/README.md)
before changing anything under it — particularly the re-authoring order, since
piper has no `--seed` and a re-render changes every committed hash.

```bash
# Everything that needs no GPU and no LLM (what CI's synthetic-session job runs).
make synthetic-session

# Or, piecemeal, from webapp/backend:
python -m evals.synthetic_session verify                      # structural
pytest tests/test_synthetic_session_manifest.py               # fast
pytest tests/test_synthetic_session_assembly.py               # ~40 s, needs ffmpeg
pytest tests/test_synthetic_session_guards.py                 # ~1½ min, needs ffmpeg
```

The audio tests skip when `ffmpeg` is not on `PATH`. In CI that would be a green
run proving nothing, so the dedicated job sets `QB_SYNTHETIC_REQUIRE_AUDIO=1`,
which turns the skip into a failure.

The live leg is run by hand, needs the Whisper server, and is also the rig for
A/B-ing a transcription setting on real audio with ground truth to score
against:

```bash
# The pipeline as shipped, then the same audio with #355's vocabulary bias on.
python -m evals.synthetic_session asr-leg --vocabulary none    --record
python -m evals.synthetic_session asr-leg --vocabulary markers --record
```

`--record` writes `fixtures/synthetic_session/calibration.json` — the control
into `legs`, which every band constant in `scorers.py` cites, and a biased run
into `vocabulary_legs` keyed by mode so it can never re-derive a floor from the
best case — and appends a line per assembly to `evals/results/history.jsonl`.
`--asr-provider` and `--asr-model` name the adapter to resolve. The first
comparison run of this rig measured vocabulary bias moving marker recall from
72.2% to 96.3% with no WER cost; see the harness README's "Vocabulary bias,
measured".

---

## Pre-commit Hooks

Pre-commit hooks run automatically on `git commit`. To run them manually:

```bash
# Run all hooks on all files
pre-commit run --all-files

# Run a specific hook
pre-commit run ruff --all-files
```

Configured hooks (see `.pre-commit-config.yaml`):

| Hook | What it checks |
|------|---------------|
| `ruff` | Python linting (PEP 8, import sorting, common errors) |
| `ruff-format` | Python code formatting |
| `pip-audit` | Known vulnerabilities in `requirements.txt` |

CI additionally runs a cross-component check that the backend and bot version
constants agree — `BOT_CONTRACT_VERSION` on both sides, and `APP_VERSION` against
the bot's `BOT_EXPECTED_APP_VERSION`. Run it locally with:

```bash
make check-versions
```

See `docs/OPERATIONS.md` → "Cutting a Release" for when each constant moves.

---

## Adding a New Feature — End-to-End Walkthrough

This example adds a `color` field to campaigns.

### 1. Database migration

Add the column to the model (`webapp/backend/app/models/campaign.py`):
```python
color: Mapped[str | None] = mapped_column(Text, nullable=True)
```

Generate and apply the migration:
```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml exec backend alembic revision --autogenerate -m "add color to campaigns"
docker compose -f docker-compose.yml -f docker-compose.dev.yml exec backend alembic upgrade head
```

### 2. Schema

Add `color` to `CampaignCreate`, `CampaignUpdate`, and `CampaignResponse` in `webapp/backend/app/schemas/campaign.py`.

### 3. Service

`update_campaign` already uses `data.model_dump(exclude_unset=True)` so no changes needed there. `create_campaign` needs `color=data.color` added to the `Campaign(...)` constructor.

### 4. Router

No changes needed if the schema changes are sufficient.

### 5. Frontend

- Add a color input to the create/edit forms in `CampaignDetail.jsx` and `Dashboard.jsx`.
- Add `color` to the `createForm` initial state.
- Pass `color: createForm.color || null` in the API call body.

---

## Troubleshooting

### "Session expired or invalid" immediately after login

Check that `APP_URL` in `.env` matches the origin the browser is connecting from. If they don't match, the CORS middleware rejects the callback redirect and the session cookie is not set.

### Celery tasks not executing

1. Check the worker is running: `docker compose ps`
2. Check for errors in the worker logs: `docker compose -f docker-compose.yml -f docker-compose.dev.yml logs worker`
3. Verify `CELERY_BROKER_URL` points to the correct Redis DB.

### Alembic "Target database is not up to date"

Run `alembic upgrade head`. If the migration history is corrupt, check `alembic current` and `alembic history` to diagnose.

### OIDC "Invalid or expired state parameter"

The PKCE state token has a 10-minute TTL. If the user takes longer than 10 minutes on the provider's login page, the callback will fail. This is expected behaviour — click "Sign in" again.

### Discord webhook not sending

1. Verify the webhook URL starts with `https://discord.com/api/webhooks/`.
2. Check the Celery worker logs for HTTP errors.
3. Confirm the worker is connected to the correct Redis broker.
4. Ensure the campaign has its own webhook configured. There is no instance-wide
   fallback (D67): a campaign with neither its own webhook nor a bot guild gets
   no Discord post from this path.

### Vite dev server blocks requests from a custom hostname

Vite 8 enforces an `allowedHosts` allowlist. If you access the dev server via a
custom domain (reverse proxy, tunnel, or a named host) and see "Blocked request.
This host is not allowed", set `VITE_ALLOWED_HOSTS` in `.env`:

```
VITE_ALLOWED_HOSTS=questboard-dev.example.com
```

Multiple hosts are comma-separated. The value is passed into the frontend
container via `docker-compose.dev.yml` and read by `vite.config.js`. Never
commit hostnames directly into `vite.config.js`.

### Bot not receiving notifications

1. Check `QUESTBOARD_BOT_URL` is set correctly (e.g. `http://bot:8080` in Docker Compose).
2. Check `BOT_API_KEY` matches on both the webapp and bot sides.
3. Check bot logs: `docker compose -f docker-compose.yml -f docker-compose.dev.yml logs bot`.
4. Use **Admin → Bot Settings → Send Test Message** to verify connectivity.
