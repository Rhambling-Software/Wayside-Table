"""``e1279a0b1c2d``: the page's infobox columns on ``lore_entries`` (#1279).

The harness builds its schema with ``create_all``, so these run the
migration's real ``upgrade()`` and ``downgrade()`` in a scratch schema (as
``tests/export/test_import_jobs_migration`` does): up, down, up again, with a
page that exists before the first upgrade.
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

BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent
MIGRATION = BACKEND_ROOT / "alembic" / "versions" / "e1279a0b1c2d_page_infobox.py"


def _module():
    spec = util.spec_from_file_location("e1279a0b1c2d", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_it_revises_the_shelf_copies_head():
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)
    assert scripts.get_revision("e1279a0b1c2d").down_revision == "d1321c0e5a7b"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.create_table(" not in source and "sa.Enum(" not in source
    assert "DROP COLUMN IF EXISTS facts_dismissed" in source
    assert "DROP COLUMN IF EXISTS image_map_id" in source
    assert "DROP COLUMN IF EXISTS image_caption" in source


async def _run(engine, *steps) -> dict:
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    schema = f"mig1279_{uuid.uuid4().hex[:8]}"
    page, other_map = uuid.uuid4(), uuid.uuid4()
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            await conn.execute(text("CREATE TABLE maps (id UUID PRIMARY KEY)"))
            await conn.execute(text("CREATE TABLE lore_entries (id UUID PRIMARY KEY)"))
            await conn.execute(
                text("INSERT INTO lore_entries VALUES (:i)"), {"i": page}
            )
            await conn.execute(text("INSERT INTO maps VALUES (:i)"), {"i": other_map})
            seen: dict = {"page": page, "map": other_map}
            for step in steps:
                if getattr(step, "is_sql", False):
                    await step(conn, seen)
                    continue

                def apply(sync_conn, step=step):
                    context = MigrationContext.configure(sync_conn)
                    with Operations.context(context):
                        step(module)

                await conn.run_sync(apply)
            seen["columns"] = {
                name: (kind, nullable == "YES", default)
                for name, kind, nullable, default in (
                    await conn.execute(
                        text(
                            "SELECT column_name, data_type, is_nullable, column_default"
                            " FROM information_schema.columns"
                            " WHERE table_schema = :s AND table_name = 'lore_entries'"
                        ),
                        {"s": schema},
                    )
                ).all()
            }
            return seen
        finally:
            await transaction.rollback()


def _sql(fn):
    fn.is_sql = True
    return fn


def _up(module):
    module.upgrade()


def _down(module):
    module.downgrade()


async def test_up_down_up(engine):
    @_sql
    async def existing_page_has_the_defaults(conn, seen):
        row = (
            await conn.execute(
                text(
                    "SELECT image_caption, image_map_id, facts_dismissed"
                    " FROM lore_entries WHERE id = :i"
                ),
                {"i": seen["page"]},
            )
        ).one()
        assert row.image_caption is None and row.image_map_id is None
        assert row.facts_dismissed == []
        await conn.execute(
            text(
                "UPDATE lore_entries SET image_caption = 'c', image_map_id = :m,"
                " facts_dismissed = '[\"Role\"]'::jsonb WHERE id = :i"
            ),
            {"i": seen["page"], "m": seen["map"]},
        )

    @_sql
    async def a_map_going_leaves_the_page_without_one(conn, seen):
        await conn.execute(text("DELETE FROM maps WHERE id = :m"), {"m": seen["map"]})
        row = (
            await conn.execute(
                text("SELECT image_map_id, image_caption FROM lore_entries")
            )
        ).one()
        assert row.image_map_id is None and row.image_caption == "c"

    @_sql
    async def the_map_is_a_real_key(conn, seen):
        savepoint = await conn.begin_nested()
        with pytest.raises(IntegrityError):
            await conn.execute(
                text("UPDATE lore_entries SET image_map_id = :m"), {"m": uuid.uuid4()}
            )
        await savepoint.rollback()

    up = await _run(
        engine,
        _up,
        existing_page_has_the_defaults,
        a_map_going_leaves_the_page_without_one,
        the_map_is_a_real_key,
    )
    assert up["columns"]["image_caption"][:2] == ("text", True)
    assert up["columns"]["image_map_id"][:2] == ("uuid", True)
    kind, nullable, default = up["columns"]["facts_dismissed"]
    assert (kind, nullable) == ("jsonb", False) and "[]" in default

    down = await _run(engine, _up, _down)
    assert not {"image_caption", "image_map_id", "facts_dismissed"} & set(
        down["columns"]
    )
    # And up again, over a table that has been down.
    again = await _run(engine, _up, _down, _up)
    assert {"image_caption", "image_map_id", "facts_dismissed"} <= set(again["columns"])


async def test_the_model_matches_the_migration():
    from app.models.lore_entry import LoreEntry

    table = LoreEntry.__table__
    assert table.c.image_caption.nullable and table.c.image_map_id.nullable
    assert not table.c.facts_dismissed.nullable
    (fk,) = table.c.image_map_id.foreign_keys
    assert fk.column.table.name == "maps" and fk.ondelete == "SET NULL"
