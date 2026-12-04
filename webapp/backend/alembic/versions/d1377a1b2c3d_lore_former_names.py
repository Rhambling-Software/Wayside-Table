"""Former names on a wiki page (#1377).

* ``lore_entry_aliases.kind``: TEXT NOT NULL, default ``alias``, CHECK
  ``alias``/``former``. A former name is the old name of a thing that was
  renamed (a character who changed their name): it matters to the story but
  is controlled, so it is not autolinked, searched or offered.
* ``lore_entry_aliases.audience``: nullable JSONB, the same wire shape a page
  fact's audience uses. A former name with no audience is the GMs' only.

Revision ID: d1377a1b2c3d
Revises: c1502a1b2c3d
Create Date: 2026-12-04

**Downgrade** deletes the former-name rows first (as plain aliases they would
make a hidden name public), then drops the constraint and both columns.
"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "d1377a1b2c3d"
down_revision = "c1502a1b2c3d"
branch_labels = None
depends_on = None


_TABLE = "ALTER TABLE lore_entry_aliases"
_KIND_CHECK = "ck_lore_entry_aliases_kind"


def upgrade() -> None:
    op.execute(f"{_TABLE} ADD COLUMN IF NOT EXISTS kind TEXT NOT NULL DEFAULT 'alias'")
    op.execute(f"{_TABLE} ADD COLUMN IF NOT EXISTS audience JSONB")
    op.execute(f"{_TABLE} DROP CONSTRAINT IF EXISTS {_KIND_CHECK}")
    op.execute(
        f"{_TABLE} ADD CONSTRAINT {_KIND_CHECK} CHECK (kind IN ('alias', 'former'))"
    )


def downgrade() -> None:
    op.execute("DELETE FROM lore_entry_aliases WHERE kind = 'former'")
    op.execute(f"{_TABLE} DROP CONSTRAINT IF EXISTS {_KIND_CHECK}")
    op.execute(f"{_TABLE} DROP COLUMN IF EXISTS audience")
    op.execute(f"{_TABLE} DROP COLUMN IF EXISTS kind")
