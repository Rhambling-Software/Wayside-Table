- **[repo] The safety steps around updates and backups are tested.** The order
  of `make migrate-safe`, the comparison at the end of the PostgreSQL upgrade,
  the refusal to write a backup that can't be restored, and the compose files'
  start order and private ports. (#1675)
