"""Foundry users, and who each one is in Quest Board (#1427, D368).

``foundry_users`` is the latest snapshot of a world's users (Foundry id, name,
GM or not) and the member each is linked to (``member_user_id``, with
``link_source`` ``auto`` or ``gm``, the same two sources as a character's
link). ``foundry_actors.owner_ids`` holds the Foundry user ids that own each
actor, which is how an owner is matched to the member whose character the actor
is linked to. ``foundry_events`` gains ``author_user_id`` (the Foundry user who typed or
rolled it), and the members they and a whisper's recipients were *when the
event arrived*: ``author_member_id`` and ``party_member_ids``, so a later
relink cannot move an old line or whisper to someone else.

Raw SQL rather than ``op.create_table`` (house style). Plain text with a CHECK.

**Downgrade** drops the table and the columns. The audience column is
unchanged, so every whisper is GMs-only again; the links are lost, and the next
snapshot links by ownership again.

Revision ID: d9006a1b2c3d
Revises: c8005a1b2c3d
Create Date: 2026-11-23

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "d9006a1b2c3d"
down_revision = "c8005a1b2c3d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS foundry_users (
            id UUID PRIMARY KEY,
            campaign_id UUID NOT NULL
                REFERENCES campaigns(id) ON DELETE CASCADE,
            world_id UUID NOT NULL
                REFERENCES foundry_worlds(id) ON DELETE CASCADE,
            user_id TEXT NOT NULL,
            name TEXT NOT NULL,
            is_gm BOOLEAN NOT NULL DEFAULT FALSE,
            member_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
            link_source TEXT,
            erasure_member_user_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
            whisper_access BOOLEAN NOT NULL DEFAULT FALSE,
            synced_at TIMESTAMPTZ NOT NULL,
            CONSTRAINT uq_foundry_users_world_user UNIQUE (world_id, user_id),
            CONSTRAINT ck_foundry_users_link_source
                CHECK (link_source IN ('auto', 'gm'))
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_foundry_users_campaign_id "
        "ON foundry_users (campaign_id)"
    )
    op.execute(
        "ALTER TABLE foundry_actors "
        "ADD COLUMN IF NOT EXISTS owner_ids JSONB NOT NULL DEFAULT '[]'::jsonb"
    )
    op.execute(
        "ALTER TABLE foundry_events "
        "ADD COLUMN IF NOT EXISTS author_user_id VARCHAR(64), "
        "ADD COLUMN IF NOT EXISTS author_member_id UUID "
        "REFERENCES users(id) ON DELETE SET NULL, "
        "ADD COLUMN IF NOT EXISTS party_member_ids JSONB"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE foundry_events "
        "DROP COLUMN IF EXISTS party_member_ids, "
        "DROP COLUMN IF EXISTS author_member_id, "
        "DROP COLUMN IF EXISTS author_user_id"
    )
    op.execute("ALTER TABLE foundry_actors DROP COLUMN IF EXISTS owner_ids")
    op.execute("DROP TABLE IF EXISTS foundry_users")
