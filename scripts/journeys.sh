#!/usr/bin/env sh
# Run the end-to-end journeys suite (#726) — the whole thing, one command.
#
#   make journeys                       every journey, all three projects
#   make journeys ARGS="--project=phone"
#   scripts/journeys.sh --grep "J0"     the same, without make
#
# This is what CI's `journeys` job runs, unchanged, which is the point: a red
# job is reproduced locally by typing the same words.
#
# It brings the stack up from scratch every time. A journeys suite that shares a
# database with the last run is a suite whose failures depend on what you did
# yesterday; `down -v` first is a few seconds against a class of flake that is
# very expensive to diagnose.
#
# Environment:
#   QB_E2E_DEV=1   add docker-compose.e2e.dev.yml, which bind-mounts the specs,
#                  the fakes and the seed off this checkout so editing one does
#                  not need a rebuild. Local only — CI must never set it, and
#                  the default is deliberately the thing CI runs.
#   KEEP_STACK=1   leave the stack up afterwards (to poke at http://localhost:8099
#                  in a real browser, or read the fake bot's log on :8098)
#   NO_BUILD=1     skip `--build`, for a fast loop when only specs changed
#   QB_E2E_NO_PORTS=1  add docker-compose.e2e.ci.yml, which publishes nothing to
#                  the host. What CI sets, so two runs can share a runner: every
#                  published port in the e2e overlay is there for a person to
#                  look at and the suite reaches the stack by service name, so
#                  on a runner they only stop a second stack from starting.
#                  Leave it unset locally — the ports are the whole point of
#                  KEEP_STACK.
#   QB_E2E_RM_IMAGES=1  remove the images this run built when the stack comes
#                  down. What CI sets: there the project name carries the run
#                  id, so every run builds a set of images under names no later
#                  run will ever use again, and nothing else removes them. They
#                  filled the runners' disks (about ten images a project, the
#                  Playwright one near 4 GB). Leave it unset locally, where the
#                  project name is fixed and the next run reuses them.
#   PLAYWRIGHT_WORKERS=N   see the note in e2e/playwright.config.js first
#   QB_E2E_STRICT_A11Y=1   ignore the accessibility baseline (a11y-baseline.js)
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"

PROJECT=${COMPOSE_PROJECT_NAME:-questboard-e2e}
COMPOSE="docker compose -p $PROJECT --env-file .env.e2e -f docker-compose.yml -f docker-compose.e2e.yml"
if [ "${QB_E2E_DEV:-}" = "1" ]; then
    COMPOSE="$COMPOSE -f docker-compose.e2e.dev.yml"
fi
# Last, so it resets the ports whatever the overlays before it published.
if [ "${QB_E2E_NO_PORTS:-}" = "1" ]; then
    COMPOSE="$COMPOSE -f docker-compose.e2e.ci.yml"
fi

# Named rather than `--rm`, because the traces, videos and the HTML report are
# inside it and have to be copied out after it stops. See run_suite below.
RUNNER="${PROJECT}-playwright-run"

# How the stack is taken down. `--profile tools` so that `seed` and
# `playwright`, which are behind that profile, are part of what `--rmi` removes;
# `local` removes only images named after this project, never one that was
# pulled.
DOWN="down -v --remove-orphans"
if [ "${QB_E2E_RM_IMAGES:-}" = "1" ]; then
    DOWN="--profile tools $DOWN --rmi local"
fi
ARTEFACTS="$ROOT/webapp/frontend/e2e"

say() { printf '\n\033[1m== %s\033[0m\n' "$*"; }

