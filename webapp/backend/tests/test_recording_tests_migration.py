"""``10c3d4e5f6a7``: Test the bot's table (D124, #824, lane 10 PR 6).

The suite builds its schema with ``create_all``, so nothing else runs this
migration. These run its real ``upgrade()`` and ``downgrade()`` in a scratch
schema holding just the tables it references, as ``test_safety_migration``
does.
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
MIGRATION = BACKEND_ROOT / "alembic" / "versions" / "10c3d4e5f6a7_recording_tests.py"


def _module():
    spec = util.spec_from_file_location("10c3d4e5f6a7", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _values(sql: str) -> tuple[str, ...]:
    return tuple(part.strip().strip("'") for part in sql.split(","))


def test_this_migration_is_still_in_the_chain():
    """Where this revision sits. The "one head" pin follows the newest
    migration (see test_notifications).

    Written on top of ``c4e6a8b0d2f1``, and re-chained at merge onto lane 10
    PR 2's ``10a1b2c3d4e5``; the pin moved here from
    ``test_outbound_notifications_migration``, and on to
    ``tests/wiki/test_wiki_links_migration`` when lane 8 PR 2a's
    ``8b2c3d4e5f6a`` was written on top of this.
    """
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_revision("8b2c3d4e5f6a").down_revision == "10c3d4e5f6a7"
    assert scripts.get_revision("10c3d4e5f6a7").down_revision == "10a1b2c3d4e5"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.add_column(" not in source
    assert "op.create_table(" not in source
    assert "sa.Enum(" not in source


def test_the_migration_and_the_model_agree_on_the_statuses():
    """The CHECK the migration makes and the one ``create_all`` makes must
    allow the same values, or tests would pass on a rule production doesn't
    have."""
    from app.models.recording_test import (
        RECORDING_TEST_STAGES,
        RECORDING_TEST_STATUSES,
    )

    module = _module()
    assert _values(module.STATUSES_SQL) == RECORDING_TEST_STATUSES
    assert _values(module.STAGES_SQL) == RECORDING_TEST_STAGES


CAMPAIGN = uuid.UUID(int=1)
USER = uuid.UUID(int=2)


async def _in_scratch(engine, steps, check) -> None:
    """``campaigns`` and ``users`` in a scratch schema; *steps* applied, then
    *check* run. Always rolled back."""
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    schema = f"migl10t_{uuid.uuid4().hex[:8]}"
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            await conn.execute(text("CREATE TABLE users (id UUID PRIMARY KEY)"))
            await conn.execute(text("CREATE TABLE campaigns (id UUID PRIMARY KEY)"))
            await conn.execute(text("INSERT INTO users VALUES (:u)"), {"u": USER})
            await conn.execute(
                text("INSERT INTO campaigns VALUES (:c)"), {"c": CAMPAIGN}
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


async def _tables(conn) -> set[str]:
    rows = await conn.execute(
        text(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = current_schema()"
        )
    )
    return {r[0] for r in rows.all()}


async def test_upgrade_makes_the_table_with_its_defaults(engine):
    async def check(conn):
        assert "recording_tests" in await _tables(conn)
        await conn.execute(
            text(
                "INSERT INTO recording_tests (id, campaign_id, started_by) "
                "VALUES (:i, :c, :u)"
            ),
            {"i": uuid.uuid4(), "c": CAMPAIGN, "u": USER},
        )
        row = (
            await conn.execute(
                text(
                    "SELECT keep, seconds, status, stages::text, heard "
                    "FROM recording_tests"
                )
            )
        ).one()
        assert row == (False, 30, "recording", "{}", None)

    await _in_scratch(engine, [lambda m: m.upgrade()], check)


@pytest.mark.parametrize(
    "column, value",
    [("status", "played"), ("failed_stage", "done")],
)
async def test_the_checks_refuse_what_the_model_does_not_allow(engine, column, value):
    async def check(conn):
        with pytest.raises(IntegrityError):
            await conn.execute(
                text(
                    f"INSERT INTO recording_tests (id, campaign_id, {column}) "
                    "VALUES (:i, :c, :v)"
                ),
                {"i": uuid.uuid4(), "c": CAMPAIGN, "v": value},
            )

    await _in_scratch(engine, [lambda m: m.upgrade()], check)


async def test_a_campaign_takes_its_tests_and_a_user_leaves_theirs(engine):
    """CASCADE from the campaign; SET NULL from the GM who ran it."""

    async def check(conn):
        test_id = uuid.uuid4()
        await conn.execute(
            text(
                "INSERT INTO recording_tests (id, campaign_id, started_by, keep) "
                "VALUES (:i, :c, :u, true)"
            ),
            {"i": test_id, "c": CAMPAIGN, "u": USER},
        )
        await conn.execute(text("DELETE FROM users WHERE id = :u"), {"u": USER})
        assert (
            await conn.execute(text("SELECT started_by FROM recording_tests"))
        ).scalar_one() is None
        await conn.execute(text("DELETE FROM campaigns WHERE id = :c"), {"c": CAMPAIGN})
        assert (
            await conn.execute(text("SELECT count(*) FROM recording_tests"))
        ).scalar_one() == 0

    await _in_scratch(engine, [lambda m: m.upgrade()], check)


async def test_downgrade_drops_it_and_upgrade_again_is_clean(engine):
    async def check(conn):
        assert "recording_tests" in await _tables(conn)

    await _in_scratch(
        engine,
        [lambda m: m.upgrade(), lambda m: m.downgrade(), lambda m: m.upgrade()],
        check,
    )

    async def gone(conn):
        assert "recording_tests" not in await _tables(conn)

    await _in_scratch(engine, [lambda m: m.upgrade(), lambda m: m.downgrade()], gone)
