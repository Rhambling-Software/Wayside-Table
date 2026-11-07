"""``d958c0a1b2c3``: which game system a sheet version was written for (#958).

The harness builds its schema with ``create_all``, so this runs the migration's
real ``upgrade()`` and ``downgrade()`` against seeded rows in a scratch schema
(as ``test_level_waiting_migration`` does): the backfill is the thing to
prove, and that the downgrade leaves a schema the older code can use.
"""

from __future__ import annotations

import uuid
from importlib import util
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent
MIGRATION = (
    BACKEND_ROOT / "alembic" / "versions" / "d958c0a1b2c3_sheet_version_system.py"
)


def _module():
    spec = util.spec_from_file_location("d958c0a1b2c3", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_model_has_the_column_the_migration_adds():
    from app.models.sheet import CharacterSheetVersion

    column = CharacterSheetVersion.__table__.c["system_id"]
    assert column.nullable is True
    (fk,) = column.foreign_keys
    assert fk.column.table.name == "game_systems"
    assert fk.ondelete == "SET NULL"


async def _run(engine, *steps) -> dict:
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import text

    module = _module()
    schema = f"mig958_{uuid.uuid4().hex[:8]}"
    system, sheet, version = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            await conn.execute(text("CREATE TABLE game_systems (id UUID PRIMARY KEY)"))
            await conn.execute(
                text(
                    "CREATE TABLE character_sheets ("
                    " id UUID PRIMARY KEY, system_id UUID NOT NULL)"
                )
            )
            await conn.execute(
                text(
                    "CREATE TABLE character_sheet_versions ("
                    " id UUID PRIMARY KEY, sheet_id UUID NOT NULL)"
                )
            )
            await conn.execute(
                text("INSERT INTO game_systems VALUES (:i)"), {"i": system}
            )
            await conn.execute(
                text("INSERT INTO character_sheets VALUES (:i, :s)"),
                {"i": sheet, "s": system},
            )
            await conn.execute(
                text("INSERT INTO character_sheet_versions VALUES (:i, :s)"),
                {"i": version, "s": sheet},
            )
            for step in steps:

                def apply(sync_conn, step=step):
                    context = MigrationContext.configure(sync_conn)
                    with Operations.context(context):
                        step(module)

                await conn.run_sync(apply)
            rows = await conn.execute(text("SELECT * FROM character_sheet_versions"))
            return {"system": system, "row": dict(rows.one()._mapping)}
        finally:
            await transaction.rollback()


async def test_before_it_a_version_names_no_system(engine):
    out = await _run(engine)
    assert set(out["row"]) == {"id", "sheet_id"}


async def test_upgrade_stamps_every_version_with_its_sheets_system(engine):
    out = await _run(engine, lambda m: m.upgrade())
    assert out["row"]["system_id"] == out["system"]


async def test_downgrade_drops_it_and_upgrade_again_is_the_same(engine):
    down = await _run(engine, lambda m: m.upgrade(), lambda m: m.downgrade())
    assert set(down["row"]) == {"id", "sheet_id"}
    again = await _run(
        engine, lambda m: m.upgrade(), lambda m: m.downgrade(), lambda m: m.upgrade()
    )
    assert again["row"]["system_id"] == again["system"]
