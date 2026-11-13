"""Foundry member sync: the latest snapshot of a world's characters (#7, #8).

``foundry_actors`` is the latest snapshot of one world's player characters, as
its holder's module sent them; a snapshot replaces the world's rows.
``campaign_characters`` gains the Foundry actor each character is linked to
(``foundry_document_id``) and who made the link (``foundry_link_source``,
``auto`` or ``gm``). Contract: ``docs/design/foundry-members.md``.

Raw SQL rather than ``op.create_table`` (house style). Plain text with a CHECK,
not a PG enum.

**Downgrade** drops the table and the two columns, so every link is lost; the
next snapshot links by name again, and a GM's own choices must be made again.

Revision ID: b6003a1b2c3d
Revises: a5002b3c4d5e
Create Date: 2026-11-13

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "b6003a1b2c3d"
down_revision = "a5002b3c4d5e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS foundry_actors (
            id UUID PRIMARY KEY,
            campaign_id UUID NOT NULL
                REFERENCES campaigns(id) ON DELETE CASCADE,
            world_id UUID NOT NULL
                REFERENCES foundry_worlds(id) ON DELETE CASCADE,
            document_id TEXT NOT NULL,
            name TEXT NOT NULL,
            owners JSONB NOT NULL DEFAULT '[]'::jsonb,
            "values" JSONB NOT NULL DEFAULT '{}'::jsonb,
            synced_at TIMESTAMPTZ NOT NULL,
            CONSTRAINT uq_foundry_actors_world_document
                UNIQUE (world_id, document_id)
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_foundry_actors_campaign_id "
        "ON foundry_actors (campaign_id)"
    )
    op.execute(
        "ALTER TABLE campaign_characters "
        "ADD COLUMN IF NOT EXISTS foundry_document_id TEXT, "
        "ADD COLUMN IF NOT EXISTS foundry_link_source TEXT"
    )
    op.execute(
        "ALTER TABLE campaign_characters ADD CONSTRAINT "
        "ck_campaign_characters_foundry_link_source "
        "CHECK (foundry_link_source IN ('auto', 'gm'))"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE campaign_characters DROP CONSTRAINT IF EXISTS "
        "ck_campaign_characters_foundry_link_source"
    )
    op.execute(
        "ALTER TABLE campaign_characters "
        "DROP COLUMN IF EXISTS foundry_link_source, "
        "DROP COLUMN IF EXISTS foundry_document_id"
    )
    op.execute("DROP TABLE IF EXISTS foundry_actors")
