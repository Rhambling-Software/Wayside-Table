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


def test_this_migration_is_still_in_the_chain():
    """Where this revision sits. The "one head" pin moved on to
    ``tests/wiki/test_wiki_migration`` when ``8a1b2c3d4e5f`` (lane 8 PR 1)
    landed on top of it (see test_notifications for the whole history)."""
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_revision("7f2d0c1a3b4e").down_revision == "7d15c0a1b2e3"
    assert scripts.get_revision("8a1b2c3d4e5f").down_revision == "7f2d0c1a3b4e"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.add_column(" not in source
    assert "op.create_table(" not in source
    assert "sa.Enum(" not in source


def test_the_lists_are_the_models():
    """The CHECKs this wrote are the model's lists; a downgrade narrows back to
    exactly what the migration before wrote.

    Its kind CHECK was the one in force until lane 10's ``10a1b2c3d4e5``
    (#736) widened it with four more; it is a historical fact now, the model's
    list without those, and exactly what ``10a1b2c3d4e5`` narrows back to.
    ``test_outbound_notifications_migration`` holds the one in force. Kinds
    added later still (``reveal_taken_back``, lane 10's ``10b2c3d4e5f6``) are
    left out the same way."""
    from app.models.notification import NOTIFICATION_KINDS, SUBJECT_TYPES

    module = _module()
    lane_10 = _load(VERSIONS / "10a1b2c3d4e5_outbound_notifications.py", "10a1b2c3d4e5")
    # Widened again since: lane 10's ``10b2c3d4e5f6`` (``reveal_taken_back``)
    # and lane 8 PR 5's ``8a7b8c9d0e1f`` (``handout_shown``) — not in the
    # model's list at this migration's own point in the chain.
    # And ``c1007a1b2c3d`` (``level_waiting``, #1007) after those.
    later = set(lane_10.LANE_10_KINDS) | {
        "reveal_taken_back",
        "handout_shown",
        "level_waiting",
        # And ``a125c0b1e5e1`` (#125).
        "campaign_invitation",
        # And ``e1541a1b2c3d`` (#1541).
        "voices_to_name",
        "backup_failed",  # ``f1602a1b2c3d`` (#1602)
        "erasure_finished",  # ``f1582a1b2c3d`` (#1582)
        "erasure_incomplete",
        "vote_undecided",  # ``f1636a1b2c3d`` (#1636)
        "admin_processing_again",
        "admin_new_summary",
        "admin_stopped_processing",
        "admin_wiki_suggestions",
        "ai_turned_on",  # ``a1857b2c3d4e`` (#1857)
        "ai_turned_off",
        "server_filling_up",  # ``a1152b2c3d4e`` (#1152)
        "added_to_campaign",  # ``a1151b2c3d4e`` (#1151)
    }
    assert _values(module.KINDS_SQL) == tuple(
        k for k in NOTIFICATION_KINDS if k not in later
    )
    assert _values(module.KINDS_SQL) == _values(lane_10.KINDS_SQL_BEFORE)
    assert _values(module.KINDS_SQL_BEFORE) == _values(
        _load(BEFORE, "f1a3c5e7b9d2").KINDS_SQL
    )
    # Widened again since (lane 8 PR 5's ``8a7b8c9d0e1f``, ``lore_entry``):
    # this migration's list is a historical fact now too, not the union in
    # force — the model's list without that one.
    assert _values(module.SUBJECT_TYPES_SQL) == tuple(
        s
        for s in SUBJECT_TYPES
        if s not in ("lore_entry", "campaign_invite", "backup_log", "server_load")
    )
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
