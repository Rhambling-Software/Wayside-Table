#!/usr/bin/env sh
# `make restore FILE=backups/questboard_<stamp>.dump` (#1671): put the database
# back to a backup, whatever is in it now.
#
# `pg_restore --clean` into the live database is not safe after an upgrade: the
# dump knows nothing of the tables made since, their foreign keys stop the old
# tables being dropped, and what is left is a mixture of both. So this never
# restores over anything:
#
#   1. check the file is a dump this server can read, and ask
#   2. stop the services that write
#   3. restore into a new, empty database beside the live one, all or nothing
#   4. check it: the revision is one this release knows, and the app's own role
#      can read it
#   5. swap the two names in one transaction
#
# Until step 5 the live database is untouched, so a bad file costs nothing. The
# database that was live is kept under another name, and the command that removes
# it is printed. There must be room on the disk for both.
#
# It leaves the app stopped. Start it with `docker compose up -d`, or check out
# an earlier release first if this is a rollback.
#
# Run from the repository root with `db` running. COMPOSE_FILE,
# COMPOSE_PROJECT_NAME and .env are read by compose as usual. YES=1 skips the
# question. Sourcing this file with RESTORE_SOURCE=1 defines the functions
# without running anything (the tests do that).

set -eu

COMPOSE="${COMPOSE:-docker compose}"
FILE="${FILE:-}"
NEW_DB="questboard_restoring"
NEW_DB_MADE=0
APP_STOPPED=0

step() {
    printf '\n==> %s\n' "$1"
}

fail() {
    printf '\nrestore stopped: %s\n' "$1" >&2
    exit 1
}

cleanup() {
    status=$?
    trap - EXIT INT TERM
    if [ "$status" != "0" ]; then
        if [ "$NEW_DB_MADE" = "1" ]; then
            sql postgres "drop database if exists \"$NEW_DB\" with (force)" >/dev/null 2>&1 || true
        fi
        printf 'The live database was not changed.\n' >&2
        if [ "$APP_STOPPED" = "1" ]; then
            printf 'The app is stopped. Start it again with: %s up -d\n' "$COMPOSE" >&2
        fi
    fi
    exit "$status"
}

# Runs SQL as the administrator, whose name only the db container needs to know.
# $1 is the database, $2 the SQL.
sql() {
    printf '%s\n' "$2" | $COMPOSE exec -T db sh -c \
        'PGOPTIONS="-c client_min_messages=warning" exec psql -X -q -At -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$1"' sh "$1"
}

# The dump on stdout. Backups belong to the app's user, so one that this user
# cannot read is read through the backend image, which mounts the same folder.
dump_stream() {
    if [ -r "$FILE" ]; then
        cat "$FILE"
    else
        $COMPOSE run --rm --no-deps -T backend cat "/app/backups/$(basename "$FILE")" </dev/null
    fi
}

confirm() {
    [ "${YES:-}" = "1" ] && return 0
    [ -t 0 ] || fail "nobody to ask. Set YES=1 to restore without the question."
    printf 'Everything saved since that backup will no longer be in Wayside Table.\nType restore to go on: '
    read -r answer
    [ "$answer" = "restore" ] || fail "not confirmed"
}

main() {
    trap cleanup EXIT INT TERM

    [ -n "$FILE" ] || fail "say which backup: make restore FILE=backups/questboard_YYYYMMDDTHHMMSSZ.dump"
    live_db=$($COMPOSE exec -T db printenv POSTGRES_DB </dev/null) \
        || fail "the database is not running. Start it with: $COMPOSE up -d db"
    sql "$live_db" "select 1" >/dev/null || fail "could not connect to the database $live_db"

    step "1/5 Checking $FILE"
    dump_stream | $COMPOSE exec -T db pg_restore --list >/dev/null \
        || fail "$FILE is missing, or is not a backup this PostgreSQL can read"
    confirm

    step "2/5 Stopping the services that write"
    APP_STOPPED=1
    $COMPOSE stop bot beat worker recordings backend || fail "could not stop the services"

    step "3/5 Restoring beside the live database"
    sql postgres "drop database if exists \"$NEW_DB\" with (force)" || fail "could not clear an earlier attempt"
    NEW_DB_MADE=1
    sql postgres "create database \"$NEW_DB\" template template0" || fail "could not create a database to restore into"
    # As the administrator, and with the owners and grants the dump carries.
    dump_stream | $COMPOSE exec -T db sh -c \
        'exec pg_restore --single-transaction --exit-on-error -U "$POSTGRES_USER" -d "$1"' sh "$NEW_DB" \
        || fail "pg_restore failed"
    # The grants that belong to a database rather than to what is in it. An
    # install from before the roles were split has no separate administrator
    # and nothing to grant (OPERATIONS.md, "Existing installs").
    # shellcheck disable=SC2016
    $COMPOSE exec -T -e POSTGRES_DB="$NEW_DB" db bash -c \
        '[ "$POSTGRES_USER" = questboard ] || exec bash /docker-entrypoint-initdb.d/init.sh' </dev/null >/dev/null \
        || fail "could not set the roles' access"
    sql "$NEW_DB" "analyze" || fail "ANALYZE failed"

    step "4/5 Checking what was restored"
    revision=$(sql "$NEW_DB" "select version_num from alembic_version") || fail "the backup has no schema revision"
    $COMPOSE run --rm --no-deps -T backend alembic show "$revision" </dev/null >/dev/null \
        || fail "this release does not know the backup's schema revision, $revision. Check out the release the backup came from, or a later one."
    users=$(sql "$NEW_DB" "set role questboard; select count(*) from users") \
        || fail "the app's role cannot read the restored database"
    echo "Schema revision $revision, $users users."

    step "5/5 Swapping it in"
    had_tables=$(sql "$live_db" "select count(*) from pg_tables where schemaname = 'public'") || fail "could not read the live database"
    kept="${live_db}_before_restore_$(date -u +%Y%m%d%H%M%S)"
    sql postgres "select pg_terminate_backend(pid) from pg_stat_activity where datname in ('$live_db', '$NEW_DB') and pid <> pg_backend_pid()" >/dev/null \
        || fail "could not close the open connections"
    sql postgres "begin; alter database \"$live_db\" rename to \"$kept\"; alter database \"$NEW_DB\" rename to \"$live_db\"; commit;" \
        || fail "could not swap the databases"
    NEW_DB_MADE=0
    trap - EXIT INT TERM

    printf '\nrestore done. The app is stopped.\n'
    if [ "$had_tables" = "0" ]; then
        sql postgres "drop database \"$kept\"" || true
    else
        printf 'What was live is kept as the database %s. When you no longer need it:\n' "$kept"
        printf "  %s exec db sh -c 'dropdb -U \"\$POSTGRES_USER\" %s'\n" "$COMPOSE" "$kept"
    fi
    made=$(basename "$FILE" | sed -n 's/.*_\([0-9]\{8\}T[0-9]\{6\}Z\)\.dump$/\1/p')
    printf 'The backup still has what people deleted after it was made. Delete it again before anyone signs in:\n'
    printf '  %s up -d db redis migrate\n' "$COMPOSE"
    printf '  %s run --rm worker python -m app.cli delete_again --since %s\n' "$COMPOSE" "${made:-YYYYMMDDTHHMMSSZ}"
    printf 'Then start the app with: %s up -d\n' "$COMPOSE"
    printf 'Rolling back a release? Check out the earlier one first.\n'
}

if [ "${RESTORE_SOURCE:-}" != "1" ]; then
    main "$@"
fi
