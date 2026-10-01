"""A failed run's retention clock starts when its audio arrived (#798)

One nullable timestamp column on ``sessions``: ``audio_received_at``, when the
bot's audio for the session was **first** accepted. Write-once -- the audio
handoff stamps it only while it is NULL -- and it is the retention anchor for a
session that was never processed successfully (``app.retention``).

#791 moved a *processed* session's anchor onto the write-once
``audio_processed_at``. A session whose processing only ever failed has no such
stamp, so it still counted from ``updated_at``, which moves on any write to the
row: the erasure note a member erase adds, a title edit. Erasing a member from a
failed session therefore restarted its audio clock -- a privacy control causing
more to be kept.

**Backfill.** ``audio_received_at = updated_at`` for every row that holds audio
(``audio_file_path`` is set), has no ``audio_processed_at`` and no
``transcript_updated_at`` (the anchor ``first_processed_at`` falls back to).
That is exactly the anchor retention was using for those rows the moment before
the upgrade (``updated_at``), so nothing is caught earlier or later on upgrade
day. A row that is already processed keeps its anchor, and a row with no audio
stays NULL.

**Downgrade** drops the column; the older code anchors on ``updated_at``.

Revision ID: a798c0d1e2f3
Revises: 11d4e5f6a7b8
Create Date: 2026-10-01

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "a798c0d1e2f3"
down_revision = "11d4e5f6a7b8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE sessions ADD COLUMN IF NOT EXISTS audio_received_at TIMESTAMPTZ"
    )
    op.execute(
        "UPDATE sessions SET audio_received_at = updated_at "
        "WHERE audio_received_at IS NULL "
        "AND audio_file_path IS NOT NULL "
        "AND audio_processed_at IS NULL "
        "AND transcript_updated_at IS NULL"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE sessions DROP COLUMN IF EXISTS audio_received_at")
