"""drop narrative_style from campaign_storylines

Revision ID: x4y5z6a7b8c9
Revises: w3x4y5z6a7b8
Create Date: 2026-04-24

"""
from alembic import op
import sqlalchemy as sa

revision = "x4y5z6a7b8c9"
down_revision = "w3x4y5z6a7b8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_column("campaign_storylines", "narrative_style")


def downgrade() -> None:
    op.add_column(
        "campaign_storylines",
        sa.Column("narrative_style", sa.Text(), nullable=True),
    )
