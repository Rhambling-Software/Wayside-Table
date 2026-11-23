"""The origin a Foundry world was paired from (#1428).

``foundry_worlds.origin`` is the ``https://host[:port]`` the world's module
reported when a GM paired it. The server fetches a linked character's portrait
only from this origin, never from what a later socket says its Origin is.
Nullable: a world paired before this has none and fetches nothing until it is
paired again.

Downgrade drops the column.

Revision ID: c9006a1b2c3d
Revises: c7004a1b2c3d
Create Date: 2026-11-23

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "c9006a1b2c3d"
down_revision = "c7004a1b2c3d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE foundry_worlds ADD COLUMN IF NOT EXISTS origin TEXT")


def downgrade() -> None:
    op.execute("ALTER TABLE foundry_worlds DROP COLUMN IF EXISTS origin")
