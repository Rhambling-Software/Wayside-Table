"""``e5f7a9b1c3d4``: the frozen free-text ``shelf_cards.scene`` goes (#689, #731).

The suite builds its schema with ``create_all``, so nothing else runs this
migration. These run its real ``upgrade()`` and ``downgrade()`` in a scratch
schema, as ``test_started_at_quick_note_migration`` does: the column goes and
the filing in ``scene_id`` stays, and a downgrade puts the column back holding
each card's live scene's name — which ``b2c4d6e8f0a1``'s own downgrade then
needs to find there.
"""

from __future__ import annotations

import uuid
from importlib import util
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text

from app.models.shelf_card import ShelfCard

BACKEND_ROOT = Path(__file__).resolve().parent.parent
MIGRATION = (
    BACKEND_ROOT / "alembic" / "versions" / "e5f7a9b1c3d4_drop_shelf_card_scene_text.py"
)


def _module():
    spec = util.spec_from_file_location("e5f7a9b1c3d4", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_this_migration_is_still_in_the_chain():
    """Where this revision sits.

    The "one head" pin follows the newest migration (see test_notifications):
    it moved here from ``test_safety_migration`` when this landed on top of
    ``7e5afe7a1b2c`` (lane 5 PR 4b, re-chained at merge: it was written on top
    of ``d4e6f8a0b2c3``), and on to ``test_backup_archive_paths_migration``
    when ``a2c4e6f8b0d1`` (#795) landed on top of this. (Lane 7's
    ``7d15c0a1b2e3`` was briefly chained here too; the merge train moved it
    onto lane 6's ``d6f8b0c2e4a7``.)
    """
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_revision("a2c4e6f8b0d1").down_revision == "e5f7a9b1c3d4"
    assert scripts.get_revision("e5f7a9b1c3d4").down_revision == "7e5afe7a1b2c"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.add_column(" not in source
    assert "op.drop_column(" not in source
    assert "op.create_table(" not in source
    assert "sa.Enum(" not in source


def test_nothing_maps_the_column():
    """The model has not mapped it since ``b2c4d6e8f0a1``; ``create_all``
    therefore never made it, and the tests never saw it."""
    assert "scene" not in ShelfCard.__table__.columns
    assert "scene_id" in ShelfCard.__table__.columns


CAMPAIGN = uuid.uuid4()
ROAD = uuid.uuid4()
FERRY = uuid.uuid4()


async def _in_scratch(engine, steps, check) -> None:
    """The post-``d4e6f8a0b2c3`` ``scenes`` and ``shelf_cards`` (the frozen
    ``scene`` text still there) in a scratch schema, seeded, *steps* applied,
    then *check* run on the connection.

    One transaction, always rolled back, so the shared test schema is never
    touched.
    """
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    schema = f"mig4b_{uuid.uuid4().hex[:8]}"
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            await conn.execute(
                text(
                    "CREATE TABLE scenes ("
                    " id UUID PRIMARY KEY,"
                    " campaign_id UUID NOT NULL,"
                    " name TEXT NOT NULL,"
                    " deleted_at TIMESTAMPTZ)"
                )
            )
            await conn.execute(
                text(
                    "CREATE TABLE shelf_cards ("
                    " id UUID PRIMARY KEY,"
                    " title TEXT NOT NULL,"
                    " scene TEXT,"
                    " scene_id UUID REFERENCES scenes (id) ON DELETE SET NULL)"
                )
            )
            await conn.execute(
                text(
                    "INSERT INTO scenes VALUES "
                    "(:road, :c, 'The coast road', NULL), "
                    "(:ferry, :c, 'Sallow Reach ferry', now())"
                ),
                {"road": ROAD, "ferry": FERRY, "c": CAMPAIGN},
            )
            # The frozen text says what the card was tagged at migration time;
            # the filing has moved on since (renamed, refiled, deleted).
            for title, frozen, scene_id in (
                ("Odile Marsh", "the coast road ", ROAD),
                ("Blackfen adder", "Sallow Reach ferry", FERRY),
                ("The ledger's map", "Docks", None),
            ):
                await conn.execute(
                    text("INSERT INTO shelf_cards VALUES (:id, :t, :s, :sid)"),
                    {"id": uuid.uuid4(), "t": title, "s": frozen, "sid": scene_id},
                )
            for step in steps:

                def apply(sync_conn, step=step):
                    context = MigrationContext.configure(sync_conn)
                    with Operations.context(context):
                        step(module)

                await conn.run_sync(apply)
            await check(conn)
        finally:
            await transaction.rollback()


async def _columns(conn) -> set[str]:
    rows = await conn.execute(
        text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = 'shelf_cards'"
        )
    )
    return {r[0] for r in rows.all()}


async def test_upgrade_drops_the_text_and_keeps_the_filing(engine):
    async def check(conn):
        assert "scene" not in await _columns(conn)
        rows = (
            await conn.execute(text("SELECT title, scene_id FROM shelf_cards"))
        ).all()
        filed = dict(rows)
        assert filed["Odile Marsh"] == ROAD
        assert filed["Blackfen adder"] == FERRY
        assert filed["The ledger's map"] is None

    await _in_scratch(engine, [lambda m: m.upgrade()], check)


async def test_upgrade_is_safe_to_run_twice(engine):
    async def check(conn):
        assert "scene" not in await _columns(conn)

    await _in_scratch(engine, [lambda m: m.upgrade(), lambda m: m.upgrade()], check)


async def test_downgrade_writes_each_cards_live_scene_back_as_its_name(engine):
    async def check(conn):
        assert "scene" in await _columns(conn)
        rows = (await conn.execute(text("SELECT title, scene FROM shelf_cards"))).all()
        names = dict(rows)
        # The live scene's name, as it is now — not the frozen spelling.
        assert names["Odile Marsh"] == "The coast road"
        # A deleted scene and Unfiled are both no name, as the old model had.
        assert names["Blackfen adder"] is None
        assert names["The ledger's map"] is None

    await _in_scratch(engine, [lambda m: m.upgrade(), lambda m: m.downgrade()], check)
