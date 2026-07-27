"""shelf reveal-to-table (#245)

Adds the ``shelf_reveals`` table (one row per showing of a card to the players,
with the shown text frozen at reveal time) plus ``shelf_cards.player_text`` —
the persistent player-safe layer the GM authors alongside the GM-only card.

Revision ID: d9e0f1a2b3c4
Revises: c8d9e0f1a2b3
Create Date: 2026-07-27

"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "d9e0f1a2b3c4"
down_revision = "c8d9e0f1a2b3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "shelf_cards",
        sa.Column("player_text", sa.Text(), nullable=True),
    )

    op.create_table(
        "shelf_reveals",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("shelf_card_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("player_text", sa.Text(), nullable=False),
        sa.Column(
            "targets",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("revealed_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "revealed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["session_id"], ["sessions.id"], ondelete="CASCADE"),
        # SET NULL, not CASCADE: discarding the card in the end-of-session sweep
        # must not erase the record of what the table was shown.
        sa.ForeignKeyConstraint(
            ["shelf_card_id"], ["shelf_cards.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["revealed_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_shelf_reveals_session_id", "shelf_reveals", ["session_id"])
    # The player view's only query: this session's live reveals, newest first.
    op.create_index(
        "ix_shelf_reveals_session_live",
        "shelf_reveals",
        ["session_id", "revealed_at"],
        postgresql_where=sa.text("revoked_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_shelf_reveals_session_live", table_name="shelf_reveals")
    op.drop_index("ix_shelf_reveals_session_id", table_name="shelf_reveals")
    op.drop_table("shelf_reveals")
    op.drop_column("shelf_cards", "player_text")
