"""The migrations and the models describe one database (#1666).

The suite builds its schema from the models, and production's comes from the
migrations, so a column, a rule or an index in only one of them passes every
other test. This builds a database each way, in scratch databases of its own,
and compares what PostgreSQL says is in them.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import asyncpg
import pytest
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from app.database import Base
from tests.conftest import TEST_DATABASE_URL

_BACKEND = Path(__file__).resolve().parents[1]
#: Alembic's own table, which no model has.
_ALEMBIC = "alembic_version"

_QUERIES = {
    "columns": """
        select c.relname || '.' || a.attname || ' '
            || format_type(a.atttypid, a.atttypmod)
            || case when a.attnotnull then ' not null' else '' end
            || case when a.attgenerated <> '' then ' generated' else '' end
            || coalesce(' default ' || pg_get_expr(d.adbin, d.adrelid), '')
        from pg_attribute a
        join pg_class c on c.oid = a.attrelid and c.relkind = 'r'
        left join pg_attrdef d on d.adrelid = c.oid and d.adnum = a.attnum
        where c.relnamespace = 'public'::regnamespace
            and a.attnum > 0 and not a.attisdropped and c.relname <> $1""",
    # NOT NULL is read with the columns; PostgreSQL 18 also lists it here.
    "constraints": """
        select conrelid::regclass || ' ' || conname || ' '
            || pg_get_constraintdef(oid)
        from pg_constraint
        where connamespace = 'public'::regnamespace and contype <> 'n'
            and conrelid::regclass::text <> $1""",
    "indexes": """
        select indexdef from pg_indexes
        where schemaname = 'public' and tablename <> $1""",
    # By name: a value added by a migration goes last there, and in its place
    # in the model. Nothing sorts by one of these columns.
    "enums": """
        select t.typname || ' ' || string_agg(e.enumlabel, ',' order by e.enumlabel)
        from pg_type t join pg_enum e on e.enumtypid = t.oid
        where t.typname <> $1 group by t.typname""",
}

#: Plain indexes another index on the same table starts with.
_REDUNDANT = """
    select a.relname || ' is covered by ' || b.relname
    from pg_index i
    join pg_index j on j.indrelid = i.indrelid and j.indexrelid <> i.indexrelid
    join pg_class a on a.oid = i.indexrelid
    join pg_class b on b.oid = j.indexrelid
    where a.relnamespace = 'public'::regnamespace and a.relam = b.relam
        and not i.indisunique
        and i.indpred is null and j.indpred is null
        and i.indexprs is null and j.indexprs is null
        and (string_to_array(j.indkey::text, ' '))[1:i.indnkeyatts]
            = string_to_array(i.indkey::text, ' ')
        and (string_to_array(j.indclass::text, ' '))[1:i.indnkeyatts]
            = string_to_array(i.indclass::text, ' ')"""


def _url(name: str, role: str | None = None) -> str:
    url = make_url(TEST_DATABASE_URL).set(database=name)
    if role:
        url = url.set(username=role, password=role)
    return url.render_as_string(hide_password=False)


async def _connect(name: str):
    return await asyncpg.connect(_url(name).replace("+asyncpg", ""))


def _alembic(database: str, *args: str, role: str | None = None) -> str:
    env = {
        **os.environ,
        "DATABASE_URL": _url(database, role),
        "DATABASE_MIGRATE_URL": _url(database, role),
    }
    done = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=_BACKEND,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert done.returncode == 0, done.stderr[-3000:]
    return done.stderr


async def _described(database: str) -> dict[str, set[str]]:
    conn = await _connect(database)
    try:
        return {
            what: {row[0] for row in await conn.fetch(query, _ALEMBIC)}
            for what, query in _QUERIES.items()
        }
    finally:
        await conn.close()


@pytest.fixture(scope="module")
async def built():
    """Two empty databases, one migrated to the head and one from the models."""
    own = make_url(TEST_DATABASE_URL).database
    names = SimpleNamespace(migrated=f"mig_{own}", models=f"mod_{own}")
    conn = await _connect(own)
    try:
        for name in (names.migrated, names.models):
            await conn.execute(f'drop database if exists "{name}"')
            await conn.execute(f'create database "{name}"')
        _alembic(names.migrated, "upgrade", "head")
        engine = create_async_engine(_url(names.models))
        async with engine.begin() as models:
            await models.run_sync(Base.metadata.create_all)
        await engine.dispose()
        yield names
    finally:
        for name in (names.migrated, names.models):
            await conn.execute(f'drop database if exists "{name}" with (force)')
        await conn.close()


async def test_the_migrations_and_the_models_build_the_same_database(built):
    migrated = await _described(built.migrated)
    models = await _described(built.models)
    assert len(models["columns"]) > 1000  # the queries read something
    for what in _QUERIES:
        only_migrated = sorted(migrated[what] - models[what])
        only_models = sorted(models[what] - migrated[what])
        assert (only_migrated, only_models) == (
            [],
            [],
        ), f"{what} differ: a migration and a model must say the same"


async def test_no_index_repeats_the_start_of_another(built):
    conn = await _connect(built.migrated)
    try:
        assert [row[0] for row in await conn.fetch(_REDUNDANT)] == []
    finally:
        await conn.close()


async def test_every_migration_can_be_undone_and_done_again(built):
    """The last test here, as it takes the migrated database down and up."""
    before = await _described(built.migrated)
    _alembic(built.migrated, "downgrade", "base")
    left = await _described(built.migrated)
    assert (left["columns"], left["enums"]) == (set(), set())
    _alembic(built.migrated, "upgrade", "head")
    assert await _described(built.migrated) == before


def _hand_over_sql(role: str) -> str:
    """The commands "Upgrading to 5.5.0" gives, for this test's own role."""
    guide = (_BACKEND.parents[1] / "docs" / "OPERATIONS.md").read_text("utf-8")
    section = guide.split("#### Upgrading to 5.5.0")[1].split("\n#### ")[0]
    sql = section.split("<<'SQL'\n")[1].split("\n  SQL\n")[0]
    assert "questboard_migrate" in sql
    return sql.replace("questboard_migrate", f'"{role}"')


