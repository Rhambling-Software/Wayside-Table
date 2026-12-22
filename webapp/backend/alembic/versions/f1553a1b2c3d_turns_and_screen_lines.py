"""Turns (#1553) and lines and veils on the shared screen (#1555).

* ``session_fights``: the one fight a session is running, only while it runs
  (ending it deletes the row). ``source`` is TEXT + CHECK ``quest_board`` /
  ``foundry``; ``entries`` is JSONB in turn order.
* ``sessions.screen_lines_shown_at``: when the GM put the table's lines and
  veils on the shared screen; NULL while they are down.

Revision ID: f1553a1b2c3d
Revises: f1552a1b2c3d
Create Date: 2026-12-22

**Downgrade** drops the table and the column.
"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "f1553a1b2c3d"
down_revision = "f1552a1b2c3d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE session_fights (
            id UUID PRIMARY KEY,
            session_id UUID NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
            source TEXT NOT NULL,
            foundry_combat_id TEXT,
            round INTEGER NOT NULL DEFAULT 1,
            current TEXT,
            entries JSONB NOT NULL DEFAULT '[]'::jsonb,
            started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_session_fights_session UNIQUE (session_id),
            CONSTRAINT ck_session_fights_source
                CHECK (source IN ('quest_board', 'foundry'))
        )
        """
    )
    op.execute(
        "ALTER TABLE sessions ADD COLUMN IF NOT EXISTS "
        "screen_lines_shown_at TIMESTAMPTZ"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE sessions DROP COLUMN IF EXISTS screen_lines_shown_at")
    op.execute("DROP TABLE IF EXISTS session_fights")
