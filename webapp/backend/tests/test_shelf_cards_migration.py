"""``c3d5e7f9a1b2``: rule cards and removal that sticks (lane 5 PR 2, #731).

The suite builds its schema with ``create_all``, so nothing else runs this
migration. These run its real ``upgrade()`` and ``downgrade()`` in a scratch
schema holding the pre-lane-5-PR-2 tables, as ``test_scenes_migration`` does.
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
MIGRATION = (
    BACKEND_ROOT
    / "alembic"
    / "versions"
    / "c3d5e7f9a1b2_shelf_card_rule_and_removal.py"
)


def _module():
    spec = util.spec_from_file_location("c3d5e7f9a1b2", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_this_migration_is_still_in_the_chain():
    """The "one head" pin follows the newest migration (see test_notifications).

    It moved here from ``test_scenes_migration`` when this landed on top of
    ``b2c4d6e8f0a1`` (#689), and on to ``test_started_at_quick_note_migration``
    when ``d4e6f8a0b2c3`` (D116, #731) was re-chained on top of this. (Lane 6's
    ``b8c0d2e4f6a7`` was written on top of this too, and re-chained onto
    ``e5f7a9b1c3d4``, and later onto ``c4e6a8b0d2f1``, at merges.)
    """
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_revision("d4e6f8a0b2c3").down_revision == "c3d5e7f9a1b2"
    assert scripts.get_revision("c3d5e7f9a1b2").down_revision == "b2c4d6e8f0a1"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.add_column(" not in source
    assert "op.create_table(" not in source
    assert "sa.Enum(" not in source


def test_the_migration_and_the_model_agree_on_the_kinds():
    """The CHECK the migration makes and the one ``create_all`` makes must
    allow the same kinds, or tests would pass on a rule production doesn't
    have."""
    from app.models.shelf_card import SHELF_CARD_KIND_CHECK_SQL, SHELF_CARD_KINDS

    assert _module().KIND_CHECK == SHELF_CARD_KIND_CHECK_SQL
    for kind in SHELF_CARD_KINDS:
        assert f"'{kind}'" in SHELF_CARD_KIND_CHECK_SQL


SESSION = uuid.UUID(int=11)
RULE = uuid.UUID(int=21)
ON_SHELF, TAKEN_OFF = uuid.UUID(int=101), uuid.UUID(int=102)
PIN = uuid.UUID(int=31)

_OLD_CHECK = "card_kind IN ('generation', 'lore', 'note')"


async def _in_scratch(engine, steps, check) -> None:
    """The pre-c3d5e7f9a1b2 tables in a scratch schema, two note cards seeded,
    *steps* applied, then *check* run on the connection.

    One transaction, always rolled back, so the shared test schema (already
    current, from ``create_all``) is never touched.
    """
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    schema = f"migl5p2_{uuid.uuid4().hex[:8]}"
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            for ddl in (
                "CREATE TABLE sessions (id UUID PRIMARY KEY)",
                "CREATE TABLE reference_entries (id UUID PRIMARY KEY)",
                "CREATE TABLE shelf_pins (id UUID PRIMARY KEY,"
                " card_kind TEXT NOT NULL,"
                " snapshot JSONB NOT NULL DEFAULT '{}'::jsonb,"
                f" CONSTRAINT ck_shelf_pins_card_kind CHECK ({_OLD_CHECK}))",
                "CREATE TABLE shelf_cards (id UUID PRIMARY KEY,"
                " session_id UUID NOT NULL REFERENCES sessions (id),"
                " card_kind TEXT NOT NULL,"
                " snapshot JSONB NOT NULL DEFAULT '{}'::jsonb,"
                " pin_id UUID REFERENCES shelf_pins (id),"
                f" CONSTRAINT ck_shelf_cards_card_kind CHECK ({_OLD_CHECK}))",
            ):
                await conn.execute(text(ddl))
            await conn.execute(text("INSERT INTO sessions VALUES (:s)"), {"s": SESSION})
            await conn.execute(
                text("INSERT INTO reference_entries VALUES (:r)"), {"r": RULE}
            )
            for card in (ON_SHELF, TAKEN_OFF):
                await conn.execute(
                    text(
                        "INSERT INTO shelf_cards (id, session_id, card_kind)"
                        " VALUES (:id, :s, 'note')"
                    ),
                    {"id": card, "s": SESSION},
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


async def _columns(conn, table: str) -> set[str]:
    rows = await conn.execute(
        text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = :t"
        ),
        {"t": table},
    )
    return {r[0] for r in rows.all()}


def _add_rule_card_and_pin(module):
    from alembic import op

    op.execute(
        "INSERT INTO shelf_pins (id, card_kind, reference_entry_id, snapshot) "
        f"VALUES ('{PIN}', 'rule', '{RULE}', "
        """'{"kind": "rule", "title": "Slack Water", "summary": "No roll."}')"""
    )
    op.execute(
        "INSERT INTO shelf_cards"
        " (id, session_id, card_kind, reference_entry_id, snapshot, pin_id) "
        f"VALUES ('{uuid.UUID(int=103)}', '{SESSION}', 'rule', '{RULE}', "
        """'{"kind": "rule", "title": "Slack Water", "summary": "No roll."}', """
        f"'{PIN}')"
    )


def _take_one_off(module):
    from alembic import op

    op.execute(f"UPDATE shelf_cards SET removed_at = now() WHERE id = '{TAKEN_OFF}'")


async def test_upgrade_adds_the_columns_and_allows_a_rule(engine):
    async def check(conn):
        assert {"removed_at", "reference_entry_id"} <= await _columns(
            conn, "shelf_cards"
        )
        assert "reference_entry_id" in await _columns(conn, "shelf_pins")
        rows = await conn.execute(
            text("SELECT id, removed_at FROM shelf_cards ORDER BY id")
        )
        # Every card already on a shelf stays on it.
        assert [tuple(r) for r in rows.all()][:2] == [
            (ON_SHELF, None),
            (TAKEN_OFF, None),
        ]
        kinds = await conn.execute(text("SELECT card_kind FROM shelf_pins"))
        assert kinds.scalars().all() == ["rule"]

    await _in_scratch(engine, [lambda m: m.upgrade(), _add_rule_card_and_pin], check)


async def test_the_kind_is_still_checked(engine):
    async def check(conn):
        savepoint = await conn.begin_nested()
        with pytest.raises(IntegrityError):
            await conn.execute(
                text(
                    "INSERT INTO shelf_cards (id, session_id, card_kind)"
                    " VALUES (:id, :s, 'handout')"
                ),
                {"id": uuid.uuid4(), "s": SESSION},
            )
        await savepoint.rollback()

    await _in_scratch(engine, [lambda m: m.upgrade()], check)


async def test_one_card_per_rule_per_session(engine):
    async def check(conn):
        savepoint = await conn.begin_nested()
        with pytest.raises(IntegrityError):
            await conn.execute(
                text(
                    "INSERT INTO shelf_cards"
                    " (id, session_id, card_kind, reference_entry_id)"
                    " VALUES (:id, :s, 'rule', :r)"
                ),
                {"id": uuid.uuid4(), "s": SESSION, "r": RULE},
            )
        await savepoint.rollback()

    await _in_scratch(engine, [lambda m: m.upgrade(), _add_rule_card_and_pin], check)


async def test_a_removed_record_leaves_the_card(engine):
    async def check(conn):
        await conn.execute(text("DELETE FROM reference_entries"))
        rows = await conn.execute(
            text("SELECT reference_entry_id FROM shelf_cards WHERE card_kind = 'rule'")
        )
        assert rows.scalars().all() == [None]
        pins = await conn.execute(text("SELECT reference_entry_id FROM shelf_pins"))
        assert pins.scalars().all() == [None]

    await _in_scratch(engine, [lambda m: m.upgrade(), _add_rule_card_and_pin], check)


async def test_upgrade_is_safe_to_run_twice(engine):
    async def check(conn):
        assert "removed_at" in await _columns(conn, "shelf_cards")

    await _in_scratch(engine, [lambda m: m.upgrade(), lambda m: m.upgrade()], check)


async def test_downgrade_keeps_a_rule_card_as_a_note_and_drops_removed_cards(engine):
    """The old model has no rule kind and no removal. A rule card keeps its
    title and text as a note; a removed card is deleted, which is what the
    old code did on removal."""

    async def check(conn):
        assert "removed_at" not in await _columns(conn, "shelf_cards")
        assert "reference_entry_id" not in await _columns(conn, "shelf_cards")
        assert "reference_entry_id" not in await _columns(conn, "shelf_pins")
        rows = await conn.execute(
            text("SELECT id, card_kind, snapshot FROM shelf_cards ORDER BY id")
        )
        cards = {r.id: r for r in rows.all()}
        assert set(cards) == {ON_SHELF, uuid.UUID(int=103)}
        rule = cards[uuid.UUID(int=103)]
        assert rule.card_kind == "note"
        assert rule.snapshot == {
            "kind": "note",
            "title": "Slack Water",
            "summary": "No roll.",
        }
        pin = (await conn.execute(text("SELECT card_kind FROM shelf_pins"))).scalar()
        assert pin == "note"

        savepoint = await conn.begin_nested()
        with pytest.raises(IntegrityError):
            await conn.execute(
                text(
                    "INSERT INTO shelf_cards (id, session_id, card_kind)"
                    " VALUES (:id, :s, 'rule')"
                ),
                {"id": uuid.uuid4(), "s": SESSION},
            )
        await savepoint.rollback()

    await _in_scratch(
        engine,
        [
            lambda m: m.upgrade(),
            _add_rule_card_and_pin,
            _take_one_off,
            lambda m: m.downgrade(),
        ],
        check,
    )
