"""milestone icon column

Revision ID: c1d2e3f4a5b6
Revises: b0c1d2e3f4a5
Create Date: 2026-03-20

Changes:
  milestones — add icon (nullable Text) for graphical timeline indicators
"""

from alembic import op
import sqlalchemy as sa

revision = "c1d2e3f4a5b6"
down_revision = "b0c1d2e3f4a5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "milestones",
        sa.Column("icon", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("milestones", "icon")
