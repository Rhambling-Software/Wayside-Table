#!/bin/sh
# The command the `playwright` service runs (docker-compose.e2e.yml).
#
# It exists so the container's entry point is a file somebody can read rather
# than a shell one-liner in YAML, and so the dependency install is conditional:
# `npm ci` takes about a minute and the node_modules volume survives between
# runs, so it is only worth paying when the lockfile has actually moved.
#
# Anything after the script name is passed through to Playwright, so
#   docker compose ... run --rm playwright sh e2e/run-suite.sh --project=phone
# does what it looks like. (Relative path on purpose: Git Bash on Windows turns
# a leading-slash argument into a host path before Docker sees it.)
set -eu

LOCK=/app/package-lock.json
STAMP=/app/node_modules/.qb-e2e-lockfile

want=$(sha256sum "$LOCK" | cut -d' ' -f1)
have=$(cat "$STAMP" 2>/dev/null || echo "none")

if [ "$want" != "$have" ]; then
    echo "[run-suite] package-lock.json changed (or node_modules is empty) — npm ci"
    npm ci --no-audit --no-fund
    printf '%s' "$want" >"$STAMP"
else
    echo "[run-suite] node_modules matches package-lock.json — skipping npm ci"
fi

exec npx playwright test --config /app/e2e/playwright.config.js "$@"
