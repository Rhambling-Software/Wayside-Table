"""The Foundry connection: paired worlds and their GMs' tokens (#5, #6).

``foundry_worlds`` is one row per campaign (unique ``campaign_id``);
``foundry_tokens`` is one row per Foundry GM who paired, holding only the
sha256 hex of the token. Plain text columns throughout: no enums, so nothing
to create or drop beyond the tables. Contract: docs/design/foundry-connection.md.

Raw SQL rather than ``op.create_table`` (house style, see the other tables).

**Downgrade** drops both tables, so every pairing is lost; the Foundry GMs must
pair again after an upgrade.

Revision ID: f5001a1b2c3d
Revises: d958c0a1b2c3
Create Date: 2026-11-07

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "f5001a1b2c3d"
down_revision = "d958c0a1b2c3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS foundry_worlds (
            id UUID PRIMARY KEY,
            campaign_id UUID NOT NULL
                REFERENCES campaigns(id) ON DELETE CASCADE,
            world_id TEXT NOT NULL,
            world_title TEXT NOT NULL,
            system_id TEXT NOT NULL,
            system_version TEXT NOT NULL,
            core_version TEXT NOT NULL,
            module_version TEXT NOT NULL,
            paired_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            paired_by_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
            last_seen_at TIMESTAMPTZ,
            CONSTRAINT uq_foundry_worlds_campaign_id UNIQUE (campaign_id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS foundry_tokens (
            id UUID PRIMARY KEY,
            world_id UUID NOT NULL
                REFERENCES foundry_worlds(id) ON DELETE CASCADE,
            campaign_id UUID NOT NULL
                REFERENCES campaigns(id) ON DELETE CASCADE,
            token_hash TEXT NOT NULL,
            foundry_user_id TEXT NOT NULL,
            foundry_user_name TEXT NOT NULL,
            paired_by_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            last_seen_at TIMESTAMPTZ,
            revoked_at TIMESTAMPTZ,
            CONSTRAINT uq_foundry_tokens_token_hash UNIQUE (token_hash)
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_foundry_tokens_campaign_id "
        "ON foundry_tokens (campaign_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_foundry_tokens_world_id "
        "ON foundry_tokens (world_id)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS foundry_tokens")
    op.execute("DROP TABLE IF EXISTS foundry_worlds")
