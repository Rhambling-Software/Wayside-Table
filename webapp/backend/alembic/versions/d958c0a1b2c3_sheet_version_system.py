"""Which game system a sheet version was written for (#958, IS-424).

Converting a sheet from another system changes the page's sheet in place: its
definition, its system and its values. Its history has to keep the sheet as it
was (D83's spirit: never deleted), and a version written for one system must
never be put back onto a sheet that is now another's, because its paths mean
nothing there. ``character_sheet_versions`` therefore gains ``system_id``, the
game system the version's values were written under.

**Backfilled** from the sheet's own ``system_id``: until now a sheet never
changed system, so that is true of every existing row. NULL stays legal (and
reads as "the sheet's own system"), for rows written by anything that does not
stamp it. ``ON DELETE SET NULL``: a system that is removed leaves the history.

**Downgrade** drops the column. A sheet that was converted keeps its new
system and its history; the older code has no idea which versions belong to
the system it came from and would offer "Put back" on them, so do not
downgrade past this revision with converted sheets in the database.

Revision ID: d958c0a1b2c3
Revises: b0011d1ae570
Create Date: 2026-11-07

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "d958c0a1b2c3"
down_revision = "b0011d1ae570"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE character_sheet_versions "
        "ADD COLUMN IF NOT EXISTS system_id UUID "
        "REFERENCES game_systems(id) ON DELETE SET NULL"
    )
    op.execute(
        "UPDATE character_sheet_versions v SET system_id = s.system_id "
        "FROM character_sheets s WHERE s.id = v.sheet_id AND v.system_id IS NULL"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE character_sheet_versions DROP COLUMN IF EXISTS system_id")
