# Wayside Table developer guide

This guide covers how to run a local development environment, make changes, run tests, and follow the project's conventions.

For production deployment and updates, see [../README.md](../README.md) and [OPERATIONS.md](OPERATIONS.md).

---

## Table of contents

1. [Prerequisites](#prerequisites)
2. [First-time setup](#first-time-setup)
3. [Running in development](#running-in-development)
4. [Environment variables](#environment-variables)
5. [Database migrations](#database-migrations)
6. [Project structure](#project-structure)
7. [Backend conventions](#backend-conventions)
8. [Frontend conventions](#frontend-conventions)
9. [Bot conventions](#bot-conventions)
10. [Testing](#testing)
11. [Pre-commit hooks](#pre-commit-hooks)
12. [Adding a new feature: an example](#adding-a-new-feature-an-example)
13. [Troubleshooting](#troubleshooting)

---

## Prerequisites

| Tool | Minimum version | Install |
|------|----------------|---------|
| Docker Desktop | 24+ | https://docs.docker.com/get-docker/ |
| Docker Compose | v2 (bundled with Docker Desktop) | — |
| Node.js | 24+ | https://nodejs.org/ (for local JS tooling only; not needed if you use Docker) |
| Python | 3.12 | https://python.org/ (for local Python tooling only; the images and CI use 3.12) |
| pre-commit | any | `pip install pre-commit` |

---

## First-time setup

```bash
# 1. Clone the repository
git clone <your-repo-url> wayside-table
cd wayside-table

# 2. Copy and edit the environment file
cp .env.example .env
# Edit .env — at minimum change the database passwords, and set OIDC_* or clear all four
# If another copy runs on this machine, give this one its own COMPOSE_PROJECT_NAME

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

## Running in development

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

- **Backend:** Uvicorn runs with `--reload`, so it picks up Python file changes by itself.
- **Frontend:** Vite's hot module replacement updates the browser when you change a `.jsx` or `.css` file.
- **Bot:** doesn't hot-reload. Restart it after code changes:
  ```bash
  docker compose -f docker-compose.yml -f docker-compose.dev.yml restart bot
  ```
- **Celery worker and beat:** don't hot-reload. Restart them after task code changes:
  ```bash
  docker compose -f docker-compose.yml -f docker-compose.dev.yml restart worker beat
  ```

---

## Environment variables

Copy `.env.example` to `.env` and fill in the values. `.env.example` has the complete reference. The most important settings are:

| Variable | Description |
|----------|-------------|
| `APP_URL` | Public URL of the frontend (e.g. `http://localhost:5173` in dev) |
| `SECRET_KEY` | A random secret. Generate it with `openssl rand -hex 32` |
| `INVITE_CODE` | An optional sign-up gate. Leave it blank for open sign-up. When it's set, a new account needs this code or a working campaign invite link (#643) |
| `DATABASE_URL` | asyncpg connection string for FastAPI |
| `DATABASE_MIGRATE_URL` | asyncpg connection string for Alembic (uses the privileged migrate user) |
| `OIDC_DISCOVERY_URL` | URL of the OIDC provider's `.well-known/openid-configuration` |
| `OIDC_CLIENT_ID` | OAuth 2.0 client ID |
| `OIDC_CLIENT_SECRET` | OAuth 2.0 client secret |
| `OIDC_REDIRECT_URI` | Must match the callback URL registered with the provider: `{APP_URL}/auth/callback` |
| `SIGN_IN` | `provider`, `email` or `both`. Blank: `provider` when the four `OIDC_*` values above are set, `email` when none is |
| `OIDC_NAME` | The provider's name on its button |
| `QUESTBOARD_API_URL` | URL the bot uses to call the webapp API (e.g. `http://backend:8000` in Docker) |
| `QUESTBOARD_BOT_URL` | URL the webapp uses to call the bot (e.g. `http://bot:8080` in Docker) |
| `BOT_API_KEY` | Shared secret for calls between the web app and the bot. It must be identical on both sides |

> **Note:** An administrator sets the Whisper and LLM configuration (URLs, API keys, model names) at runtime under **Admin → AI models**, not in environment variables.

---

## Database migrations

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

A downgrade doesn't bring back data that a migration combined or dropped, and several from 4.5.0 on do. To roll back a deployment, restore a backup instead (see [OPERATIONS.md](OPERATIONS.md)).

> **Note:** Always review autogenerated migrations before you apply them. Alembic can't detect every change. A column type change, for example, may need a manual edit.

### Migration conventions

- All ENUM types are created with raw `op.execute("CREATE TYPE ...")` before the tables that use them.
- The `server_default` for PostgreSQL ENUM columns must use `sa.text("'value'")` (with quotes inside the string), not a plain string.
- Drop in the reverse order of creation in `downgrade()`.

---

## Project structure

```
wayside-table/
├── .env.example              # Environment variable template (webapp + bot combined)
├── .pre-commit-config.yaml   # Pre-commit hooks (ruff, pip-audit)
├── docker-compose.yml        # Production-safe default stack
├── docker-compose.dev.yml    # Explicit development overlay
├── docker-compose.prod.yml   # Compatibility no-op for older prod commands
├── docker-compose.override.yml  # Intentionally empty; avoids auto-enabling dev mode
├── Dockerfile                # Unified multi-stage (backend/frontend/bot × dev/prod)
├── docs/
│   ├── API.md                # API endpoint reference
│   ├── CONTENT-PACKS.md      # Importing and exporting content packs
│   ├── DEVELOPMENT.md        # This file
│   ├── INTEGRATIONS.md       # OIDC, Discord and Foundry setup
│   ├── OPERATIONS.md         # Running and updating production
│   ├── ROADMAP-COMPLETED.md  # Condensed archive of shipped roadmap items
│   └── design/               # Contracts and decisions for each feature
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
│   │       ├── notifications/ # Discord webhook and email backends
│   │       ├── providers/    # ASR and LLM adapters
│   │       ├── reference/    # Content-pack import, export and search
│   │       ├── sheets/       # Character sheet definitions and evaluator
│   │       ├── foundry/      # The Foundry module and its adapters
│   │       └── tasks/        # Celery app, reminder, audio and room-recording tasks
│   │       # (and more: names/, fill/, game_systems/, and others)
│   │
│   ├── frontend/             # React SPA
│   │   ├── nginx.conf        # Production: serves SPA + proxies /api and /auth
│   │   ├── nginx-security-headers.conf  # Headers its server block and file locations share
│   │   ├── vite.config.js
│   │   └── src/
│   │       ├── main.jsx      # React entry point
│   │       ├── App.jsx       # Router + AuthProvider setup
│   │       ├── api/          # Fetch wrappers (one file per resource)
│   │       ├── components/   # Shared components (AuthGuard, VotingGrid and others)
│   │       ├── hooks/        # useAuth, useTheme and other hooks
│   │       ├── help/         # The in-app guides, as Markdown
│   │       ├── sheets/       # The character sheet evaluator, in JavaScript
│   │       ├── shell/        # The signed-in app frame and navigation
│   │       ├── ui/           # The shared interface components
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
        ├── api_client.py     # Typed async httpx wrapper for all Wayside Table endpoints
        ├── cogs/             # Discord cogs (notifications, voting, linking, recording, sessions, safety, help)
        ├── services/         # Recording state and the Redis event bus
        └── utils/            # Audio conversion, resampling, capture checks, the ready chime
```

---

## Backend conventions

### Layers

The backend has three layers:

```
Router (HTTP) → Service (business logic) → Database (SQLAlchemy)
```

- **Routers** (`app/routers/`) handle HTTP specifics: request parsing, response codes, `HTTPException`. They call services and translate `ValueError` → `HTTPException(400)`.
- **Services** (`app/services/`) contain all business logic. They take `AsyncSession` and domain objects; they raise `ValueError` for invalid operations. No `HTTPException` here.
- **Models** (`app/models/`) are pure SQLAlchemy ORM definitions.
- **Schemas** (`app/schemas/`) are Pydantic models that validate API input and serialize output.

### Database sessions

The `get_db` dependency (in `database.py`) provides a session per request, commits on success, and rolls back on exception. Always declare it as `Depends(get_db, scope="function")`. At FastAPI's default scope, its commit would run after the response was sent (#851), and `tests/test_commit_before_response.py` fails the build on one that isn't function-scoped. Services should call `await db.flush()` to get auto-generated IDs before creating related rows, then `await db.commit()` at the end of a logical operation.

### Adding a model

1. Create `app/models/your_model.py` with the SQLAlchemy class.
2. Import it in `app/models/__init__.py` so Alembic autogenerate picks it up.
3. Generate a migration: `alembic revision --autogenerate -m "add your_model table"`.
4. Review and apply: `alembic upgrade head`.

### Adding an endpoint

1. Add the route to the relevant router in `app/routers/`.
2. Create or extend the schema in `app/schemas/`.
3. Implement business logic in `app/services/`.
4. If the router is in a new file, register it in `app/main.py`.

### Adding a provider adapter

Wayside Table has to run on a self-hosted CPU, a self-hosted GPU or any of several managed APIs without a rewrite. `app/providers/` makes that possible, and **`webapp/backend/tests/conformance/` is the bar**. An adapter is finished when it passes that suite, not when it works once against your endpoint.

1. Write the adapter in `app/providers/`. ASR adapters implement `submit` /
   `poll` and declare an `AsrCapabilities`; LLM adapters declare an
   `LlmCapabilities`, spell a JSON schema, and read their own usage shape.
   Declare them honestly. A capability you overstate becomes a silent wrong answer, which is the failure this package exists to prevent.
2. Register it in `app/providers/registry.py` (`ASR_PROVIDERS` /
   `LLM_PROVIDERS`). The name you use there is what an administrator selects in
   Admin → AI models. **Name it for the wire shape, not the vendor.** The
   ASR `openai` entry covers OpenAI, Groq and every self-hostable server that speaks
   `POST /v1/audio/transcriptions`. Three registry entries pointing at one
   class would suggest differences that don't exist, and would need a fourth the next
   time somebody ships a clone.
3. Add a **case** to `tests/conformance/cases.py`: a factory for your adapter and, if it speaks HTTP, a fake for its wire format in `tests/conformance/stubs.py`. You don't write new tests. Every existing conformance test now runs against your adapter too.
4. Run the suite. Anything your adapter genuinely can't do should *skip with a reason* (the case's `require_*` guards do this). Never delete the test.

The test docstrings say what the suite asserts and why. In short, for ASR: a result comes back under the exact `track_id` it was submitted with. An ordinary request's result carries no speaker field, because speaker identity comes from Discord track ownership (#342). Only a diarized request, which room recording makes (#1541), keeps one. word spans are monotonic and inside their segment; an adapter that interpolates word timings says so; declared vocabulary and size limits are applied on the client; and a 429 is a distinct, typed error that isn't swallowed. For the LLM: a positive declared context window, the schema spelled the way the transport spells it, usage normalized from that provider's own shape, and one deliberate asymmetry. A truncated *structured* response raises, and truncated *prose* returns flagged.

```bash
cd webapp/backend

# CI mode — deterministic, no network, no database. This is what runs on every
# push as part of the ordinary backend job.
pytest tests/conformance -q

# See which properties are untested for which adapter, and why.
pytest tests/conformance -q -rs
```

**Live mode** runs the same suite against a real endpoint. Cases that need a scripted response (a 429, a `max_tokens` stop) or would send a large prompt to a metered provider skip themselves with a reason. The rest make real requests. Live mode never runs in CI: the flag is opt-in, and the suite refuses it when `CI` is set.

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

Both live cases build their adapter through `app.providers.registry`, exactly as the pipeline does. So `--live` can drive the **managed** ASR adapter as well as the bundled server. Wayside Table has only ever checked the managed adapter's wire format against a fake built from the vendors' docs. To put a real Groq or OpenAI response through it:

```bash
export QB_CONFORMANCE_ASR_URL=https://api.groq.com/openai/v1
export QB_CONFORMANCE_ASR_PROVIDER=openai     # the wire shape, not the vendor
export QB_CONFORMANCE_ASR_MODEL=whisper-large-v3-turbo
export QB_CONFORMANCE_API_KEY=gsk_...
```

`QB_CONFORMANCE_ASR_PROVIDER` takes the names the settings form stores: `local_whisper` for the bundled server and `openai` for anything that speaks `POST /v1/audio/transcriptions`. It also accepts `local` as a shorthand for the first. You can leave the model blank on OpenAI and Groq, which have a default for each host. On any other host the case skips and says so, instead of failing mid-suite.

An unset variable makes the case *skip* instead of fail, and the skip names the variable. A live run that silently tested nothing is the outcome to avoid.

**The monthly canary** (`app/tasks/canary_tasks.py`, Celery beat entry `provider-canary`) is the deployed half of the same idea. Every 30 days it transcribes one second of synthesized silence through the configured ASR adapter and asks the configured LLM to reply with "OK". It then writes `{ran_at, asr_ok, llm_ok, asr_provider, llm_provider, error}` to the `provider_canary` key in `app_settings`, and logs at WARNING on failure. It grades nothing and retries nothing. It exists so that a GM doesn't find out in July that an endpoint stopped answering in April.

---

## Frontend conventions

### State management

There's no global state library. State lives in React's `useState` and `useEffect`:

- Authentication state is provided by `AuthProvider` / `useAuth` (context).
- Page-local state (campaign data, form fields, errors) is co-located in the page component.
- Optimistic updates are used where appropriate: new items are prepended to lists immediately without waiting for a re-fetch.

### API client

Each resource has a dedicated file in `src/api/`:

- `auth.js`: `/api/me`, `PATCH /api/me`, admin user management
- `campaigns.js`: campaign CRUD, members, joining by invite, milestones, wiki pages
- `invites.js`: the public invite preview, and a GM's invite links and join requests (#643)
- `sessions.js`: sessions, time slots, votes, attendance, notes, the audio pipeline
- `roomRecording.js`, `screens.js`, `turns.js`: room recording, the shared screen and turns (5.4.0)
- `foundry.js`, `sheets.js`, `contentPacks.js`: Foundry, character sheets and content packs
- `users.js`: platform links and bot settings (admin)

There are more files in `src/api/`, one for each resource.

All files use a private `request()` helper that:
- Sends credentials (the cookie) with every request
- Throws an `Error` with the backend's `detail` message on a non-OK response
- Returns `null` for `204 No Content`

### Route structure

```
/                             → Front.jsx           (public front page)
/login, /auth-error           → Login.jsx, AuthError.jsx (public)
/join/:code                   → JoinCampaign.jsx    (public)
/help, /help/:guide           → HelpPage.jsx        (public)
/screen                       → SharedScreen        (no sign-in, paired by a code)
/dashboard                    → Home.jsx            (protected)
/campaigns/:id                → ThisWeek.jsx        (protected)
/campaigns/:id/sessions       → Sessions.jsx        (protected)
/campaigns/:id/members        → Members.jsx         (protected)
/campaigns/:id/wiki           → WikiFrontPage.jsx   (protected)
/campaigns/:id/wiki/:entryId  → WikiArticlePage.jsx (protected; /edit, /history, /sheet beside it)
/campaigns/:id/settings/*     → the campaign settings pages (protected)
/sessions/:id                 → session/SessionPage.jsx (protected; drawn by status, Read tab once played)
/sessions/:id/review          → session/SessionPage.jsx (protected; the GM's Review tab)
/sessions/:id/table           → TableMode           (protected; the GM's table, with Turns and the shared screen)
/sessions/:id/print           → PrintHandouts       (protected; one handout per page)
/profile                      → Profile.jsx         (protected)
/admin, /admin/*              → the admin pages     (protected, admin only)
/campaigns/:id/lore, /sessions/:id/recording → redirects (legacy)
*                             → NotFound
```

`webapp/frontend/src/App.jsx` has the full route table.

All protected routes are wrapped in `<AuthGuard>`, which sends signed-out users to `/login`.

### Styling

Most pages and components have a CSS file beside them, built on the shared components and design tokens in `src/ui/` (`ui/tokens.css`). Tailwind CSS v4 is also available (`index.css` imports it), and a few components use its classes. Reuse a component from `src/ui/` before you write new styles.

### Paths that are not the app

The service worker answers page navigations with the app shell, except for the paths in `navigateFallbackDenylist` (`webapp/frontend/workbox.config.js`): `/api/`, `/auth/`, `/public/`, `/calendar/`, `/media/` and `/feedback` (a separate site the edge proxy serves under the same hostname). Anything new on the hostname that isn't the app goes on that list, or an installed app opens itself in its place.

---

## Bot conventions

The bot is a thin layer for Discord and audio capture. All business logic, transcription and summaries live in the backend. The bot only sends and receives Discord messages and captures audio.

### Key patterns

- Full async/await, with no blocking I/O on the event loop.
- All outbound API calls go through `api_client.py` (`QuestBoardClient`).
- Calls from Wayside Table arrive through the aiohttp HTTP server (`main.py`) and are dispatched as bot events (for example `bot.dispatch("bot_notify", payload)`).
- Slash command responses: ephemeral for private/error messages, public for shared embeds.
- One active voice recording per guild, enforced by the `_active` dict in `RecordingCog`.
- Redis is optional. Every cog falls back to in-memory state if `REDIS_URL` is blank.

### Adding a slash command

1. Add the handler to the appropriate cog in `cogs/` (or create a new cog).
2. Decorate with `@app_commands.command()` and `@app_commands.describe()`.
3. Register the cog in `main.py`.

### Adding a notification event

1. Add a handler method `_handle_<event_type>` in `cogs/notifications.py`, taking `(channel, session_id, extra)`.
2. Register it in the `_handlers` dispatch dict inside `NotificationsCog.on_bot_notify`.
3. Publish from the backend with `publish_bot_event` (sync, from Celery tasks) or `publish_bot_event_async` (from async handlers), both in `app/services/bot_pubsub.py`. The payload is `{event_type, session_id, campaign_id, guild_id, channel_id, extra}`.
4. If the event is about a session, splat `**session_url_extra(session_id)` into its `extra` (also `app/services/bot_pubsub.py`) and call `_add_quest_board_link(embed, extra)` in the handler, so the embed carries a link back to Wayside Table. The helper omits the field when `APP_URL` is unset, so the handler needs no condition of its own.
5. Document it in the event table in `docs/INTEGRATIONS.md`.

Events go onto a **durable Redis stream** (`qb:bot:events`), with the HTTP `/notify` endpoint as an optional fast path. Both are deduplicated by `event_id`, so an event raised while the bot is down is delivered on restart instead of lost. Don't send a new event only as a direct `POST <bot_url>/notify`. That path alone loses events.

Adding an event is **additive** and doesn't need a `BOT_CONTRACT_VERSION` bump. That version covers the `/api/bot/*` request and response shapes, not the event names. An older bot logs and ignores an unknown event type.

---

## Testing

### A test that can fail

Undo the change a test is for, and run the test. If it still passes, it protects nothing. A review in December 2026 broke 529 behaviors one at a time, and 148 went unnoticed. The usual reasons:

- **It holds by construction.** Two fields set from the same source always agree, so comparing them tests nothing.
- **The fixture is too small.** It stays under the threshold, the window or the batch size, so the code in question never runs.
- **The name promises more than the test does.** It says "filters", and nothing in the fixture would be filtered out.
- **A mock repeats the assumption.** Mock the outside service, not the function that decides. Assert on the request that would be sent.
- **A patch lands on the wrong module.** Patch a name where it's used, not where it's defined.
- **Only the parts are tested.** Each function is right alone and wrong together. Test the route or the task as well.

Start with what would hurt most: deleted data, whose words are whose, sign-in, and who can see what.

### Backend

The backend test suite uses `pytest-asyncio` with a real PostgreSQL database (asyncpg). Each test runs in its own transaction, which is rolled back on teardown, so no data carries over between tests.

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

> **Important:** The backend tests need a live PostgreSQL instance. Set `TEST_DATABASE_URL` if the default `postgresql+asyncpg://questboard:questboard@localhost:5432/questboard_test` doesn't match your setup.

### Bot

The bot test suite is pure unit tests, with no Discord gateway and no real HTTP connections. It mocks every Discord object and the Wayside Table API client.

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

Tests sit next to the code they cover as `*.test.jsx`. Page tests mock the `src/api/*` modules and `react-router-dom`'s `useParams` and `useNavigate` instead of hitting a server. `src/pages/SessionShelf.test.jsx` shows the pattern.

Lint runs separately and is gated in CI:

```bash
npm run lint
```

### Synthetic session harness (transcription end to end)

`webapp/backend/evals/synthetic_session/` holds a fully invented 30-minute session. It has six speaker tracks of committed TTS audio, a manifest that is the ground truth for everything it scores, and an assembler that turns the two into exactly the directory the bot hands the backend. It tests the per-speaker transcription pipeline end to end without a GPU, a real recording or anybody's voice. Read [`evals/synthetic_session/README.md`](../webapp/backend/evals/synthetic_session/README.md) before you change anything under it. Pay particular attention to the re-authoring order: piper has no `--seed`, so a re-render changes every committed hash.

```bash
# Everything that needs no GPU and no LLM (what CI's synthetic-session job runs).
make synthetic-session

# Or, piecemeal, from webapp/backend:
python -m evals.synthetic_session verify                      # structural
pytest tests/test_synthetic_session_manifest.py               # fast
pytest tests/test_synthetic_session_assembly.py               # ~40 s, needs ffmpeg
pytest tests/test_synthetic_session_guards.py                 # ~1½ min, needs ffmpeg
```

The audio tests skip when `ffmpeg` isn't on `PATH`. In CI that would be a green run that proves nothing, so the dedicated job sets `QB_SYNTHETIC_REQUIRE_AUDIO=1`, which turns the skip into a failure.

You run the live leg by hand. It needs the Whisper server, and it's also the rig for comparing a transcription setting on audio that has a ground truth to score against:

```bash
# The pipeline as shipped, then the same audio with #355's vocabulary bias on.
python -m evals.synthetic_session asr-leg --vocabulary none    --record
python -m evals.synthetic_session asr-leg --vocabulary markers --record
```

`--record` writes `fixtures/synthetic_session/calibration.json`. The control run goes into `legs`, which every band constant in `scorers.py` cites. A biased run goes into `vocabulary_legs`, keyed by mode, so a floor can never be re-derived from the best case. `--record` also appends a line per assembly to `evals/results/history.jsonl`. `--asr-provider` and `--asr-model` name the adapter to resolve. The first comparison run of this rig measured vocabulary bias raising marker recall from 72.2% to 96.3% with no WER cost. See "Vocabulary bias, measured" in the harness README.

---

## Pre-commit hooks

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
| File checks | Trailing whitespace, a final newline, valid YAML, large added files, merge conflict markers and private keys |

CI also checks that the backend and bot version constants agree: `BOT_CONTRACT_VERSION` on both sides, and `APP_VERSION` against the bot's `BOT_EXPECTED_APP_VERSION`. Run the check locally with:

```bash
make check-versions
```

See `docs/OPERATIONS.md` → "Cutting a Release" for when each constant moves.

---

## Adding a new feature: an example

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

`update_campaign` already uses `data.model_dump(exclude_unset=True)`, so it needs no change. Add `color=data.color` to the `Campaign(...)` constructor in `create_campaign`.

### 4. Router

The router needs no change if the schema change covers it.

### 5. Frontend

- Add a color input to the create/edit forms in `CampaignSettingsGeneral.jsx` and `NewCampaign.jsx`.
- Add `color` to the form's first state, and send it with the other fields.

---

## Troubleshooting

### "Session expired or invalid" right after login

Check that `APP_URL` in `.env` matches the origin the browser connects from. If they don't match, the CORS middleware rejects the callback redirect and the session cookie isn't set.

### Celery tasks not executing

1. Check the worker is running: `docker compose ps`
2. Check for errors in the worker logs: `docker compose -f docker-compose.yml -f docker-compose.dev.yml logs worker`
3. Verify `CELERY_BROKER_URL` points to the correct Redis DB.

### Alembic "Target database is not up to date"

Run `alembic upgrade head`. If the migration history is corrupt, check `alembic current` and `alembic history` to diagnose.

### OIDC "Invalid or expired state parameter"

The PKCE state token expires after 10 minutes. If the user takes longer than that on the provider's login page, the callback fails. This is expected behavior. Choose "Sign in" again.

### Discord webhook not sending

1. Verify the webhook URL starts with `https://discord.com/api/webhooks/`.
2. Check the Celery worker logs for HTTP errors.
3. Confirm the worker is connected to the correct Redis broker.
4. Make sure the campaign has its own webhook. There's no instance-wide fallback (D67). A campaign with neither its own webhook nor a bot guild gets no Discord post from this path.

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
4. Under **Admin → Discord**, choose **Check it** to test the connection. Wayside Table asks the bot who it's signed in to Discord as, and reports whether the key matches.
