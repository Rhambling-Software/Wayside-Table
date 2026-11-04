"""``f1280a0b1c2d``: ``fact_suggestions`` and the run counts (#1280)."""

from __future__ import annotations

import uuid
from importlib import util
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

BACKEND_ROOT = Path(__file__).resolve().parents[2]
MIGRATION = BACKEND_ROOT / "alembic" / "versions" / "f1280a0b1c2d_fact_suggestions.py"


def _module():
    spec = util.spec_from_file_location("f1280a0b1c2d", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_it_follows_the_infobox_and_is_the_head():
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)
    assert scripts.get_revision("f1280a0b1c2d").down_revision == "e1279a0b1c2d"
    # The head has moved on (name offers, #1257); this one is its parent.
    assert scripts.get_revision("a1257b0c1d2e").down_revision == "f1280a0b1c2d"


def test_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.create_table(" not in source and "sa.Enum(" not in source
    assert "CREATE TYPE" not in source
    assert "DROP TABLE IF EXISTS fact_suggestions" in source
    assert "DROP COLUMN IF EXISTS fact_suggestions" in source
    assert "\nfrom app" not in source and "\nimport app" not in source


def test_the_check_and_the_model_agree():
    from app.models import fact_suggestion

    source = MIGRATION.read_text(encoding="utf-8")
    for status in fact_suggestion.STATUSES:
        assert f"'{status}'" in source


async def test_up_down_up(engine):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    schema = f"mig1280_{uuid.uuid4().hex[:8]}"
    ids = {k: uuid.uuid4() for k in ("campaign", "page", "session", "run", "user")}

    async def tables(conn):
        return {
            row[0]
            for row in (
                await conn.execute(
                    text(
                        "SELECT table_name FROM information_schema.tables"
                        " WHERE table_schema = :s"
                    ),
                    {"s": schema},
                )
            ).all()
        }

    async def run(conn, step):
        def apply(sync_conn):
            context = MigrationContext.configure(sync_conn)
            with Operations.context(context):
                getattr(module, step)()

        await conn.run_sync(apply)

    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            for table in (
                "campaigns",
                "lore_entries",
                "sessions",
                "users",
                "summarisation_runs",
            ):
                await conn.execute(text(f"CREATE TABLE {table} (id UUID PRIMARY KEY)"))
            for table, key in (
                ("campaigns", "campaign"),
                ("lore_entries", "page"),
                ("sessions", "session"),
                ("users", "user"),
                ("summarisation_runs", "run"),
            ):
                await conn.execute(
                    text(f"INSERT INTO {table} VALUES (:i)"), {"i": ids[key]}
                )

            await run(conn, "upgrade")
            assert "fact_suggestions" in await tables(conn)
            insert = text(
                "INSERT INTO fact_suggestions (id, campaign_id, lore_entry_id,"
                " session_id, label, value, quote, status)"
                " VALUES (:id, :c, :p, :s, :label, 'Dead', 'q', :status)"
            )
            args = {
                "c": ids["campaign"],
                "p": ids["page"],
                "s": ids["session"],
                "status": "pending",
            }
            await conn.execute(insert, {**args, "id": uuid.uuid4(), "label": "Status"})
            # One pending per session, page and label, whatever the case.
            nested = await conn.begin_nested()
            with pytest.raises(IntegrityError):
                await conn.execute(
                    insert, {**args, "id": uuid.uuid4(), "label": "STATUS"}
                )
            await nested.rollback()
            # A decided one does not count against it.
            await conn.execute(
                insert,
                {**args, "id": uuid.uuid4(), "label": "Status", "status": "used"},
            )
            nested = await conn.begin_nested()
            with pytest.raises(IntegrityError):
                await conn.execute(
                    insert,
                    {**args, "id": uuid.uuid4(), "label": "Ruler", "status": "maybe"},
                )
            await nested.rollback()
            await conn.execute(
                text("UPDATE summarisation_runs SET fact_suggestions = '{\"a\": 1}'")
            )
            # The page going takes its suggestions with it.
            await conn.execute(
                text("DELETE FROM lore_entries WHERE id = :p"), {"p": ids["page"]}
            )
            left = await conn.scalar(text("SELECT count(*) FROM fact_suggestions"))
            assert left == 0

            await run(conn, "downgrade")
            assert "fact_suggestions" not in await tables(conn)
            columns = {
                r[0]
                for r in (
                    await conn.execute(
                        text(
                            "SELECT column_name FROM information_schema.columns"
                            " WHERE table_schema = :s"
                            " AND table_name = 'summarisation_runs'"
                        ),
                        {"s": schema},
                    )
                ).all()
            }
            assert "fact_suggestions" not in columns

            await run(conn, "upgrade")
            assert "fact_suggestions" in await tables(conn)
            assert (
                await conn.scalar(
                    text("SELECT fact_suggestions FROM summarisation_runs")
                )
                is None
            )
        finally:
            await transaction.rollback()
