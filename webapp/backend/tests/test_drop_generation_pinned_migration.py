"""``d6f8b0c2e4a7``: History's retired keep-pin, ``generation_results.pinned``,
is dropped (lane 6, #732, P12).

The suite builds its schema with ``create_all``, so nothing else runs this
migration. These run its real ``upgrade()`` and ``downgrade()`` in a scratch
schema holding a ``generation_results`` as ``f6a8b0c2d4e5`` leaves it, as
``test_planning_migration`` does.
"""

from __future__ import annotations

import uuid
from importlib import util
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text

BACKEND_ROOT = Path(__file__).resolve().parent.parent
REVISION = "d6f8b0c2e4a7"
MIGRATION = (
    BACKEND_ROOT / "alembic" / "versions" / f"{REVISION}_drop_generation_pinned.py"
)


def _module():
    spec = util.spec_from_file_location(REVISION, MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_this_migration_is_still_in_the_chain():
    """The "one head" pin follows the newest migration (see test_notifications).

    It moved here from ``test_planning_migration`` when this landed on top of
    ``a7b9c1d3e5f6`` (lane 6 PR 3), and on to lane 7's
    ``test_discussion_notifications_migration`` when ``7d15c0a1b2e3`` was
    re-chained on top of this in the merge train.
    """
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_revision("7d15c0a1b2e3").down_revision == REVISION
    assert scripts.get_revision(REVISION).down_revision == "a7b9c1d3e5f6"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.add_column(" not in source
    assert "op.drop_column(" not in source
    assert "op.create_table(" not in source
    assert "sa.Enum(" not in source


def test_the_model_no_longer_has_the_column():
    """``create_all`` builds the suite's schema from the model, so a model that
    still mapped it would let tests pass against a column production dropped."""
    from app.models.generation_result import GenerationResult

    assert "pinned" not in GenerationResult.__table__.columns


CAMPAIGN = uuid.UUID(int=1)
#: What ``f6a8b0c2d4e5`` leaves pinned: a run that never finished.
FAILED = uuid.UUID(int=101)
#: An ordinary run.
LOOSE = uuid.UUID(int=102)


async def _in_scratch(engine, steps, check) -> None:
    """``generation_results`` as it is before this migration, in a scratch
    schema: a failed run still pinned and a loose one. *steps* applied, then
    *check* run on the connection. Always rolled back."""
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    schema = f"migl6p12_{uuid.uuid4().hex[:8]}"
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            await conn.execute(
                text(
                    "CREATE TABLE generation_results (id UUID PRIMARY KEY,"
                    " campaign_id UUID NOT NULL, tool_id TEXT NOT NULL,"
                    " status TEXT NOT NULL,"
                    " pinned BOOLEAN NOT NULL DEFAULT false,"
                    " created_at TIMESTAMPTZ NOT NULL DEFAULT now(),"
                    " deleted_at TIMESTAMPTZ)"
                )
            )
            for run_id, status, pinned in (
                (FAILED, "failed", True),
                (LOOSE, "ready", False),
            ):
                await conn.execute(
                    text(
                        "INSERT INTO generation_results"
                        " (id, campaign_id, tool_id, status, pinned)"
                        " VALUES (:i, :c, 'read_aloud', :s, :p)"
                    ),
                    {"i": run_id, "c": CAMPAIGN, "s": status, "p": pinned},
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


async def _column(conn) -> dict | None:
    row = (
        await conn.execute(
            text(
                "SELECT is_nullable, column_default FROM information_schema.columns"
                " WHERE table_schema = current_schema()"
                " AND table_name = 'generation_results' AND column_name = 'pinned'"
            )
        )
    ).one_or_none()
    return None if row is None else dict(row._mapping)


async def test_upgrade_drops_the_column_and_keeps_every_run(engine):
    """P12: the failed run it held stays, as an ordinary run the sweep will
    clear in its time. Nothing is deleted here."""

    async def check(conn):
        assert await _column(conn) is None
        rows = await conn.execute(text("SELECT id FROM generation_results"))
        assert {r.id for r in rows.all()} == {FAILED, LOOSE}

    await _in_scratch(engine, [lambda m: m.upgrade()], check)


async def test_downgrade_puts_it_back_not_null_default_false(engine):
    async def check(conn):
        column = await _column(conn)
        assert column is not None
        assert column["is_nullable"] == "NO"
        assert column["column_default"] == "false"
        rows = await conn.execute(text("SELECT id, pinned FROM generation_results"))
        assert dict(rows.all()) == {FAILED: False, LOOSE: False}

    await _in_scratch(engine, [lambda m: m.upgrade(), lambda m: m.downgrade()], check)


async def test_up_down_up_and_twice_are_clean(engine):
    async def check(conn):
        assert await _column(conn) is None

    await _in_scratch(
        engine,
        [
            lambda m: m.upgrade(),
            lambda m: m.upgrade(),
            lambda m: m.downgrade(),
            lambda m: m.downgrade(),
            lambda m: m.upgrade(),
        ],
        check,
    )
