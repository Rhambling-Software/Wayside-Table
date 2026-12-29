#!/usr/bin/env sh
# `make pg-upgrade` (#1245): move an install's database from PostgreSQL 16 to 18.
#
# A dump and restore into a NEW volume, not pg_upgrade. The old cluster may have
# been built by the glibc Debian image or the musl alpine one, and pg_upgrade
# carries the on-disk indexes across as they are, so a change of C library can
# leave text indexes silently out of order. A restore rebuilds every index on
# the new server.
#
# The 18 image keeps its data in /var/lib/postgresql/18/docker, so the compose
# file mounts a new volume, `postgres18_data`, at /var/lib/postgresql. The old
# `postgres_data` volume is only ever opened by a throwaway 16 container to dump
# from, and is never deleted by this script; it is the rollback.
#
#   1. refuse unless the old volume holds a PostgreSQL 16 cluster and the new
#      one holds none (FORCE=1 allows a populated new volume)
#   2. `backup_now` from the running stack, if it is up
#   3. stop the app services and the old db
#   4. open the old volume with a throwaway postgres:16-alpine; dump with ITS
#      pg_dump into ./backups (the archive), and count every table
#   5. start `db` on the new volume (--no-deps: that is how it gets past
#      pg-upgrade-guard); init.sh creates the roles
#   6. pg_restore (18), vacuumdb --analyze-only
#   7. count again, compare table by table, compare the alembic revision
#
# It leaves `db` running on 18 and the app stopped. Start the app with
# `docker compose up -d`; the guard now passes.
#
# If it fails after the 18 volume was created or found empty by this run, the
# volume is removed again, so the guard keeps stopping the stack and a re-run
# starts clean. Under FORCE=1 the new volume is never removed.
#
# Run from the repository root, from the NEW release's checkout. COMPOSE_FILE,
# COMPOSE_PROJECT_NAME and .env are read by compose as usual.
#   OLD_VOLUME / NEW_VOLUME  override the volume names
#                            (default <project>_postgres_data / <project>_postgres18_data);
#                            NEW_VOLUME must be the volume compose mounts on db
#   BACKUP_DIR               where the pre-upgrade dump goes (default ./backups)
#   OLD_IMAGE                the image that opens the old cluster (default postgres:16-alpine)
#   FORCE=1                  proceed even though the new volume already holds a
#                            cluster; the restore then REPLACES the database in it
#
# Sourcing this file with PG_UPGRADE_SOURCE=1 defines the functions without
# running anything (the tests do that).

set -eu

COMPOSE="${COMPOSE:-docker compose}"
OLD_IMAGE="${OLD_IMAGE:-postgres:16-alpine}"
BACKUP_DIR="${BACKUP_DIR:-$(pwd)/backups}"
FORCE="${FORCE:-0}"
OLD_CONTAINER=""
OLD_VOLUME=""
NEW_VOLUME=""
NEW_VOLUME_IS_OURS=0
NEW_DB_STARTED=0
APP_STOPPED=0
DONE=0

step() {
    printf '\n==> %s\n' "$1"
}

fail() {
    printf '\npg-upgrade stopped: %s\n' "$1" >&2
    exit 1
}

