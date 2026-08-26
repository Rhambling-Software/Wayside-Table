"""transcript segment rows (#335)

Structured form of the session transcript, one row per transcribed utterance.

The transcript was a single flat Text column, and four separate places
re-parsed it — member erasure by regex, highlight validation by substring, lore
chunking by character offset, and the GM's own free-text editor — which made the
*rendering format* a load-bearing data contract. Rows make the structure the
source of truth and the text a view of it.

Deliberately additive: `sessions.transcript` is untouched and remains what the
UI renders and the GM edits. Existing sessions have no rows and are not
backfilled, because the structure they would need was never captured — a
best-effort re-parse of an old blob would produce rows that look authoritative
and are not, which is the failure this table exists to end.

Revision ID: a2b3c4d5e6f8
Revises: f1a2b3c4d5e7
Create Date: 2026-08-26

"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "a2b3c4d5e6f8"
down_revision = "f1a2b3c4d5e7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "transcript_segments",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("track_owner_id", sa.Text(), nullable=False),
        sa.Column("speaker_label", sa.Text(), nullable=False),
        sa.Column("start_seconds", sa.Float(), nullable=False),
        sa.Column("end_seconds", sa.Float(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["session_id"], ["sessions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_transcript_segments_session_id", "transcript_segments", ["session_id"]
    )
    op.create_index(
        "ix_transcript_segments_session_seq",
        "transcript_segments",
        ["session_id", "seq"],
    )
    op.create_index(
        "ix_transcript_segments_session_owner",
        "transcript_segments",
        ["session_id", "track_owner_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_transcript_segments_session_owner", "transcript_segments")
    op.drop_index("ix_transcript_segments_session_seq", "transcript_segments")
    op.drop_index("ix_transcript_segments_session_id", "transcript_segments")
    op.drop_table("transcript_segments")
