"""drop narrative_style from campaign_storylines

Revision ID: z6a7b8c9d0e1
Revises: y5z6a7b8c9d0
Create Date: 2026-04-24

"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "z6a7b8c9d0e1"
down_revision = "y5z6a7b8c9d0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    if "campaign_storylines" not in inspector.get_table_names():
        return
    column_names = {
        column["name"] for column in inspector.get_columns("campaign_storylines")
    }
    if "narrative_style" in column_names:
        op.drop_column("campaign_storylines", "narrative_style")


def downgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    if "campaign_storylines" not in inspector.get_table_names():
        return
    column_names = {
        column["name"] for column in inspector.get_columns("campaign_storylines")
    }
    if "narrative_style" not in column_names:
        op.add_column(
            "campaign_storylines",
            sa.Column("narrative_style", sa.Text(), nullable=True),
        )
