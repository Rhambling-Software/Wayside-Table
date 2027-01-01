"""A run that writes only the summary says so on the session (#1868)

``sessions.audio_processing_from_transcript``: the run starts from the saved
transcript. If it fails, Try again then does the same, and doesn't transcribe the
recording again over a transcript a GM has edited.

**Downgrade** drops the column.

Revision ID: a1868b2c3d4e
Revises: a1151b2c3d4e
Create Date: 2026-12-31
"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "a1868b2c3d4e"
down_revision = "a1151b2c3d4e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE sessions ADD COLUMN audio_processing_from_transcript boolean "
        "NOT NULL DEFAULT false"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE sessions DROP COLUMN audio_processing_from_transcript")
