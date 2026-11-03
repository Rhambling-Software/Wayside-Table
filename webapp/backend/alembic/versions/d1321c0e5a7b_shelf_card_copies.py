"""Copies of a creature on the shelf (D318, #1321)

``shelf_cards.copy_number`` INTEGER NOT NULL DEFAULT 1. A rules entry could be
on a session's shelf once (``uq_shelf_cards_session_reference``), so three
goblins were one card. That index becomes one over ``(session_id,
reference_entry_id, copy_number)``: the same entry can be on a shelf more than
once, each copy a card of its own with its own HP. Every card that exists is
copy 1.

**Downgrade drops the copies.** The old index allows one card per rule per
session, so every card with ``copy_number > 1`` is deleted (copy 1 stays), then
the column goes and the old index comes back.

Revision ID: d1321c0e5a7b
Revises: b1242c0d1e2f
Create Date: 2026-11-02

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "d1321c0e5a7b"
down_revision = "b1242c0d1e2f"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE shelf_cards "
        "ADD COLUMN IF NOT EXISTS copy_number INTEGER NOT NULL DEFAULT 1"
    )
    op.execute("DROP INDEX IF EXISTS uq_shelf_cards_session_reference")
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_shelf_cards_session_reference "
        "ON shelf_cards (session_id, reference_entry_id, copy_number) "
        "WHERE reference_entry_id IS NOT NULL"
    )


def downgrade() -> None:
    """Drops the copies: a card with ``copy_number > 1`` is deleted."""
    op.execute("DELETE FROM shelf_cards WHERE copy_number > 1")
    op.execute("DROP INDEX IF EXISTS uq_shelf_cards_session_reference")
    op.execute("ALTER TABLE shelf_cards DROP COLUMN IF EXISTS copy_number")
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_shelf_cards_session_reference "
        "ON shelf_cards (session_id, reference_entry_id) "
        "WHERE reference_entry_id IS NOT NULL"
    )
