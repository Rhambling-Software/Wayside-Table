"""Audio pipeline — session audio columns and transcript_feedback table

Revision ID: a4b5c6d7e8f9
Revises: 930af97f5798
Create Date: 2026-03-20

Changes:
  sessions            — audio_file_path (Text, nullable)
                      — audio_processing_status (Enum, nullable)
                      — audio_processing_error (Text, nullable)
                      — audio_trashed_at (DateTime(tz), nullable)
                      — audio_trashed_by_id (UUID FK → users, nullable)
  transcript_feedback — new table (session_id, user_id, rating, created_at)
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "a4b5c6d7e8f9"

down_revision = "930af97f5798"
branch_labels = None
depends_on = None

def upgrade() -> None:
    # PostgreSQL has no CREATE TYPE IF NOT EXISTS.  Use a DO block that catches
    # duplicate_object so the migration is idempotent even when the type was
    # pre-created by an older version of the codebase.  sa.Enum(create_type=False)
    # without value literals is used in column definitions so SQLAlchemy never
    # auto-emits its own CREATE TYPE DDL.

    # ── sessions: audio pipeline columns ──────────────────────────────────────
    op.execute("""
        DO $$ BEGIN
            CREATE TYPE audioprocessingstatus
                AS ENUM ('processing', 'ready', 'failed', 'trashed', 'approved');
        EXCEPTION WHEN duplicate_object THEN NULL;
        END $$
    """)
    op.add_column("sessions", sa.Column("audio_file_path", sa.Text(), nullable=True))
    op.add_column(
        "sessions",
        sa.Column(
            "audio_processing_status",
            sa.Enum(name="audioprocessingstatus", create_type=False),
            nullable=True,
        ),
    )
    op.add_column(
        "sessions", sa.Column("audio_processing_error", sa.Text(), nullable=True)
    )
    op.add_column(
        "sessions",
        sa.Column(
            "audio_trashed_at", sa.DateTime(timezone=True), nullable=True
        ),
    )
    op.add_column(
        "sessions",
        sa.Column(
            "audio_trashed_by_id",
            UUID(as_uuid=True),
            sa.ForeignKey("users.id"),
            nullable=True,
        ),
    )

    # ── transcript_feedback: new table ────────────────────────────────────────
    op.execute("""
        DO $$ BEGIN
            CREATE TYPE transcriptrating AS ENUM ('accurate', 'issues', 'wrong');
        EXCEPTION WHEN duplicate_object THEN NULL;
        END $$
    """)
    op.create_table(
        "transcript_feedback",
        sa.Column(
            "id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")
        ),
        sa.Column(
            "session_id",
            UUID(as_uuid=True),
            sa.ForeignKey("sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "rating",
            sa.Enum(name="transcriptrating", create_type=False),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "session_id", "user_id", name="uq_transcript_feedback_session_user"
        ),
    )
    op.create_index(
        "ix_transcript_feedback_session_id", "transcript_feedback", ["session_id"]
    )
    op.create_index(
        "ix_transcript_feedback_user_id", "transcript_feedback", ["user_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_transcript_feedback_user_id", table_name="transcript_feedback")
    op.drop_index("ix_transcript_feedback_session_id", table_name="transcript_feedback")
    op.drop_table("transcript_feedback")
    _transcript_rating_enum.drop(op.get_bind(), checkfirst=True)

    op.drop_column("sessions", "audio_trashed_by_id")
    op.drop_column("sessions", "audio_trashed_at")
    op.drop_column("sessions", "audio_processing_error")
    op.drop_column("sessions", "audio_processing_status")
    op.drop_column("sessions", "audio_file_path")
    _audio_status_enum.drop(op.get_bind(), checkfirst=True)
