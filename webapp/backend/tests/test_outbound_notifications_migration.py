"""``10a1b2c3d4e5``: notifications out (lane 10 PR 2, #736).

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
MIGRATION = VERSIONS / "10a1b2c3d4e5_outbound_notifications.py"
BEFORE = VERSIONS / "7e5afe7a1b2c_table_rules_and_safety.py"


def _load(path: Path, name: str):
    spec = util.spec_from_file_location(name, path)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _module():
    return _load(MIGRATION, "10a1b2c3d4e5")


def _values(sql: str) -> tuple[str, ...]:
    return tuple(part.strip().strip("'") for part in sql.split(","))


def test_this_migration_is_still_in_the_chain():
    """Where this revision sits. The "one head" pin follows the newest
    migration (see test_notifications).

    Written on top of ``c4e6a8b0d2f1``, and re-chained at merge onto lane 8
    PR 1's ``8a1b2c3d4e5f``; the pin moved here from
    ``tests/wiki/test_wiki_migration``, and on to
    ``test_recording_tests_migration`` when lane 10 PR 6's ``10c3d4e5f6a7``
    (D124) was re-chained on top of this.
    """
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_revision("10c3d4e5f6a7").down_revision == "10a1b2c3d4e5"
    assert scripts.get_revision("10a1b2c3d4e5").down_revision == "8a1b2c3d4e5f"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.add_column(" not in source
    assert "op.drop_column(" not in source
    assert "op.create_table(" not in source
    assert "sa.Enum(" not in source


def test_the_check_is_the_union_and_the_models_list():
    """The CHECK this makes and the one ``create_all`` makes allow the same
    kinds — apart from the kinds carried for lanes not merged yet, and apart
    from ``reveal_taken_back``, added after this one by ``10b2c3d4e5f6`` (lane
    10 PR 4b) — ``test_reveal_discord_message_migration`` holds *that* union,
    the one actually in force, to the model.

    Written so that it holds both before and after those lanes merge: a carried
    kind is skipped only while the model does not have it, so once lane 9 A and
    lane 7 are in, this is plain equality with the model's list minus
    ``reveal_taken_back``.
    """
    from app.models.notification import NOTIFICATION_KINDS

    module = _module()
    in_force = _values(module.KINDS_SQL)
    # Widened again since (lane 10's ``10b2c3d4e5f6``, ``reveal_taken_back``,
    # then lane 8 PR 5's ``8a7b8c9d0e1f``, ``handout_shown``): this
    # migration's own list is a historical fact, not the union in force any
    # more — the same reasoning test_notifications gives its "later" set.
    # And ``c1007a1b2c3d`` (``level_waiting``, #1007) after those.
    later = {
        "reveal_taken_back",
        "handout_shown",
        "level_waiting",
        "campaign_invitation",  # ``a125c0b1e5e1`` (#125)
        "voices_to_name",  # ``e1541a1b2c3d`` (#1541)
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
    assert tuple(
        k for k in in_force if k not in module.CARRIED_KINDS or k in NOTIFICATION_KINDS
    ) == tuple(k for k in NOTIFICATION_KINDS if k not in later)
    # Every lane 10 kind is new, and every earlier kind is kept.
    assert set(module.LANE_10_KINDS) <= set(in_force)
    assert set(_values(_load(BEFORE, "7e5afe7a1b2c").KINDS_SQL)) <= set(in_force)
    # Lane 9 A's and lane 7's kinds are all there (the union).
    assert set(module.CARRIED_KINDS) == {
        "server_ownership_offer",
        "campaign_handed_on",
        "thread_started",
        "thread_reply",
        "rumour_decided",
        "thread_widened",
    }
    assert set(module.CARRIED_KINDS) <= set(in_force)
    # And a downgrade narrows back to exactly the union without lane 10's.
    assert _values(module.KINDS_SQL_BEFORE) == tuple(
        k for k in in_force if k not in module.LANE_10_KINDS
    )
    # Which is exactly the list in force before it: ``7f2d0c1a3b4e``'s
    # (``8a1b2c3d4e5f``, between them, does not touch the CHECK).
    assert _values(module.KINDS_SQL_BEFORE) == _values(
        _load(
            VERSIONS / "7f2d0c1a3b4e_discussion_notifications.py", "7f2d0c1a3b4e"
        ).KINDS_SQL
    )
    assert "ck_notifications_kind" not in (
        VERSIONS / "8a1b2c3d4e5f_wiki_text_and_audiences.py"
    ).read_text(encoding="utf-8")


def test_every_kind_has_a_category_and_the_gm_ones_are_gm_only():
    from app.models.notification import NotificationKind
    from app.services.notification_service import GM_ONLY_KINDS
    from app.services.notification_settings_service import category_of

    assert category_of(NotificationKind.session_reminder) == "sessions"
    # Its own row since D232 (O29, lane 10 PR 3) — see
    # test_session_feedback_category_migration for that split.
    assert category_of(NotificationKind.feedback_requested) == "session_feedback"
    assert category_of(NotificationKind.session_at_risk) == "gm_tasks"
    assert category_of(NotificationKind.audio_deletion_pending) == "gm_tasks"
    assert NotificationKind.session_at_risk in GM_ONLY_KINDS
    assert NotificationKind.audio_deletion_pending in GM_ONLY_KINDS
    assert NotificationKind.session_reminder not in GM_ONLY_KINDS
    assert NotificationKind.feedback_requested not in GM_ONLY_KINDS


USER = uuid.UUID(int=2)


async def _in_scratch(engine, steps, check) -> None:
    """The tables this migration touches, as they were before it, in a scratch
    schema; *steps* applied, then *check* run. Always rolled back."""
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    before = _load(BEFORE, "7e5afe7a1b2c")
    schema = f"migl10p2_{uuid.uuid4().hex[:8]}"
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            for ddl in (
                "CREATE TABLE users (id UUID PRIMARY KEY)",
                "CREATE TABLE campaigns (id UUID PRIMARY KEY,"
                " notification_channel_id TEXT)",
                "CREATE TABLE platform_links (id UUID PRIMARY KEY,"
                " user_id UUID NOT NULL, platform_user_id TEXT NOT NULL)",
                "CREATE TABLE notifications (id UUID PRIMARY KEY,"
                " user_id UUID NOT NULL, kind TEXT NOT NULL,"
                f" CONSTRAINT ck_notifications_kind CHECK (kind IN ({before.KINDS_SQL})))",
                "CREATE TABLE notification_deliveries ("
                " notification_id UUID REFERENCES notifications (id) ON DELETE CASCADE,"
                " channel TEXT NOT NULL)",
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


def _use_it(module):
    from alembic import op

    for kind in module.LANE_10_KINDS:
        op.execute(
            "INSERT INTO notifications (id, user_id, kind, in_bell) VALUES "
            f"(gen_random_uuid(), '{USER}', '{kind}', false)"
        )
    op.execute(
        "INSERT INTO notification_deliveries "
        "SELECT id, 'email' FROM notifications WHERE kind = 'session_reminder'"
    )
    # A carried kind is admitted too, so an upgrade through here never drops
    # lane 9 A's or lane 7's rows.
    op.execute(
        "INSERT INTO notifications (id, user_id, kind) VALUES "
        f"(gen_random_uuid(), '{USER}', 'thread_reply')"
    )


async def test_upgrade_adds_the_columns_and_admits_the_kinds(engine):
    async def check(conn):
        assert (await _columns(conn, "notifications"))["in_bell"] == "boolean"
        links = await _columns(conn, "platform_links")
        assert links["dm_failed_at"] == "timestamp with time zone"
        assert links["dm_failed_reason"] == "text"
        assert (await _columns(conn, "campaigns"))["voice_channel_id"] == "text"
        # The row that was there is a bell row, which is what every row was.
        old = await conn.scalar(
            text("SELECT in_bell FROM notifications WHERE kind = 'session_confirmed'")
        )
        assert old is True
        kinds = await conn.execute(text("SELECT kind FROM notifications"))
        assert set(kinds.scalars().all()) == {
            "session_confirmed",
            "session_reminder",
            "session_at_risk",
            "audio_deletion_pending",
            "feedback_requested",
            "thread_reply",
        }

    await _in_scratch(engine, [lambda m: m.upgrade(), _use_it], check)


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
        kinds = await conn.execute(text("SELECT kind FROM notifications"))
        # The downgrade deleted the rows its narrower CHECK could not hold,
        # and their delivery rows with them; the carried kind survives.
        assert set(kinds.scalars().all()) == {"session_confirmed", "thread_reply"}
        assert (
            await conn.scalar(text("SELECT count(*) FROM notification_deliveries")) == 0
        )
        assert "in_bell" in await _columns(conn, "notifications")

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
        assert "in_bell" not in await _columns(conn, "notifications")
        links = await _columns(conn, "platform_links")
        assert "dm_failed_at" not in links
        assert "dm_failed_reason" not in links
        assert "voice_channel_id" not in await _columns(conn, "campaigns")
        savepoint = await conn.begin_nested()
        with pytest.raises(IntegrityError):
            await conn.execute(
                text(
                    "INSERT INTO notifications VALUES "
                    f"(gen_random_uuid(), '{USER}', 'session_reminder')"
                )
            )
        await savepoint.rollback()

    await _in_scratch(
        engine, [lambda m: m.upgrade(), _use_it, lambda m: m.downgrade()], check
    )
