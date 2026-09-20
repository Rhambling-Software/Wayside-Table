"""Record when a session's audio went into processing (#534, #381)

One nullable timestamp column on ``sessions``.

The session page shows how long "Processing…" has been going (#381), so a GM
can tell a long transcription from a hang. The pipeline recorded no start time,
so the timer anchored on ``sessions.updated_at`` — which any unrelated edit to
the session resets, making the timer silently under-report.

Stamped where the status *becomes* ``processing`` (the bot hand-off and the two
retry endpoints), not where ``process_audio`` picks the job up. The GM sees one
continuous "Processing…" from hand-off to result, including any provider queue
and Celery retries, and a pickup stamp would restart the clock on every retry
while the status never changed.

Not cleared when processing ends: it is the start of the latest run, and a
reader only consults it while the status is ``processing``.

The backfill gives a session that is mid-pipeline during the upgrade the anchor
it was already using, so its timer does not blank or jump.

Revision ID: c2d3e4f5a6b7
Revises: b1c2d3e4f5a6
Create Date: 2026-09-13

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "c2d3e4f5a6b7"
down_revision = "b1c2d3e4f5a6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE sessions ADD COLUMN audio_processing_started_at TIMESTAMPTZ"
    )
    op.execute(
        "UPDATE sessions SET audio_processing_started_at = updated_at "
        "WHERE audio_processing_status = 'processing'"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE sessions DROP COLUMN IF EXISTS audio_processing_started_at")
