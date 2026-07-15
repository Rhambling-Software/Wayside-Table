"""lore entry image_url

Revision ID: t0u1v2w3x4y5
Revises: s9t0u1v2w3x4
Create Date: 2026-04-23

"""

from alembic import op
import sqlalchemy as sa


revision = "t0u1v2w3x4y5"
down_revision = "s9t0u1v2w3x4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("lore_entries", sa.Column("image_url", sa.Text, nullable=True))


def downgrade() -> None:
    op.drop_column("lore_entries", "image_url")
