"""``db_preflight`` on a database with nothing in it (#1676)."""

import uuid

import asyncpg
import pytest
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app import cli
from tests.conftest import TEST_DATABASE_URL


async def test_an_empty_database_is_explained(monkeypatch, capsys):
    url = make_url(TEST_DATABASE_URL)
    name = f"qb_empty_{uuid.uuid4().hex[:12]}"
    admin = await asyncpg.connect(
        host=url.host,
        port=url.port or 5432,
        user=url.username,
        password=url.password,
        database=url.database,
    )
    try:
        await admin.execute(f'create database "{name}"')
        engine = create_async_engine(url.set(database=name), poolclass=NullPool)
        monkeypatch.setattr(
            "app.database.AsyncSessionLocal", async_sessionmaker(engine)
        )
        try:
            with pytest.raises(SystemExit):
                await cli._db_preflight()
        finally:
            await engine.dispose()
            await admin.execute(f'drop database "{name}"')
    finally:
        await admin.close()
    out = capsys.readouterr()
    assert "alembic_revisions=[]" in out.out
    assert "No public tables found" in out.err
