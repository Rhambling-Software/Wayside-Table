"""A saved transcript keeps what its transcription found (#1794).

``session_transcript_versions.findings`` holds ``{"losses", "hallucinations",
"names", "vocabulary_style"}`` for a transcript the pipeline made. A summary
that failed is written again from the saved transcript, and until now that run
had forgotten how much speech was lost, so the review page did not say so.

NULL for every existing row: what their runs found is on the runs, or gone.

**Downgrade** drops the column. A later retry says nothing about lost speech,
as before.

Revision ID: f1794a1b2c3d
Revises: f1740a1b2c3d
Create Date: 2026-12-25

"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "f1794a1b2c3d"
down_revision = "f1740a1b2c3d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "session_transcript_versions",
        sa.Column("findings", postgresql.JSONB(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("session_transcript_versions", "findings")
