"""session summary_discord_message_id

Revision ID: v2w3x4y5z6a7
Revises: u1v2w3x4y5z6
Create Date: 2026-04-24

"""

from alembic import op
import sqlalchemy as sa


revision = "v2w3x4y5z6a7"
down_revision = "u1v2w3x4y5z6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "sessions",
        sa.Column("summary_discord_message_id", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("sessions", "summary_discord_message_id")
