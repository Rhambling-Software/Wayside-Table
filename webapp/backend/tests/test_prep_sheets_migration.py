"""``b8c0d2e4f6a7``: prep sheets, their items, and a pin's shelf start (lane 6
PR 1a, #732, D38–D41, P3).

The suite builds its schema with ``create_all``, so nothing else runs this
migration. These run its real ``upgrade()`` and ``downgrade()`` in a scratch
schema holding the pre-lane-6 tables, as ``test_shelf_cards_migration`` does.
"""

from __future__ import annotations

import uuid
from importlib import util
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

BACKEND_ROOT = Path(__file__).resolve().parent.parent
REVISION = "b8c0d2e4f6a7"
MIGRATION = BACKEND_ROOT / "alembic" / "versions" / f"{REVISION}_prep_sheets.py"


def _module():
    spec = util.spec_from_file_location(REVISION, MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_this_migration_is_still_in_the_chain():
    """Where this revision sits.

    The "one head" pin follows the newest migration (see test_notifications):
    it moved here from ``test_shelf_cards_migration`` when this landed on top
    of ``c3d5e7f9a1b2`` (lane 5 PR 2), and on to
    ``test_generation_history_migration`` when ``f6a8b0c2d4e5`` (lane 6 PR 2)
    landed on top of this. Written on top of ``c3d5e7f9a1b2``, it was
    re-chained onto ``e5f7a9b1c3d4`` (lane 5 PR 4b) when it met main, and onto
    ``c4e6a8b0d2f1`` (lane 9 B1) when it met main again, and onto
    ``b3d5f7a9c1e4`` (lane 9 B2) in the merge train (#855, #859, #858).
    """
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_revision("f6a8b0c2d4e5").down_revision == REVISION
    assert scripts.get_revision(REVISION).down_revision == "b3d5f7a9c1e4"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.add_column(" not in source
    assert "op.create_table(" not in source
    assert "sa.Enum(" not in source


def test_the_migration_and_the_models_agree_on_the_checks():
    """The CHECKs the migration makes and the ones ``create_all`` makes must
    allow the same values, or tests would pass on a rule production doesn't
    have."""
    from app.models.prep_item import (
        PREP_ITEM_KIND_CHECK_SQL,
        PREP_ITEM_KINDS,
        PREP_ITEM_SECTION_CHECK_SQL,
        PREP_ITEM_SECTIONS,
    )

    module = _module()
    assert module.ITEM_KIND_CHECK == PREP_ITEM_KIND_CHECK_SQL
    assert module.ITEM_SECTION_CHECK == PREP_ITEM_SECTION_CHECK_SQL
    for kind in PREP_ITEM_KINDS:
        assert f"'{kind}'" in PREP_ITEM_KIND_CHECK_SQL
    for section in PREP_ITEM_SECTIONS:
        assert f"'{section}'" in PREP_ITEM_SECTION_CHECK_SQL


CAMPAIGN = uuid.UUID(int=1)
S1, S2, S3 = uuid.UUID(int=11), uuid.UUID(int=12), uuid.UUID(int=13)
#: Pinned at the table on the first session, as every pin before lane 6 was.
TABLE_PIN = uuid.UUID(int=31)
#: Written by the new code after the upgrade: made on a sheet, never shelved.
SHEET_PIN = uuid.UUID(int=32)
#: Made on the first sheet and put on the shelf at the third.
LATE_PIN = uuid.UUID(int=33)


async def _in_scratch(engine, steps, check) -> None:
    """The pre-b8c0d2e4f6a7 tables in a scratch schema, one table pin seeded,
    *steps* applied, then *check* run on the connection.

    One transaction, always rolled back, so the shared test schema (already
    current, from ``create_all``) is never touched.
    """
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    schema = f"migl6p1_{uuid.uuid4().hex[:8]}"
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            for ddl in (
                "CREATE TABLE users (id UUID PRIMARY KEY)",
                "CREATE TABLE campaigns (id UUID PRIMARY KEY)",
                "CREATE TABLE sessions (id UUID PRIMARY KEY)",
                "CREATE TABLE generation_results (id UUID PRIMARY KEY)",
                "CREATE TABLE lore_entries (id UUID PRIMARY KEY)",
                "CREATE TABLE reference_entries (id UUID PRIMARY KEY)",
                "CREATE TABLE shelf_pins (id UUID PRIMARY KEY,"
                " campaign_id UUID NOT NULL REFERENCES campaigns (id),"
                " card_kind TEXT NOT NULL,"
                " start_session_id UUID NOT NULL"
                "   REFERENCES sessions (id) ON DELETE CASCADE,"
                " end_session_id UUID REFERENCES sessions (id) ON DELETE SET NULL)",
            ):
                await conn.execute(text(ddl))
            await conn.execute(
                text("INSERT INTO campaigns VALUES (:c)"), {"c": CAMPAIGN}
            )
            for session in (S1, S2, S3):
                await conn.execute(
                    text("INSERT INTO sessions VALUES (:s)"), {"s": session}
                )
            await conn.execute(
                text(
                    "INSERT INTO shelf_pins (id, campaign_id, card_kind,"
                    " start_session_id) VALUES (:p, :c, 'lore', :s)"
                ),
                {"p": TABLE_PIN, "c": CAMPAIGN, "s": S1},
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


def _new_code_pins(module):
    """What lane 6's code writes once the column exists."""
    from alembic import op

    op.execute(
        "INSERT INTO shelf_pins (id, campaign_id, card_kind, start_session_id,"
        f" shelf_start_session_id) VALUES ('{SHEET_PIN}', '{CAMPAIGN}', 'note',"
        f" '{S1}', NULL), ('{LATE_PIN}', '{CAMPAIGN}', 'note', '{S1}', '{S3}')"
    )


async def _tables(conn) -> set[str]:
    rows = await conn.execute(
        text(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = current_schema()"
        )
    )
    return {r[0] for r in rows.all()}


async def _columns(conn, table: str) -> set[str]:
    rows = await conn.execute(
        text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = :t"
        ),
        {"t": table},
    )
    return {r[0] for r in rows.all()}


async def _pins(conn) -> dict:
    rows = await conn.execute(
        text("SELECT id, start_session_id, shelf_start_session_id FROM shelf_pins")
    )
    return {r.id: r for r in rows.all()}


async def test_upgrade_makes_the_tables_and_backfills_the_shelf_start(engine):
    """Every pin before lane 6 was made at the table, so it has always ridden
    the shelves from its own session: its shelf start is its start."""

    async def check(conn):
        assert {"prep_sheets", "prep_items"} <= await _tables(conn)
        assert "shelf_start_session_id" in await _columns(conn, "shelf_pins")
        pin = (await _pins(conn))[TABLE_PIN]
        assert pin.shelf_start_session_id == S1

    await _in_scratch(engine, [lambda m: m.upgrade()], check)


async def test_a_sheet_starts_at_version_one_and_is_one_per_session(engine):
    async def check(conn):
        await conn.execute(
            text(
                "INSERT INTO prep_sheets (id, campaign_id, session_id)"
                " VALUES (:id, :c, :s)"
            ),
            {"id": uuid.uuid4(), "c": CAMPAIGN, "s": S1},
        )
        version = await conn.scalar(text("SELECT version FROM prep_sheets"))
        assert version == 1

        savepoint = await conn.begin_nested()
        with pytest.raises(IntegrityError):
            await conn.execute(
                text(
                    "INSERT INTO prep_sheets (id, campaign_id, session_id)"
                    " VALUES (:id, :c, :s)"
                ),
                {"id": uuid.uuid4(), "c": CAMPAIGN, "s": S1},
            )
        await savepoint.rollback()

    await _in_scratch(engine, [lambda m: m.upgrade()], check)


async def test_an_items_section_and_kind_are_checked(engine):
    async def check(conn):
        insert = text(
            "INSERT INTO prep_items (id, campaign_id, session_id, section, kind)"
            " VALUES (:id, :c, :s, :section, :kind)"
        )
        # For later is an item with no session (IS-352).
        await conn.execute(
            insert,
            {
                "id": uuid.uuid4(),
                "c": CAMPAIGN,
                "s": None,
                "section": "generated",
                "kind": "generation",
            },
        )
        for section, kind in (("margin", "generation"), ("wiki", "handout")):
            savepoint = await conn.begin_nested()
            with pytest.raises(IntegrityError):
                await conn.execute(
                    insert,
                    {
                        "id": uuid.uuid4(),
                        "c": CAMPAIGN,
                        "s": S1,
                        "section": section,
                        "kind": kind,
                    },
                )
            await savepoint.rollback()

    await _in_scratch(engine, [lambda m: m.upgrade()], check)


async def test_deleting_a_shelf_start_session_leaves_the_pin(engine):
    async def check(conn):
        await conn.execute(text("DELETE FROM sessions WHERE id = :s"), {"s": S3})
        pins = await _pins(conn)
        assert pins[LATE_PIN].shelf_start_session_id is None
        assert pins[LATE_PIN].start_session_id == S1

    await _in_scratch(engine, [lambda m: m.upgrade(), _new_code_pins], check)


async def test_upgrade_twice_does_not_put_a_sheet_pin_on_the_shelves(engine):
    """The backfill runs only when the column is made. Run again, it would
    turn every sheet-only pin into one that rides the shelves."""

    async def check(conn):
        pins = await _pins(conn)
        assert pins[SHEET_PIN].shelf_start_session_id is None
        assert pins[TABLE_PIN].shelf_start_session_id == S1

    await _in_scratch(
        engine,
        [lambda m: m.upgrade(), _new_code_pins, lambda m: m.upgrade()],
        check,
    )


async def test_downgrade_keeps_the_shelves_as_they_were(engine):
    """The old model has one start, and every pin rides the shelves from it.
    A sheet-only pin would start filling shelves, so it goes; a pin shelved
    later starts at its shelf start, so no earlier shelf gains a card. A
    table pin is untouched."""

    async def check(conn):
        assert not {"prep_sheets", "prep_items"} & await _tables(conn)
        assert "shelf_start_session_id" not in await _columns(conn, "shelf_pins")
        rows = await conn.execute(text("SELECT id, start_session_id FROM shelf_pins"))
        assert {r.id: r.start_session_id for r in rows.all()} == {
            TABLE_PIN: S1,
            LATE_PIN: S3,
        }

    await _in_scratch(
        engine,
        [lambda m: m.upgrade(), _new_code_pins, lambda m: m.downgrade()],
        check,
    )


async def test_upgrade_after_a_downgrade_backfills_again(engine):
    async def check(conn):
        pins = await _pins(conn)
        assert pins[TABLE_PIN].shelf_start_session_id == S1
        assert pins[LATE_PIN].shelf_start_session_id == S3

    await _in_scratch(
        engine,
        [
            lambda m: m.upgrade(),
            _new_code_pins,
            lambda m: m.downgrade(),
            lambda m: m.upgrade(),
        ],
        check,
    )
