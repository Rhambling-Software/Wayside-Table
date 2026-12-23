#!/bin/bash
# Initialisation script run once by the PostgreSQL Docker entrypoint, on a
# fresh (empty) data directory only.
#
# POSTGRES_USER (e.g. "questboard_admin") is a *dedicated administrative*
# account: the postgres Docker entrypoint always creates it as the cluster's
# bootstrap superuser, and Postgres unconditionally refuses to ever strip
# SUPERUSER from that role again ("ALTER ROLE ... NOSUPERUSER" on it fails
# with "the bootstrap user must have the SUPERUSER attribute", no matter
# which role issues the ALTER). By naming it something the app itself never
# connects as, that permanent superuser status is fine — it's break-glass
# admin access, not a privilege the application carries at runtime.
#
# This script (running as POSTGRES_USER, i.e. as that superuser) creates two
# separate, purpose-built roles instead:
#   - questboard_migrate: LOGIN, DDL-capable. Alembic connects as this role
#     via DATABASE_MIGRATE_URL. Password from POSTGRES_MIGRATE_PASSWORD.
#   - questboard: LOGIN, NOSUPERUSER/NOCREATEDB/NOCREATEROLE, DML-only. The
#     application connects as this role via DATABASE_URL. Password from
#     POSTGRES_APP_PASSWORD. It can SELECT/INSERT/UPDATE/DELETE on tables and
#     sequences that exist now or that questboard_migrate creates in the
#     future (via ALTER DEFAULT PRIVILEGES), but cannot CREATE or hold
#     superuser.
#
# See docs/OPERATIONS.md ("Existing installs: DML-only app user") for the one-time migration
# that converges deployments whose data dir predates this split (init
# scripts only run once, against an empty data dir).
set -e

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<-EOSQL
    -- ── questboard_migrate: DDL-capable role used by Alembic ──────────────────
    DO \$\$
    BEGIN
        IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'questboard_migrate') THEN
            CREATE ROLE questboard_migrate WITH LOGIN;
        END IF;
    END
    \$\$;

    -- Set (or update) the password from the environment variable
    ALTER ROLE questboard_migrate WITH LOGIN PASSWORD '$POSTGRES_MIGRATE_PASSWORD';

    GRANT ALL PRIVILEGES ON DATABASE $POSTGRES_DB TO questboard_migrate;
    GRANT ALL ON SCHEMA public TO questboard_migrate;
    ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES TO questboard_migrate;
    ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON SEQUENCES TO questboard_migrate;

    -- ── questboard: DML-only role used by the application ─────────────────────
    DO \$\$
    BEGIN
        IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'questboard') THEN
            CREATE ROLE questboard WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
        END IF;
    END
    \$\$;

    -- Set (or update) the password from the environment variable
    ALTER ROLE questboard WITH LOGIN PASSWORD '$POSTGRES_APP_PASSWORD' NOSUPERUSER NOCREATEDB NOCREATEROLE;

    GRANT CONNECT ON DATABASE $POSTGRES_DB TO questboard;
    GRANT USAGE ON SCHEMA public TO questboard;
    REVOKE CREATE ON SCHEMA public FROM questboard;
    GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO questboard;
    GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO questboard;
    ALTER DEFAULT PRIVILEGES FOR ROLE questboard_migrate IN SCHEMA public
        GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO questboard;
    ALTER DEFAULT PRIVILEGES FOR ROLE questboard_migrate IN SCHEMA public
        GRANT USAGE, SELECT ON SEQUENCES TO questboard;
EOSQL
