"""Retention counts from a session's first processing, not its last edit (#791)

One nullable timestamp column on ``sessions``: ``audio_processed_at``, when the
session's audio was **first** processed successfully. Write-once —
``process_audio``'s success path stamps it only while it is NULL — and it is
the anchor both retention windows now measure from (``app.retention``).

They used to measure from ``transcript_updated_at``, which means "when the
transcript was last touched". A member erase rewrites it on every session it
scrubs, so erasing one member restarted the audio and transcript clocks for
everybody else in those sessions; a reprocess rewrites it too. The owner's
decision (R1, 2026-09-24): retention counts from when the audio was first
processed, which neither of those moves.

**Backfill.** Every row that has a ``transcript_updated_at`` gets it copied
into the new column. That is exactly the anchor retention was using for the
row at the moment of the upgrade, so **nothing is caught earlier or later on
upgrade day** than it would have been without this migration: the fix only
stops *future* erases and reprocesses from moving the clock. A session already
erased or reprocessed before the upgrade keeps the later date that erase or
reprocess gave it; the true first-processing time was never recorded, and
guessing it (from ``summarisation_runs``, say) would delete things on the day
of an upgrade that the GM was told were being kept.

A row with no ``transcript_updated_at`` — never processed successfully, a
failed run, still uploading — stays NULL, and retention reads it exactly as
before: a failed run counts from ``updated_at``, anything else is not caught.

**Downgrade** drops the column. The older code anchors on
``transcript_updated_at``, which this revision never stops writing.

Revision ID: e1f2a3b4c5d6
Revises: d0e1f2a3b4c5
Create Date: 2026-09-24

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "e1f2a3b4c5d6"
down_revision = "d0e1f2a3b4c5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE sessions ADD COLUMN IF NOT EXISTS audio_processed_at TIMESTAMPTZ"
    )
    op.execute(
        "UPDATE sessions SET audio_processed_at = transcript_updated_at "
        "WHERE audio_processed_at IS NULL AND transcript_updated_at IS NOT NULL"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE sessions DROP COLUMN IF EXISTS audio_processed_at")
