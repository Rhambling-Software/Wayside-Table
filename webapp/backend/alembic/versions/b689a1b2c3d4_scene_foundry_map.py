"""A scene and its Foundry map (#689, D383, D386).

* ``scenes.foundry_scene_id`` / ``.foundry_scene_name``: the Foundry Scene
  document a scene is paired with, and its name as last seen (shown while
  Foundry is out of reach, and in "Foundry no longer has its map, <name>").
  One Foundry map pairs with at most one live scene of a campaign: a partial
  unique index on ``(campaign_id, foundry_scene_id)``.
* ``foundry_worlds.scenes`` (the world's maps, ``[{id, name}]``, NULL until the
  module has reported them) and ``.active_scene`` (the map Foundry last
  activated, ``{id, name, at}``), what the chooser and the offer read.
* The queue gains the kind ``view_scene`` and the source type ``scene``.

Revision ID: b689a1b2c3d4
Revises: b1376a1b2c3d
Create Date: 2026-12-17

**Downgrade** deletes the ``view_scene`` commands the narrower CHECKs cannot
hold, restores the CHECKs and drops the index and the columns. Every pairing is
lost; the scene keeps its cards.
"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "b689a1b2c3d4"
down_revision = "b1376a1b2c3d"
branch_labels = None
depends_on = None

OLD_KINDS = (
    "'create_actor', 'update_actor', 'create_journal', 'update_journal', "
    "'create_character', 'update_character', 'set_play'"
)
NEW_KINDS = OLD_KINDS + ", 'view_scene'"
OLD_SOURCES = "'generation_result', 'lore_entry', 'reference_entry', 'character_sheet'"
NEW_SOURCES = OLD_SOURCES + ", 'scene'"


def _check(name: str, expr: str) -> None:
    op.execute(f"ALTER TABLE foundry_commands DROP CONSTRAINT IF EXISTS {name}")
    op.execute(f"ALTER TABLE foundry_commands ADD CONSTRAINT {name} CHECK ({expr})")


def upgrade() -> None:
    op.execute(
        "ALTER TABLE scenes "
        "ADD COLUMN IF NOT EXISTS foundry_scene_id TEXT, "
        "ADD COLUMN IF NOT EXISTS foundry_scene_name TEXT"
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_scenes_campaign_foundry_scene "
        "ON scenes (campaign_id, foundry_scene_id) "
        "WHERE foundry_scene_id IS NOT NULL AND deleted_at IS NULL"
    )
    op.execute(
        "ALTER TABLE foundry_worlds "
        "ADD COLUMN IF NOT EXISTS scenes JSONB, "
        "ADD COLUMN IF NOT EXISTS active_scene JSONB"
    )
    _check("ck_foundry_commands_kind", f"kind IN ({NEW_KINDS})")
    _check("ck_foundry_commands_source_type", f"source_type IN ({NEW_SOURCES})")


def downgrade() -> None:
    op.execute(
        "DELETE FROM foundry_commands "
        "WHERE kind = 'view_scene' OR source_type = 'scene'"
    )
    _check("ck_foundry_commands_source_type", f"source_type IN ({OLD_SOURCES})")
    _check("ck_foundry_commands_kind", f"kind IN ({OLD_KINDS})")
    op.execute(
        "ALTER TABLE foundry_worlds "
        "DROP COLUMN IF EXISTS active_scene, DROP COLUMN IF EXISTS scenes"
    )
    op.execute("DROP INDEX IF EXISTS uq_scenes_campaign_foundry_scene")
    op.execute(
        "ALTER TABLE scenes "
        "DROP COLUMN IF EXISTS foundry_scene_name, "
        "DROP COLUMN IF EXISTS foundry_scene_id"
    )
