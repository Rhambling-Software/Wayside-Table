"""The audio archive's own path on the backup row (#795, IS-396)

A backup row records the dump's local path (``destination``, #753) and where
it was shipped (``remote_destination``, #414). The audio snapshot written
alongside the dump when ``include_audio`` is on has never had a column of its
own — the only way to find it was to derive its name from the dump's
timestamp, which a restore helper or ADMIN-14's instance health would have to
know how to do.

One nullable column, no backfill:

- ``audio_archive_path`` TEXT — the audio archive's local path, stamped by
  ``run_scheduled_backup`` the moment it writes one. A row from before this
  migration keeps NULL; ``backup_offsite_service.derive_audio_archive_path``
  rebuilds the same name from ``destination`` for those, and the backup
  verify endpoint falls back to it.

**Downgrade** drops the column. Older code never read it, so nothing is lost
that a reader could not already derive.

Revision ID: a2c4e6f8b0d1
Revises: e5f7a9b1c3d4
Create Date: 2026-09-26

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "a2c4e6f8b0d1"
down_revision = "e5f7a9b1c3d4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE backup_logs ADD COLUMN IF NOT EXISTS audio_archive_path TEXT"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE backup_logs DROP COLUMN IF EXISTS audio_archive_path")
