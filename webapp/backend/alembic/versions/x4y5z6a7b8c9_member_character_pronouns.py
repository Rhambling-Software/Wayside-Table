"""member character_pronouns

Revision ID: x4y5z6a7b8c9
Revises: w3x4y5z6a7b8
Create Date: 2026-04-23

"""

from alembic import op
import sqlalchemy as sa


revision = "x4y5z6a7b8c9"
down_revision = "w3x4y5z6a7b8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "campaign_members",
        sa.Column("character_pronouns", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("campaign_members", "character_pronouns")