check_bind_mounts() {
    # Since the stack was made bind-mount-free this is a smoke test rather than
    # the safeguard it used to be — the safeguard is that nothing mounts the
    # host at all (docker-compose.e2e.yml, note 5). It is kept because it costs
    # one container and it is the first thing that would fail if somebody put a
    # mount back, or if QB_E2E_DEV=1 is set on a machine whose daemon cannot see
    # the checkout, which is exactly when the dev overlay misleads.
    say "checking the fakes can read their own code"
    if $COMPOSE run --rm --no-deps oidc sh -c 'test -f /e2e/identities.json'; then
        return 0
    fi
    cat >&2 <<EOF

/e2e is empty in the fakes' container.

Without QB_E2E_DEV that means the image was built wrong — check the `e2e-fakes`
stage in the Dockerfile, and that .dockerignore still lets
webapp/frontend/e2e into the build context.

With QB_E2E_DEV=1 it means the Docker daemon cannot see

  $ROOT/webapp/frontend/e2e

which is the case on a CI runner that executes the job inside a container with
the host's docker socket, behind a remote DOCKER_HOST, or on a Windows drive not
shared with Docker Desktop. Unset QB_E2E_DEV and run what CI runs.

EOF
    exit 1
}

collect_artefacts() {
    # `docker cp` streams a tar from the daemon to this client, so it works
    # wherever the daemon is — no shared filesystem, which is the whole reason
    # the stack does not bind-mount. That is what lets CI's upload-artifact step
    # find the traces in its own workspace.
    #
    # Only the source needs care on Windows: `$RUNNER:/app/...` starts with the
    # container name, so Git Bash leaves it alone, and the destination is an
    # absolute MSYS path it converts correctly.
    [ -n "$(docker ps -aq --filter "name=^${RUNNER}$")" ] || return 0
    docker cp "$RUNNER:/app/e2e/test-results" "$ARTEFACTS/" >/dev/null 2>&1 || true
    docker cp "$RUNNER:/app/e2e/playwright-report" "$ARTEFACTS/" >/dev/null 2>&1 || true
    docker rm -f "$RUNNER" >/dev/null 2>&1 || true
}

cleanup() {
    status=$?
    collect_artefacts
    if [ "${KEEP_STACK:-}" = "1" ]; then
        say "KEEP_STACK=1 — the stack is still up (frontend on http://localhost:8099)"
    else
        say "tearing the stack down"
        # shellcheck disable=SC2086  # $DOWN is words on purpose
        $COMPOSE $DOWN >/dev/null 2>&1 || true
    fi
    exit $status
}

say "starting from nothing"
$COMPOSE down -v --remove-orphans >/dev/null 2>&1 || true
docker rm -f "$RUNNER" >/dev/null 2>&1 || true
rm -rf "$ARTEFACTS/test-results" "$ARTEFACTS/playwright-report"
trap cleanup EXIT INT TERM

# Built as its own step, with the `tools` profile enabled, because `up --build`
# only builds what it is about to start — and the two services that matter most
# here, `seed` and `playwright`, are behind that profile and started later by
# `run`. Without this they silently keep whatever image a previous run left
# behind, which is how "python: can't open file '/e2e/seed/seed.py'" happens
# five minutes after the file was copied into the image.
if [ "${NO_BUILD:-}" != "1" ]; then
    say "building the images"
    $COMPOSE --profile tools build
fi

say "starting the stack"
$COMPOSE up -d

check_bind_mounts

# No `--wait` on the `up` above, deliberately: `migrate` is a one-shot that
# exits 0, which `--wait` reads as a service that stopped. The waiting is done
# by `depends_on: condition: service_healthy` on the two services below, which
# is both more precise and the thing that has to be right anyway.
say "seeding the fiction"
$COMPOSE run --rm seed

say "running the journeys"
# `e2e/run-suite.sh`, not `/app/e2e/run-suite.sh`: Git Bash rewrites an argument
# beginning with a slash into a Windows path before Docker ever sees it.
#
# Not `--rm`: the EXIT trap copies the artefacts out of the stopped container
# and removes it afterwards, on the failing path as much as the passing one.
$COMPOSE run --name "$RUNNER" playwright sh e2e/run-suite.sh "$@"
