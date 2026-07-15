"""session vote reminder sent timestamp

Revision ID: c3d4e5f6g7h8
Revises: b2c3d4e5f6a8
Create Date: 2026-05-11

"""

from alembic import op
import sqlalchemy as sa


revision = "c3d4e5f6g7h8"
down_revision = "b2c3d4e5f6a8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "sessions",
        sa.Column("vote_reminder_sent_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("sessions", "vote_reminder_sent_at")
