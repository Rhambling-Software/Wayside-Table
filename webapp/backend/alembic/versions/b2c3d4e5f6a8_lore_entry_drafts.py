"""lore entry drafts (LLM rephrase / proposal-merge review)

Revision ID: b2c3d4e5f6a8
Revises: a1b2c3d4e5f7
Create Date: 2026-05-07

Changes:
  loredraftstatus enum — new
  lore_entry_drafts — new table; one in-progress LLM draft per lore entry
"""

from alembic import op


revision = "b2c3d4e5f6a8"
down_revision = "a1b2c3d4e5f7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        DO $$ BEGIN
            CREATE TYPE loredraftstatus AS ENUM ('generating', 'ready', 'failed');
        EXCEPTION WHEN duplicate_object THEN NULL;
        END $$;
    """)

    op.execute("""
        CREATE TABLE IF NOT EXISTS lore_entry_drafts (
            id UUID PRIMARY KEY,
            lore_entry_id UUID NOT NULL REFERENCES lore_entries(id) ON DELETE CASCADE,
            source_proposal_id UUID REFERENCES lore_entries(id) ON DELETE SET NULL,
            status loredraftstatus NOT NULL DEFAULT 'generating',
            current_title TEXT NOT NULL,
            current_pronouns TEXT,
            current_body TEXT NOT NULL DEFAULT '',
            current_linked_session_id UUID REFERENCES sessions(id) ON DELETE SET NULL,
            iteration_count INTEGER NOT NULL DEFAULT 0,
            last_directive TEXT,
            last_error TEXT,
            requested_by UUID REFERENCES users(id) ON DELETE SET NULL,
            requested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_lore_entry_drafts_entry_id UNIQUE (lore_entry_id)
        )
    """)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS lore_entry_drafts")
    op.execute("DROP TYPE IF EXISTS loredraftstatus")
