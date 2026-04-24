"""drop narrative_style from campaign_storylines

Revision ID: z6a7b8c9d0e1
Revises: y5z6a7b8c9d0
Create Date: 2026-04-24

"""
from alembic import op
import sqlalchemy as sa

revision = "z6a7b8c9d0e1"
down_revision = "y5z6a7b8c9d0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_column("campaign_storylines", "narrative_style")


def downgrade() -> None:
    op.add_column(
        "campaign_storylines",
        sa.Column("narrative_style", sa.Text(), nullable=True),
    )
