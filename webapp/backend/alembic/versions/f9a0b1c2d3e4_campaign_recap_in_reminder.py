"""campaign recap_in_reminder (#110)

Adds ``recap_in_reminder`` to campaigns: when true (the default), the FINAL
pre-session reminder includes a "Previously on..." recap block (last approved
session summary + a few open quests). Defaults to on, but is harmless for
campaigns with no approved summary yet — the recap block is skipped entirely
when there's nothing to show.

Revision ID: f9a0b1c2d3e4
Revises: e8f9a0b1c2d3
Create Date: 2026-07-17

"""

from alembic import op
import sqlalchemy as sa


revision = "f9a0b1c2d3e4"
down_revision = "e8f9a0b1c2d3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "campaigns",
        sa.Column(
            "recap_in_reminder",
            sa.Boolean(),
            nullable=False,
            server_default="true",
        ),
    )


def downgrade() -> None:
    op.drop_column("campaigns", "recap_in_reminder")
