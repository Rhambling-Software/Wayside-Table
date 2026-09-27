"""``10d4e5f6a7b8``: the star-and-wish ask gets its own row (D232, O29, #736).

The suite builds its schema with ``create_all``, so nothing else runs this
migration. These run its real ``upgrade()`` and ``downgrade()`` in a scratch
schema holding just ``notification_settings``, as ``test_safety_migration``
does for its own table.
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
MIGRATION = (
    BACKEND_ROOT / "alembic" / "versions" / "10d4e5f6a7b8_session_feedback_category.py"
)


def _module():
    spec = util.spec_from_file_location("10d4e5f6a7b8", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _values(sql: str) -> tuple[str, ...]:
    return tuple(part.strip().strip("'") for part in sql.split(","))


def test_this_migration_is_still_in_the_chain():
    """Where this revision sits (see test_notifications).

    Written on top of ``10c3d4e5f6a7``; the pin moved here from
    ``test_recording_tests_migration``, and on to
    ``test_reveal_discord_message_migration`` when lane 10 PR 4b's
    ``10b2c3d4e5f6`` (O10) was chained on top of this.
    """
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_revision("10b2c3d4e5f6").down_revision == "10d4e5f6a7b8"
    assert scripts.get_revision("10d4e5f6a7b8").down_revision == "10c3d4e5f6a7"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.add_column(" not in source
    assert "op.create_table(" not in source
    assert "sa.Enum(" not in source


def test_the_widened_category_check_is_the_list_in_the_model():
    from app.models.notification import NOTIFICATION_CATEGORIES

    module = _module()
    assert _values(module.CATEGORIES_SQL) == NOTIFICATION_CATEGORIES
    assert _values(module.CATEGORIES_SQL_BEFORE) == (
        "sessions",
        "recaps",
        "discussions",
        "wiki",
        "gm_tasks",
    )


def test_every_kind_still_has_a_category():
    from app.models.notification import NotificationKind
    from app.services.notification_settings_service import category_of

    assert category_of(NotificationKind.feedback_requested) == "session_feedback"
    # Nothing else moved off ``sessions``.
    assert category_of(NotificationKind.session_reminder) == "sessions"
    assert category_of(NotificationKind.session_confirmed) == "sessions"


USER_A = uuid.UUID(int=1)
USER_B = uuid.UUID(int=2)


async def _in_scratch(engine, steps, check) -> None:
    """``notification_settings`` alone, as it was before this migration, in a
    scratch schema; *steps* applied, then *check* run. Always rolled back."""
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    schema = f"migl10p3_{uuid.uuid4().hex[:8]}"
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            await conn.execute(
                text(
                    "CREATE TABLE notification_settings ("
                    " user_id UUID NOT NULL, category TEXT NOT NULL,"
                    " channel TEXT NOT NULL, enabled BOOLEAN NOT NULL,"
                    " PRIMARY KEY (user_id, category, channel),"
                    " CONSTRAINT ck_notification_settings_category"
                    " CHECK (category IN "
                    f"({module.CATEGORIES_SQL_BEFORE})))"
                )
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


def _seed(module):
    from alembic import op

    op.execute(
        "INSERT INTO notification_settings (user_id, category, channel, enabled) "
        "VALUES "
        f"('{USER_A}', 'sessions', 'email', true), "
        f"('{USER_A}', 'sessions', 'discord_dm', false), "
        f"('{USER_A}', 'wiki', 'email', true), "
        f"('{USER_B}', 'sessions', 'email', false)"
    )


async def test_upgrade_copies_the_sessions_row_for_each_channel(engine):
    async def check(conn):
        rows = (
            await conn.execute(
                text(
                    "SELECT user_id, channel, enabled FROM notification_settings "
                    "WHERE category = 'session_feedback' ORDER BY user_id, channel"
                )
            )
        ).all()
        assert {(r.user_id, r.channel, r.enabled) for r in rows} == {
            (USER_A, "discord_dm", False),
            (USER_A, "email", True),
            (USER_B, "email", False),
        }
        # ``sessions`` itself is untouched — a copy, not a move.
        sessions_rows = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM notification_settings "
                    "WHERE category = 'sessions'"
                )
            )
        ).scalar_one()
        assert sessions_rows == 3
        # And nothing not-``sessions`` was copied.
        wiki_rows = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM notification_settings "
                    "WHERE category = 'session_feedback' AND user_id = :u"
                ),
                {"u": USER_A},
            )
        ).scalar_one()
        assert wiki_rows == 2  # email + discord_dm, not a third for 'wiki'

    await _in_scratch(engine, [_seed, lambda m: m.upgrade()], check)


async def test_upgrade_is_idempotent_against_a_replayed_deploy(engine):
    """Running the INSERT again must not explode on the primary key it
    already satisfied — belt-and-braces for a replayed deploy."""

    async def check(conn):
        count = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM notification_settings "
                    "WHERE category = 'session_feedback'"
                )
            )
        ).scalar_one()
        assert count == 3  # not 6 — the second INSERT touched nothing

    await _in_scratch(
        engine,
        [_seed, lambda m: m.upgrade(), lambda m: m.upgrade()],
        check,
    )


async def test_an_unknown_category_is_still_refused(engine):
    async def check(conn):
        savepoint = await conn.begin_nested()
        with pytest.raises(IntegrityError):
            await conn.execute(
                text(
                    "INSERT INTO notification_settings VALUES "
                    f"('{USER_A}', 'gossip', 'email', true)"
                )
            )
        await savepoint.rollback()

    await _in_scratch(engine, [lambda m: m.upgrade()], check)


async def test_downgrade_deletes_the_new_rows_and_narrows_the_check(engine):
    async def check(conn):
        count = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM notification_settings "
                    "WHERE category = 'session_feedback'"
                )
            )
        ).scalar_one()
        assert count == 0
        # ``sessions`` rows survive: downgrade only ever touches the copy.
        sessions_rows = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM notification_settings "
                    "WHERE category = 'sessions'"
                )
            )
        ).scalar_one()
        assert sessions_rows == 3
        savepoint = await conn.begin_nested()
        with pytest.raises(IntegrityError):
            await conn.execute(
                text(
                    "INSERT INTO notification_settings VALUES "
                    f"('{USER_A}', 'session_feedback', 'email', true)"
                )
            )
        await savepoint.rollback()

    await _in_scratch(
        engine,
        [_seed, lambda m: m.upgrade(), lambda m: m.downgrade()],
        check,
    )


async def test_downgrade_then_upgrade_again_restores_the_copy(engine):
    async def check(conn):
        count = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM notification_settings "
                    "WHERE category = 'session_feedback'"
                )
            )
        ).scalar_one()
        assert count == 3

    await _in_scratch(
        engine,
        [
            _seed,
            lambda m: m.upgrade(),
            lambda m: m.downgrade(),
            lambda m: m.upgrade(),
        ],
        check,
    )
