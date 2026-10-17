"""A GM can change who was involved when rewording an event (#1190).

Two nullable array columns, both additive:

* ``session_pending_corrections.actors``: the people the GM set on a saved
  reword. NULL leaves the event's people alone; an empty array is the event
  with nobody.
* ``session_beats.gm_original_actors``: who the model said was involved, kept on
  a recomposed run's copy of an event whose people the GM changed, so the pair
  stays together as the original wording does. NULL when the people are the
  model's own.

Existing rows read NULL, which is what they meant: nothing was changed.

**Downgrade** drops both columns; nothing else refers to them.

Revision ID: a1190e7e0a01
Revises: f1187a1b2c3d
Create Date: 2026-10-17

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "a1190e7e0a01"
down_revision = "f1187a1b2c3d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE session_pending_corrections ADD COLUMN actors TEXT[]")
    op.execute("ALTER TABLE session_beats ADD COLUMN gm_original_actors TEXT[]")


def downgrade() -> None:
    op.execute("ALTER TABLE session_beats DROP COLUMN IF EXISTS gm_original_actors")
    op.execute("ALTER TABLE session_pending_corrections DROP COLUMN IF EXISTS actors")
