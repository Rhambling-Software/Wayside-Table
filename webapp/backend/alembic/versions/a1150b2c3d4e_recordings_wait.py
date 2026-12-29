"""A recording can wait for its turn for hours (#1150)

``sessions.audio_processing_waiting``: its run is in the queue. The workers show
the sign of life for these, so a long queue is not taken for a lost worker.

**Downgrade** drops the column.

Revision ID: a1150b2c3d4e
Revises: a1396b2c3d4e
Create Date: 2026-12-29
"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "a1150b2c3d4e"
down_revision = "a1396b2c3d4e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE sessions ADD COLUMN audio_processing_waiting boolean "
        "NOT NULL DEFAULT false"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE sessions DROP COLUMN audio_processing_waiting")
