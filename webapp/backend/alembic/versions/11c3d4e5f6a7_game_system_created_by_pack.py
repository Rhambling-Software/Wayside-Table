"""game_systems.created_by_pack_id: which pack introduced a system (lane 11 PR 8, #737)

Pack format v2 (character-sheets spec 4.5): a pack's ``system.json`` may
update the definitions of a system *that pack itself introduced*, and only
that pack. This is the pointer that says so. NULL for the built-in systems,
for a system an administrator made by hand, and for one whose pack was
removed (``ON DELETE SET NULL``; the system and its sheets stay).

Existing rows are left NULL: a system a pack created before this revision
cannot be told apart from one an administrator made, and updating the wrong
one would be worse than not updating.

Revision ID: 11c3d4e5f6a7
Revises: 11a1b2c3d4e5
Create Date: 2026-09-30

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "11c3d4e5f6a7"
down_revision = "11a1b2c3d4e5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE game_systems ADD COLUMN created_by_pack_id UUID "
        "CONSTRAINT fk_game_systems_created_by_pack REFERENCES content_packs (id) ON DELETE SET NULL"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE game_systems DROP COLUMN created_by_pack_id")
