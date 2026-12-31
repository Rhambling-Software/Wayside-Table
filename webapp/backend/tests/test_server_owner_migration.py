"""``f1a3c5e7b9d2``: the server has an owner (D68, IS-397, lane 9 A).

The suite builds its schema with ``create_all``, so nothing else runs this
migration. These run its real ``upgrade()``/``downgrade()`` in a scratch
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
MIGRATION = VERSIONS / "f1a3c5e7b9d2_server_owner.py"
BEFORE_KINDS = VERSIONS / "7e5afe7a1b2c_table_rules_and_safety.py"
BEFORE_SUBJECT_TYPES = VERSIONS / "f5a6b7c8d9eb_notifications.py"
#: Lane 7 PR 2, which widens both CHECKs again on top of this one.
LATER = VERSIONS / "7f2d0c1a3b4e_discussion_notifications.py"


def _load(path: Path, name: str):
    spec = util.spec_from_file_location(name, path)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _module():
    return _load(MIGRATION, "f1a3c5e7b9d2")


def _values(sql: str) -> tuple[str, ...]:
    return tuple(part.strip().strip("'") for part in sql.split(","))


def test_this_migration_is_still_in_the_chain():
    """The "one head" pin follows the newest migration (see test_notifications).

    It moved here from ``test_discord_webhook_fallback_removal_migration``
    when this landed on top of ``c4e6a8b0d2f1`` (lane 9 B1, D67), and on to
    ``test_media_archive_path_and_bot_token_removal_migration`` when
    ``b3d5f7a9c1e4`` (lane 9 B2) was re-chained on top of this.
    """
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_revision("b3d5f7a9c1e4").down_revision == "f1a3c5e7b9d2"
    assert scripts.get_revision("f1a3c5e7b9d2").down_revision == "c4e6a8b0d2f1"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.add_column(" not in source
    assert "op.create_table(" not in source
    assert "sa.Enum(" not in source


def test_the_widened_kind_check_is_the_list_in_the_model():
    """The two new kinds exist in both the CHECK and the model, or in neither.

    ``7e5afe7a1b2c``'s list was the one in force until this migration, and
    this one's until lane 7 PR 2's ``7f2d0c1a3b4e`` widened it with the
    discussion kinds, and lane 10's ``10a1b2c3d4e5`` with its four
    (``test_outbound_notifications_migration`` holds that union to the model).
    So this CHECK is the model's list less those, and the next migration
    narrows back to exactly it.
    """
    from app.models.notification import NOTIFICATION_KINDS

    module = _module()
    before = _load(BEFORE_KINDS, "7e5afe7a1b2c")
    later = _load(LATER, "7f2d0c1a3b4e")
    lane_10 = _load(
        LATER.parent / "10a1b2c3d4e5_outbound_notifications.py", "10a1b2c3d4e5"
    )

    assert _values(module.KINDS_SQL) == tuple(
        k
        for k in NOTIFICATION_KINDS
        if k not in later.DISCUSSION_KINDS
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
    assert _values(later.KINDS_SQL_BEFORE) == _values(module.KINDS_SQL)
    assert "server_ownership_offer" in NOTIFICATION_KINDS
    assert "campaign_handed_on" in NOTIFICATION_KINDS
    # And a downgrade narrows back to exactly what the migration before wrote.
    assert _values(module.KINDS_SQL_BEFORE) == _values(before.KINDS_SQL)


def test_the_widened_subject_type_check_is_the_list_in_the_model():
    from app.models.notification import SUBJECT_TYPES

    module = _module()
    before = _load(BEFORE_SUBJECT_TYPES, "f5a6b7c8d9eb")
    later = _load(LATER, "7f2d0c1a3b4e")

    # In force until lane 7 PR 2 added the discussion subjects on top.
    assert _values(module.SUBJECT_TYPES_SQL) == tuple(
        s
        for s in SUBJECT_TYPES
        if s not in later.DISCUSSION_SUBJECTS
        # Widened again since (lane 8 PR 5's ``8a7b8c9d0e1f``, ``lore_entry``).
        and s not in ("lore_entry", "campaign_invite", "backup_log", "server_load")
    )
    assert _values(later.SUBJECT_TYPES_SQL_BEFORE) == _values(module.SUBJECT_TYPES_SQL)
    assert "server_ownership_offer" in SUBJECT_TYPES
    assert _values(module.SUBJECT_TYPES_SQL_BEFORE) == _values(before.SUBJECT_TYPES_SQL)


def test_the_offer_outcomes_match_the_campaign_ones():
    """Reused rather than redefined — see the model's own docstring."""
    from app.models.campaign_ownership_offer import OFFER_OUTCOMES

    module = _module()
    assert _values(module.OUTCOMES_SQL) == OFFER_OUTCOMES


# ── Scratch-schema behaviour ─────────────────────────────────────────────────

ADMIN_A = uuid.UUID(int=1)
ADMIN_B = uuid.UUID(int=2)
NON_ADMIN = uuid.UUID(int=3)


