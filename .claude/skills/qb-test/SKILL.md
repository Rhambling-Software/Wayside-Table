---
name: qb-test
description: >-
  Run Quest Board's CI suites locally in Docker: backend pytest, ruff lint and
  format, frontend eslint and vitest, frontend prod build, bot tests, and
  changelog/version checks. Use before pushing, when asked to run or verify
  tests, or to reproduce a red CI job. Takes an optional suite:
  backend|frontend|bot|lint|build|checks|all, plus optional pytest/vitest
  selectors.
argument-hint: "[backend|frontend|bot|lint|build|checks|all] [test selector]"
context: fork
agent: qb-test-runner
---

# Quest Board local CI recipes

Requested: `$ARGUMENTS` (empty means `all`).

Repo root: `C:\Users\Ryan Brooks\coding\Quest-Board`, or the worktree you are
in; the recipes write it as `<repo>`. **Use the PowerShell tool for every
`docker` command.** Git Bash rewrites `/repo` into a Windows path.

Pick a short unique suffix `<s>` for this run (for example your agent label, or
`tr`) so parallel runs don't collide on container and volume names. Remove what
you created, by name, in a **separate** call. Never `docker container prune`.

## Images (cached, cheap to rebuild)

Build from the Dockerfile targets so the dependencies always match this
checkout. Docker's layer cache makes a rerun take seconds when the
requirements haven't changed:

```powershell
docker build --target backend-dev -t qb-backend-test:local "<repo>"
docker build --target bot-dev     -t qb-bot-test:local     "<repo>"
```

Don't use the old `qb-backend-test:latest` / `qb-bot-test:latest` tags. The
bot one predates numpy and fails collection.

## backend (pytest: the default run takes about 9 min and ~5,800 tests, so pass a selector unless asked for everything)

Run this in the background. Prefer a selector (`tests/test_<area>*.py` or
`-k <name>`) for the modules you touched, and leave the full run to
`/qb-verify` or CI.

```powershell
docker network create qb-test-<s>
docker run -d --name qb-pg-<s> --network qb-test-<s> -e POSTGRES_USER=questboard -e POSTGRES_PASSWORD=questboard -e POSTGRES_DB=questboard_test postgres:16
docker run --rm --network qb-test-<s> -v "<repo>:/repo" -w /repo/webapp/backend `
  -e SECRET_KEY=ci-dummy-secret-key-0000000000000000000000000000000000 `
  -e TEST_DATABASE_URL="postgresql+asyncpg://questboard:questboard@qb-pg-<s>:5432/questboard_test" `
  -e PYTHONDONTWRITEBYTECODE=1 qb-backend-test:local python -m pytest -q -p no:cacheprovider -m "not synthetic" <selector>
```

- Mount the **repo root**, not `webapp/backend`. Otherwise `test_version_sync.py`
  dies at collection with a bare `IndexError: 3`, which looks like a real
  breakage and isn't.
- If the first run sees "connection refused", Postgres is still starting.
  Wait about 5 s and rerun.
- `SECRET_KEY` must be at least 32 characters.
- Clean up: `docker rm -f qb-pg-<s>`, then `docker network rm qb-test-<s>`.
- The default run deselects the synthetic-session harness (`-m "not synthetic"`, same as CI's backend job); see `## synthetic` below.
- Tests stub the local-Whisper `/health` probe and refuse to resolve unmocked hostnames (#937). A test that needs the real probe carries `@pytest.mark.real_asr_probe`; one that needs a genuinely local server carries `@pytest.mark.allow_network`.

## synthetic (the synthetic-session harness, about 5 min)

These four modules are deselected from the default backend run. CI's `synthetic-session` job is where they normally run; run them locally only when you touched the harness. They are deliberately serial (#684): one command, no pytest-xdist.

```powershell
docker run --rm --network qb-test-<s> -v "<repo>:/repo" -w /repo/webapp/backend `
  -e SECRET_KEY=ci-dummy-secret-key-0000000000000000000000000000000000 `
  -e TEST_DATABASE_URL="postgresql+asyncpg://questboard:questboard@qb-pg-<s>:5432/questboard_test" `
  -e PYTHONDONTWRITEBYTECODE=1 qb-backend-test:local python -m pytest -q -p no:cacheprovider -m synthetic `
  tests/test_synthetic_session_manifest.py tests/test_synthetic_session_scorers.py `
  tests/test_synthetic_session_assembly.py tests/test_synthetic_session_guards.py
```

## lint (ruff 0.4.4, CI-exact)

CI runs **both** format and check, over these three paths:

```powershell
docker run --rm -v "<repo>:/repo" -w /repo qb-backend-test:local sh -c "ruff format --check webapp/backend/ scripts/ webapp/frontend/e2e/ && ruff check webapp/backend/ scripts/ webapp/frontend/e2e/"
```

If a delegate asked for a fix rather than a report, it can run the same command
with `ruff format` (no `--check`). The test runner only reports.

## frontend (eslint and vitest, about 3 min cold)

`node_modules` lives in a named volume so `npm ci` runs against Linux, not the
Windows tree:

```powershell
docker run --rm -v "<repo>\webapp\frontend:/app" -v qb-fe-modules-<s>:/app/node_modules -w /app node:24-alpine sh -c "npm ci --no-audit --no-fund && npm run lint && npx vitest run <selector>"
```

Only eslint **errors** fail CI; warnings don't. Clean up with
`docker volume rm qb-fe-modules-<s>`, or keep the volume if more runs will
follow.

## build (frontend prod image, the only way to exercise the CSP and nginx)

```powershell
docker build --target frontend-prod -t qb-frontend-prod:local "<repo>"
```

## bot (about 10 s once built)

```powershell
docker run --rm -v "<repo>\bot:/bot" -w /bot qb-bot-test:local python -m pytest -q -p no:cacheprovider <selector>
```

A collection error of the form `cannot import name 'voice_recv'` means the
image was built without `requirements-git.txt`. Rebuild from the `bot-dev`
target; it isn't a code bug.

## checks (fast, no Docker needed if Python is on PATH)

```powershell
py -3 scripts/check_version_sync.py
py -3 scripts/changelog.py check
```

If `py` isn't available, run them in `qb-backend-test:local` with the repo
root mounted.

## all

Run lint, checks, backend, bot and frontend. Lint and checks go first because
they're cheapest. Keep going after a failure so the report covers every suite.
