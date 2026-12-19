"""Foundry's clock, handouts both ways, "Previously on..." (#1382, D387-D390).

* ``foundry_worlds.world_time`` / ``.date_label`` / ``.clock_reported_at``: the
  world's clock as the holder's module last reported it. Read only.
* ``foundry_session_clock``: per session, the world time when it went in
  progress and when it completed, the GM's "Keep" on the suggested span, and
  when "Previously on..." was queued.
* The queue gains the kind ``show_journal`` and the source types
  ``shelf_reveal`` and ``session_recap``; the links gain the same two source
  types.

Revision ID: d1382a1b2c3d
Revises: b689a1b2c3d4
Create Date: 2026-12-18

**Downgrade** deletes the ``show_journal`` commands and the links to journals
made for a reveal or a recap (the narrower CHECKs cannot hold them), restores
the CHECKs, and drops the table and the columns. The journals stay in Foundry.
"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "d1382a1b2c3d"
down_revision = "b689a1b2c3d4"
branch_labels = None
depends_on = None

OLD_KINDS = (
    "'create_actor', 'update_actor', 'create_journal', 'update_journal', "
    "'create_character', 'update_character', 'set_play', 'view_scene'"
)
NEW_KINDS = OLD_KINDS + ", 'show_journal'"
OLD_SOURCES = (
    "'generation_result', 'lore_entry', 'reference_entry', 'character_sheet', 'scene'"
)
NEW_SOURCES = OLD_SOURCES + ", 'shelf_reveal', 'session_recap'"
OLD_LINK_SOURCES = (
    "'generation_result', 'lore_entry', 'reference_entry', 'character_sheet'"
)
NEW_LINK_SOURCES = OLD_LINK_SOURCES + ", 'shelf_reveal', 'session_recap'"


def _check(table: str, name: str, expr: str) -> None:
    op.execute(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name}")
    op.execute(f"ALTER TABLE {table} ADD CONSTRAINT {name} CHECK ({expr})")


def upgrade() -> None:
    op.execute(
        "ALTER TABLE foundry_worlds "
        "ADD COLUMN IF NOT EXISTS world_time BIGINT, "
        "ADD COLUMN IF NOT EXISTS date_label TEXT, "
        "ADD COLUMN IF NOT EXISTS clock_reported_at TIMESTAMPTZ"
    )
    op.execute(
        "CREATE TABLE IF NOT EXISTS foundry_session_clock ("
        " session_id UUID PRIMARY KEY REFERENCES sessions (id) ON DELETE CASCADE,"
        " campaign_id UUID NOT NULL REFERENCES campaigns (id) ON DELETE CASCADE,"
        " start_world_time BIGINT,"
        " end_world_time BIGINT,"
        " span_dismissed_at TIMESTAMPTZ,"
        " recap_queued_at TIMESTAMPTZ)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_foundry_session_clock_campaign_id "
        "ON foundry_session_clock (campaign_id)"
    )
    _check("foundry_commands", "ck_foundry_commands_kind", f"kind IN ({NEW_KINDS})")
    _check(
        "foundry_commands",
        "ck_foundry_commands_source_type",
        f"source_type IN ({NEW_SOURCES})",
    )
    _check(
        "foundry_links",
        "ck_foundry_links_source_type",
        f"source_type IN ({NEW_LINK_SOURCES})",
    )


def downgrade() -> None:
    op.execute(
        "DELETE FROM foundry_commands "
        "WHERE kind = 'show_journal' "
        "OR source_type IN ('shelf_reveal', 'session_recap')"
    )
    op.execute(
        "DELETE FROM foundry_links "
        "WHERE source_type IN ('shelf_reveal', 'session_recap')"
    )
    _check(
        "foundry_links",
        "ck_foundry_links_source_type",
        f"source_type IN ({OLD_LINK_SOURCES})",
    )
    _check(
        "foundry_commands",
        "ck_foundry_commands_source_type",
        f"source_type IN ({OLD_SOURCES})",
    )
    _check("foundry_commands", "ck_foundry_commands_kind", f"kind IN ({OLD_KINDS})")
    op.execute("DROP INDEX IF EXISTS ix_foundry_session_clock_campaign_id")
    op.execute("DROP TABLE IF EXISTS foundry_session_clock")
    op.execute(
        "ALTER TABLE foundry_worlds "
        "DROP COLUMN IF EXISTS clock_reported_at, "
        "DROP COLUMN IF EXISTS date_label, "
        "DROP COLUMN IF EXISTS world_time"
    )
