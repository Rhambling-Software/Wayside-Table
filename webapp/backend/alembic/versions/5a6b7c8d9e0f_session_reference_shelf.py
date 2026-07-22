"""Session Reference Shelf: shelf_cards table (#239)

Adds the ``shelf_cards`` table — per-session cards on a GM's reference shelf. A
card references a GM Workbench ``GenerationResult`` or a wiki ``LoreEntry`` (or
is a free ``note``) and carries a self-sufficient ``snapshot`` so it survives
retention pruning / source deletion — the source FKs are ON DELETE SET NULL. The
card owns its board ``position`` (never auto-reflowed), ``tonight_notes``, and
an optional ``scene``.

``card_kind`` is plain TEXT + a CHECK constraint (not a PG enum), matching this
repo's convention.

Revision ID: 5a6b7c8d9e0f
Revises: f0a1b2c3d4e5
Create Date: 2026-07-22

"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import UUID

revision = "5a6b7c8d9e0f"
down_revision = "f0a1b2c3d4e5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "shelf_cards",
        sa.Column("id", UUID(as_uuid=True), nullable=False),
        sa.Column("session_id", UUID(as_uuid=True), nullable=False),
        sa.Column("card_kind", sa.Text(), nullable=False),
        sa.Column("generation_result_id", UUID(as_uuid=True), nullable=True),
        sa.Column("lore_entry_id", UUID(as_uuid=True), nullable=True),
        sa.Column(
            "snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "position",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("tonight_notes", sa.Text(), nullable=True),
        sa.Column("scene", sa.Text(), nullable=True),
        sa.Column("created_by", UUID(as_uuid=True), nullable=True),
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
        sa.ForeignKeyConstraint(["session_id"], ["sessions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["generation_result_id"], ["generation_results.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["lore_entry_id"], ["lore_entries.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "card_kind IN ('generation', 'lore', 'note')",
            name="ck_shelf_cards_card_kind",
        ),
    )
    op.create_index(
        op.f("ix_shelf_cards_session_id"),
        "shelf_cards",
        ["session_id"],
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_shelf_cards_session_id"), table_name="shelf_cards")
    op.drop_table("shelf_cards")
