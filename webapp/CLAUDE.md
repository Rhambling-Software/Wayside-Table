# Wayside Table — Web App

Self-hosted TTRPG session scheduling tool. Players vote on proposed time slots,
the GM confirms the winner, and the group gets reminded via Discord before every
session. A companion Discord bot (separate package in this monorepo) handles
reaction-based voting and session recording.

---

## Tech stack

| Layer | Technology |
|---|---|
| Backend API | Python 3.12 (base image pinned to match CI — #87), FastAPI 0.115, SQLAlchemy 2 (async), Pydantic v2 |
| Database | PostgreSQL 18, Alembic migrations |
| Async driver | asyncpg |
| Task queue | Celery 5 + Redis 7 (broker on db 1, results on db 2) |
| Auth | Emailed codes, or generic OIDC via authlib (Authentik, Keycloak, Google, etc.), or both: `SIGN_IN` (#1148) |
| Sessions | Redis (db 0), server-side, opaque cookie |
| Frontend | React 19, Vite 8, Tailwind 4, react-router-dom 7 |
| Container | Docker Compose — dev (bind mounts) and prod (pre-built images) |

TLS is terminated externally. Do **not** add TLS/cert logic to this project.

---

## Repository layout

```
webapp/backend/
  app/
    auth/           # Emailed codes, OIDC flow, Redis sessions, auth dependencies
    middleware/     # Security headers
    models/         # SQLAlchemy ORM models (one file per table)
    notifications/  # Discord webhook + email backends
    routers/        # FastAPI routers (one file per resource)
    schemas/        # Pydantic request/response schemas
    services/       # Business logic (one file per domain)
    tasks/          # Celery tasks (one file per kind of work, see "Celery tasks")
    config.py       # Pydantic Settings singleton (`settings`)
    database.py     # Async engine, AsyncSessionLocal, Base, get_db()
    main.py         # App factory, middleware, router registration
  alembic/
    versions/       # Migration files (never edit existing ones)
  requirements.txt
  requirements-dev.txt
  # No per-component Dockerfile — see root Dockerfile (backend-dev / backend-prod targets)

webapp/frontend/
  src/
    api/            # Fetch wrappers (one file per resource)
    components/     # Shared UI components
    hooks/          # useAuth, useTheme
    pages/          # One file per route
  nginx.conf        # Production: serves SPA + proxies /api and /auth
  nginx-security-headers.conf  # Headers shared by its server block and file locations
  # No per-component Dockerfile — see root Dockerfile (frontend-dev / frontend-prod targets)

webapp/postgres/
  init.sh           # Creates questboard_migrate (DDL) and questboard (DML-only) app roles
```

---

## Running locally

```bash
cp .env.example .env   # .env.example is at the monorepo root
docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build
```

The `migrate` service applies `alembic upgrade head` automatically on `up`
(from the bind-mounted source in dev) before the backend starts — no manual
migrate step. To apply a migration you just generated without restarting the
stack: `docker compose ... exec backend alembic upgrade head`.

- Frontend: `http://localhost:$FRONTEND_PORT` (default 5173)
- Backend API: `http://localhost:$BACKEND_PORT` (default 8000)
- Swagger docs: `http://localhost:$BACKEND_PORT/docs`

### Minimum required env vars

| Variable | Notes |
|---|---|
| `SECRET_KEY` | `openssl rand -hex 32` |
| `DATABASE_URL` | `postgresql+asyncpg://questboard:pw@postgres/questboard` |
| `DATABASE_MIGRATE_URL` | Same but using the `questboard_migrate` user |
| `OIDC_DISCOVERY_URL` | Provider's `.well-known/openid-configuration` URL |
| `OIDC_CLIENT_ID` | From your OIDC provider |
| `OIDC_CLIENT_SECRET` | From your OIDC provider |
| `OIDC_REDIRECT_URI` | `http://localhost:8000/auth/callback` in dev |
| `SIGN_IN` | `provider`, `email` or `both`. Leave it and all four `OIDC_*` blank for emailed codes only |
| `APP_URL` | Frontend origin — `http://localhost:5173` in dev |

---

## Database conventions

- **Three DB roles**: `questboard_admin` (the `POSTGRES_USER` bootstrap
  superuser — break-glass admin only, never used by the app or Alembic),
  `questboard_migrate` (Alembic + `pg_dump` backups, DDL, owns the schema),
  and `questboard` (app, DML only via `DATABASE_URL`). Never use the admin
  or migrate credentials from application code. Enforced by
  `webapp/postgres/init.sh` for fresh installs — `questboard` is created
  without SUPERUSER/CREATEDB/CREATEROLE and can only
  SELECT/INSERT/UPDATE/DELETE on tables and sequences that exist now or that
  `questboard_migrate` creates in the future. Installs whose data directory
  predates this change (init scripts only run once, on an empty data dir)
  must apply the one-time migration in `docs/OPERATIONS.md` ("Existing
  installs: DML-only app user") to get the same guarantee.
- **All PKs are UUIDs** (`UUID(as_uuid=True)`) — prevents enumeration attacks.
- **Never edit an existing migration.** Always generate a new one:
  ```bash
  docker compose -f docker-compose.yml -f docker-compose.dev.yml exec backend alembic revision --autogenerate -m "describe change"
  docker compose -f docker-compose.yml -f docker-compose.dev.yml exec backend alembic upgrade head
  ```
- **Import every new model** in `backend/app/models/__init__.py` so Alembic's
  autogenerate picks it up.
- The migrate URL uses `postgresql+asyncpg://` but Alembic `env.py` strips the
  `+asyncpg` driver prefix for synchronous use.

### The migration chain

`alembic history` prints it (run it in the backend container), and each file's
docstring says what it adds and what its downgrade does. There is one head:
`tests/export/test_import_jobs_migration.py` pins it, so move the pin with a new
migration.

## Data model overview

| Model | Table | Notes |
|---|---|---|
| `User` | `users` | Unique on `(oidc_sub, oidc_issuer)` (both null without a provider) and on `sign_in_email` (#1148). Has `display_name_override`, `timezone`, `is_admin`, `recap_email_opt_in`. |
| `UserPasskey` | `user_passkeys` | The public half of a passkey (#1148). Nothing in it is secret. |
| `Campaign` | `campaigns` | Has `guild_id`, `notification_channel_id` for bot routing; `reminder_offsets_minutes` JSONB. |
| `CampaignMember` | `campaign_members` | PK is `(campaign_id, user_id)`. Roles: `gm`, `player`. Has `character_sheet_url`. A campaign may have no GM (#644). |
| `CampaignOwnershipOffer` | `campaign_ownership_offers` | An offer to transfer `campaigns.owner_id` (#644). One open per campaign (partial unique index); expiry is lazy, resolved on read by `ownership_service`. The owner is a campaign property, not a role, and always a member. |
| `Session` | `sessions` | `SchedulingMode`: vote/direct/tentative. `SessionStatus`: proposed/confirmed/completed/cancelled. Has `summary`, `transcript`, `recording_url`. |
| `TimeSlot` | `time_slots` | Proposed times for vote-mode sessions. |
| `Vote` | `votes` | `Availability`: yes/maybe/no. Unique on `(time_slot_id, user_id)`. |
| `SessionNote` | `session_notes` | Per-user notes. `NoteVisibility`: private/public. Unique on `(session_id, user_id, visibility)`. |
| `SessionAttendance` | `session_attendance` | PK is `(session_id, user_id)`. `attended` bool, defaults true. |
| `PlatformLink` | `platform_links` | Links a User to a Discord or Matrix account. |
| `Milestone` | `milestones` | Campaign milestones, optionally linked to a session. |
| `LoreEntry` | `lore_entries` | Campaign wiki entries. `LoreType`: location/faction/npc/item/event/other. |
| `AppSetting` | `app_settings` | Key-value store for admin-configurable settings (SMTP, bot key, LLM config, etc.). |
| `SessionSeries` | `session_series` | Recurrence rule (#98). `SeriesCadence`: weekly/biweekly/monthly_by_weekday; `weekday` 0=Mon; `time_of_day` in campaign zone. Materialized into sessions by a Beat task. |
| `UserWeeklyAvailability` | `user_weekly_availability` | Standing weekly availability window (#104), in the **user's own** timezone. |
| `UserAbsence` | `user_absences` | Date-range absence (#104), with optional note. |
| `SessionAtRiskNotified` | `session_at_risk_notified` | Sent-marker (#104) keyed on `(session_id, confirmed_time)`; one at-risk warning per session, re-arms on reschedule. |
| `ImportJob` | `import_jobs` | A campaign import from its upload to its answer (#1054). TEXT `status` + CHECK. Its states are moved by plain UPDATEs that say which state they move from, so read one with `import_jobs.get_job`, never `db.get`. The upload itself is a file in `media/private/.imports/<id>.zip`, removed on every outcome. |
| `GenerationResult` | `generation_results` | GM Workbench output + async status (#138). TEXT `status` + CHECK, not a PG enum. Carries `session_id`, which is what let the shelf reference it. |
| `ShelfCard` | `shelf_cards` | One card on a session's shelf (#239). Always holds a self-sufficient `snapshot`, so it stays renderable when its source is pruned. Source FKs are SET NULL, not CASCADE. `position` is the GM's placement and is **never** auto-reflowed. |
| `ShelfPin` | `shelf_pins` | Campaign-level carry-forward interval over the session timeline (#254): `start_session_id` with optional `end_session_id`. Coverage is computed live by scheduled date, so rescheduling a boundary session moves the interval. |
| `ShelfReveal` | `shelf_reveals` | One showing of a card to the players (#245). `title`/`player_text` are **frozen at reveal time**; `shelf_card_id` is SET NULL so the record outlives a discarded card. `revoked_at` takes it down without deleting the history. |
| `CampaignCharacter` | `campaign_characters` | One character a member runs (#330). The **source of truth** — `CampaignMember.character_name` and its four siblings are read-only properties over the active one, so they cannot drift. Writes go only through `campaign_character_service`. |
| `SessionCharacterOverride` | `session_character_overrides` | Which character a member was running for one session (#330). Absent a row the active character applies. |

v3.6.0 also added columns: `sessions.series_id`/`series_occurrence_date`/`updated_at`,
`campaigns.quorum_min_players`, `users.calendar_feed_token` (#107) and
`users.calendar_invite_opt_in` (#189).

---

## Authentication and authorisation

### User auth (codes or OIDC, + session cookie)

- `settings.signs_in_with_email` / `signs_in_with_provider` say which ways in this
  server has. `GET /auth/ways` tells the frontend.
- Code flow (`routers/sign_in.py`, `auth/codes.py`): `POST /auth/code` →
  `POST /auth/code/check` → for a new address `POST /auth/code/account`. The code
  is kept hashed in Redis (`qb:code:`), belongs to the browser that asked (cookie
  `qb_code`), and works once. Asking never says whether an address has an account.
- `users.sign_in_email` is the address a code signs in; `users.email` is only what
  the provider or the person gave. Accounts are **never** joined because addresses
  match (D421). Both ways make accounts through `auth/accounts.py`.
- Passkeys (`routers/passkeys.py`, `auth/passkeys.py`, `user_passkeys`) go with codes
  and need a host name in `APP_URL`, which is the address they belong to. Each
  challenge (`qb:passkey:`) belongs to a browser (cookie `qb_passkey`) and a purpose,
  and works once. Taking an account back removes them all
  (`services/sign_in_address.py`).
- Provider flow: `GET /auth/login` → OIDC provider → `GET /auth/callback` →
  session written to Redis → `qb_session` cookie set → redirect to frontend.
- Cookie: `qb_session`, HttpOnly, SameSite=Lax, Secure (in prod).
- Redis key: `session:{token}`, TTL 8h sliding window. It carries `users.session_number`; raising that signs out every device. Read a session with `dependencies.session_user`, which checks it.
- PKCE state key: `oidc_state:{state}`, TTL 10 min, deleted on first use.
- After callback: redirect to `{APP_URL}/dashboard`.

### Auth dependencies (use these in routers)

```python
get_current_user         # Returns User or raises 401
require_campaign_member  # Returns User or raises 403 (needs campaign_id path param)
require_gm               # Returns User or raises 403 (needs campaign_id path param)
require_owner            # Returns User or raises 403 — the campaign's owner (#644); NOT implied by GM, and grants no content
require_owner_or_admin   # As require_owner, but an instance admin passes too (un-archive only)
require_membership_manager  # Returns Campaign; "GM or owner" via invite_service.can_manage_membership (#643, #644)
get_session_for_member   # Returns Session or raises 403/404 (needs session_id path param)
get_session_for_gm       # Returns Session or raises 403/404 (needs session_id path param)
require_admin            # Returns User or raises 403
require_recent_proof     # Needs a code, a passkey or a fresh provider sign-in, from the last 10 minutes (#1148); the app asks for one and sends the request again
require_bot_auth         # Validates X-Bot-Key header; raises 401 on mismatch
```

### Bot auth

The bot authenticates with `X-Bot-Key: <key>` on all `/api/bot/*` endpoints.
The key is stored in `app_settings` and validated via `secrets.compare_digest`.
Generate/rotate it in Admin → Discord.

---

## API organisation

Routers are mounted in `main.py`:

| Prefix | Router file | Who uses it |
|---|---|---|
| `/auth` | `routers/auth.py`, `sign_in.py`, `sign_in_address.py`, `passkeys.py` | Browser (OIDC flow, emailed codes, passkeys) |
| `/api` | `routers/users.py` | Frontend + admin |
| `/api/campaigns` | `routers/campaigns.py`, `campaign_*.py`, `lore*.py`, `wiki_tools.py`, `ledger.py`, `workbench.py` | Frontend. Routes are matched in the order `main.py` mounts them (`tests/test_routes_resolve.py`, #1669) |
| `/api` | `routers/sessions.py` | Frontend |
| `/api` | `routers/timeslots.py` | Frontend |
| `/api` | `routers/votes.py` | Frontend |
| `/api` | `routers/series.py` | Frontend — recurring series CRUD + detach (#98) |
| `/calendar` | `routers/calendar.py` | **Unauthenticated** per-user iCal feed by token (#107) |
| `/api` | `routers/shelf.py` | Frontend — Session Reference Shelf (#239); GM-only except `GET /sessions/{id}/revealed`, which any member reads (#245) |
| `/api` | `routers/bot.py` | Discord bot only (`X-Bot-Key`) |

Availability endpoints (#104) live on the existing `campaigns.py`
(`/campaigns/{id}/availability`) and `users.py` (`/me/availability`,
`/me/absences`, `/me/calendar-feed`) routers.

Route ordering matters inside campaign router: literal paths (`/join`, `/me`)
must be declared **before** parameterised paths (`/{campaign_id}`).

---

## Celery tasks

Tasks live in `backend/app/tasks/`, by what they are for (#1669): `reminder_tasks.py` (votes, reminders, series, the clock), `announcement_tasks.py` (what is told to Discord, email and calendars), `recording_tasks.py` (transcript and summary), `wiki_tasks.py` (what the model writes for the wiki, the story and Prep), `cleanup_tasks.py` (trash, retention, backups, lost jobs) and `erasure_tasks.py`. **A task's registered name does not change when it moves**: most still start with `app.tasks.reminder_tasks.`, because a queued job is found by that name (`tests/test_task_names.py`). A map's tiles are in `map_tiles.py` and a campaign import's reading in `import_jobs.py` (#1054: tried once, never retried after a worker's death, and under the lock a map's picture takes). Key tasks:

| Task name | When fired |
|---|---|
| `send_session_confirmed` | Session confirmed; routes to bot or webhook |
| `poll_session_reminders` | Celery Beat, every minute; delivers due reminders, deduped by `session_reminders_sent` rows (sole reminder path) |
| `send_session_proposed` | Vote-mode session created on a bot-connected campaign |
| `send_session_cancelled` | Session cancelled on a bot-connected campaign |
| `send_session_completed` | Session auto-transitions confirmed → completed |
| `send_vote_notification` | Each vote cast (mode=each_vote) or all votes in (mode=all_voted) |
| `send_recap_email` | After bot uploads a transcript |
| `poll_votes` | Celery Beat, every minute; closes the votes whose `vote_closes_at` has passed, and reminds people who haven't voted three days after a vote opened (#1673) |
| `auto_complete_sessions` | Celery Beat, every 5 min; confirmed → completed when time passes |
| `materialize_session_series` | Celery Beat, hourly; creates recurring-series occurrences a rolling 4 weeks ahead, idempotently (#98) |
| `poll_session_at_risk` | Celery Beat, every 5 min; warns the GM once when a confirmed session is likely below quorum (#104) |

### Bot notification routing pattern

Every task that sends a notification follows this pattern:

1. If `guild_id` and `bot_url` are both set → POST to `{bot_url}/notify` with
   `X-Bot-Key`. On success, return early. On HTTP failure, log a warning and
   **fall through** to the webhook (do not silently drop).
2. Otherwise → post to the Discord webhook directly.

---

## Adding a new feature — checklist

1. **Model** — add a file in `backend/app/models/`, import it in `models/__init__.py`.
2. **Migration** — `alembic revision --autogenerate -m "..."`, then `alembic upgrade head`.
3. **Schema** — add Pydantic request/response models in `backend/app/schemas/`.
4. **Service** — add business logic in `backend/app/services/`. Keep DB access out of routers.
5. **Router** — add endpoints in `backend/app/routers/`. Register in `main.py` if it's a new file.
6. **Frontend API client** — add fetch functions in `frontend/src/api/`.
7. **Frontend page/component** — add in `frontend/src/pages/` or `components/`. Register route in `App.jsx`.

---

## Important constraints

- **No local passwords.** People sign in with an emailed code, a passkey or through OIDC; never store or accept passwords.
- **No TLS in this codebase.** It's terminated by the external reverse proxy.
- **All UUIDs, no integer PKs.**
- **`votes.updated_at` has `server_default` only** — the service layer must set
  it manually on UPDATE.
- **`session.status` server_default** uses `text("'proposed'")` (quoted, for
  PostgreSQL ENUM).
- **`celery_task_ids`** on Session is a legacy JSONB column, no longer written.
  Reminders are delivered by the `poll_session_reminders` Beat task and
  deduplicated by `session_reminders_sent` rows; the old ETA-scheduled
  `send_session_reminder` path (and its task-ID revocation) was retired in v3.3.0.
- **Settings singleton** — import `from app.config import settings`. Never
  instantiate `Settings()` directly.
- **Admin-configurable secrets** (SMTP password, bot API key, LLM API key) are
  stored in `app_settings` via `settings_service`, not in env vars, so they can
  be rotated without a redeploy.
- **`overrides.@babel/plugin-transform-runtime` in `webapp/frontend/package.json`
  is deliberate, and constrains a package that is not installed (#316).**
  `@vitejs/plugin-react` 6.1.1 declares `@rolldown/plugin-babel` as an *optional*
  peer, whose own optional peer `@babel/plugin-transform-runtime` resolves to
  8.0.1, which peers on `@babel/core@^8`. The tree has 7.29.7, so npm's
  incremental resolution fails with ERESOLVE — and Renovate's lockfile step
  fails with it, which is why #316 sat red for six runs with a `package.json`
  that said 6.1.1 and a lockfile that said 6.0.5. None of those packages end up
  in the tree; the override exists purely to stop npm speculatively resolving
  that chain. Without it, a full from-scratch regen is the only way to move
  `@vitejs/plugin-react`, and that drags 61 unrelated transitive bumps with it.
  **Remove this when the frontend moves to Babel 8** — at that point it would
  hold `@babel/plugin-transform-runtime` back rather than unblock anything.
  JSON has no comments, which is the only reason this note lives here.
