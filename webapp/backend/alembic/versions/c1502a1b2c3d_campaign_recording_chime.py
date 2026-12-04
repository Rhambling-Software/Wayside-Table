"""Whether the bot plays chimes in the voice channel (#1502).

* ``campaigns.recording_chime``: BOOLEAN NOT NULL, default true. The bot's soft
  chimes when a recording is ready, stops or runs into trouble. A cue for the
  table, never a consent gate.

Revision ID: c1502a1b2c3d
Revises: a1491b2c3d4e
Create Date: 2026-12-04

**Downgrade** drops the column; nothing else refers to it.
"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "c1502a1b2c3d"
down_revision = "a1491b2c3d4e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE campaigns "
        "ADD COLUMN IF NOT EXISTS recording_chime BOOLEAN NOT NULL DEFAULT true"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE campaigns DROP COLUMN IF EXISTS recording_chime")
