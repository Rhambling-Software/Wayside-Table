"""``7d15c0a1b2e3``: discussions' five tables (lane 7 PR 1, #733).

The suite builds its schema with ``create_all``, so these run the migration's
real ``upgrade()`` and ``downgrade()`` in a scratch schema, as
``test_shelf_cards_migration`` does, and hold its lists equal to the models'.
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
MIGRATION = BACKEND_ROOT / "alembic" / "versions" / "7d15c0a1b2e3_discussions.py"
TABLES = (
    "discussion_threads",
    "discussion_posts",
    "discussion_audience_people",
    "discussion_follows",
    "discussion_reads",
)


def _module():
    spec = util.spec_from_file_location("7d15c0a1b2e3", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_this_migration_is_still_in_the_chain():
    """Where this revision sits.

    The "one head" pin follows the newest migration (see test_notifications):
    it moved here from ``test_safety_migration`` when this was re-chained on
    top of ``7e5afe7a1b2c`` (lane 7 PR 3), and on to
    ``test_discussion_notifications_migration`` when ``7f2d0c1a3b4e`` (lane 7
    PR 2) landed on top of this. At lane 7's merge it was re-chained again, on
    top of ``e5f7a9b1c3d4`` (lane 5 PR 4b), which had reached main first, and
    once more in the merge train, on top of lane 6's ``d6f8b0c2e4a7`` (after
    lane 9 A, lane 9 B2 and lane 6's four).
    """
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_revision("7f2d0c1a3b4e").down_revision == "7d15c0a1b2e3"
    assert scripts.get_revision("7d15c0a1b2e3").down_revision == "d6f8b0c2e4a7"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.add_column(" not in source
    assert "op.create_table(" not in source
    assert "sa.Enum(" not in source


def test_the_migration_and_the_models_agree():
    """The CHECKs ``create_all`` makes and the ones production gets must allow
    the same values, or tests would pass on a rule production doesn't have."""
    from app.models.audience import AUDIENCE_KINDS
    from app.models.discussion import THREAD_KINDS, VERDICTS

    module = _module()
    assert module.THREAD_KINDS == THREAD_KINDS
    assert module.AUDIENCE_KINDS == AUDIENCE_KINDS
    assert module.VERDICTS == VERDICTS


CAMPAIGN, USER, SESSION, ENTRY = (uuid.UUID(int=n) for n in (1, 2, 3, 4))
THREAD, POST = uuid.UUID(int=11), uuid.UUID(int=12)


async def _in_scratch(engine, check) -> None:
    """The tables this migration points at, as stubs in a scratch schema;
    then *check* with a way to run ``upgrade`` and ``downgrade``. One
    transaction, always rolled back."""
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    schema = f"migl7p1_{uuid.uuid4().hex[:8]}"
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            for table in (
                "campaigns",
                "users",
                "sessions",
                "lore_entries",
                "plot_threads",
                "campaign_characters",
            ):
                await conn.execute(text(f"CREATE TABLE {table} (id UUID PRIMARY KEY)"))
            for table, row in (
                ("campaigns", CAMPAIGN),
                ("users", USER),
                ("sessions", SESSION),
                ("lore_entries", ENTRY),
            ):
                await conn.execute(
                    text(f"INSERT INTO {table} VALUES (:id)"), {"id": row}
                )

            async def run(step: str) -> None:
                def apply(sync_conn):
                    context = MigrationContext.configure(sync_conn)
                    with Operations.context(context):
                        getattr(module, step)()

                await conn.run_sync(apply)

            await check(conn, run)
        finally:
            await transaction.rollback()


async def _tables(conn) -> set[str]:
    rows = await conn.execute(
        text(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = current_schema()"
        )
    )
    return {row[0] for row in rows}


async def test_up_down_and_up_again(engine):
    async def check(conn, run):
        await run("upgrade")
        assert set(TABLES) <= await _tables(conn)
        await run("upgrade")  # twice is harmless
        await conn.execute(
            text(
                "INSERT INTO discussion_threads (id, campaign_id, kind, title, "
                "audience_kind) VALUES (:t, :c, 'question', 'Q', 'table')"
            ),
            {"t": THREAD, "c": CAMPAIGN},
        )
        await conn.execute(
            text(
                "INSERT INTO discussion_posts (id, thread_id, author_id, body) "
                "VALUES (:p, :t, :u, 'A.')"
            ),
            {"p": POST, "t": THREAD, "u": USER},
        )
        await conn.execute(
            text("UPDATE discussion_threads SET answer_post_id = :p"), {"p": POST}
        )
        # Deleting the answer reopens the question.
        await conn.execute(text("DELETE FROM discussion_posts"))
        assert (
            await conn.scalar(text("SELECT answer_post_id FROM discussion_threads"))
        ) is None

        await run("downgrade")
        assert not set(TABLES) & await _tables(conn)
        await run("upgrade")
        assert set(TABLES) <= await _tables(conn)

    await _in_scratch(engine, check)


@pytest.mark.parametrize(
    "columns, values",
    [
        # About two things at once.
        ("session_id, lore_entry_id", ":s, :e"),
        # An unknown audience.
        ("audience_kind", "'everyone'"),
    ],
)
async def test_the_checks_hold(engine, columns, values):
    async def check(conn, run):
        await run("upgrade")
        base_cols = "id, campaign_id, kind, title"
        base_vals = ":t, :c, 'question', 'Q'"
        if "audience_kind" not in columns:
            base_cols += ", audience_kind"
            base_vals += ", 'table'"
        with pytest.raises(IntegrityError):
            async with conn.begin_nested():
                await conn.execute(
                    text(
                        f"INSERT INTO discussion_threads ({base_cols}, {columns}) "
                        f"VALUES ({base_vals}, {values})"
                    ),
                    {"t": THREAD, "c": CAMPAIGN, "s": SESSION, "e": ENTRY},
                )

    await _in_scratch(engine, check)
