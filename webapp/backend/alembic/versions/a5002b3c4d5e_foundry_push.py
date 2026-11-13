"""The Foundry push: the command queue and document links (#9, #146, #7).

``foundry_commands`` is what Quest Board has asked a paired world to do (D335);
``foundry_links`` is which Foundry document a Quest Board thing became, so a
second send updates instead of duplicating. Plain text columns with CHECK
constraints, not PG enums. Contract: docs/design/foundry-push.md.

Raw SQL rather than ``op.create_table`` (house style, see the other tables).
``foundry_links`` is created first: a command's ``link_id`` points at it.

**Downgrade** drops both tables, so every link and queued command is lost; a
source sent again afterwards makes a new actor rather than updating the old one.

Revision ID: a5002b3c4d5e
Revises: f5001a1b2c3d
Create Date: 2026-11-08

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "a5002b3c4d5e"
down_revision = "f5001a1b2c3d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS foundry_links (
            id UUID PRIMARY KEY,
            campaign_id UUID NOT NULL
                REFERENCES campaigns(id) ON DELETE CASCADE,
            world_id UUID NOT NULL
                REFERENCES foundry_worlds(id) ON DELETE CASCADE,
            source_type TEXT NOT NULL,
            source_id UUID NOT NULL,
            source_index INTEGER NOT NULL DEFAULT 0,
            document_type TEXT NOT NULL DEFAULT 'Actor',
            document_id TEXT NOT NULL,
            last_pushed_at TIMESTAMPTZ,
            last_push_hash TEXT,
            CONSTRAINT ck_foundry_links_doctype
                CHECK (document_type IN ('Actor')),
            CONSTRAINT ck_foundry_links_source_type
                CHECK (source_type IN
                    ('generation_result', 'lore_entry', 'reference_entry')),
            CONSTRAINT uq_foundry_links_source UNIQUE
                (world_id, source_type, source_id, source_index, document_type)
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_foundry_links_campaign_id "
        "ON foundry_links (campaign_id)"
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS foundry_commands (
            id UUID PRIMARY KEY,
            campaign_id UUID NOT NULL
                REFERENCES campaigns(id) ON DELETE CASCADE,
            kind TEXT NOT NULL,
            payload JSONB NOT NULL,
            source_type TEXT NOT NULL,
            source_id UUID NOT NULL,
            source_index INTEGER NOT NULL DEFAULT 0,
            link_id UUID REFERENCES foundry_links(id) ON DELETE SET NULL,
            label TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'queued',
            attempts INTEGER NOT NULL DEFAULT 0,
            sent_at TIMESTAMPTZ,
            done_at TIMESTAMPTZ,
            result JSONB,
            error_code TEXT,
            error TEXT,
            created_by_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            expires_at TIMESTAMPTZ NOT NULL,
            CONSTRAINT ck_foundry_commands_kind
                CHECK (kind IN ('create_actor', 'update_actor')),
            CONSTRAINT ck_foundry_commands_source_type
                CHECK (source_type IN
                    ('generation_result', 'lore_entry', 'reference_entry')),
            CONSTRAINT ck_foundry_commands_status
                CHECK (status IN ('queued', 'sent', 'done', 'failed', 'cancelled'))
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_foundry_commands_campaign_status "
        "ON foundry_commands (campaign_id, status)"
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_foundry_commands_active_source "
        "ON foundry_commands (campaign_id, source_type, source_id, source_index) "
        "WHERE status IN ('queued', 'sent')"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS foundry_commands")
    op.execute("DROP TABLE IF EXISTS foundry_links")
