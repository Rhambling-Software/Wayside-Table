# Wayside Table

Wayside Table is a tabletop RPG session management web app with a Discord companion bot.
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
├── docker-compose.yml       Default (production-safe) stack — prod settings live here
├── docker-compose.dev.yml   Development overrides (bind mounts, dev ports) — opt in explicitly
├── docker-compose.prod.yml  No-op compatibility overlay (retained for old deploy scripts)
├── docker-compose.override.yml  Intentionally empty (auto-loaded); dev lives in docker-compose.dev.yml
├── .env.example             Canonical env template (webapp + bot combined)
└── CLAUDE.md                ← you are here
```

Both components build from `python:3.12-slim` (see root `Dockerfile`), the same
interpreter CI tests against. Keep the base image and the CI `python-version` on
the same version (resolved in **#87**); Renovate is pinned to hold the image on
the 3.12 line. Move both together, deliberately.

Changes that touch the API contract between `webapp/` and `bot/` should update
both sides in the same commit. The canonical contract is `webapp/backend/app/routers/bot.py`
and `bot/questboard_bot/api_client.py` — keep these in sync.

**Bot API contract version.** Both components carry a `BOT_CONTRACT_VERSION`
integer — backend in `webapp/backend/app/version.py`, bot in
`bot/questboard_bot/api_client.py`. It must be bumped on **both sides together,
in the same commit**, whenever the bot API (`/api/bot/*`) changes in a
backwards-incompatible way (removed/renamed endpoint, changed request/response
shape, or changed semantics an older bot would mishandle). Purely additive
changes do not need a bump. The bot fetches `GET /api/bot/meta` once at startup
and refuses to start if the contract versions differ, so a self-hoster who
upgrades only one image gets a clear error instead of undefined behaviour.

The bot also carries `BOT_EXPECTED_APP_VERSION` — the backend release it was cut
alongside. It never blocks startup (a mismatch only logs a warning), but it must
be set to the backend's `APP_VERSION` in every release commit.

**Both invariants are enforced by CI** (`scripts/check_version_sync.py`, run by
the "Quick checks" job). Run `make check-versions` locally before a
release commit. See `docs/OPERATIONS.md` → "Cutting a Release".

**Changelog.** New entries go in `changelog.d/` as a small fragment file, never
directly into `CHANGELOG.md` — direct edits to `[Unreleased]` clash between PRs
that merge close together. See `changelog.d/README.md`. `make changelog`
gathers the fragments into `CHANGELOG.md` at release time.

## Shared infrastructure

| Service | Purpose |
|---------|---------|
| PostgreSQL | Application database |
| Redis DB 0 | Sessions, OIDC state, sign-in codes (`qb:code:`), linking tokens (`discord_link:<token>`) |
| Redis DB 1 | Celery broker |
| Redis DB 2 | Celery result backend |
| `audio_temp` volume | Bot writes one WAV per speaker here; backend worker reads them for transcription |

Never use Redis DB 1 or 2 directly — those belong to Celery.

Whisper ASR and Ollama run on a **separate GPU server** and are not part of this
Docker Compose stack. Configure their URLs in Admin → AI models.

## Cross-component authentication

Backend → Bot and Bot → Backend both use `X-Bot-Key: <BOT_API_KEY>`.
- Backend validates with the `require_bot_auth` FastAPI dependency (`webapp/backend/app/auth/dependencies.py`)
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

The bot records **per-speaker** audio rather than mixing to a single track:

1. The bot joins voice and streams each Discord user's audio **straight to
   disk** as it arrives, converting it from Discord's 48 kHz stereo to
   Whisper's 16 kHz mono in the capture path (#176) — one headerless
   `.16k-mono.s16le` track per speaker, in the `audio_temp` root. Nothing is
   buffered in memory for the length of the session (#82). The conversion
   low-pass filters before decimating; a naive resample folds everything above
   8 kHz back into the speech band, so `utils/resample.py` is not replaceable
   with two lines of `audioop`.
2. On stop, each raw track gets a WAV header written around it — it is already
   16 kHz mono, so there is no re-encode — at
   `{audio_temp_dir}/{session_id}/{discord_user_id}.wav`.
3. A `speakers.json` mapping `discord_user_id → display_name` is written
   alongside the WAVs in the same per-session directory, for backend speaker
   attribution.
4. The bot notifies the backend via `POST /api/bot/sessions/{session_id}/audio`
   with the session directory path (`bot/questboard_bot/cogs/recording.py`,
   `webapp/backend/app/routers/bot.py`).
5. The backend queues the Celery `process_audio` task, which:
   - Reads the WAV tracks and `speakers.json` from the shared `audio_temp` volume
   - Transcribes each speaker's WAV independently via the configured remote
     Whisper endpoint
   - Drops the segments Whisper produced for silence (caption credits,
     "Thank you." runs, lone dots, and echoes of the vocabulary prompt)
     before merging; counts land on the summarisation run (#569)
   - Merges all per-speaker segments into a single attributed transcript,
     sorted by timestamp
   - Summarises the merged transcript with the configured LLM (Ollama or API)
   - Saves transcript + summary to the session record
   - Tells the campaign's GMs in Wayside Table: a transcript to review, or a
     recording that could not be transcribed. **Nothing goes to Discord yet**
     (D96): players can read the summary in Wayside Table, and its accuracy
     check ("Does this look right?") is asked there.
6. When a GM approves the session, the backend sends the bot a
   `session_summary_approved` event and the bot posts the approved summary to
   the campaign's channel. That is the first time it reaches Discord. A summary
   already posted as a draft before D96 counts as cleared (D105)
   (`app/services/discord_summary.py` holds the rule every Discord-bound route
   uses).

The per-session audio directory is **not** deleted at the end of processing,
so a session can be re-processed. How long it stays is the retention policy
(instance default, per-campaign override, admin cap; `settings_service`,
`app/retention.py`). Under the usual `retain_days` mode the clock starts when
the audio is **first processed** (`sessions.audio_processed_at`, #791) and runs
**whether or not a GM approves the session** (#119: unapproved sessions used to
keep everyone's audio forever). `trash_after_approval` is the mode that waits
for approval, though not past the instance's own limit in days: a recording nobody
approves goes to the trash when it is that old (D414). Every mode reaches deletion through the audio trash and its grace
(#427), never in one step.

**Room recording (#1541, D392–D396)** is the second source, for a table in one
room, and involves no bot. The browser uploads one mixed track in parts, from the
device's microphone or from a file, to
`{audio_temp}/{session_id}/room/part-NNN.<ext>`. On stop, the worker joins the
parts into `room/room.wav` (16 kHz mono) and sends it to the ASR server with
`diarize=true` (WhisperX API v3, iac-repo #1271). The transcript is labeled
Voice 1, Voice 2 and so on. A GM names each voice from 2 clips (no voiceprints,
GMs only), and the summary waits until they do (`sessions.voices_named_at`).
After that it is the same summary stage as above (`_summarise_and_publish`),
with the same D96 rule for Discord. `sessions.recording_source` is `room` for
these sessions. "Process again" refuses them, and erasing a member deletes any
room recording they are named in, since a shared track can't lose one voice.
The contract is `docs/design/room-recording.md`.

**"Test the bot" (D124, #824)** uses the same capture path and the same invariants
(one t0, absolute placement, streamed to disk), but writes under
`{audio_temp}/tests/{test_id}/` and hands off to `POST /api/bot/recording-tests/{id}/audio`.
A test is attached to no session, its audio is deleted as soon as it is transcribed
(D150), and nothing it produces reaches players. Crash recovery and the bot's startup
sweep must **never** look inside `tests/` — the sweep once would have deleted handed-off
test directories as empty sessions.

**Losing the voice channel (D411, #1614).** The receive library closes a sink when
its connection ends, so each connection gets a `Feed` of its own over the
recording's one sink (`bot/questboard_bot/services/voice_link.py`); never pass the
sink itself to `listen()`. After a network drop the bot rejoins, for up to 15
minutes, and carries on in the same tracks: absolute placement makes the time away
silence. If someone disconnected it, the recording ends and is handed over.

**Crash recovery (#399).** Steps 2–4 all happen at stop, so a bot that dies
mid-session leaves only the raw per-speaker capture tracks
(`{audio_temp}/{session_id}_{take_id}_{user_id}_raw.16k-mono.s16le`) — no
session dir, no manifest, no handoff marker. Their presence at startup is therefore a reliable
signal on its own that a recording never finished, since the normal stop path
deletes each raw track the moment it converts.

Two startup passes handle the two failure shapes, and neither ever deletes
audio:

- `_retry_pending_handoffs` (`main.py`, in `setup_hook`) re-posts a *converted*
  session directory whose upload failed.
- `recover_interrupted_recordings` (`cogs/recording.py`, a background task
  started from `on_ready`) converts and hands off raw tracks from a crash
  during capture. It runs after `on_ready` rather than in `setup_hook` because
  resolving guild nicknames needs a warm member cache, and once per process
  because `on_ready` re-fires on every gateway reconnect.

The recovery says so afterwards (#393). Each `/record start` writes the guild,
channel, session, title and start time to Redis DB 0 under
`qb:bot:recording:<guild_id>`, and `announce_interrupted_recordings` runs
straight after the recovery pass to tell that channel which of three things
happened — the audio was recovered and is being transcribed, it is kept but has
not reached the backend yet, or nothing had been captured. Without that record
the bot knows a session's audio exists but not who to tell, because the channel
id lived only in the dead process.

A session can be recorded more than once, so recovery works by **take**, not by
session (#1613). The sink's take id is in its raw tracks' names, in the
directory's `.recording.json` and in the Redis record. A take is only ever
finished in its own directory (`{session_id}`, then `{session_id}-take2`, …), and
a raw track is deleted only when a directory of the same take that the backend
has taken holds a WAV of the same length. "This session was handed off" is never
enough to delete audio.

Recovery is safe to automate only because placement in the raw tracks is
**absolute** — each is silence-padded from the session's t0 before every append
— so the tracks are already mutually aligned and the session length is exactly
`max(file size) / BYTES_PER_SECOND`. Do not change that property without
revisiting this; per-speaker private clocks are the whole of #320.

All Whisper and LLM configuration belongs to the backend (`Admin → AI models`).
The bot only owns capture, per-speaker WAV encoding, and the volume write.

## Consent model
All members of each group have given standing consent to be recorded. There is no
per-session individual opt-in flow. When recording begins the bot announces it: in the
campaign's channel (or, for `/record start`, the channel the command was run in), else
in the voice channel's own chat. If neither post lands, it **records anyway** and tells
the GM plainly — on the recording panel and privately in Discord — to tell the table
(D171; the owner's choice over refusing to record). The announcement is always attempted
first; it is not a gate. Do not add consent gates.

## Wording

Every word Wayside Table shows (app, emails, the bot's posts, Help, error responses) follows
**`docs/design/wording/FRAMEWORK.md`** (D391): brief, literal, one name per thing,
contractions, American spelling, numerals, and Wayside Table by name, never "we". New
wording that follows it needs no separate approval from the owner.

## What NOT to do
- Do not call the Discord API from the backend — route all Discord actions through the bot
- Do not hardcode reminder timing values — read reminder_offsets_minutes from the campaign
- Do not expose Redis, PostgreSQL, or the bot's internal HTTP server on public ports
- Do not commit .env, or any audio of real people — see the one carve-out below
- Do not split a cross-component change (bot API + backend endpoint) across separate PRs

## Synthetic audio fixtures — the one committed-audio exception

**Recorded audio is never committed.** Not a session, not a clip, not a
"harmless" three seconds for debugging. That rule is unchanged and absolute:
real audio is the most sensitive data this project touches, it is covered by a
standing consent to be *recorded*, not to be published, and once it is in git
history it cannot be taken back.

The single exception, added for the transcription eval harness (**#433**):

**Invented speech, generated by TTS, under `webapp/backend/evals/fixtures/`,
committed as `.opus`.** No real voices, no real session content, no line taken
from a real transcript — every utterance is written for the fixture. Timing is
sampled from statistics with a fixed seed rather than copied from a real
session.

Three reasons it has to be committed rather than generated at test time:

1. **piper has no `--seed`.** Re-rendering the same text produces different
   audio, so a regenerated clip is not the fixture the scorers were calibrated
   against. The clip *is* the artifact; the manifest alone cannot reproduce it.
2. **The Opus encode is the test.** It is how the harness simulates Discord's
   codec, and Opus decode is bit-exact per RFC 6716, so a committed lossy file
   decodes identically everywhere — which is the property that makes a golden
   transcript meaningful.
3. **Voice models are 63 MB each.** Making them a test-time dependency would put
   190 MB of model downloads in CI for no gain.

Constraints on anything added under this exception:

- **Path-scoped.** Only under `webapp/backend/evals/fixtures/`. Audio anywhere
  else in the tree is a mistake, whatever its provenance.
- **Opus only.** `.wav`, `.mp3`, `.pcm` and `.ogg` stay ignored, so the format
  itself is a signal that a file was deliberately authored rather than captured.
- **Budget ~10 MB total.** The 30-minute scene is about that; a fixture set
  growing past it wants a rethink, not another commit.
- **The manifest is the source of truth for *content*** — text, speakers,
  registers, timing — and is reviewed as code. The clips are build output that
  happens to be committed, and a diff to them without a matching manifest change
  should be treated as suspicious.

If you are about to commit audio and cannot point at this section, the answer is
no.

## Project profile

The values the global Claude Code skills and agents read (`run-tests`, `preflight`,
`ci-log`, `dev-server`, `render-check`, `cut-release`, `security-audit`, and the
`verify`, `review-branch` and `build-slice` workflows). The procedures live in the
global set; this section holds only Wayside Table's values. The `qb-*` skills and
workflows in `.claude/` are thin wrappers over them. The recipes below are the
only copy: do not restate them elsewhere.

### Repo
- **forge:** rbrooks/Wayside-Table   # from the Forgejo remote and .forgejo/workflows/release.yml (REGISTRY rbrooks)
- **default branch:** main   # from .forgejo/workflows/ci.yml `branches: ["main"]`
- **release branches:** a feature release X.Y.0 is built on `develop/X.Y` from main, its PRs target that branch, its rcs are tagged there, and it merges to main only when released; patches are built from main and then merged into any open `develop/*`. Never merge an unreleased feature into main.   # owner decision 2026-11-28; docs/OPERATIONS.md "Where a release is built"
- **protected main:** yes   # docs/OPERATIONS.md "Cutting a Release" step 3 lands a release by PR; the protection rule itself was not read
- **required checks:** `CI / *` (every CI job)   # owner confirmed 2026-10-03 (#1042); the rule set of 2026-06-24 used the same glob
  - jobs `ci.yml` defines, for reference only: `Frontend (shard 1/2)`, `Frontend (shard 2/2)`, `Backend migration, tests, and audit` (three shards, Forgejo appends `(1)` to `(3)`; #1454), `Summarisation accuracy eval harness (stub provider)`, `Bot tests and audit`, `Quick checks (lint, version sync, feedback site, Foundry module)`, `Docker image build`, `What does this change need? (journeys, recording path)`, `Synthetic session harness (no GPU, no LLM)` (runs only when the diff touches the recording path), `End-to-end journeys (desktop)`, `End-to-end journeys (phone)`, `End-to-end journeys (keyboard)` (on a pull request: none when the diff cannot affect them, all three when it touches the journeys, their stack or a release branch, otherwise `desktop` only; all three on main, #1173)   # from .forgejo/workflows/ci.yml

### Test recipes
- **where:** local-docker   # from the former .claude/skills/qb-test/SKILL.md
- On Windows every `docker` command below runs through PowerShell (the backtick is its line continuation). Git Bash rewrites `/repo` into a Windows path.
- `<repo>` in a recipe is the repo root, or the current worktree. The recipes mount the repo root, so a worktree tests its own checkout.
- **dev-server alternative** (a machine with no Docker, such as `claude-dev`): every `local-docker` suite runs as `where: dev-server`, `sync: work-dir`. The commands are the ones below, unchanged apart from the shell:
  - `<repo>` is the work directory on `docker-test`, written as an absolute path (`/home/claude/work/...`): `~` does not expand inside the quoted `-v` argument.
  - Each command goes on one line (drop the PowerShell backticks), and paths take forward slashes (`<repo>/webapp/frontend`, `<repo>/webapp/backend/app/sheets`, `<repo>/bot`).
  - It tests committed code only (`git archive HEAD`).
  - `checks` needs no Docker: run it in the local checkout with `python3` in place of `py -3`.
- **suites:**
  - `backend` (slow: CI splits it into three shards of about 30 min each; a serial run on a busy dev host takes well over an hour): pytest over the backend against a throwaway Postgres. The default run is long: pass a selector (`tests/test_<area>*.py` or `-k <name>`) for the modules you touched, and leave the full run to the `verify` workflow or CI. Run it in the background. It deselects the synthetic-session harness (`-m "not synthetic"`, the same as CI's backend job); that is the `synthetic` suite.
    ```powershell
    docker build --target backend-dev -t qb-backend-test:local "<repo>"
    docker network create qb-test-<suffix>
    docker run -d --name qb-pg-<suffix> --network qb-test-<suffix> -e POSTGRES_USER=questboard -e POSTGRES_PASSWORD=questboard -e POSTGRES_DB=questboard_test postgres:18
    docker run --rm --network qb-test-<suffix> -v "<repo>:/repo" -w /repo/webapp/backend `
      -e SECRET_KEY=ci-dummy-secret-key-0000000000000000000000000000000000 `
      -e TEST_DATABASE_URL="postgresql+asyncpg://questboard:questboard@qb-pg-<suffix>:5432/questboard_test" `
      -e PYTHONDONTWRITEBYTECODE=1 qb-backend-test:local python -m pytest -q -p no:cacheprovider -m "not synthetic" <selector>
    ```
  - `synthetic` (slow: ~5 min): the synthetic-session harness. Four modules the `backend` suite deselects. CI's `synthetic-session` job is where they normally run; run this only when you touched the harness. Deliberately serial (#684): one command, no pytest-xdist.
    ```powershell
    docker build --target backend-dev -t qb-backend-test:local "<repo>"
    docker network create qb-test-<suffix>
    docker run -d --name qb-pg-<suffix> --network qb-test-<suffix> -e POSTGRES_USER=questboard -e POSTGRES_PASSWORD=questboard -e POSTGRES_DB=questboard_test postgres:18
    docker run --rm --network qb-test-<suffix> -v "<repo>:/repo" -w /repo/webapp/backend `
      -e SECRET_KEY=ci-dummy-secret-key-0000000000000000000000000000000000 `
      -e TEST_DATABASE_URL="postgresql+asyncpg://questboard:questboard@qb-pg-<suffix>:5432/questboard_test" `
      -e PYTHONDONTWRITEBYTECODE=1 qb-backend-test:local python -m pytest -q -p no:cacheprovider -m synthetic `
      tests/test_synthetic_session_manifest.py tests/test_synthetic_session_scorers.py `
      tests/test_synthetic_session_assembly.py tests/test_synthetic_session_guards.py
    ```
  - `lint` (ruff 0.4.4, CI-exact): CI runs both format and check, over these three paths.
    ```powershell
    docker build --target backend-dev -t qb-backend-test:local "<repo>"
    docker run --rm -v "<repo>:/repo" -w /repo qb-backend-test:local sh -c "ruff format --no-cache --check webapp/backend/ scripts/ webapp/frontend/e2e/ && ruff check --no-cache webapp/backend/ scripts/ webapp/frontend/e2e/"
    ```
  - `frontend` (about 3 min cold): eslint and vitest. `node_modules` lives in a named volume so `npm ci` runs against Linux, not the Windows tree. Only eslint **errors** fail CI; warnings do not.
    ```powershell
    docker run --rm --name qb-fe-<suffix> -v "<repo>\webapp\frontend:/app" -v "<repo>\webapp\backend\app\sheets:/backend/app/sheets:ro" -v qb-fe-modules-<suffix>:/app/node_modules -w /app node:24-alpine sh -c "npm ci --no-audit --no-fund && npm run lint && npx vitest run <selector>"
    ```
  - `build`: the frontend prod image, the only way to exercise the CSP and nginx.
    ```powershell
    docker build --target frontend-prod -t qb-frontend-prod:local "<repo>"
    ```
  - `bot` (about 10 s once built): bot pytest.
    ```powershell
    docker build --target bot-dev -t qb-bot-test:local "<repo>"
    docker run --rm -v "<repo>\bot:/bot" -w /bot qb-bot-test:local python -m pytest -q -p no:cacheprovider <selector>
    ```
  - `checks` (where: local; fast, needs Python on PATH, no Docker): version sync and changelog fragment validation.
    ```powershell
    py -3 scripts/check_version_sync.py
    py -3 scripts/changelog.py check
    ```
    If `py` is not available, run the same two scripts in the backend image with the repo root mounted (the image from the `backend` suite's first command):
    ```powershell
    docker run --rm -v "<repo>:/repo" -w /repo qb-backend-test:local sh -c "python scripts/check_version_sync.py && python scripts/changelog.py check"
    ```
  - Order for `all`: `lint`, `checks`, `build`, `bot`, `frontend`, `backend`, then `synthetic`. The original default set for "all" was lint, checks, backend, bot and frontend; `build` and `synthetic` ran only when asked.   # from the former qb-test "## all" and qb-verify defaults
- **default suites:** lint, checks, backend, bot, frontend   # what qb-verify ran before the wrappers; `build` and `synthetic` run when named
- **cleanup:** run in a separate call, by exact name, with the run's suffix; never any prune command.
  - `docker rm -f qb-pg-<suffix>`, then `docker network rm qb-test-<suffix>` (the `backend` and `synthetic` suites)
  - `docker rm -f qb-fe-<suffix>`, then `docker volume rm qb-fe-modules-<suffix>` (the `frontend` suite; keep the volume only if more runs will follow). The container is named so it can be removed: over SSH, a run whose client timed out keeps going on the host and holds the volume, and the volume then cannot be removed.
  - The `:local` images are cached on purpose and are not removed.
- **gotchas:**
  - Build the images from the Dockerfile targets (`backend-dev`, `bot-dev`) so the dependencies match this checkout. Docker's layer cache makes a rerun take seconds when the requirements have not changed. Use the `:local` tags only: the old `qb-backend-test:latest` and `qb-bot-test:latest` tags are stale (the bot one predates numpy and fails collection).
  - Mount the **repo root**, not `webapp/backend`. Otherwise `test_version_sync.py` dies at collection with a bare `IndexError: 3`, which looks like a real breakage and is not.
  - "connection refused" on the first backend run: Postgres is still starting. Wait about 5 s and rerun.
  - `SECRET_KEY` must be at least 32 characters.
  - Tests stub the local-Whisper `/health` probe and refuse to resolve unmocked hostnames (#937). A test that needs the real probe carries `@pytest.mark.real_asr_probe`; one that needs a genuinely local server carries `@pytest.mark.allow_network`.
  - Bot collection error `cannot import name 'voice_recv'`: the image was built without `requirements-git.txt`. Rebuild from the `bot-dev` target; it is not a code bug.
  - `frontend`: the sheet tests (`src/sheets/conformance.test.js`, `src/pages/sheet/*`) read the backend's `app/sheets/` by a path relative to the repository layout, which from `/app` is `/backend/app/sheets`. That is what the second `-v` is for; without it about 130 sheet tests fail in milliseconds with a missing file, and it is not a code bug.
  - `frontend` on a busy host: tests that normally take under a second time out when several suites run on the dev host at once (seen at a load average of 25 to 30). A handful of timeouts in unrelated files, each test having run for 10 s or more, is load: rerun the `frontend` suite by itself before calling it a failure.
  - `lint`: `--no-cache` because the image runs as an unprivileged user, which cannot write `.ruff_cache` into a mounted work directory on the dev host (`Permission denied`).
  - `lint`: to fix rather than report, an implementer runs the same command with `ruff format` (no `--check`). The test runner only reports.
  - The `backend`, `synthetic`, `lint` and `checks` recipes all tag the same `qb-backend-test:local` image; a parallel rebuild of the same tag is harmless.

### Preflight
- **extra checks:**
  - Changelog fragment: the diff adds `changelog.d/<slug>.<section>.md`, section one of `added`, `changed`, `deprecated`, `removed`, `fixed`, `security`, content starting `- **[area] ...**` (`[webapp]`, `[bot]`, `[docs]`, `[repo]`); `CHANGELOG.md` is unchanged unless this is a release commit. Verify: `python scripts/changelog.py check`, and look at the diff for `CHANGELOG.md`.   # from the former qb-preflight item 1, changelog.d/README.md
  - Bot contract: if `webapp/backend/app/routers/bot.py` or `bot/questboard_bot/api_client.py` changed, both changed (one cross-component commit). A removed or renamed endpoint or a changed request/response shape is matched by a `BOT_CONTRACT_VERSION` bump on BOTH sides (`webapp/backend/app/version.py` and `bot/questboard_bot/api_client.py`); purely additive changes need none. Verify: `python scripts/check_version_sync.py`, and read the diff of the two files.   # from CLAUDE.md "Bot API contract version"
  - Audio: no `.wav`, `.mp3`, `.pcm`, `.ogg`, `.opus`, `.flac`, `.m4a` or `.s16le` file anywhere in the diff, except `.opus` under `webapp/backend/evals/fixtures/` together with a matching manifest change. Verify: `git diff --name-status origin/main...HEAD`, filter by extension.   # from CLAUDE.md "Synthetic audio fixtures"
  - UI coverage: a new user-facing frontend feature has a row in `docs/design/redesign-surfaces/CATALOGUE.md`. Verify: read the diff of that file against the new feature.   # from the former qb-preflight item 6
  - `BOT_API_KEY` is never logged: no new log call, f-string or exception message in the diff includes it. Verify: grep the diff for `BOT_API_KEY`.   # from CLAUDE.md "Cross-component authentication"
  - Migrations: a new Alembic revision's `down_revision` is the current head (no second head) and its `downgrade()` is real. This restates generic item 5; verify with `alembic heads` in the backend image if it is in doubt. Note that tests use `create_all`, not Alembic, so seed rows a migration inserts are absent in tests.   # from the former qb-preflight item 5 and qb-implementer.md
  - Ruff: covered by the `lint` suite (ruff 0.4.4, format and check); no separate check.
- **generated artifacts:** none found. CI has no `--check` step over a committed generated file. The nearest is `python -m evals.synthetic_session verify` (the committed Opus clips against their manifest), which CI's synthetic-session job checks inside a harness image. It is deliberately not listed: it needs that image, so on a machine without Docker preflight would report NOT CHECKED, and `/qb-verify` needs READY.   # owner answer 2026-10-03 (#1042)
- **never:** see "What NOT to do" above, plus two rules that are written elsewhere in this file:
  - Never use Redis DB 1 or 2 directly; they belong to Celery (see "Shared infrastructure").
  - Never add a consent gate to recording start (see "Consent model").

### Release
- **version files:**   # from docs/OPERATIONS.md "Cutting a Release" and CLAUDE.md
  - `webapp/backend/app/version.py`: `APP_VERSION` (the new semantic version)
  - `bot/questboard_bot/api_client.py`: `BOT_EXPECTED_APP_VERSION` (set equal to `APP_VERSION`)
  - `docker-compose.images.yml`: the seven `image:` tags (`migrate`, `backend`, `worker`, `recordings`, `beat`, `frontend`, `bot`), set equal to `APP_VERSION`; `check_version_sync.py` enforces it   # from #1043
  - `BOT_CONTRACT_VERSION` in both files: only on a backwards-incompatible `/api/bot/*` change, then on both sides in the same commit
- **version check:** `python scripts/check_version_sync.py` (`make check-versions`); CI runs it in the "Quick checks" job   # from docs/OPERATIONS.md, ci.yml quick-checks (#1454)
- **changelog:** fragments (changelog.d, make changelog)   # from changelog.d/README.md. After `make changelog`, add a `## [X.Y.Z] — YYYY-MM-DD` header at the top of `[Unreleased]`; the preamble says whether there are migrations and whether `BOT_CONTRACT_VERSION` changed. `.forgejo/workflows/release.yml` reads `CHANGELOG.md`, not the fragments, so the changelog must land before the tag; without it the `check` job stops the release (#1674).
- **prerelease changelog:** the fragments are not gathered for an rc (no `make changelog`, no `CHANGELOG.md` heading); they stay in `changelog.d/` for the final. `release.yml` renders the rc's notes from `changelog.d/` with `python3 scripts/changelog.py render`, under a first line saying it is a prerelease for the dev server.   # from #1043, docs/OPERATIONS.md "Cutting a prerelease"
- **tag format:** vX.Y.Z (annotated: `git tag -a vX.Y.Z -m "vX.Y.Z — <milestone name>"`); a tag containing `-` is a prerelease (example in the workflow: vX.Y.Z-rc1)   # from release.yml (`v*.*.*`, `contains(ref_name, '-')`), docs/OPERATIONS.md
- **what the tag triggers:** `.forgejo/workflows/release.yml`: job `check` first (`scripts/release_check.py`: the tag is the code's version, CI passed on that commit, a final has its changelog section; nothing is published if it fails), then job `release` (creates the Forgejo release) and job `images` (builds the `backend-prod`, `frontend-prod` and `bot-prod` targets and pushes them as `quest-board-backend`, `quest-board-frontend` and `quest-board-bot` to the Forgejo container registry under `rbrooks/`, tagged with the version without the `v`)   # from release.yml. The `images` job needs the Actions secrets `REGISTRY_USER` and `REGISTRY_TOKEN`.
- **release object:** created by CI (job `release`, the forgejo-release action, prerelease flag set when the tag contains `-`, body taken from the matching `CHANGELOG.md` section for a final, and rendered from `changelog.d/` for a prerelease)   # from release.yml
- **latest tag:** per fleet rule. The workflow pushes `:latest` only for the newest final release, never for a prerelease (a tag containing `-` gets `:<version>` only) or a patch to an older version.   # from release.yml, docs/OPERATIONS.md "Running from Published Images"
- **prod deploy:** image, manual. On the production host: `make backup-now`, then `git fetch --tags && git checkout vX.Y.Z && docker compose pull && docker compose up -d` (for a risky migration, `make migrate-safe` before `up`: since #1045 it pulls the new image and runs preflight, backup and migration from it, not from the old running container). Never build from source on prod. Dev first with a prerelease, then ask: never deploy to production without the owner's say.   # owner decision 2026-10-03 (#1042, #1043); procedure in docs/OPERATIONS.md "Updating Production"
- **verify:** after a deploy, `curl -s https://<host>/api/meta` returns `{"version": "<X.Y.Z>"}`, unauthenticated (`/api/meta` in `webapp/backend/app/main.py`); or `docker compose exec -T backend python -c "import app.version as v; print(v.APP_VERSION)"` on the host. For the release itself, the Forgejo release carries the changelog body and the three images exist at `:<version>`   # from #1042 item 4, the former qb-deploy-dev skill and docs/OPERATIONS.md step 5

### Deploy
- **model:** image   # owner decision 2026-10-03 (#1043). The dev host runs prereleases (`vX.Y.Z-rcN`), not `main`. Never build from source on it.
- **compose file:** docker-compose.images.yml -> docker-compose.images.yml   # the host's `.env` sets `COMPOSE_FILE=docker-compose.yml:docker-compose.images.yml`
- Wayside Table hosts keep a git checkout and update by checking out the release tag, which carries both compose files and names that release's images (see `.claude/skills/qb-deploy-dev/SKILL.md`). There is no copy step.
- **dev path:** ~/projects/Quest-Board   # from the former qb-deploy-dev skill (user `claude` on `docker-test`)
- **compose project:** quest-board   # from `docker compose ls` on docker-test (2026-10-02); no `name:` is set in the compose files, so it is derived from the directory name. The rename (#1800) left it alone: a renamed directory starts with empty volumes
- **health:** `docker compose -p quest-board exec -T backend python -c "import urllib.request as u; print(u.urlopen('http://localhost:8000/ready').read().decode())"` prints `{"status":"ok"}`; and `docker compose -p quest-board ps` shows every service running or healthy. A second form that needs no exec: `curl -s http://localhost:18081/api/meta` on the dev host returns the version JSON   # the backend's port 8000 is not published on the dev host (only the frontend is, on 18081, and it proxies `/api`), so a `curl` from the host cannot reach `/ready`; the first form is the compose healthcheck's own probe
- **version probe:** `docker compose exec -T backend python -c "import app.version as v; print(v.APP_VERSION)"`, compared with `webapp/backend/app/version.py` at the checked-out commit   # from the former qb-deploy-dev skill
- **logs:** `docker compose logs backend --since=3m | grep -iE "error|traceback"`   # from the former qb-deploy-dev skill
- The dev host is `docker-test` (the SSH alias `ai-dev-server` was the old name of the same machine). The dev bot has no Discord token, so bot behaviour cannot be verified there. Dev has real users and nothing outbound.

### Review
- **extra dimensions:**   # verbatim from the former .claude/workflows/qb-review.js
  - `contract` — the bot↔backend API contract: routers/bot.py vs api_client.py drift, BOT_CONTRACT_VERSION bumps, notify event shapes, Alembic migration correctness (downgrade, heads, seed data missing under create_all), and Celery task idempotency.
  - `frontend` — React correctness (effects, keys, stale state), WCAG 2.2 AA (names, focus, contrast, target size), D20 (no explanatory callouts on frequent pages), plurals and empty states, and phone layout overflow. Skip this dimension (return []) if the diff has no frontend.

### Security
- **auth dependencies:** in `webapp/backend/app/auth/dependencies.py`: `get_current_user`, `require_campaign_member`, `require_gm`, `require_owner`, `require_owner_or_admin`, `require_membership_manager`, `require_admin`, and `require_bot_auth` (the `X-Bot-Key` check for `/api/bot/*`). The bot validates the key with `secrets.compare_digest`.   # from webapp/backend/app/auth/dependencies.py and CLAUDE.md "Cross-component authentication"
- **sanitisers:** `webapp/backend/app/reference/sanitize.py` (nh3, an allowlist HTML cleaner): `sanitize_markdown`, `sanitize_summary`, `clean_html`   # from webapp/backend/app/reference/sanitize.py, requirements.txt
- **invariants:**   # from CLAUDE.md and the former qb-review.js `security` dimension
  - Authorisation on every new route is deliberate: GM vs player vs public.
  - Data never reaches the wrong campaign or user.
  - Backend and bot both authenticate with `X-Bot-Key: <BOT_API_KEY>`; the value is never logged and is rotated independently of other secrets.
  - Secrets never appear in logs or the diff; `.env` is never committed.
  - File upload handling is safe, and any configurable URL fetched server-side (SSRF) is validated.
  - Audio and transcript privacy: nothing reaches Discord before a GM approves the session summary (D96); the backend never calls the Discord API (all Discord actions go through the bot).
  - No stack traces in HTTP responses; every error response is `{"detail": "Human-readable message"}`; 4xx for client errors, 5xx for server errors.
  - Redis DB 1 and 2 belong to Celery and are never used directly; Redis, PostgreSQL and the bot's internal HTTP server are never exposed on public ports.
  - Recorded audio is never committed; the one exception is synthetic TTS `.opus` under `webapp/backend/evals/fixtures/`.
  - The bot's startup sweep and crash recovery never look inside `{audio_temp}/tests/`.
- **dependency audit:**   # from .forgejo/workflows/ci.yml and dependency-audit.yml (the daily sweep)
  - Frontend, merge gate (production deps, high and critical, allowlisted): from `webapp/frontend`, `npm audit --omit=dev --json > audit.json || true` then `node scripts/audit-allowlist.mjs`
  - Frontend, daily sweep (allowlist in `scripts/npm-audit-allowlist.json`): from `webapp/frontend`, `node ../../scripts/check_npm_audit.mjs --omit=dev` and `node ../../scripts/check_npm_audit.mjs`
  - Backend: from `webapp/backend`, `pip install pip-audit==2.10.0`, then `pip-audit -r requirements.txt` and `pip-audit -r requirements-dev.txt` (advisory in CI, blocking in the daily sweep)
  - Bot: from `bot`, `pip install pip-audit==2.10.0`, then `pip-audit -r requirements.txt`

### UI
- **base URL:** http://localhost:8099 (the seeded journeys stack, started with `make journeys-up`; the Vite dev server is not used, it orders CSS differently from a production build). Only this stack: the dev URL needs a real login and has real users' data.   # owner answer 2026-10-03 (#1042); from the former qb-render skill, scripts/journeys.sh
- **auth for screenshots:** the seeded identities in `webapp/frontend/e2e/identities.json` through the `signInAs` fixture in `webapp/frontend/e2e/fixtures.js` (a fake OIDC issuer on the stack's own network, so a browser must run on that network; see `webapp/frontend/e2e/README.md`). Prototype lane pages need none.   # from the former qb-render skill
- **themes:** light, dark   # prototype pages take `?theme=light`; table mode is dark in both themes on purpose
- **serve:** `make journeys-up` (seeded stack on http://localhost:8099, Mailpit on http://localhost:8096); tear it down with `make journeys-down` only if you brought it up. Prototype lane pages are static HTML under `tools/feedback-site/static/prototype/`, no build step.   # from the Makefile and the former qb-render skill
- **viewports:** 390x844 (phone), 1280x800 (desktop, the e2e `desktop` project in `webapp/frontend/e2e/playwright.config.js`), 820x1180 (tablet portrait, render checks only, not a CI project); prototype lane pages are shot at 1700 px wide in a tall window   # from the former qb-render skill and playwright.config.js; tablet added by owner answer 2026-10-03 (#1042)
- **playwright image:** the official Playwright image for the version of `@playwright/test` pinned in `webapp/frontend/package.json` (tag `v<version>-noble`, named once, in the `Dockerfile`'s `e2e-playwright` stage; the CI `journeys` job reads it from there, and `check_version_sync.py` fails when the two differ)   # from ci.yml, package.json
- **key pages:**
  - the prototype lane pages under `tools/feedback-site/static/prototype/` (`lane1.html` to `lane9.html` and their lettered variants, `look.html`, `icons.html`), rendered one section at a time with `?only=<section>`   # from the former qb-render skill and the directory listing
  - the design-system route `/design` (the components a new page should reuse)   # from .claude/agents/qb-frontend.md
  - the built-app routes, from `webapp/frontend/src/App.jsx` (the seeded journeys stack defines no stable ids, so `:id` and `:entryId` are the seeded campaign's and its entries; read them from the stack):   # owner answer 2026-10-03 (#1042)
    - Home: `/` signed out, `/dashboard` signed in
    - a campaign home: `/campaigns/:id`
    - a session page: `/sessions/:id`
    - the table: `/sessions/:id/table`
    - a wiki article: `/campaigns/:id/wiki/:entryId`
    - a character sheet: `/campaigns/:id/wiki/:entryId/sheet`
