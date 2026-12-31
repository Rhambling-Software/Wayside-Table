"""``7e5afe7a1b2c``: Table rules & safety (#121, lane 7 PR 3).

The suite builds its schema with ``create_all``, so nothing else runs this
migration. These run its real ``upgrade()`` and ``downgrade()`` in a scratch
schema holding just the tables it touches, as ``test_shelf_cards_migration``
does.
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
MIGRATION = VERSIONS / "7e5afe7a1b2c_table_rules_and_safety.py"
BEFORE = VERSIONS / "d6e7f8a9b1c2_notification_transcript_failed.py"


def _load(path: Path, name: str):
    spec = util.spec_from_file_location(name, path)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _module():
    return _load(MIGRATION, "7e5afe7a1b2c")


def _values(sql: str) -> tuple[str, ...]:
    return tuple(part.strip().strip("'") for part in sql.split(","))


def test_this_migration_is_still_in_the_chain():
    """The "one head" pin follows the newest migration (see test_notifications).

    It moved here from ``test_started_at_quick_note_migration`` when this
    landed on top of ``d4e6f8a0b2c3`` (D116, lane 5), and on to
    ``test_drop_scene_text_migration`` when ``e5f7a9b1c3d4`` (lane 5 PR 4b) was
    re-chained on top of this.
    """
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_revision("e5f7a9b1c3d4").down_revision == "7e5afe7a1b2c"
    assert scripts.get_revision("7e5afe7a1b2c").down_revision == "d4e6f8a0b2c3"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.add_column(" not in source
    assert "op.create_table(" not in source
    assert "sa.Enum(" not in source


def test_the_migration_and_the_models_agree_on_the_kinds():
    """The CHECKs the migration makes and the ones ``create_all`` makes must
    allow the same values, or tests would pass on a rule production doesn't
    have."""
    from app.models.notification import NOTIFICATION_KINDS
    from app.models.safety import SAFETY_ENTRY_KINDS, SAFETY_SUBMISSION_KINDS

    module = _module()
    assert _values(module.ENTRY_KINDS_SQL) == SAFETY_ENTRY_KINDS
    assert _values(module.SUBMISSION_KINDS_SQL) == SAFETY_SUBMISSION_KINDS
    # This migration's widened CHECK was the one in force until
    # ``f1a3c5e7b9d2`` (lane 9 A, D68) widened it again, and lane 7 PR 2's
    # ``7f2d0c1a3b4e`` widened that with the discussion kinds, and lane 10's
    # ``10a1b2c3d4e5`` (#736) with its four; this is now a historical fact,
    # not the model's current list — see
    # ``test_outbound_notifications_migration`` for the one in force. The
    # next migration narrows back to exactly this list.
    later = _load(VERSIONS / "f1a3c5e7b9d2_server_owner.py", "f1a3c5e7b9d2")
    assert _values(module.KINDS_SQL) == _values(later.KINDS_SQL_BEFORE)
    discussions = _load(
        VERSIONS / "7f2d0c1a3b4e_discussion_notifications.py", "7f2d0c1a3b4e"
    )
    lane_10 = _load(VERSIONS / "10a1b2c3d4e5_outbound_notifications.py", "10a1b2c3d4e5")
    assert _values(module.KINDS_SQL) == tuple(
        k
        for k in NOTIFICATION_KINDS
        if k not in ("server_ownership_offer", "campaign_handed_on")
        and k not in discussions.DISCUSSION_KINDS
        and k not in lane_10.LANE_10_KINDS
        # Added later still, by lane 10's 10b2c3d4e5f6.
        and k != "reveal_taken_back"
        # Widened again since (lane 8 PR 5's ``8a7b8c9d0e1f``, ``handout_shown``).
        and k != "handout_shown"
        # And again (``c1007a1b2c3d``, ``level_waiting``, #1007).
        and k != "level_waiting"
        # And again (``a125c0b1e5e1``, ``campaign_invitation``, #125).
        and k != "campaign_invitation"
        # And again (``e1541a1b2c3d``, ``voices_to_name``, #1541).
        and k != "voices_to_name"
        # And again (``f1602a1b2c3d``, ``backup_failed``, #1602).
        and k != "backup_failed"
        # And again (``f1582a1b2c3d``, how an erasure ended, #1582).
        and k not in ("erasure_finished", "erasure_incomplete")
        # And again (``f1636a1b2c3d``, a vote nobody could decide, #1636).
        and k != "vote_undecided"
        # And again (``a1396b2c3d4e``, what an administrator did, #1396).
        and not k.startswith("admin_")
        # And again (``a1857b2c3d4e``, the switch for AI features, #1857).
        and k not in ("ai_turned_on", "ai_turned_off")
        # And again (``a1152b2c3d4e``, how full the server is, #1152).
        and k != "server_filling_up"
        # And again (``a1151b2c3d4e``, being added to a campaign, #1151).
        and k != "added_to_campaign"
    )
    # And a downgrade narrows back to exactly what the migration before wrote.
    assert _values(module.KINDS_SQL_BEFORE) == _values(
        _load(BEFORE, "d6e7f8a9b1c2").KINDS_SQL
    )


CAMPAIGN = uuid.UUID(int=1)
USER = uuid.UUID(int=2)
SESSION = uuid.UUID(int=3)


async def _in_scratch(engine, steps, check) -> None:
    """The tables this migration touches, as they were before it, in a scratch
    schema; *steps* applied, then *check* run. Always rolled back."""
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    before = _load(BEFORE, "d6e7f8a9b1c2")
    schema = f"migl7p3_{uuid.uuid4().hex[:8]}"
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            for ddl in (
                "CREATE TABLE users (id UUID PRIMARY KEY)",
                "CREATE TABLE campaigns (id UUID PRIMARY KEY)",
                "CREATE TABLE sessions (id UUID PRIMARY KEY)",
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
                text("INSERT INTO campaigns VALUES (:c)"), {"c": CAMPAIGN}
            )
            await conn.execute(text("INSERT INTO sessions VALUES (:s)"), {"s": SESSION})
            await conn.execute(
                text(
                    "INSERT INTO notifications VALUES "
                    "(gen_random_uuid(), :u, 'transcript_failed')"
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


async def _tables(conn) -> set[str]:
    rows = await conn.execute(
        text(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = current_schema()"
        )
    )
    return {r[0] for r in rows.all()}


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

    op.execute(
        "INSERT INTO safety_entries (id, campaign_id, kind, text, created_by) "
        f"VALUES (gen_random_uuid(), '{CAMPAIGN}', 'line', 'Harm to children', "
        f"'{USER}')"
    )
    op.execute(
        "INSERT INTO safety_submissions "
        "(id, campaign_id, kind, text, session_id, submitted_on) "
        f"VALUES (gen_random_uuid(), '{CAMPAIGN}', 'concern', 'Too far', "
        f"'{SESSION}', DATE '2026-09-22')"
    )
    op.execute(
        "INSERT INTO notifications VALUES "
        f"(gen_random_uuid(), '{USER}', 'safety_waiting')"
    )


async def test_upgrade_makes_the_tables_and_admits_the_kind(engine):
    async def check(conn):
        assert {"safety_entries", "safety_submissions"} <= await _tables(conn)
        submissions = await _columns(conn, "safety_submissions")
        assert set(submissions) == {
            "id",
            "campaign_id",
            "kind",
            "text",
            "session_id",
            "submitted_on",
        }
        assert submissions["submitted_on"] == "date"
        assert "removed_at" in await _columns(conn, "safety_entries")
        kinds = await conn.execute(text("SELECT kind FROM notifications ORDER BY kind"))
        assert kinds.scalars().all() == ["safety_waiting", "transcript_failed"]
        # The session going leaves the concern, about no session.
        await conn.execute(text("DELETE FROM sessions"))
        about = await conn.scalar(text("SELECT session_id FROM safety_submissions"))
        assert about is None
        # The writer going leaves the line.
        await conn.execute(text("DELETE FROM users"))
        writer = await conn.scalar(text("SELECT created_by FROM safety_entries"))
        assert writer is None

    await _in_scratch(engine, [lambda m: m.upgrade(), _use_it], check)


async def test_the_kinds_are_checked(engine):
    async def check(conn):
        for sql in (
            "INSERT INTO safety_entries (id, campaign_id, kind, text) "
            f"VALUES (gen_random_uuid(), '{CAMPAIGN}', 'boundary', 'x')",
            "INSERT INTO safety_submissions "
            "(id, campaign_id, kind, text, submitted_on) "
            f"VALUES (gen_random_uuid(), '{CAMPAIGN}', 'rant', 'x', current_date)",
        ):
            savepoint = await conn.begin_nested()
            with pytest.raises(IntegrityError):
                await conn.execute(text(sql))
            await savepoint.rollback()

    await _in_scratch(engine, [lambda m: m.upgrade()], check)


async def test_downgrade_then_upgrade_again(engine):
    async def check(conn):
        assert {"safety_entries", "safety_submissions"} <= await _tables(conn)
        assert await conn.scalar(text("SELECT count(*) FROM safety_entries")) == 0
        kinds = await conn.execute(text("SELECT kind FROM notifications"))
        # The downgrade deleted the row its narrower CHECK could not hold.
        assert kinds.scalars().all() == ["transcript_failed"]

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
        assert not {"safety_entries", "safety_submissions"} & await _tables(conn)
        savepoint = await conn.begin_nested()
        with pytest.raises(IntegrityError):
            await conn.execute(
                text(
                    "INSERT INTO notifications VALUES "
                    f"(gen_random_uuid(), '{USER}', 'safety_waiting')"
                )
            )
        await savepoint.rollback()

    await _in_scratch(
        engine, [lambda m: m.upgrade(), _use_it, lambda m: m.downgrade()], check
    )
