- **[repo] Two backend tests stop leaking rows into later test files** (#869).
  `test_recap_email` deletes the SMTP config row rather than nulling it, so it no
  longer breaks `test_admin`'s test-email tests when it runs first, and
  `test_backup_offsite` cleans up the BackupLog rows its task tests commit.
