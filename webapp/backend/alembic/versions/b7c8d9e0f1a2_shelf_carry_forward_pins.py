"""shelf carry-forward pins (#254)

Adds the ``shelf_pins`` table (campaign-level carry-forward intervals) plus
``shelf_cards.pin_id`` / ``shelf_cards.notes_harvested_at`` and the
one-wiki-card-per-session partial unique index.

Revision ID: b7c8d9e0f1a2
Revises: 5a6b7c8d9e0f
Create Date: 2026-07-22

"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "b7c8d9e0f1a2"
down_revision = "5a6b7c8d9e0f"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "shelf_pins",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("campaign_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("card_kind", sa.Text(), nullable=False),
        sa.Column(
            "generation_result_id", postgresql.UUID(as_uuid=True), nullable=True
        ),
        sa.Column("lore_entry_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("start_session_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("end_session_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["campaign_id"], ["campaigns.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["generation_result_id"], ["generation_results.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["lore_entry_id"], ["lore_entries.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["start_session_id"], ["sessions.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["end_session_id"], ["sessions.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "card_kind IN ('generation', 'lore', 'note')",
            name="ck_shelf_pins_card_kind",
        ),
    )
    op.create_index("ix_shelf_pins_campaign_id", "shelf_pins", ["campaign_id"])
    op.create_index(
        "ix_shelf_pins_start_session_id", "shelf_pins", ["start_session_id"]
    )

    op.add_column(
        "shelf_cards",
        sa.Column("pin_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "shelf_cards",
        sa.Column("notes_harvested_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_shelf_cards_pin_id",
        "shelf_cards",
        "shelf_pins",
        ["pin_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_shelf_cards_pin_id", "shelf_cards", ["pin_id"])

    # Collapse any pre-existing duplicate wiki cards (same session + lore entry)
    # before enforcing uniqueness — keep the earliest, drop the rest.
    op.execute(
        """
        DELETE FROM shelf_cards a USING shelf_cards b
        WHERE a.lore_entry_id IS NOT NULL
          AND a.lore_entry_id = b.lore_entry_id
          AND a.session_id = b.session_id
          AND (a.created_at > b.created_at
               OR (a.created_at = b.created_at AND a.ctid > b.ctid))
        """
    )
    op.create_index(
        "uq_shelf_cards_session_lore",
        "shelf_cards",
        ["session_id", "lore_entry_id"],
        unique=True,
        postgresql_where=sa.text("lore_entry_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_shelf_cards_session_lore", table_name="shelf_cards")
    op.drop_index("ix_shelf_cards_pin_id", table_name="shelf_cards")
    op.drop_constraint("fk_shelf_cards_pin_id", "shelf_cards", type_="foreignkey")
    op.drop_column("shelf_cards", "notes_harvested_at")
    op.drop_column("shelf_cards", "pin_id")
    op.drop_index("ix_shelf_pins_start_session_id", table_name="shelf_pins")
    op.drop_index("ix_shelf_pins_campaign_id", table_name="shelf_pins")
    op.drop_table("shelf_pins")
