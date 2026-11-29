"""The party ledger and Foundry (#1464, D373, D374).

* ``foundry_links.ledger`` JSONB: for a linked character, the coins and
  carried items Foundry last reported, the coin total the ledger expects
  Foundry to hold, what is waiting to be sent, and the quantity last sent for
  each ledger item;
* ``loot_entries.foundry_item_id``: the item a ledger line is in its holder's
  Foundry actor, once known;
* ``gold_ledger_entries.foundry_origin`` (CHECK ``change``/``opening``): a
  movement Foundry made, which is never sent back;
* ``foundry_suggestions``: what Foundry shows that the ledger doesn't, for the
  GM to accept or dismiss. One row per character, kind and item (a dismissal
  is remembered by keeping its row).

Revision ID: f1464a1b2c3d
Revises: e9007a1b2c3d
Create Date: 2026-11-29

**Downgrade** drops the table and the three columns; nothing else refers to
them.
"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "f1464a1b2c3d"
down_revision = "e9007a1b2c3d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE foundry_links ADD COLUMN IF NOT EXISTS ledger JSONB")
    op.execute(
        "ALTER TABLE loot_entries ADD COLUMN IF NOT EXISTS foundry_item_id TEXT"
    )
    op.execute(
        "ALTER TABLE gold_ledger_entries ADD COLUMN IF NOT EXISTS foundry_origin TEXT"
    )
    op.execute(
        "ALTER TABLE gold_ledger_entries "
        "ADD CONSTRAINT ck_gold_ledger_entries_foundry_origin "
        "CHECK (foundry_origin IS NULL OR foundry_origin IN ('change', 'opening'))"
    )
    op.execute(
        """
        CREATE TABLE foundry_suggestions (
            id UUID PRIMARY KEY,
            campaign_id UUID NOT NULL
                REFERENCES campaigns(id) ON DELETE CASCADE,
            character_id UUID NOT NULL
                REFERENCES campaign_characters(id) ON DELETE CASCADE,
            kind TEXT NOT NULL,
            item_key TEXT NOT NULL,
            foundry_item_id TEXT,
            loot_entry_id UUID REFERENCES loot_entries(id) ON DELETE CASCADE,
            from_character_id UUID
                REFERENCES campaign_characters(id) ON DELETE CASCADE,
            name TEXT NOT NULL,
            qty INTEGER NOT NULL DEFAULT 1,
            status TEXT NOT NULL DEFAULT 'pending',
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            decided_at TIMESTAMPTZ,
            decided_by_id UUID REFERENCES users(id) ON DELETE SET NULL,
            CONSTRAINT ck_foundry_suggestions_kind
                CHECK (kind IN ('gained', 'removed', 'moved')),
            CONSTRAINT ck_foundry_suggestions_status
                CHECK (status IN ('pending', 'accepted', 'dismissed')),
            CONSTRAINT uq_foundry_suggestions_item
                UNIQUE (character_id, kind, item_key)
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_foundry_suggestions_character_id "
        "ON foundry_suggestions (character_id)"
    )
    op.execute(
        "CREATE INDEX ix_foundry_suggestions_campaign_status "
        "ON foundry_suggestions (campaign_id, status)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS foundry_suggestions")
    op.execute(
        "ALTER TABLE gold_ledger_entries "
        "DROP CONSTRAINT IF EXISTS ck_gold_ledger_entries_foundry_origin"
    )
    op.execute("ALTER TABLE gold_ledger_entries DROP COLUMN IF EXISTS foundry_origin")
    op.execute("ALTER TABLE loot_entries DROP COLUMN IF EXISTS foundry_item_id")
    op.execute("ALTER TABLE foundry_links DROP COLUMN IF EXISTS ledger")
