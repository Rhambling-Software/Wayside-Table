"""lore proposal targets

Revision ID: e4f5a6b7c8d9
Revises: j8k9l0m1n2o3
Create Date: 2026-04-21 01:30:00.000000

Adds a nullable self-reference on lore_entries so bot-generated proposals can
target an existing approved entry for reviewable updates instead of always
creating duplicates.
"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "e4f5a6b7c8d9"
down_revision = "j8k9l0m1n2o3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "lore_entries",
        sa.Column("proposed_for_entry_id", sa.UUID(), nullable=True),
    )
    op.create_index(
        "ix_lore_entries_proposed_for_entry_id",
        "lore_entries",
        ["proposed_for_entry_id"],
    )
    op.create_foreign_key(
        "fk_lore_entries_proposed_for_entry_id",
        "lore_entries",
        "lore_entries",
        ["proposed_for_entry_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_lore_entries_proposed_for_entry_id",
        "lore_entries",
        type_="foreignkey",
    )
    op.drop_index(
        "ix_lore_entries_proposed_for_entry_id",
        table_name="lore_entries",
    )
    op.drop_column("lore_entries", "proposed_for_entry_id")
