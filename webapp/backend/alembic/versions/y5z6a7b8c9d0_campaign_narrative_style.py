"""campaign narrative_style

Revision ID: y5z6a7b8c9d0
Revises: x4y5z6a7b8c9
Create Date: 2026-04-23

"""

from alembic import op
import sqlalchemy as sa


revision = "y5z6a7b8c9d0"
down_revision = "x4y5z6a7b8c9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "campaigns",
        sa.Column("narrative_style", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("campaigns", "narrative_style")