async def _in_scratch(engine, steps, check, *, seed=None) -> None:
    """The tables this migration touches, as they were before it, in a
    scratch schema; *seed* (optional) then *steps* applied, then *check* run.
    Always rolled back."""
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    before_kinds = _load(BEFORE_KINDS, "7e5afe7a1b2c")
    before_subjects = _load(BEFORE_SUBJECT_TYPES, "f5a6b7c8d9eb")
    schema = f"migl9a_{uuid.uuid4().hex[:8]}"
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            for ddl in (
                "CREATE TABLE users ("
                " id UUID PRIMARY KEY,"
                " is_admin BOOLEAN NOT NULL DEFAULT false,"
                " created_at TIMESTAMPTZ NOT NULL DEFAULT now())",
                "CREATE TABLE audit_logs ("
                " id UUID PRIMARY KEY DEFAULT gen_random_uuid(),"
                " actor_id UUID,"
                " event TEXT NOT NULL,"
                " created_at TIMESTAMPTZ NOT NULL DEFAULT now())",
                "CREATE TABLE notifications ("
                " id UUID PRIMARY KEY,"
                " user_id UUID NOT NULL,"
                " kind TEXT NOT NULL,"
                " subject_type TEXT NOT NULL,"
                f" CONSTRAINT ck_notifications_kind CHECK (kind IN ({before_kinds.KINDS_SQL})),"
                " CONSTRAINT ck_notifications_subject_type "
                f"CHECK (subject_type IN ({before_subjects.SUBJECT_TYPES_SQL})))",
            ):
                await conn.execute(text(ddl))
            if seed is not None:
                await seed(conn)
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


async def _owner_ids(conn) -> list[uuid.UUID]:
    rows = await conn.execute(
        text("SELECT id FROM users WHERE is_server_owner ORDER BY id")
    )
    return [r[0] for r in rows.all()]


async def test_upgrade_adds_the_column_and_the_table(engine):
    async def check(conn):
        assert {"server_ownership_offers"} <= await _tables(conn)
        cols = await conn.execute(
            text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = current_schema() AND table_name = 'users'"
            )
        )
        assert "is_server_owner" in {r[0] for r in cols.all()}

    await _in_scratch(engine, [lambda m: m.upgrade()], check)


async def test_backfill_prefers_the_setup_finisher_if_still_admin(engine):
    async def seed(conn):
        await conn.execute(
            text(
                "INSERT INTO users (id, is_admin, created_at) VALUES "
                "(:a, true, now()), (:b, true, now() - interval '1 day')"
            ),
            {"a": ADMIN_A, "b": ADMIN_B},
        )
        await conn.execute(
            text(
                "INSERT INTO audit_logs (actor_id, event, created_at) VALUES "
                "(:a, 'admin.setup.finished', now())"
            ),
            {"a": ADMIN_A},
        )

    async def check(conn):
        # ADMIN_A finished setup and is still an admin, so they win even
        # though ADMIN_B was created first.
        assert await _owner_ids(conn) == [ADMIN_A]

    await _in_scratch(engine, [lambda m: m.upgrade()], check, seed=seed)


async def test_backfill_falls_back_to_earliest_admin_if_the_finisher_left(engine):
    async def seed(conn):
        # ADMIN_A finished setup once, but is no longer an admin.
        await conn.execute(
            text(
                "INSERT INTO users (id, is_admin, created_at) VALUES "
                "(:a, false, now() - interval '2 days'), "
                "(:b, true, now() - interval '1 day')"
            ),
            {"a": ADMIN_A, "b": ADMIN_B},
        )
        await conn.execute(
            text(
                "INSERT INTO audit_logs (actor_id, event, created_at) VALUES "
                "(:a, 'admin.setup.finished', now())"
            ),
            {"a": ADMIN_A},
        )

    async def check(conn):
        assert await _owner_ids(conn) == [ADMIN_B]

    await _in_scratch(engine, [lambda m: m.upgrade()], check, seed=seed)


async def test_backfill_picks_nobody_with_no_administrators(engine):
    async def seed(conn):
        await conn.execute(
            text("INSERT INTO users (id, is_admin) VALUES (:a, false)"),
            {"a": NON_ADMIN},
        )

    async def check(conn):
        assert await _owner_ids(conn) == []

    await _in_scratch(engine, [lambda m: m.upgrade()], check, seed=seed)


async def test_the_kinds_and_subject_type_are_checked(engine):
    async def check(conn):
        for sql in (
            "INSERT INTO notifications (id, user_id, kind, subject_type) "
            f"VALUES (gen_random_uuid(), '{ADMIN_A}', 'server_ownership_offer', "
            "'server_ownership_offer')",
        ):
            await conn.execute(text(sql))
        # The two new values now admitted, on both CHECKs.
        kinds = await conn.execute(text("SELECT kind FROM notifications"))
        assert kinds.scalars().all() == ["server_ownership_offer"]

        savepoint = await conn.begin_nested()
        with pytest.raises(IntegrityError):
            await conn.execute(
                text(
                    "INSERT INTO notifications (id, user_id, kind, subject_type) "
                    f"VALUES (gen_random_uuid(), '{ADMIN_A}', 'not_a_kind', 'session')"
                )
            )
        await savepoint.rollback()

    await _in_scratch(engine, [lambda m: m.upgrade()], check)


async def test_downgrade_removes_what_it_added(engine):
    async def check(conn):
        assert "server_ownership_offers" not in await _tables(conn)
        cols = await conn.execute(
            text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = current_schema() AND table_name = 'users'"
            )
        )
        assert "is_server_owner" not in {r[0] for r in cols.all()}

    await _in_scratch(engine, [lambda m: m.upgrade(), lambda m: m.downgrade()], check)


async def test_up_down_up_on_a_fresh_schema(engine):
    """Migration reversibility, per the harness convention."""

    async def check(conn):
        assert {"server_ownership_offers"} <= await _tables(conn)

    await _in_scratch(
        engine,
        [lambda m: m.upgrade(), lambda m: m.downgrade(), lambda m: m.upgrade()],
        check,
    )
