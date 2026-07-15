"""session summary and transcript search vectors

Revision ID: d4e5f6g7h8i9
Revises: c3d4e5f6g7h8
Create Date: 2026-05-11

"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "d4e5f6g7h8i9"
down_revision = "c3d4e5f6g7h8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "sessions",
        sa.Column(
            "summary_search_vector",
            postgresql.TSVECTOR(),
            sa.Computed(
                "to_tsvector('english'::regconfig, coalesce(summary, ''))",
                persisted=True,
            ),
            nullable=True,
        ),
    )
    op.add_column(
        "sessions",
        sa.Column(
            "transcript_search_vector",
            postgresql.TSVECTOR(),
            sa.Computed(
                "to_tsvector('english'::regconfig, coalesce(transcript, ''))",
                persisted=True,
            ),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_sessions_summary_search_vector",
        "sessions",
        ["summary_search_vector"],
        postgresql_using="gin",
    )
    op.create_index(
        "ix_sessions_transcript_search_vector",
        "sessions",
        ["transcript_search_vector"],
        postgresql_using="gin",
    )


def downgrade() -> None:
    op.drop_index("ix_sessions_transcript_search_vector", table_name="sessions")
    op.drop_index("ix_sessions_summary_search_vector", table_name="sessions")
    op.drop_column("sessions", "transcript_search_vector")
    op.drop_column("sessions", "summary_search_vector")
