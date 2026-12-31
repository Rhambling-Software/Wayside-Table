"""``10b2c3d4e5f6``: reactions and taking things back (O10, lane 10 PR 4b, #736)

The suite builds its schema with ``create_all``, so nothing else runs this
migration. These run its real ``upgrade()`` and ``downgrade()`` in a scratch
schema holding just the tables it touches, as ``test_safety_migration`` does.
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
MIGRATION = VERSIONS / "10b2c3d4e5f6_reveal_discord_message.py"


def _load(path: Path, name: str):
    spec = util.spec_from_file_location(name, path)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _module():
    return _load(MIGRATION, "10b2c3d4e5f6")


def _values(sql: str) -> tuple[str, ...]:
    return tuple(part.strip().strip("'") for part in sql.split(","))


def test_this_migration_is_still_in_the_chain():
    """Where this revision sits (see test_notifications).

    Written on top of ``10d4e5f6a7b8``; the pin moved here from
    ``test_session_feedback_category_migration``, and on to
    ``tests/wiki/test_wiki_links_migration`` when lane 8 PR 2a's
    ``8b2c3d4e5f6a`` was re-chained on top of this at merge.
    """
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_revision("8b2c3d4e5f6a").down_revision == "10b2c3d4e5f6"
    assert scripts.get_revision("10b2c3d4e5f6").down_revision == "10d4e5f6a7b8"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.add_column(" not in source
    assert "op.create_table(" not in source
    assert "sa.Enum(" not in source


def test_the_check_is_the_union_and_the_models_list():
    """A historical fact since lane 8 PR 5's ``8a7b8c9d0e1f`` widened the
    CHECK again with ``handout_shown`` (``tests/wiki/test_handouts_migration``
    holds that one, the union in force, to the model): the model's list
    without any kind added later on the chain (``level_waiting`` since, with
    ``c1007a1b2c3d``, #1007)."""
    from app.models.notification import NOTIFICATION_KINDS

    later = {
        "handout_shown",
        "level_waiting",
        "campaign_invitation",
        "voices_to_name",
        "backup_failed",
        "erasure_finished",
        "erasure_incomplete",
        "vote_undecided",
        "admin_processing_again",
        "admin_new_summary",
        "admin_stopped_processing",
        "admin_wiki_suggestions",
        "ai_turned_on",  # ``a1857b2c3d4e`` (#1857)
        "ai_turned_off",
        "server_filling_up",  # ``a1152b2c3d4e`` (#1152)
        "added_to_campaign",  # ``a1151b2c3d4e`` (#1151)
    }
    module = _module()
    assert _values(module.KINDS_SQL) == tuple(
        k for k in NOTIFICATION_KINDS if k not in later
    )
    # And a downgrade narrows back to exactly the union without this one.
    assert _values(module.KINDS_SQL_BEFORE) == tuple(
        k for k in NOTIFICATION_KINDS if k != module.NEW_KIND and k not in later
    )


def test_every_kind_still_has_a_category_and_reveal_taken_back_is_gm_only():
    from app.models.notification import NotificationKind
    from app.services.notification_service import GM_ONLY_KINDS
    from app.services.notification_settings_service import category_of

    assert category_of(NotificationKind.reveal_taken_back) == "gm_tasks"
    assert NotificationKind.reveal_taken_back in GM_ONLY_KINDS
    # Nothing else moved.
    assert category_of(NotificationKind.session_at_risk) == "gm_tasks"


USER = uuid.UUID(int=2)


async def _in_scratch(engine, steps, check) -> None:
    """``notifications`` and ``shelf_reveals``, as they were before this
    migration, in a scratch schema; *steps* applied, then *check* run. Always
    rolled back."""
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    before = _load(VERSIONS / "10a1b2c3d4e5_outbound_notifications.py", "10a1b2c3d4e5")
    schema = f"migl10p4b_{uuid.uuid4().hex[:8]}"
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            for ddl in (
                "CREATE TABLE users (id UUID PRIMARY KEY)",
                "CREATE TABLE sessions (id UUID PRIMARY KEY)",
                "CREATE TABLE shelf_cards (id UUID PRIMARY KEY)",
                "CREATE TABLE notifications (id UUID PRIMARY KEY,"
                " user_id UUID NOT NULL, kind TEXT NOT NULL,"
                f" CONSTRAINT ck_notifications_kind CHECK (kind IN ({before.KINDS_SQL})))",
                "CREATE TABLE shelf_reveals (id UUID PRIMARY KEY,"
                " session_id UUID NOT NULL REFERENCES sessions (id),"
                " shelf_card_id UUID REFERENCES shelf_cards (id),"
                " title TEXT NOT NULL, player_text TEXT NOT NULL,"
                " targets JSONB NOT NULL DEFAULT '[]'::jsonb,"
                " revealed_by UUID REFERENCES users (id),"
                " revealed_at TIMESTAMPTZ NOT NULL DEFAULT now(),"
                " revoked_at TIMESTAMPTZ)",
            ):
                await conn.execute(text(ddl))
            await conn.execute(text("INSERT INTO users VALUES (:u)"), {"u": USER})
            await conn.execute(
                text(
                    "INSERT INTO notifications VALUES "
                    "(gen_random_uuid(), :u, 'session_confirmed')"
                ),
                {"u": USER},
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


async def _columns(conn, table: str) -> dict[str, str]:
    rows = await conn.execute(
        text(
            "SELECT column_name, data_type FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = :t"
        ),
        {"t": table},
    )
    return dict(rows.all())


async def test_upgrade_adds_the_columns_and_admits_the_kind(engine):
    async def check(conn):
        columns = await _columns(conn, "shelf_reveals")
        assert columns["discord_message_id"] == "text"
        assert columns["discord_channel_id"] == "text"
        await conn.execute(
            text(
                "INSERT INTO notifications (id, user_id, kind) VALUES "
                f"(gen_random_uuid(), '{USER}', 'reveal_taken_back')"
            )
        )
        # A kind from before this migration still stands.
        kinds = (
            (await conn.execute(text("SELECT kind FROM notifications"))).scalars().all()
        )
        assert set(kinds) == {"session_confirmed", "reveal_taken_back"}

    await _in_scratch(engine, [lambda m: m.upgrade()], check)


async def test_an_unknown_kind_is_still_refused(engine):
    async def check(conn):
        savepoint = await conn.begin_nested()
        with pytest.raises(IntegrityError):
            await conn.execute(
                text(
                    "INSERT INTO notifications (id, user_id, kind) VALUES "
                    f"(gen_random_uuid(), '{USER}', 'gossip')"
                )
            )
        await savepoint.rollback()

    await _in_scratch(engine, [lambda m: m.upgrade()], check)


async def test_downgrade_then_upgrade_again(engine):
    async def check(conn):
        kinds = (
            (await conn.execute(text("SELECT kind FROM notifications"))).scalars().all()
        )
        # The downgrade deleted the row its narrower CHECK could not hold.
        assert set(kinds) == {"session_confirmed"}
        assert "discord_message_id" in await _columns(conn, "shelf_reveals")

    def _use_it(m):
        from alembic import op

        op.execute(
            "INSERT INTO notifications (id, user_id, kind) VALUES "
            f"(gen_random_uuid(), '{USER}', 'reveal_taken_back')"
        )

    await _in_scratch(
        engine,
        [
            lambda m: m.upgrade(),
            _use_it,
            lambda m: m.downgrade(),
            lambda m: m.upgrade(),
        ],
        check,
    )


async def test_downgrade_leaves_the_old_shape(engine):
    async def check(conn):
        columns = await _columns(conn, "shelf_reveals")
        assert "discord_message_id" not in columns
        assert "discord_channel_id" not in columns
        savepoint = await conn.begin_nested()
        with pytest.raises(IntegrityError):
            await conn.execute(
                text(
                    "INSERT INTO notifications (id, user_id, kind) VALUES "
                    f"(gen_random_uuid(), '{USER}', 'reveal_taken_back')"
                )
            )
        await savepoint.rollback()

    await _in_scratch(engine, [lambda m: m.upgrade(), lambda m: m.downgrade()], check)
