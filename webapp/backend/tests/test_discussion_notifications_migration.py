"""``7f2d0c1a3b4e``: discussions' notification kinds and imported writers
(lane 7 PR 2, #733).

Runs the real ``upgrade()`` and ``downgrade()`` in a scratch schema, and holds
the migration's lists to the model's.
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
VERSIONS = BACKEND_ROOT / "alembic" / "versions"
MIGRATION = VERSIONS / "7f2d0c1a3b4e_discussion_notifications.py"
BEFORE = VERSIONS / "f1a3c5e7b9d2_server_owner.py"


def _load(path: Path, name: str):
    spec = util.spec_from_file_location(name, path)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _module():
    return _load(MIGRATION, "7f2d0c1a3b4e")


def _values(sql: str) -> tuple[str, ...]:
    return tuple(part.strip().strip("'") for part in sql.split(","))


def test_this_migration_is_the_one_head():
    """The "one head" pin follows the newest migration (see test_notifications).

    It moved here from ``test_discussions_migration`` when this landed on top
    of ``7d15c0a1b2e3`` (lane 7 PR 1), and came back here from lane 6's
    ``test_drop_generation_pinned_migration`` when ``7d15c0a1b2e3`` was
    re-chained onto ``d6f8b0c2e4a7`` in the merge train. A second head is how a
    deploy ends up with half a schema, and Alembic reports it as a warning
    rather than an error.
    """
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert list(scripts.get_heads()) == ["7f2d0c1a3b4e"]
    assert scripts.get_revision("7f2d0c1a3b4e").down_revision == "7d15c0a1b2e3"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.add_column(" not in source
    assert "op.create_table(" not in source
    assert "sa.Enum(" not in source


def test_the_lists_are_the_models():
    """The CHECKs in force are the model's lists; a downgrade narrows back to
    exactly what the migration before wrote."""
    from app.models.notification import NOTIFICATION_KINDS, SUBJECT_TYPES

    module = _module()
    assert _values(module.KINDS_SQL) == NOTIFICATION_KINDS
    assert _values(module.KINDS_SQL_BEFORE) == _values(
        _load(BEFORE, "f1a3c5e7b9d2").KINDS_SQL
    )
    assert _values(module.SUBJECT_TYPES_SQL) == SUBJECT_TYPES
    assert _values(module.SUBJECT_TYPES_SQL_BEFORE) == _values(
        _load(BEFORE, "f1a3c5e7b9d2").SUBJECT_TYPES_SQL
    )
    assert set(_values(module.KINDS_SQL)) - set(
        _values(module.KINDS_SQL_BEFORE)
    ) == set(module.DISCUSSION_KINDS)


USER = uuid.UUID(int=2)


async def _in_scratch(engine, check) -> None:
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    before = _load(BEFORE, "f1a3c5e7b9d2")
    schema = f"migl7p2_{uuid.uuid4().hex[:8]}"
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            for ddl in (
                "CREATE TABLE notifications (id UUID PRIMARY KEY,"
                " user_id UUID NOT NULL, kind TEXT NOT NULL,"
                " subject_type TEXT NOT NULL,"
                f" CONSTRAINT ck_notifications_kind CHECK (kind IN ({before.KINDS_SQL})),"
                " CONSTRAINT ck_notifications_subject_type CHECK (subject_type IN"
                f" ({module.SUBJECT_TYPES_SQL_BEFORE})))",
                "CREATE TABLE discussion_threads (id UUID PRIMARY KEY)",
                "CREATE TABLE discussion_posts (id UUID PRIMARY KEY)",
            ):
                await conn.execute(text(ddl))

            async def run(step: str) -> None:
                def apply(sync_conn):
                    context = MigrationContext.configure(sync_conn)
                    with Operations.context(context):
                        getattr(module, step)()

                await conn.run_sync(apply)

            await check(conn, run)
        finally:
            await transaction.rollback()


async def _insert(conn, kind: str, subject_type: str) -> None:
    await conn.execute(
        text(
            "INSERT INTO notifications (id, user_id, kind, subject_type) "
            "VALUES (gen_random_uuid(), :u, :k, :s)"
        ),
        {"u": USER, "k": kind, "s": subject_type},
    )


async def test_up_down_and_up_again(engine):
    async def check(conn, run):
        await run("upgrade")
        await _insert(conn, "thread_reply", "discussion_post")
        await _insert(conn, "safety_waiting", "campaign")
        # Lane 9 A's kinds and subject type sit below this in the chain, so
        # both the upgrade and the downgrade must keep allowing them.
        await _insert(conn, "server_ownership_offer", "server_ownership_offer")
        await conn.execute(
            text(
                "INSERT INTO discussion_posts (id, imported_author) VALUES (:p, 'Ade')"
            ),
            {"p": uuid.uuid4()},
        )
        await run("downgrade")
        # The discussion rows the old CHECK can't hold are gone; the rest stay.
        kinds = (
            await conn.execute(text("SELECT kind FROM notifications ORDER BY kind"))
        ).scalars()
        assert list(kinds) == ["safety_waiting", "server_ownership_offer"]
        with pytest.raises(IntegrityError):
            async with conn.begin_nested():
                await _insert(conn, "thread_started", "discussion_thread")
        await run("upgrade")
        await _insert(conn, "thread_started", "discussion_thread")

    await _in_scratch(engine, check)
