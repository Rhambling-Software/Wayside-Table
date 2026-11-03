"""The page's infobox: a caption, a map as the picture, dismissed facts (#1279)

Three columns on ``lore_entries``:

* ``image_caption`` TEXT NULL, the line under the picture or map.
* ``image_map_id`` UUID NULL, a map shown as the page's picture, FK
  ``maps.id`` ON DELETE SET NULL (D321).
* ``facts_dismissed`` JSONB NOT NULL DEFAULT ``'[]'``, the suggested fact
  labels a GM removed from the page (D319): never offered again.

**Downgrade drops the three columns** (the caption, the chosen map and the
dismissed labels are lost; the pictures and the facts themselves stay).

Revision ID: e1279a0b1c2d
Revises: d1321c0e5a7b
Create Date: 2026-11-03

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "e1279a0b1c2d"
down_revision = "d1321c0e5a7b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE lore_entries ADD COLUMN IF NOT EXISTS image_caption TEXT")
    op.execute(
        "ALTER TABLE lore_entries ADD COLUMN IF NOT EXISTS image_map_id UUID "
        "REFERENCES maps (id) ON DELETE SET NULL"
    )
    op.execute(
        "ALTER TABLE lore_entries ADD COLUMN IF NOT EXISTS facts_dismissed JSONB "
        "NOT NULL DEFAULT '[]'::jsonb"
    )


def downgrade() -> None:
    """Drops the caption, the chosen map and the dismissed labels."""
    op.execute("ALTER TABLE lore_entries DROP COLUMN IF EXISTS facts_dismissed")
    op.execute("ALTER TABLE lore_entries DROP COLUMN IF EXISTS image_map_id")
    op.execute("ALTER TABLE lore_entries DROP COLUMN IF EXISTS image_caption")
