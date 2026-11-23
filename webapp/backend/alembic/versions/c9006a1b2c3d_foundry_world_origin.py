"""The origin a Foundry world was paired from (#1428).

``foundry_worlds.origin`` is the ``https://host[:port]`` the world's module
reported when a GM paired it. The server fetches a linked character's portrait
only from this origin, never from what a later socket says its Origin is.
Nullable: a world paired before this has none and fetches nothing until it is
paired again.

``local_network_trusted_at`` / ``local_network_trusted_by_id``: an
administrator's per-world approval for a portrait to be fetched from a private
address (a Foundry on the home network), and ``local_network_trusted_origin``,
the origin the administrator saw when approving, so approval never carries to
another. Cleared by re-pairing.

Downgrade drops the column.

Revision ID: c9006a1b2c3d
Revises: d9006a1b2c3d
Create Date: 2026-11-23

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "c9006a1b2c3d"
down_revision = "d9006a1b2c3d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE foundry_worlds ADD COLUMN IF NOT EXISTS origin TEXT")
    op.execute(
        "ALTER TABLE foundry_worlds "
        "ADD COLUMN IF NOT EXISTS local_network_trusted_at TIMESTAMPTZ"
    )
    op.execute(
        "ALTER TABLE foundry_worlds "
        "ADD COLUMN IF NOT EXISTS local_network_trusted_origin TEXT"
    )
    op.execute(
        "ALTER TABLE foundry_worlds ADD COLUMN IF NOT EXISTS "
        "local_network_trusted_by_id UUID REFERENCES users(id) ON DELETE SET NULL"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE foundry_worlds "
        "DROP COLUMN IF EXISTS local_network_trusted_origin"
    )
    op.execute(
        "ALTER TABLE foundry_worlds DROP COLUMN IF EXISTS local_network_trusted_by_id"
    )
    op.execute(
        "ALTER TABLE foundry_worlds DROP COLUMN IF EXISTS local_network_trusted_at"
    )
    op.execute("ALTER TABLE foundry_worlds DROP COLUMN IF EXISTS origin")