async def test_the_migrations_run_where_another_role_owns_two_tables():
    """As on an install whose NPC tables are older than its database roles."""
    own = make_url(TEST_DATABASE_URL).database
    name, role = f"own_{own}", f"own_role_{own}"
    index = "ix_npc_appearances_session_id"
    conn = await _connect(own)
    try:
        await conn.execute(f'drop database if exists "{name}" with (force)')
        await conn.execute(f'drop role if exists "{role}"')
        await conn.execute(f"create role \"{role}\" login password '{role}'")
        await conn.execute(f'create database "{name}" owner "{role}"')
        _alembic(name, "upgrade", "f1643a1b2c3d", role=role)
        admin = await _connect(name)
        try:
            for table in ("npcs", "npc_appearances"):
                await admin.execute(f"alter table {table} owner to current_user")
                await admin.execute(f'grant all on {table} to "{role}"')

            said = _alembic(name, "upgrade", "head", role=role)
            assert f"Left out the index {index}" in said
            left_out = (await _described(name))["indexes"]
            assert not any(index in line for line in left_out)
            _alembic(name, "downgrade", "f1643a1b2c3d", role=role)
            _alembic(name, "upgrade", "head", role=role)

            await admin.execute(_hand_over_sql(role))
            added = (await _described(name))["indexes"] - left_out
            assert [index in line for line in added] == [True]
            _alembic(name, "downgrade", "f1643a1b2c3d", role=role)
        finally:
            await admin.close()
    finally:
        await conn.execute(f'drop database if exists "{name}" with (force)')
        await conn.execute(f'drop role if exists "{role}"')
        await conn.close()
