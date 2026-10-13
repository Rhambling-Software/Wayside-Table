"""session_series_skips: occurrence dates a series must not make again (#1156)

Revision ID: e5f6a7b8c9d1
Revises: e1159a1b2c3d
Create Date: 2026-10-13

"""

from alembic import op

revision = "e5f6a7b8c9d1"
down_revision = "e1159a1b2c3d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS session_series_skips (
            series_id UUID NOT NULL
                REFERENCES session_series(id) ON DELETE CASCADE,
            occurrence_date DATE NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
            PRIMARY KEY (series_id, occurrence_date)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS session_series_skips")
