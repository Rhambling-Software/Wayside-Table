"""Who could read a wiki page when each old version was the page (#1644).

``lore_entry_versions.audience``: the page's audience at that time, in the shape
a fact's audience has. NULL for every version saved before this revision:
nothing recorded it, and ``app.services.wiki_history`` says what is made of that.

**Downgrade** drops the column.

Revision ID: f1644a1b2c3d
Revises: f1636a1b2c3d
Create Date: 2026-12-23

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "f1644a1b2c3d"
down_revision = "f1636a1b2c3d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE lore_entry_versions ADD COLUMN audience JSONB")


def downgrade() -> None:
    op.execute("ALTER TABLE lore_entry_versions DROP COLUMN audience")
