"""lore entry soft delete (#408)

Revision ID: e3f4a5b6c7d9
Revises: d2e3f4a5b6c8
Create Date: 2026-08-31

Deleting a wiki entry was a hard delete, and `lore_entry_versions.lore_entry_id`
is ON DELETE CASCADE — so the entry's entire edit history went with it, in the
same statement. A GM who deleted what they thought was a duplicate and realised
afterwards it was the canonical entry with months of accumulated lore had
nothing to recover from: not the entry, and not the version list that would
have let them reconstruct it by hand.

`deleted_at` makes the delete reversible for a grace period. The row and its
versions stay exactly where they are; reads exclude it; a scheduled purge does
the real deletion once the window closes.

Nullable with no backfill: NULL means "not deleted", which is true of every
existing row.

The partial index matters more than it looks. Every list query now carries
`deleted_at IS NULL`, and a partial index on the live rows keeps those queries
on the same footing they had before soft-delete existed, while staying small —
it indexes only the rows anyone reads.
"""

import sqlalchemy as sa
from alembic import op

revision = "e3f4a5b6c7d9"
down_revision = "d2e3f4a5b6c8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "lore_entries",
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "lore_entries",
        sa.Column(
            "deleted_by_id",
            sa.dialects.postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    # Live rows only: the trash is small and read rarely, the live set is what
    # every wiki list, search and export query hits.
    op.create_index(
        "ix_lore_entries_campaign_live",
        "lore_entries",
        ["campaign_id"],
        unique=False,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    # The purge sweeps by age across all campaigns, so it wants the opposite.
    op.create_index(
        "ix_lore_entries_deleted_at",
        "lore_entries",
        ["deleted_at"],
        unique=False,
        postgresql_where=sa.text("deleted_at IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_lore_entries_deleted_at", table_name="lore_entries")
    op.drop_index("ix_lore_entries_campaign_live", table_name="lore_entries")
    op.drop_column("lore_entries", "deleted_by_id")
    op.drop_column("lore_entries", "deleted_at")
