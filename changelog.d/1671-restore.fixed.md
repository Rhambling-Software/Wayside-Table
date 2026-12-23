- **[repo] Restoring a backup is one command and can't damage the database
  (#1671)** — `make restore FILE=backups/…` restores beside the live database,
  checks the result, then swaps the two. The steps in the operations guide
  failed when an update had added tables since the backup, and left a mixture
  of old and new data.
