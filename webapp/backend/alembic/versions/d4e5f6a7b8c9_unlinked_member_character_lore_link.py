"""Preserve imported character wiki links on unlinked member stubs.

Revision ID: d4e5f6a7b8c9
Revises: c9d0e1f2a3b4
Create Date: 2026-05-04 00:00:00.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = "d4e5f6a7b8c9"
down_revision = "c9d0e1f2a3b4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "unlinked_members",
        sa.Column(
            "character_lore_entry_id", postgresql.UUID(as_uuid=True), nullable=True
        ),
    )
    op.create_foreign_key(
        "fk_unlinked_members_character_lore_entry_id_lore_entries",
        "unlinked_members",
        "lore_entries",
        ["character_lore_entry_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_unlinked_members_character_lore_entry_id_lore_entries",
        "unlinked_members",
        type_="foreignkey",
    )
    op.drop_column("unlinked_members", "character_lore_entry_id")
