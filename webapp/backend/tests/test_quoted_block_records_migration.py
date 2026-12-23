"""``f1714a1b2c3d``: a page with a quoted block forgets its old records (#1714).

Runs the real ``upgrade()`` against seeded rows in a scratch schema that is
always rolled back.
"""

from __future__ import annotations

import uuid
from importlib import util
from pathlib import Path

import pytest
from sqlalchemy import text

MIGRATION = (
    Path(__file__).resolve().parent.parent
    / "alembic"
    / "versions"
    / "f1714a1b2c3d_quoted_block_records.py"
)

QUOTED = (
    "Intro\n> :::gm\n> [[Secret]]\n> :::",
    "Intro\r\n \t> > :::for Ossian\r\nx",
    ">:::gm\n[[Secret]]",
    "Intro\r>:::gm\rx",
)
PLAIN = (
    ":::gm\n[[Secret]]\n:::",
    "> A quotation\n:::gm\nx\n:::",
    "> said ::: loudly",
    "",
)


async def _upgraded(engine, body: str) -> tuple:
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    spec = util.spec_from_file_location("f1714a1b2c3d", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    schema = f"mig1714_{uuid.uuid4().hex[:8]}"
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            for statement in (
                f"CREATE SCHEMA {schema}",
                f"SET LOCAL search_path TO {schema}",
                "CREATE TABLE lore_entries (id INT, body TEXT, summary TEXT)",
                "CREATE TABLE lore_links (from_entry_id INT, block TEXT)",
                "CREATE TABLE lore_references (lore_entry_id INT, block TEXT)",
                "INSERT INTO lore_links VALUES (1, NULL)",
                "INSERT INTO lore_references VALUES (1, NULL)",
            ):
                await conn.execute(text(statement))
            await conn.execute(
                text("INSERT INTO lore_entries VALUES (1, :body, 'Old')"),
                {"body": body},
            )

            def upgrade(sync_conn):
                context = MigrationContext.configure(sync_conn)
                with Operations.context(context):
                    module.upgrade()

            await conn.run_sync(upgrade)
            return (
                await conn.scalar(text("SELECT summary FROM lore_entries")),
                await conn.scalar(text("SELECT block FROM lore_links")),
                await conn.scalar(text("SELECT block FROM lore_references")),
            )
        finally:
            await transaction.rollback()


@pytest.mark.parametrize("body", QUOTED)
async def test_a_page_with_a_quoted_block_is_closed(engine, body):
    assert await _upgraded(engine, body) == (None, ":::gm", ":::gm")


@pytest.mark.parametrize("body", PLAIN)
async def test_any_other_page_is_left_alone(engine, body):
    assert await _upgraded(engine, body) == ("Old", None, None)
