"""Why a session was cancelled, and how long it was recorded for (D101, Q-14)

Five nullable columns on ``sessions``, no backfill:

- ``cancel_reason`` TEXT — the GM's words "for the people you are telling"
  (D101). At most 500 characters; the request schema enforces that, as it
  does for every other free-text field on a session.
- ``cancelled_at`` TIMESTAMPTZ and ``cancelled_by_id`` UUID → ``users``
  ``ON DELETE SET NULL`` — when, and by whom. A deleted account leaves the
  cancellation standing with nobody named, as ``content_approved_by_id`` does.
- ``uncancelled_at`` TIMESTAMPTZ — set when a cancelled session is put back on
  the calendar. The three columns above are kept rather than wiped, because
  "why it was called off stays in its history"; this one says that it was.
- ``recorded_seconds`` INTEGER — the recording's length, from the
  ``duration_seconds`` the bot's audio upload already sends (Q-14).

Sessions cancelled before this revision keep NULLs: when they were cancelled
and by whom were never recorded, and inventing either would be a claim the
page then repeats. The same for sessions recorded before it.

**Downgrade** drops all five. Older code reads none of them.

Revision ID: d7e8f9a0b1c3
Revises: e1f2a3b4c5d6
Create Date: 2026-09-24

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "d7e8f9a0b1c3"
down_revision = "e1f2a3b4c5d6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE sessions ADD COLUMN IF NOT EXISTS cancel_reason TEXT")
    op.execute("ALTER TABLE sessions ADD COLUMN IF NOT EXISTS cancelled_at TIMESTAMPTZ")
    op.execute(
        "ALTER TABLE sessions ADD COLUMN IF NOT EXISTS cancelled_by_id UUID "
        "REFERENCES users(id) ON DELETE SET NULL"
    )
    op.execute(
        "ALTER TABLE sessions ADD COLUMN IF NOT EXISTS uncancelled_at TIMESTAMPTZ"
    )
    op.execute("ALTER TABLE sessions ADD COLUMN IF NOT EXISTS recorded_seconds INTEGER")


def downgrade() -> None:
    op.execute("ALTER TABLE sessions DROP COLUMN IF EXISTS recorded_seconds")
    op.execute("ALTER TABLE sessions DROP COLUMN IF EXISTS uncancelled_at")
    op.execute("ALTER TABLE sessions DROP COLUMN IF EXISTS cancelled_by_id")
    op.execute("ALTER TABLE sessions DROP COLUMN IF EXISTS cancelled_at")
    op.execute("ALTER TABLE sessions DROP COLUMN IF EXISTS cancel_reason")
