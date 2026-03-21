"""bot-proposed lore entry columns

Revision ID: b0c1d2e3f4a5
Revises: a4b5c6d7e8f9
Create Date: 2026-03-20

Changes:
  lore_entries — add proposed_by_bot (bool, default false) and bot_proposed_at (timestamp)
"""

from alembic import op
import sqlalchemy as sa

revision = "b0c1d2e3f4a5"
down_revision = "a4b5c6d7e8f9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "lore_entries",
        sa.Column(
            "proposed_by_bot",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "lore_entries",
        sa.Column("bot_proposed_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("lore_entries", "bot_proposed_at")
    op.drop_column("lore_entries", "proposed_by_bot")
