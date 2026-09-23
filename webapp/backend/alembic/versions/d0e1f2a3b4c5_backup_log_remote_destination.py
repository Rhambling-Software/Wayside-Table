"""A shipped backup keeps its local path: the remote gets its own column (#753)

``backup_logs.destination`` carried two different things. A local-only backup
recorded the dump's path on this server; a backup shipped off-host (#414)
recorded the *redacted rclone destination* over the top of it — something like
``s3-backups:bucket/questboard`` — and the dump's timestamped filename was lost,
although the file itself was still on disk. So the instances that had done the
job properly were exactly the ones whose backups could not be read back.

From here ``destination`` is only ever the local path, and the remote goes in
``remote_destination`` beside it (already redacted by the task, as before).

**Existing rows.** A row written by a shipped backup holds only the remote
spec; its local path was never stored, and is not recoverable from the row.
The upgrade moves that spec into ``remote_destination`` and sets
``destination`` NULL, so ``destination`` means one thing for every row and a
reader never mistakes a remote spec for a path. The ``WHERE`` that picks those
rows is not a heuristic:

* every local path the task has ever written is ``str(dest_path)`` under the
  resolved backup root, which is absolute — it begins with ``/``;
* every remote spec went through ``validate_remote``, introduced in the same
  commit as shipping (262e211), which requires it to begin with a remote name
  or ``:`` — never ``/``.

The file for such a row may well still be on disk, but guessing its name from
the row's timestamps would be exactly the kind of quiet wrong answer a backup
check must not give, so nothing is guessed: the read-back reports it.

**Downgrade** drops the column. A migrated row gets its remote spec back in
``destination``, exactly as it was. A row written after this migration keeps
its local path there instead — the older code reads that column as a path, so
it is the more useful of the two to keep, and the remote spec is the one that
is lost.

Revision ID: d0e1f2a3b4c5
Revises: b8c9d0e1f2a3
Create Date: 2026-09-23

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "d0e1f2a3b4c5"
down_revision = "b8c9d0e1f2a3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE backup_logs ADD COLUMN IF NOT EXISTS remote_destination TEXT"
    )
    op.execute(
        """
        UPDATE backup_logs
        SET remote_destination = destination, destination = NULL
        WHERE destination IS NOT NULL
          AND destination NOT LIKE '/%'
        """
    )


def downgrade() -> None:
    op.execute(
        """
        UPDATE backup_logs
        SET destination = remote_destination
        WHERE destination IS NULL
          AND remote_destination IS NOT NULL
        """
    )
    op.execute("ALTER TABLE backup_logs DROP COLUMN IF EXISTS remote_destination")
