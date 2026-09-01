"""campaign soft delete (#405)

Revision ID: f4a5b6c7d8ea
Revises: e3f4a5b6c7d9
Create Date: 2026-09-01

Deleting a campaign was `db.delete(campaign)` followed immediately by a commit,
and 17 tables carry `ON DELETE CASCADE` back to `campaigns.id`. Every session,
transcript, summary, wiki entry, note, NPC, arc, plot thread and ledger row a
group had accumulated over months of play went in a single statement, behind a
single browser `confirm()`, available to any GM on the campaign rather than
only its creator.

`deleted_at` makes that reversible for a grace period. The row and all of its
children stay exactly where they are; the API stops serving it and the bot
stops talking about it; a scheduled purge does the real cascade once the window
closes.

Deliberately a separate column from `is_archived`, not a reuse of it. Archiving
is a lifecycle state a GM picks and can still read, export and browse. Deletion
is not a louder archive — it is a different thing with a countdown attached,
and collapsing the two would make "archive for the season" and "destroy
everything" the same database state.

Nullable with no backfill: NULL means "not deleted", which is true of every
existing row.

The partial indexes are worth the two lines. The live-set index keeps the
campaign list and every `deleted_at IS NULL` lookup on the footing they had
before soft delete existed, while indexing only rows anyone reads; the trash
index serves the purge, which sweeps by age across all campaigns and wants
exactly the opposite set.
"""

import sqlalchemy as sa
from alembic import op

revision = "f4a5b6c7d8ea"
down_revision = "e3f4a5b6c7d9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "campaigns",
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "campaigns",
        sa.Column(
            "deleted_by_id",
            sa.dialects.postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    # Live rows only — what every campaign list and membership check hits.
    op.create_index(
        "ix_campaigns_live",
        "campaigns",
        ["id"],
        unique=False,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    # The purge sweeps by age across all campaigns, so it wants the trash.
    op.create_index(
        "ix_campaigns_deleted_at",
        "campaigns",
        ["deleted_at"],
        unique=False,
        postgresql_where=sa.text("deleted_at IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_campaigns_deleted_at", table_name="campaigns")
    op.drop_index("ix_campaigns_live", table_name="campaigns")
    op.drop_column("campaigns", "deleted_by_id")
    op.drop_column("campaigns", "deleted_at")
