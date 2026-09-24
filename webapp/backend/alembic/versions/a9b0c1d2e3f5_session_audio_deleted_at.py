"""When a session's recording was deleted for good (SESS-3, lane 4, #730)

One nullable column on ``sessions``, no backfill:

- ``audio_deleted_at`` TIMESTAMPTZ — stamped where the audio is removed from
  disk for good: the trash sweep (``cleanup_trashed_audio``) and the retention
  sweep's first pass (``_delete_session_audio_dir``). Both leave the session in
  the terminal ``approved`` audio state, which until now recorded that the
  audio was gone but never when.

The session page's "Recording deleted" line says "Deleted on 12 June, after
the 90 days this campaign keeps recordings." Sessions whose audio went before
this revision keep NULL: the date was never recorded, and inventing one would
be a claim the page then repeats. The page words those without a date.

**Downgrade** drops the column. Older code reads nothing from it.

Revision ID: a9b0c1d2e3f5
Revises: e9a0b1c2d3f4
Create Date: 2026-09-24

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "a9b0c1d2e3f5"
down_revision = "e9a0b1c2d3f4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE sessions ADD COLUMN IF NOT EXISTS audio_deleted_at TIMESTAMPTZ"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE sessions DROP COLUMN IF EXISTS audio_deleted_at")