# Value of a key under the `db:` service's `environment:` in `docker compose
# config` output (stdin). Prints nothing when it is absent.
db_env() {
    awk -v key="$1" '
        /^services:/ { in_services = 1; next }
        /^[^ #]/ { in_services = 0 }
        in_services && /^  [A-Za-z0-9_.-]+:/ { in_db = ($1 == "db:"); in_env = 0; next }
        in_db && /^    environment:/ { in_env = 1; next }
        in_db && /^    [A-Za-z]/ { in_env = 0 }
        in_db && in_env && $1 == key ":" {
            sub(/^[^:]*:[ ]*/, ""); gsub(/^"|"$/, ""); print; exit
        }
    '
}

# The project name from `docker compose config` output (stdin).
project_name() {
    awk '/^name:/ { print $2; exit }'
}

# Count every table in the public schema, exactly: "table<TAB>rows", sorted.
COUNT_SQL="select table_name || E'\t' || (xpath('/row/c/text()', query_to_xml(format('select count(*) as c from %I.%I', table_schema, table_name), false, true, '')))[1]::text from information_schema.tables where table_schema = 'public' and table_type = 'BASE TABLE' order by table_name::text collate \"C\""

cleanup() {
    status=$?
    trap - EXIT INT TERM
    if [ -n "$OLD_CONTAINER" ]; then
        docker stop -t 60 "$OLD_CONTAINER" >/dev/null 2>&1 || true
        docker rm "$OLD_CONTAINER" >/dev/null 2>&1 || true
    fi
    if [ "$status" != "0" ] && [ "$DONE" != "1" ]; then
        # Only the 18 db this run started is removed. Before step 5 the db
        # container is still the old release's 16 one, and is left alone.
        if [ "$NEW_DB_STARTED" = "1" ]; then
            $COMPOSE rm -sf db pg-upgrade-guard >/dev/null 2>&1 || true
        fi
        if [ "$NEW_VOLUME_IS_OURS" = "1" ]; then
            printf '\nUndoing this run: removing the new volume %s, which was empty when the run began.\n' "$NEW_VOLUME" >&2
            docker volume rm "$NEW_VOLUME" >/dev/null 2>&1 || true
        fi
        printf 'The old volume %s was not touched.\n' "$OLD_VOLUME" >&2
        if [ "$APP_STOPPED" = "1" ]; then
            printf 'The app is stopped. To run the old release again: git checkout <previous tag> && %s up -d\n' "$COMPOSE" >&2
        fi
    fi
    exit "$status"
}

# Prints the first line of a file inside a volume, nothing when absent.
# $1 volume, $2 path under it.
volume_cat() {
    docker run --rm -v "$1:/v:ro" --entrypoint sh "$OLD_IMAGE" -c "cat /v/$2 2>/dev/null | head -n 1" 2>/dev/null || true
}

# Succeeds when the volume holds a PostgreSQL 18 cluster (*/docker/PG_VERSION).
new_volume_has_cluster() {
    found=$(docker run --rm -v "$1:/v:ro" --entrypoint sh "$OLD_IMAGE" -c 'ls /v/*/docker/PG_VERSION 2>/dev/null' 2>/dev/null || true)
    [ -n "$found" ]
}

# $1 = "old" runs in the throwaway 16 container, "new" in compose's db.
sql() {
    if [ "$1" = "old" ]; then
        docker exec "$OLD_CONTAINER" psql -U "$PGUSER_" -d "$PGDB_" -At -c "$2"
    else
        $COMPOSE exec -T db psql -U "$PGUSER_" -d "$PGDB_" -At -c "$2"
    fi
}

main() {
    trap cleanup EXIT INT TERM

    config=$($COMPOSE config) || fail "docker compose config failed (is .env in place and COMPOSE_FILE right?)"
    project=$(printf '%s\n' "$config" | project_name)
    [ -n "$project" ] || fail "could not read the compose project name"
    PGUSER_=$(printf '%s\n' "$config" | db_env POSTGRES_USER)
    PGDB_=$(printf '%s\n' "$config" | db_env POSTGRES_DB)
    [ -n "$PGUSER_" ] && [ -n "$PGDB_" ] || fail "could not read POSTGRES_USER / POSTGRES_DB for the db service (is .env in place?)"
    OLD_VOLUME="${OLD_VOLUME:-${project}_postgres_data}"
    NEW_VOLUME="${NEW_VOLUME:-${project}_postgres18_data}"
    [ "$OLD_VOLUME" != "$NEW_VOLUME" ] || fail "OLD_VOLUME and NEW_VOLUME are both $OLD_VOLUME; they must be different volumes"

    step "1/7 Checking the volumes ($OLD_VOLUME -> $NEW_VOLUME)"
    docker volume inspect "$OLD_VOLUME" >/dev/null 2>&1 \
        || fail "the old volume $OLD_VOLUME does not exist. Nothing to upgrade: on a fresh install just run 'docker compose up -d'."
    old_version=$(volume_cat "$OLD_VOLUME" PG_VERSION)
    [ -n "$old_version" ] \
        || fail "the old volume $OLD_VOLUME has no PG_VERSION at its top level. If it is empty, this is a fresh install: just run 'docker compose up -d'. If your .env sets PGDATA to a subdirectory, this script does not handle that layout: see OPERATIONS.md, 'Upgrading PostgreSQL 16 to 18'."
    [ "$old_version" = "16" ] \
        || fail "the old volume holds PostgreSQL $old_version, not 16. This script upgrades 16 to 18 only."
    if docker volume inspect "$NEW_VOLUME" >/dev/null 2>&1 && [ -n "$(volume_cat "$NEW_VOLUME" PG_VERSION)" ]; then
        fail "the new volume $NEW_VOLUME holds a cluster at its top level, the old layout: it looks like the old volume, not the PostgreSQL 18 one"
    fi
    new_state=empty
    if docker volume inspect "$NEW_VOLUME" >/dev/null 2>&1 && new_volume_has_cluster "$NEW_VOLUME"; then
        [ "$FORCE" = "1" ] \
            || fail "the new volume $NEW_VOLUME already holds a PostgreSQL cluster, so this install looks upgraded already. Re-run with FORCE=1 to restore into it anyway (that REPLACES the database in it)."
        echo "FORCE=1: restoring into the populated $NEW_VOLUME; its database will be replaced."
        new_state=populated
    else
        NEW_VOLUME_IS_OURS=1
    fi
    echo "old: PostgreSQL $old_version in $OLD_VOLUME; new: $NEW_VOLUME ($new_state)"

    step "2/7 Backup from the running stack (make backup-now), if it is up"
    if $COMPOSE ps --status running --services 2>/dev/null | grep -qx backend; then
        $COMPOSE exec -T backend python -m app.cli backup_now || fail "backup_now failed; the stack was not touched"
    else
        echo "The backend is not running; the dump in step 4 is the pre-upgrade backup."
    fi

    step "3/7 Stopping the app services and the old db"
    APP_STOPPED=1
    $COMPOSE stop frontend bot worker recordings beat backend migrate db || fail "could not stop the services"

    mkdir -p "$BACKUP_DIR" 2>/dev/null || true
    stamp=$(date -u +%Y%m%dT%H%M%SZ)
    dump_name="pre-pg18-upgrade_${stamp}.dump"

    step "4/7 Opening the old cluster with $OLD_IMAGE and dumping it with its own pg_dump"
    OLD_CONTAINER="qb-pg-upgrade-old-$$"
    docker run -d --name "$OLD_CONTAINER" -v "$OLD_VOLUME:/var/lib/postgresql/data" \
        -v "$BACKUP_DIR:/backups" "$OLD_IMAGE" >/dev/null || fail "could not start the old database container"
    i=0
    until docker exec "$OLD_CONTAINER" pg_isready -h 127.0.0.1 -U "$PGUSER_" -d "$PGDB_" >/dev/null 2>&1; do
        i=$((i + 1))
        [ "$i" -le 90 ] || fail "the old database did not come up (docker logs $OLD_CONTAINER)"
        sleep 2
    done
    docker exec -u root "$OLD_CONTAINER" pg_dump -U "$PGUSER_" -d "$PGDB_" --format=custom -f "/backups/$dump_name" \
        || fail "pg_dump failed"
    before=$(sql old "$COUNT_SQL") || fail "could not count the old tables"
    old_rev=$(sql old "select version_num from alembic_version") || fail "could not read the old alembic revision"
    ntables=$(printf '%s\n' "$before" | grep -c . || true)
    [ "$ntables" -gt 0 ] || fail "the old database has no tables in schema public; refusing to continue"
    echo "Dumped $ntables tables to $BACKUP_DIR/$dump_name; alembic revision $old_rev."
    docker stop -t 60 "$OLD_CONTAINER" >/dev/null && docker rm "$OLD_CONTAINER" >/dev/null && OLD_CONTAINER=""

    step "5/7 Starting PostgreSQL 18 on $NEW_VOLUME"
    NEW_DB_STARTED=1
    $COMPOSE up -d --no-deps db || fail "could not start db"
    # The entrypoint's temporary server listens on the socket only, so a plain
    # pg_isready can pass while init.sh is still running. Ask over TCP.
    i=0
    until $COMPOSE exec -T db psql -h 127.0.0.1 -U "$PGUSER_" -d "$PGDB_" -At -c 'select 1' >/dev/null 2>&1; do
        i=$((i + 1))
        [ "$i" -le 90 ] || fail "PostgreSQL 18 did not come up (see: $COMPOSE logs db)"
        sleep 2
    done

    step "6/7 Restoring with pg_restore 18, then ANALYZE"
    docker run --rm -u root --entrypoint cat -v "$BACKUP_DIR:/backups:ro" "$OLD_IMAGE" "/backups/$dump_name" \
        | $COMPOSE exec -T db pg_restore -U "$PGUSER_" -d "$PGDB_" --clean --if-exists --exit-on-error \
        || fail "pg_restore failed"
    $COMPOSE exec -T db vacuumdb -U "$PGUSER_" -d "$PGDB_" --analyze-only || fail "ANALYZE failed"

    step "7/7 Verifying"
    after=$(sql new "$COUNT_SQL") || fail "could not count the new tables"
    new_rev=$(sql new "select version_num from alembic_version") || fail "could not read the new alembic revision"
    if [ "$before" != "$after" ]; then
        printf 'Row counts differ.\n--- before (16) ---\n%s\n--- after (18) ---\n%s\n' "$before" "$after" >&2
        fail "row counts differ between 16 and 18"
    fi
    [ "$old_rev" = "$new_rev" ] || fail "alembic revision differs (16: $old_rev, 18: $new_rev)"
    printf '%s\n' "$after"
    echo "All $ntables tables match; alembic revision $new_rev."

    DONE=1
    printf '\npg-upgrade done. PostgreSQL 18 is running on %s; the app is stopped.\n' "$NEW_VOLUME"
    printf 'The pre-upgrade dump is %s/%s (keep it; see OPERATIONS.md).\n' "$BACKUP_DIR" "$dump_name"
    printf 'The old volume %s was not changed or removed; it is the rollback.\n' "$OLD_VOLUME"
    printf 'Start the app with: docker compose up -d\n'
}

if [ "${PG_UPGRADE_SOURCE:-}" != "1" ]; then
    main "$@"
fi
