"""The public form of a Foundry play event that names a hidden creature (D366, #1415).

An event that names a creature the players can't see stays ``public``; players
and the summariser read it with "a creature" in place of the name. The real
name stays in ``summary``/``actor_name``/``data`` for the GMs. Three nullable
columns hold the public reading: ``public_summary`` (null means the event hides
no name and the plain columns are what players read), ``public_actor_name`` and
``public_data``.

Additive. Rows written before this keep null and read exactly as before.

**Downgrade** drops the three columns. Older code reads the plain columns for
everyone, so the downgrade first marks every row that has a public form
GM-only, rather than let a hidden name reach the players.

Revision ID: c8005a1b2c3d
Revises: c7004a1b2c3d
Create Date: 2026-11-23

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "c8005a1b2c3d"
down_revision = "c7004a1b2c3d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE foundry_events ADD COLUMN IF NOT EXISTS public_summary TEXT"
    )
    op.execute(
        "ALTER TABLE foundry_events ADD COLUMN IF NOT EXISTS public_actor_name TEXT"
    )
    op.execute("ALTER TABLE foundry_events ADD COLUMN IF NOT EXISTS public_data JSONB")


def downgrade() -> None:
    op.execute(
        "UPDATE foundry_events SET audience = 'gm' WHERE public_summary IS NOT NULL"
    )
    op.execute("ALTER TABLE foundry_events DROP COLUMN IF EXISTS public_data")
    op.execute("ALTER TABLE foundry_events DROP COLUMN IF EXISTS public_actor_name")
    op.execute("ALTER TABLE foundry_events DROP COLUMN IF EXISTS public_summary")
