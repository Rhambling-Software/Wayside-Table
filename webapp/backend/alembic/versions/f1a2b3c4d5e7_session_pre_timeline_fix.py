"""session pre_timeline_fix marker (#328)

Marks every session transcribed before the recording-clock fix (#320) as having
an unreliable timeline.

Until that fix, per-speaker audio tracks did not share a session clock: each
track held only its speaker's speech with the silence between utterances
deleted, so its timestamps measured that speaker's cumulative talk time rather
than wall time. Merging them interleaved speakers by talk-time rank, which
produced summaries with scrambled chronology and actions credited to the wrong
player. The transcripts read coherently, which is why it went unnoticed.

Those recordings cannot be repaired — the source audio has been reaped, and
reprocessing would re-derive the same scrambled merge from the same broken
input. The marker exists so a reader knows not to trust the ordering, and so
provenance survives into everything derived from them; these summaries have
already fed the lore pipeline into campaign canon.

Backfill rule: any session that already has a transcript when this migration
runs predates the fix, because the fix ships in the same release. No date
comparison is needed, and none would be reliable across self-hosted installs
upgrading at different times.

Revision ID: f1a2b3c4d5e7
Revises: e0f1a2b3c4d5
Create Date: 2026-08-25

"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "f1a2b3c4d5e7"
down_revision = "e0f1a2b3c4d5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "sessions",
        sa.Column(
            "pre_timeline_fix",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    # Backfill before anything can write a post-fix transcript.
    op.execute(
        """
        UPDATE sessions
           SET pre_timeline_fix = true
         WHERE transcript IS NOT NULL
        """
    )


def downgrade() -> None:
    op.drop_column("sessions", "pre_timeline_fix")
