"""An expired transcript goes to the bin before it is destroyed (#680)

Two nullable timestamp columns on ``sessions``:

- ``transcript_trashed_at`` -- when the retention sweep put this session's
  transcript in the bin. While it is set the transcript's words are still in
  the row and in ``transcript_segments``, but every reader treats them as
  absent; the sweep destroys them once the bin's grace has passed -- the same
  ``audio_trash_retention_days`` trashed audio waits out -- and a GM can restore
  them until then. NULL means "not in the bin", which is every row today.
- ``transcript_deletion_warned_at`` -- the sent-marker for the warning that goes
  out before that destruction, as ``audio_deletion_warned_at`` is for audio.

Until now the sweep's third pass NULLed an expired transcript and deleted its
segment rows on the first Beat tick after a GM shortened the window: no bin, no
grace, no warning, while the same sweep had given audio all three since #427.

**No backfill.** Nothing is in a transcript bin before this revision, and a
transcript the old sweep already destroyed is not recoverable by any migration.

**Downgrade** drops both columns. A transcript that was in the bin is then
simply a transcript again, and the older sweep clears it on its next run if its
window has still elapsed -- which is what that code did the day before.

Revision ID: b680d1e2f3a4
Revises: a798c0d1e2f3
Create Date: 2026-10-01

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "b680d1e2f3a4"
down_revision = "a798c0d1e2f3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE sessions ADD COLUMN IF NOT EXISTS "
        "transcript_trashed_at TIMESTAMPTZ"
    )
    op.execute(
        "ALTER TABLE sessions ADD COLUMN IF NOT EXISTS "
        "transcript_deletion_warned_at TIMESTAMPTZ"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE sessions DROP COLUMN IF EXISTS transcript_deletion_warned_at"
    )
    op.execute("ALTER TABLE sessions DROP COLUMN IF EXISTS transcript_trashed_at")
