- **[webapp] Scheduled backups run on every instance (#1602, #1603)** — The
  admin page said backups were on, but the nightly job did nothing until
  someone pressed Save on that page. It now runs at 3:00 AM UTC unless you turn
  it off. If you never saved the page, your first scheduled backup will be the
  one after this update.
- **[webapp] Administrators are told when a scheduled backup fails (#1603)** —
  The notification links to Admin → Backup. A backup cut short by a restart is
  marked as failed instead of leaving no record.
- **[webapp] An unfinished backup no longer replaces a good one (#1602)** — A
  dump that timed out or ran out of disk was counted as the newest backup, so
  several in a row deleted the good ones. A dump now has an hour instead of
  five minutes; `BACKUP_DUMP_TIMEOUT_SECONDS` changes that.
- **[webapp] Daily and monthly jobs run on time after a redeploy (#1602)** —
  Their timers restarted with each new container, so an instance redeployed
  daily could go without them.
- **[webapp] `/metrics` reports what the worker counts (#1603)** — Failed tasks,
  failed bot deliveries and failed backups always read 0 there. It also gives
  the time of the last successful backup.
