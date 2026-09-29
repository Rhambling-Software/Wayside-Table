"""``8c9d0e1f2a3b``: every message a handout reveal was posted or DMed as
(lane 8, #896).

The suite builds its schema with ``create_all``, so nothing else runs this
migration. Holds the up/down/up round trip to a real row: a DMed handout
reveal's message.
"""

from __future__ import annotations

import uuid
from importlib import util
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text

from app.models.lore_entry import LoreEntry, LoreType
from app.models.shelf_reveal import ShelfReveal

BACKEND_ROOT = Path(__file__).resolve().parents[2]
MIGRATION = (
    BACKEND_ROOT / "alembic" / "versions" / "8c9d0e1f2a3b_handout_reveal_messages.py"
)


def _module():
    spec = util.spec_from_file_location("m8c9d0e1f2a3b", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_this_migration_is_still_in_the_chain():
    """The "one head" pin follows the newest migration (see
    test_notifications). It moved here from ``tests/wiki/test_maps_migration``
    when this landed on lane 8 PR 6's ``8b8c9d0e1f2a`` (#896), and on to
    ``test_test_usage_migration`` with ``10e5f6a7b8c9`` (D227: a test's usage
    counts and is marked as one)."""
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_revision("10e5f6a7b8c9").down_revision == "8c9d0e1f2a3b"
    assert scripts.get_revision("8c9d0e1f2a3b").down_revision == "8b8c9d0e1f2a"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.create_table(" not in source
    assert "op.add_column(" not in source
    assert "sa.Enum(" not in source
    assert "\nfrom app" not in source and "\nimport app" not in source


async def _run(db, fn):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    conn = await db.connection()

    def apply(sync_conn):
        context = MigrationContext.configure(sync_conn)
        with Operations.context(context):
            return fn(module, sync_conn)

    return await conn.run_sync(apply)


async def _table_exists(db) -> bool:
    rows = await db.execute(
        text(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
            "AND tablename = 'shelf_reveal_messages'"
        )
    )
    return bool(rows.all())


async def test_up_down_and_up_again(db):
    assert await _table_exists(db)

    await _run(db, lambda module, conn: module.downgrade())
    assert not await _table_exists(db)

    await _run(db, lambda module, conn: module.upgrade())
    assert await _table_exists(db)


async def test_up_down_up_with_seeded_rows(db, world):
    """A real row, not only an empty table: a DMed handout reveal's message."""
    w = world

    handout = LoreEntry(
        campaign_id=w.campaign.id,
        entry_type=LoreType.document,
        title="A torn letter",
        body="",
        audience_kind="gm",
    )
    db.add(handout)
    await db.flush()

    reveal = ShelfReveal(
        session_id=None,
        lore_entry_id=handout.id,
        title=handout.title,
        player_text="",
        targets=[],
        audience_kind="mine",
        audience_user_id=w.id("priya"),
        revealed_by=w.id("dana"),
    )
    db.add(reveal)
    await db.flush()
    reveal_id = reveal.id

    message_id = uuid.uuid4()
    await db.execute(
        text(
            "INSERT INTO shelf_reveal_messages "
            "(id, reveal_id, channel_id, message_id, created_at) "
            "VALUES (:id, :reveal_id, '111', '222', now())"
        ),
        {"id": message_id, "reveal_id": reveal_id},
    )

    # ── down ─────────────────────────────────────────────────────────────
    await _run(db, lambda module, conn: module.downgrade())
    assert not await _table_exists(db)
    # The reveal itself is untouched — this migration only ever adds a table.
    still_there = (
        await db.execute(
            text("SELECT count(*) FROM shelf_reveals WHERE id = :i"), {"i": reveal_id}
        )
    ).scalar_one()
    assert still_there == 1

    # ── up again ─────────────────────────────────────────────────────────
    await _run(db, lambda module, conn: module.upgrade())
    assert await _table_exists(db)

    fresh_id = uuid.uuid4()
    await db.execute(
        text(
            "INSERT INTO shelf_reveal_messages "
            "(id, reveal_id, channel_id, message_id, created_at) "
            "VALUES (:id, :reveal_id, '333', '444', now())"
        ),
        {"id": fresh_id, "reveal_id": reveal_id},
    )
    row = (
        await db.execute(
            text(
                "SELECT channel_id, message_id FROM shelf_reveal_messages "
                "WHERE id = :i"
            ),
            {"i": fresh_id},
        )
    ).one()
    assert row.channel_id == "333"
    assert row.message_id == "444"

    # Cascade: deleting the reveal takes its messages with it.
    await db.execute(text("DELETE FROM shelf_reveals WHERE id = :i"), {"i": reveal_id})
    remaining = (
        await db.execute(
            text("SELECT count(*) FROM shelf_reveal_messages WHERE reveal_id = :i"),
            {"i": reveal_id},
        )
    ).scalar_one()
    assert remaining == 0
