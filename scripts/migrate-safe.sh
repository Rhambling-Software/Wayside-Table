#!/usr/bin/env sh
# `make migrate-safe` (#1045): preflight, back up, migrate, from the NEW release.
#
# The old target ran its three steps with `docker compose exec backend ...`,
# which is the container that is running *now*, so on an upgrade it checked and
# migrated with the old release's code. This runs them from the release you are
# about to start, and touches no running service:
#
#   1. fetch the new image: `docker compose pull` on an image host (the
#      migrate service has no `build:`), `docker compose build` on a source
#      build. Asked of compose itself, not guessed from which files exist.
#   2. `db_preflight` and `backup_now` in a throwaway `backend` container: the
#      same user (appuser) and the same ./backups mount as `make backup-now`,
#      so the dump lands where that one writes.
#   3. `alembic upgrade head`, then the add-on's own migrations, in a throwaway
#      `migrate` container, the service that carries the migrate credentials. Its own command also prepares
#      ./backups (it runs as root for that, #414), so that is run as it stands.
#
# `--no-deps` keeps `run` from touching db or redis; the database must be up.
# Stops at the first failure and says which step it was.
#
# Run from the repository root. COMPOSE_FILE / COMPOSE_PROJECT_NAME and .env
# are read by compose as usual. Sourcing this file with MIGRATE_SAFE_SOURCE=1
# defines the functions without running anything (the tests do that).

set -eu

COMPOSE="${COMPOSE:-docker compose}"

# Reads `docker compose config` output on stdin; succeeds when the `migrate`
# service has a `build:` section, i.e. this host builds from source.
migrate_has_build() {
    awk '
        /^services:/ { in_services = 1; next }
        /^[^ #]/ { in_services = 0 }
        in_services && /^  [A-Za-z0-9_.-]+:/ { in_migrate = ($1 == "migrate:"); next }
        in_services && in_migrate && /^    build:/ { found = 1 }
        END { exit(found ? 0 : 1) }
    '
}

step() {
    printf '\n==> %s\n' "$1"
}

fail() {
    printf '\nmigrate-safe stopped: %s\nNothing after this step ran. The running services were not touched.\n' "$1" >&2
    exit 1
}

run_step() {
    description="$1"
    shift
    step "$description"
    "$@" || fail "$description failed"
}

main() {
    config=$($COMPOSE config) || fail "docker compose config failed (is .env in place and COMPOSE_FILE right?)"

    if printf '%s\n' "$config" | migrate_has_build; then
        run_step "Building the new release (source build)" $COMPOSE build migrate backend
    else
        run_step "Pulling the new release (published images)" $COMPOSE pull migrate backend
    fi

    run_step "1/3 Database preflight (new release)" \
        $COMPOSE run --rm --no-deps -T backend python -m app.cli db_preflight
    run_step "2/3 Backup (new release, to ./backups)" \
        $COMPOSE run --rm --no-deps -T backend python -m app.cli backup_now
    run_step "3/3 Migrations (new release)" \
        $COMPOSE run --rm --no-deps -T migrate

    printf '\nmigrate-safe done. Start the new release with: docker compose up -d\n'
}

if [ "${MIGRATE_SAFE_SOURCE:-}" != "1" ]; then
    main "$@"
fi
