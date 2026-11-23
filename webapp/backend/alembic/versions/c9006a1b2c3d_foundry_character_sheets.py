"""Character sheets and Foundry (#1249, #14, D367, D369).

No new table. A linked character's actor is a ``foundry_links`` row of the new
source type ``character_sheet`` (the source id is the sheet's), which also keeps
what Quest Board last heard of the actor's build:

* ``foundry_build`` / ``foundry_build_hash`` / ``foundry_build_at``: the build
  projection the module last reported (the *observed* build);
* ``baseline_build`` / ``baseline_hash``: the projection at the last sync,
  either direction, which "Foundry's build differs" is measured against;
* ``play_at``: when the last play state was accepted;
* ``report``: the lines of the last send's report (what Foundry worked out
  differently, what was not sent).

The queue gains three kinds (``create_character``, ``update_character``,
``set_play``) and the source type; ``campaign_characters.foundry_link_source``
gains ``sent`` (a Send made the actor); ``character_sheet_versions.kind`` gains
``foundry`` ("From Foundry").

Revision ID: c9006a1b2c3d
Revises: c8005a1b2c3d
Create Date: 2026-11-23

**Downgrade** deletes what the narrower CHECKs cannot hold (links and commands
of the new kinds), maps ``sent`` to ``gm`` and ``foundry`` versions to
``import``, then restores the CHECKs and drops the columns.
"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "c9006a1b2c3d"
down_revision = "c8005a1b2c3d"
branch_labels = None
depends_on = None

OLD_KINDS = "'create_actor', 'update_actor', 'create_journal', 'update_journal'"
NEW_KINDS = OLD_KINDS + ", 'create_character', 'update_character', 'set_play'"
OLD_SOURCES = "'generation_result', 'lore_entry', 'reference_entry'"
NEW_SOURCES = OLD_SOURCES + ", 'character_sheet'"
OLD_VERSION_KINDS = (
    "'save', 'creation', 'level_before', 'level_up', 'restore', "
    "'conversion', 'import', 'migration'"
)


def _check(table: str, name: str, expr: str) -> None:
    op.execute(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name}")
    op.execute(f"ALTER TABLE {table} ADD CONSTRAINT {name} CHECK ({expr})")


def upgrade() -> None:
    _check("foundry_commands", "ck_foundry_commands_kind", f"kind IN ({NEW_KINDS})")
    _check(
        "foundry_commands",
        "ck_foundry_commands_source_type",
        f"source_type IN ({NEW_SOURCES})",
    )
    _check(
        "foundry_links",
        "ck_foundry_links_source_type",
        f"source_type IN ({NEW_SOURCES})",
    )
    op.execute(
        "ALTER TABLE foundry_links "
        "ADD COLUMN IF NOT EXISTS foundry_build JSONB, "
        "ADD COLUMN IF NOT EXISTS foundry_build_hash TEXT, "
        "ADD COLUMN IF NOT EXISTS foundry_build_at TIMESTAMPTZ, "
        "ADD COLUMN IF NOT EXISTS baseline_build JSONB, "
        "ADD COLUMN IF NOT EXISTS baseline_hash TEXT, "
        "ADD COLUMN IF NOT EXISTS play_at TIMESTAMPTZ, "
        "ADD COLUMN IF NOT EXISTS report JSONB NOT NULL DEFAULT '[]'::jsonb"
    )
    _check(
        "campaign_characters",
        "ck_campaign_characters_foundry_link_source",
        "foundry_link_source IN ('auto', 'gm', 'sent')",
    )
    _check(
        "character_sheet_versions",
        "ck_character_sheet_versions_kind",
        f"kind IN ({OLD_VERSION_KINDS}, 'foundry')",
    )


def downgrade() -> None:
    op.execute(
        "DELETE FROM foundry_commands WHERE kind IN ('create_character', 'update_character', 'set_play') OR source_type = 'character_sheet'"
    )
    op.execute("DELETE FROM foundry_links WHERE source_type = 'character_sheet'")
    op.execute(
        "UPDATE campaign_characters SET foundry_link_source = 'gm' "
        "WHERE foundry_link_source = 'sent'"
    )
    op.execute(
        "UPDATE character_sheet_versions SET kind = 'import' WHERE kind = 'foundry'"
    )
    _check(
        "character_sheet_versions",
        "ck_character_sheet_versions_kind",
        f"kind IN ({OLD_VERSION_KINDS})",
    )
    _check(
        "campaign_characters",
        "ck_campaign_characters_foundry_link_source",
        "foundry_link_source IN ('auto', 'gm')",
    )
    op.execute(
        "ALTER TABLE foundry_links "
        "DROP COLUMN IF EXISTS report, DROP COLUMN IF EXISTS play_at, "
        "DROP COLUMN IF EXISTS baseline_hash, DROP COLUMN IF EXISTS baseline_build, "
        "DROP COLUMN IF EXISTS foundry_build_at, DROP COLUMN IF EXISTS foundry_build_hash, "
        "DROP COLUMN IF EXISTS foundry_build"
    )
    _check(
        "foundry_links",
        "ck_foundry_links_source_type",
        f"source_type IN ({OLD_SOURCES})",
    )
    _check(
        "foundry_commands",
        "ck_foundry_commands_source_type",
        f"source_type IN ({OLD_SOURCES})",
    )
    _check("foundry_commands", "ck_foundry_commands_kind", f"kind IN ({OLD_KINDS})")
