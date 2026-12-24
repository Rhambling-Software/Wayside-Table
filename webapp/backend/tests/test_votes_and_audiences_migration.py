"""``f1673a1b2c3d`` (when a vote closes, #1673) and ``f1672a1b2c3d`` (a party
that is an audience can't be deleted from under it, #1672).

The suite builds its schema with ``create_all``, so nothing else runs these.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from importlib import util
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.database import Base

VERSIONS = Path(__file__).resolve().parents[1] / "alembic" / "versions"
OPENED = datetime(2026, 12, 20, 19, 0, tzinfo=timezone.utc)
AUDIENCES = ("atlases", "maps", "map_markers", "shelf_reveals")


def _module(name: str):
    spec = util.spec_from_file_location(name, next(VERSIONS.glob(f"{name}_*.py")))
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def _run(conn, step) -> None:
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    def apply(sync_conn):
        with Operations.context(MigrationContext.configure(sync_conn)):
            step()

    await conn.run_sync(apply)


@pytest.fixture
async def scratch(engine):
    """A connection in a schema of its own, always rolled back."""
    async with engine.connect() as conn:
        transaction = await conn.begin()
        schema = f"mig1673_{uuid.uuid4().hex[:8]}"
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            yield conn
        finally:
            await transaction.rollback()


async def test_an_open_vote_keeps_its_time_to_close(scratch):
    module = _module("f1673a1b2c3d")
    await scratch.execute(
        text("CREATE TABLE campaigns (id INT PRIMARY KEY, vote_auto_close_hours INT)")
    )
    await scratch.execute(
        text(
            "CREATE TABLE sessions (id INT PRIMARY KEY, campaign_id INT, status TEXT,"
            " created_at TIMESTAMPTZ, voting_opened_at TIMESTAMPTZ,"
            " vote_close_task_id TEXT)"
        )
    )
    await scratch.execute(text("INSERT INTO campaigns VALUES (1, 48), (2, NULL)"))
    created = OPENED - timedelta(days=9)
    for row in (
        (1, 1, "proposed", OPENED, "task"),
        (2, 1, "proposed", None, "task"),
        (3, 1, "confirmed", OPENED, "task"),
        (4, 1, "proposed", OPENED, None),
        (5, 2, "proposed", OPENED, "task"),
    ):
        await scratch.execute(
            text("INSERT INTO sessions VALUES (:i, :c, :s, :a, :o, :t)"),
            dict(zip("icsot", row), a=created),
        )

    await _run(scratch, module.upgrade)
    rows = await scratch.execute(text("SELECT id, vote_closes_at FROM sessions"))
    assert {r[0]: r[1] for r in rows} == {
        1: OPENED + timedelta(hours=48),
        2: created + timedelta(hours=48),
        3: None,
        4: None,
        5: None,
    }

    await _run(scratch, module.downgrade)
    rows = await scratch.execute(text("SELECT id, vote_close_task_id FROM sessions"))
    assert {r[1] for r in rows} == {None}
    await _run(scratch, module.upgrade)


async def test_a_party_that_is_an_audience_cannot_be_deleted(scratch):
    module = _module("f1672a1b2c3d")
    assert module._TABLES == AUDIENCES
    everywhere = (*AUDIENCES, *module._WAIT)
    await scratch.execute(text("CREATE TABLE parties (id INT PRIMARY KEY)"))
    for table in AUDIENCES:
        await scratch.execute(
            text(
                f"CREATE TABLE {table} (audience_party_id INT"
                " REFERENCES parties (id) ON DELETE SET NULL)"
            )
        )
    for table, name in module._WAIT.items():
        await scratch.execute(
            text(
                f"CREATE TABLE {table} (audience_party_id INT"
                f" CONSTRAINT {name} REFERENCES parties (id))"
            )
        )
    await _run(scratch, module.upgrade)
    for party, table in enumerate(everywhere):
        await scratch.execute(text(f"INSERT INTO parties VALUES ({party})"))
        await scratch.execute(text(f"INSERT INTO {table} VALUES ({party})"))
        with pytest.raises(IntegrityError):
            async with scratch.begin_nested():
                await scratch.execute(text(f"DELETE FROM parties WHERE id = {party}"))
                # Not refused yet: the check waits for the transaction to end.
                await scratch.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
        # Together with what is shown to it, as deleting a campaign does.
        await scratch.execute(text(f"DELETE FROM parties WHERE id = {party}"))
        await scratch.execute(text(f"DELETE FROM {table}"))
        await scratch.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
        await scratch.execute(text("SET CONSTRAINTS ALL DEFERRED"))

    for party, table in enumerate(AUDIENCES):
        await scratch.execute(text(f"INSERT INTO parties VALUES ({party})"))
        await scratch.execute(text(f"INSERT INTO {table} VALUES ({party})"))
    await _run(scratch, module.downgrade)
    await scratch.execute(text("DELETE FROM parties"))
    for table in AUDIENCES:
        rows = await scratch.execute(text(f"SELECT audience_party_id FROM {table}"))
        assert rows.all() == [(None,)]


def test_the_models_refuse_as_the_migration_does():
    """Every audience: an empty party means the main one, never "gone". And
    the check waits, or a campaign with one can't be deleted for good."""
    rules = {
        table.name: (fk.ondelete, fk.deferrable, fk.initially)
        for table in Base.metadata.tables.values()
        for column in table.columns
        if column.name == "audience_party_id"
        for fk in column.foreign_keys
    }
    module = _module("f1672a1b2c3d")
    assert set(rules) == {*AUDIENCES, *module._WAIT}
    assert set(rules.values()) == {(None, True, "DEFERRED")}
