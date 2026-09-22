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
#   KEEP_STACK=1   leave the stack up afterwards (to poke at http://localhost:8099
#                  in a real browser, or read the fake bot's log on :8098)
#   NO_BUILD=1     skip `--build`, for a fast loop when only specs changed
#   PLAYWRIGHT_WORKERS=N   see the note in e2e/playwright.config.js first
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"

PROJECT=${COMPOSE_PROJECT_NAME:-questboard-e2e}
COMPOSE="docker compose -p $PROJECT --env-file .env.e2e -f docker-compose.yml -f docker-compose.e2e.yml"

say() { printf '\n\033[1m== %s\033[0m\n' "$*"; }

check_bind_mounts() {
    # The stack bind-mounts four things out of this checkout: the fakes and the
    # seed into three containers, and webapp/frontend into the Playwright one.
    # Every one is resolved by the *Docker daemon*, not by this shell — so on a
    # runner that executes the job inside a container holding the host's docker
    # socket, those paths name directories the daemon cannot see, and Docker
    # silently creates them **empty** rather than failing. The symptom is then
    # "can't open /e2e/fakes/oidc_issuer.py" from a service whose configuration
    # looks perfectly correct.
    #
    # This repository already knows that shape of problem: the
    # `synthetic-session` job in .forgejo/workflows/ci.yml copies the checkout
    # into a throwaway image precisely because "docker-in-docker cannot map a
    # workspace bind mount reliably".
    #
    # Probed through Compose rather than `docker run -v`, because Compose is
    # what resolves these paths for real — and because a `-v host:container`
    # argument is exactly the shape Git Bash rewrites on Windows, so a bare
    # `docker run` here would report a mount failure that does not exist.
    say "checking bind mounts reach this checkout"
    if $COMPOSE run --rm --no-deps oidc sh -c 'test -f /e2e/identities.json'; then
        return 0
    fi
    cat >&2 <<EOF

The Docker daemon cannot see this checkout.

  $ROOT/webapp/frontend/e2e
  mounted at /e2e, did not contain identities.json.

Four services in docker-compose.e2e.yml bind-mount from here, so nothing will
work. This happens when the daemon runs somewhere this tree does not exist — a
CI runner executing the job inside a container with the host's docker socket, a
remote DOCKER_HOST, or a Windows drive not shared with Docker Desktop.

Fixes, in order of preference:
  * run the harness where the daemon can see the tree (a runner with a host
    workspace, or Docker Desktop with this drive shared);
  * or copy the checkout somewhere the daemon can see and run it from there.

EOF
    exit 1
}

cleanup() {
    status=$?
    if [ "${KEEP_STACK:-}" = "1" ]; then
        say "KEEP_STACK=1 — the stack is still up (frontend on http://localhost:8099)"
    else
        say "tearing the stack down"
        $COMPOSE down -v --remove-orphans >/dev/null 2>&1 || true
    fi
    exit $status
}

# "From nothing" means the database, redis and the media volume. The
# `qb_e2e_modules` volume survives, because Compose does not touch volumes that
# only a profiled service uses and `playwright` is in the `tools` profile — which
# is the behaviour worth having: `run-suite.sh` reinstalls when the lockfile
# moves, so the cache is free and correct. `docker volume rm
# questboard-e2e_qb_e2e_modules` if you want it gone.
say "starting from nothing"
$COMPOSE down -v --remove-orphans >/dev/null 2>&1 || true
trap cleanup EXIT INT TERM

say "building and starting the stack"
if [ "${NO_BUILD:-}" = "1" ]; then
    $COMPOSE up -d
else
    $COMPOSE up -d --build
fi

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
$COMPOSE run --rm playwright sh e2e/run-suite.sh "$@"
