#!/bin/bash
# Initialisation script run once by the PostgreSQL Docker entrypoint, on a
# fresh (empty) data directory only.
#
# The POSTGRES_USER / POSTGRES_DB from docker-compose create the initial
# database and the cluster's bootstrap superuser (named $POSTGRES_USER, e.g.
# "questboard") automatically. This script:
#   1. Creates questboard_migrate, the DDL-capable role Alembic connects as
#      (via DATABASE_MIGRATE_URL), using the POSTGRES_MIGRATE_PASSWORD
#      environment variable.
#   2. Demotes the app's connection identity to DML-only. Because Postgres
#      never allows the bootstrap role to lose SUPERUSER, this is done by
#      renaming the bootstrap role aside (NOLOGIN) and creating a brand-new,
#      never-superuser role with the original name/password so DATABASE_URL
#      keeps working unchanged. See the tightening block below for details,
#      and docs/OPERATIONS.md for the equivalent one-time migration for
#      existing installs (whose data dir predates this change) plus the
#      break-glass superuser recovery procedure.
set -e

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<-EOSQL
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

    -- Tighten the app user down to DML-only.
    --
    -- PostgreSQL permanently marks the very first role created by initdb
    -- (here, $POSTGRES_USER, created by the postgres Docker entrypoint) as
    -- the cluster's "bootstrap" superuser and unconditionally refuses to
    -- strip its SUPERUSER attribute -- "ALTER ROLE ... NOSUPERUSER" on it
    -- fails with "permission denied to alter role / The bootstrap user must
    -- have the SUPERUSER attribute", no matter which role issues the ALTER.
    -- A superuser also bypasses all GRANT/REVOKE checks, so REVOKE/GRANT
    -- statements against that role would be silently meaningless.
    --
    -- To get a genuinely non-superuser app role while keeping the exact
    -- role name and password that DATABASE_URL already authenticates with
    -- (so no docker-compose.yml / .env change is needed), rename the
    -- bootstrap role out of the way, disable its ability to log in, and
    -- create a brand-new role with the original name/password that never
    -- had superuser to begin with. The renamed role keeps SUPERUSER
    -- (Postgres won't allow otherwise) but NOLOGIN makes it permanently
    -- unreachable over any connection -- see docs/OPERATIONS.md for the
    -- single-user-mode recovery procedure if genuine superuser access is
    -- ever needed again.
    --
    -- Postgres also refuses "ALTER ROLE ... RENAME" on the role of the
    -- current session ("session user cannot be renamed"), so questboard
    -- cannot rename itself. Instead, temporarily grant SUPERUSER to
    -- questboard_migrate, reconnect as it to perform the rename/demote/
    -- recreate, then demote questboard_migrate back down at the end.
    DO \$\$
    BEGIN
        IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = '${POSTGRES_USER}_bootstrap') THEN
            ALTER ROLE questboard_migrate WITH SUPERUSER;
        END IF;
    END
    \$\$;

    \connect - questboard_migrate

    DO \$\$
    BEGIN
        IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = '${POSTGRES_USER}_bootstrap') THEN
            ALTER ROLE $POSTGRES_USER RENAME TO ${POSTGRES_USER}_bootstrap;
            ALTER ROLE ${POSTGRES_USER}_bootstrap NOLOGIN;

            CREATE ROLE $POSTGRES_USER WITH LOGIN PASSWORD '$POSTGRES_PASSWORD' NOSUPERUSER NOCREATEDB NOCREATEROLE;
        END IF;
    END
    \$\$;

    GRANT CONNECT ON DATABASE $POSTGRES_DB TO $POSTGRES_USER;
    GRANT USAGE ON SCHEMA public TO $POSTGRES_USER;
    REVOKE CREATE ON SCHEMA public FROM $POSTGRES_USER;
    GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO $POSTGRES_USER;
    GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO $POSTGRES_USER;
    ALTER DEFAULT PRIVILEGES FOR ROLE questboard_migrate IN SCHEMA public
        GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO $POSTGRES_USER;
    ALTER DEFAULT PRIVILEGES FOR ROLE questboard_migrate IN SCHEMA public
        GRANT USAGE, SELECT ON SEQUENCES TO $POSTGRES_USER;

    -- Demote questboard_migrate back to a regular (non-superuser) DDL role.
    ALTER ROLE questboard_migrate WITH NOSUPERUSER;
EOSQL
