- **[repo] PostgreSQL moves from 16 to 18, and an existing install must run
  `make pg-upgrade` before it starts the new release.** The 18 image keeps its
  data in a new place, so the database lives in a new volume
  (`postgres18_data`) and the old one cannot simply be reused: pointing 18 at
  it would start an empty database. `make pg-upgrade` (from the new release's
  checkout, before `docker compose up -d`) backs up, dumps the old database
  with its own PostgreSQL 16 tools, restores it into the new volume, and checks
  every table's row count and the migration revision. It never removes the old
  volume, which stays as the rollback and archive; the pre-upgrade dump is
  written to `./backups`. A new `pg-upgrade-guard` service stops the stack, with
  a message naming `make pg-upgrade`, if the old volume holds a database and the
  new one is empty, so a plain `docker compose up -d` cannot give you an empty
  database. A fresh install and an already-upgraded install start as usual. The
  backend image's `pg_dump` client moves to 18 with it, so `make migrate-safe`
  refuses to back up against a 16 server until the upgrade is done. Renovate
  now sees the `PG_MAJOR` in the `Dockerfile` and moves every PostgreSQL pin in
  one pull request. See `docs/OPERATIONS.md`, "Upgrading PostgreSQL 16 to 18"
  (#1245, supersedes #627).
