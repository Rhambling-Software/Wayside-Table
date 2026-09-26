"""Rule cards, and taking a card off the shelf that sticks (lane 5, #731)

* **``card_kind`` gains ``'rule'``** on ``shelf_cards`` and ``shelf_pins``: a
  card holding a content pack's record, from Find's rules lookup (IS-177). The
  kind is TEXT + CHECK, so this swaps ``ck_shelf_cards_card_kind`` and
  ``ck_shelf_pins_card_kind``.
* **``reference_entry_id``** on both → ``reference_entries`` ON DELETE SET NULL,
  indexed: a pack's re-import deletes all of its records at once, and each
  deletion looks for cards pointing at it. The card's snapshot keeps it
  readable. ``uq_shelf_cards_session_reference`` holds a rule to one card per
  session, as ``uq_shelf_cards_session_lore`` does a wiki entry.
* **``shelf_cards.removed_at``**: taking a card off the shelf is now a soft
  delete, with an undo (D12). A hard delete let a pin put a carried card
  straight back on the next read of the shelf.

No data moves on the way up: every card on a shelf stays on it.

**Downgrade.** The old model has no rule kind and no removal. A rule card or
pin becomes a note keeping its title and text (``summary``), which is how a
note card reads, and a removed card is deleted, which is what the old code did
when a card was taken off. Lost on the way down: a rule card's link to its
record, and the undo of anything taken off.

Revision ID: c3d5e7f9a1b2
Revises: b2c4d6e8f0a1
Create Date: 2026-09-25

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "c3d5e7f9a1b2"
down_revision = "b2c4d6e8f0a1"
branch_labels = None
depends_on = None

#: ``app.models.shelf_card.SHELF_CARD_KIND_CHECK_SQL`` (a test holds them equal).
KIND_CHECK = "card_kind IN ('generation', 'lore', 'note', 'rule')"
_OLD_KIND_CHECK = "card_kind IN ('generation', 'lore', 'note')"

_TABLES = ("shelf_cards", "shelf_pins")


def _swap_kind_check(table: str, check: str) -> None:
    op.execute(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS ck_{table}_card_kind")
    op.execute(
        f"ALTER TABLE {table} ADD CONSTRAINT ck_{table}_card_kind CHECK ({check})"
    )


def upgrade() -> None:
    for table in _TABLES:
        op.execute(
            f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS reference_entry_id UUID "
            "REFERENCES reference_entries (id) ON DELETE SET NULL"
        )
        op.execute(
            f"CREATE INDEX IF NOT EXISTS ix_{table}_reference_entry_id "
            f"ON {table} (reference_entry_id)"
        )
        _swap_kind_check(table, KIND_CHECK)
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_shelf_cards_session_reference "
        "ON shelf_cards (session_id, reference_entry_id) "
        "WHERE reference_entry_id IS NOT NULL"
    )
    op.execute(
        "ALTER TABLE shelf_cards ADD COLUMN IF NOT EXISTS removed_at TIMESTAMPTZ"
    )


def downgrade() -> None:
    op.execute("DELETE FROM shelf_cards WHERE removed_at IS NOT NULL")
    op.execute("ALTER TABLE shelf_cards DROP COLUMN IF EXISTS removed_at")
    op.execute("DROP INDEX IF EXISTS uq_shelf_cards_session_reference")
    for table in _TABLES:
        op.execute(
            f"""
            UPDATE {table}
            SET card_kind = 'note',
                snapshot = jsonb_strip_nulls(jsonb_build_object(
                    'kind', 'note',
                    'title', snapshot -> 'title',
                    'summary', snapshot -> 'summary'
                ))
            WHERE card_kind = 'rule'
            """
        )
        _swap_kind_check(table, _OLD_KIND_CHECK)
        op.execute(f"DROP INDEX IF EXISTS ix_{table}_reference_entry_id")
        op.execute(f"ALTER TABLE {table} DROP COLUMN IF EXISTS reference_entry_id")
