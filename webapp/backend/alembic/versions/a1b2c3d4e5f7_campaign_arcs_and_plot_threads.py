"""campaign arcs and plot threads

Revision ID: a1b2c3d4e5f7
Revises: a7b8c9d0e1f2
Create Date: 2026-05-05

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "a1b2c3d4e5f7"
down_revision = "a7b8c9d0e1f2"
branch_labels = None
depends_on = None

# Use create_type=False so SQLAlchemy doesn't try to CREATE TYPE itself;
# we manage the enum lifecycle with raw SQL (per project convention).
_arcstatus = postgresql.ENUM("planned", "active", "concluded", name="arcstatus", create_type=False)


def upgrade() -> None:
    op.execute("""
        DO $$ BEGIN
            CREATE TYPE arcstatus AS ENUM ('planned', 'active', 'concluded');
        EXCEPTION WHEN duplicate_object THEN NULL;
        END $$;
    """)

    op.execute("""
        CREATE TABLE IF NOT EXISTS campaign_arcs (
            id UUID PRIMARY KEY,
            campaign_id UUID NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
            title TEXT NOT NULL,
            status arcstatus NOT NULL DEFAULT 'planned',
            sort_order INTEGER NOT NULL DEFAULT 0,
            notes TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_campaign_arcs_campaign_id
        ON campaign_arcs (campaign_id)
    """)

    op.execute("""
        CREATE TABLE IF NOT EXISTS plot_threads (
            id UUID PRIMARY KEY,
            campaign_id UUID NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
            title TEXT NOT NULL,
            notes TEXT,
            resolved BOOLEAN NOT NULL DEFAULT false,
            introduced_session_id UUID REFERENCES sessions(id) ON DELETE SET NULL,
            resolved_session_id UUID REFERENCES sessions(id) ON DELETE SET NULL,
            linked_lore_entry_id UUID REFERENCES lore_entries(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_plot_threads_campaign_id
        ON plot_threads (campaign_id)
    """)

    op.execute("""
        DO $$ BEGIN
            ALTER TABLE sessions ADD COLUMN beat_notes TEXT;
        EXCEPTION WHEN duplicate_column THEN NULL;
        END $$;
    """)


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
            ALTER TABLE sessions DROP COLUMN beat_notes;
        EXCEPTION WHEN undefined_column THEN NULL;
        END $$;
    """)
    op.execute("DROP INDEX IF EXISTS ix_plot_threads_campaign_id")
    op.drop_table("plot_threads")
    op.execute("DROP INDEX IF EXISTS ix_campaign_arcs_campaign_id")
    op.drop_table("campaign_arcs")
    op.execute("DROP TYPE IF EXISTS arcstatus")
