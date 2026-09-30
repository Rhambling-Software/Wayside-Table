"""``10e5f6a7b8c9``: a test's AI use counts like any other, marked as a test
(D227).

The suite builds its schema with ``create_all``, so nothing else runs this
migration. These run its real ``upgrade()`` and ``downgrade()`` in a scratch
schema holding ``session_usage`` as ``b6c7d8e9fa0b`` first built it, plus the
tables it references, as ``test_recording_tests_migration`` does for its own.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from importlib import util
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

BACKEND_ROOT = Path(__file__).resolve().parent.parent
MIGRATION = BACKEND_ROOT / "alembic" / "versions" / "10e5f6a7b8c9_test_usage.py"

CAMPAIGN = uuid.UUID(int=1)
SESSION = uuid.UUID(int=2)
TEST = uuid.UUID(int=3)


def _module():
    spec = util.spec_from_file_location("m10e5f6a7b8c9", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _values(sql: str) -> tuple[str, ...]:
    return tuple(part.strip().strip("'") for part in sql.split(","))


def _now():
    return datetime.now(timezone.utc)


def test_this_migration_is_the_one_head():
    """The "one head" pin follows the newest migration (see
    test_notifications). It moved here from
    ``tests/wiki/test_handout_reveal_messages_migration`` when this landed on
    ``8c9d0e1f2a3b`` (#896)."""
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_revision("10e5f6a7b8c9") is not None
    assert scripts.get_revision("10e5f6a7b8c9").down_revision == "8c9d0e1f2a3b"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.add_column(" not in source
    assert "op.create_table(" not in source
    assert "sa.Enum(" not in source


def test_the_purposes_check_is_the_list_in_the_model():
    from app.models.session_usage import SESSION_USAGE_PURPOSES

    module = _module()
    assert _values(module.PURPOSES_SQL) == SESSION_USAGE_PURPOSES


# ── Scratch schema helpers ──────────────────────────────────────────────────


async def _run_alembic(conn, fn) -> None:
    """Run *fn* (``module.upgrade`` or ``module.downgrade``) against *conn*."""

    def apply(sync_conn):
        context = MigrationContext.configure(sync_conn)
        with Operations.context(context):
            fn()

    await conn.run_sync(apply)


async def _create_pre_migration_schema(conn) -> None:
    """``campaigns``, ``sessions``, ``recording_tests`` and ``session_usage``
    as they stood right before ``10e5f6a7b8c9`` — the last shape being
    ``b6c7d8e9fa0b``'s, with only the columns and constraints this migration
    reads or changes."""
    await conn.execute(text("CREATE TABLE campaigns (id UUID PRIMARY KEY)"))
    await conn.execute(
        text(
            "CREATE TABLE sessions (id UUID PRIMARY KEY, "
            "campaign_id UUID NOT NULL REFERENCES campaigns (id))"
        )
    )
    await conn.execute(
        text(
            "CREATE TABLE recording_tests (id UUID PRIMARY KEY, "
            "campaign_id UUID NOT NULL REFERENCES campaigns (id))"
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE session_usage (
                id UUID PRIMARY KEY,
                session_id UUID NOT NULL
                    REFERENCES sessions (id) ON DELETE CASCADE,
                campaign_id UUID NOT NULL
                    REFERENCES campaigns (id) ON DELETE CASCADE,
                started_at TIMESTAMPTZ NOT NULL,
                finished_at TIMESTAMPTZ NOT NULL,
                status TEXT NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
            )
            """
        )
    )
    await conn.execute(text("INSERT INTO campaigns (id) VALUES (:c)"), {"c": CAMPAIGN})
    await conn.execute(
        text("INSERT INTO sessions (id, campaign_id) VALUES (:s, :c)"),
        {"s": SESSION, "c": CAMPAIGN},
    )
    await conn.execute(
        text("INSERT INTO recording_tests (id, campaign_id) VALUES (:t, :c)"),
        {"t": TEST, "c": CAMPAIGN},
    )


async def _in_scratch(engine, check) -> None:
    """The pre-migration schema, upgraded, with *check* run against the
    connection afterwards. Always rolled back."""
    module = _module()
    schema = f"migtu_{uuid.uuid4().hex[:8]}"
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            await _create_pre_migration_schema(conn)
            await _run_alembic(conn, module.upgrade)
            await check(conn)
        finally:
            await transaction.rollback()


async def _insert_session_row(conn, row_id=None) -> uuid.UUID:
    row_id = row_id or uuid.uuid4()
    await conn.execute(
        text(
            "INSERT INTO session_usage "
            "(id, session_id, campaign_id, started_at, finished_at, status) "
            "VALUES (:i, :s, :c, :st, :f, 'succeeded')"
        ),
        {"i": row_id, "s": SESSION, "c": CAMPAIGN, "st": _now(), "f": _now()},
    )
    return row_id


async def _insert_test_row(conn, row_id=None, recording_test_id=TEST) -> uuid.UUID:
    row_id = row_id or uuid.uuid4()
    await conn.execute(
        text(
            "INSERT INTO session_usage "
            "(id, session_id, recording_test_id, purpose, campaign_id, "
            "started_at, finished_at, status) "
            "VALUES (:i, NULL, :t, 'test', :c, :st, :f, 'succeeded')"
        ),
        {"i": row_id, "t": recording_test_id, "c": CAMPAIGN, "st": _now(), "f": _now()},
    )
    return row_id


# ── upgrade ──────────────────────────────────────────────────────────────────


async def test_upgrade_lets_a_test_row_leave_session_id_null(engine):
    async def check(conn):
        row_id = await _insert_test_row(conn)
        row = (
            await conn.execute(
                text(
                    "SELECT session_id, recording_test_id, purpose "
                    "FROM session_usage WHERE id = :i"
                ),
                {"i": row_id},
            )
        ).one()
        assert row == (None, TEST, "test")

    await _in_scratch(engine, check)


async def test_upgrade_backfills_existing_rows_as_session(engine):
    """A row inserted *before* this migration ran (the pre-migration schema
    has no ``purpose`` column at all) reads ``session`` once it does."""

    async def check(conn, seeded_id):
        purpose = (
            await conn.execute(
                text("SELECT purpose FROM session_usage WHERE id = :i"),
                {"i": seeded_id},
            )
        ).scalar_one()
        assert purpose == "session"

    module = _module()
    schema = f"migtu_{uuid.uuid4().hex[:8]}"
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            await _create_pre_migration_schema(conn)
            seeded_id = await _insert_session_row(conn)
            await _run_alembic(conn, module.upgrade)
            await check(conn, seeded_id)
        finally:
            await transaction.rollback()


async def test_a_session_row_needs_session_id(engine):
    async def check(conn):
        with pytest.raises(IntegrityError):
            await conn.execute(
                text(
                    "INSERT INTO session_usage "
                    "(id, session_id, purpose, campaign_id, started_at, "
                    "finished_at, status) "
                    "VALUES (gen_random_uuid(), NULL, 'session', :c, :st, :f, "
                    "'succeeded')"
                ),
                {"c": CAMPAIGN, "st": _now(), "f": _now()},
            )

    await _in_scratch(engine, check)


async def test_a_test_row_must_leave_session_id_null(engine):
    async def check(conn):
        with pytest.raises(IntegrityError):
            await conn.execute(
                text(
                    "INSERT INTO session_usage "
                    "(id, session_id, purpose, campaign_id, started_at, "
                    "finished_at, status) "
                    "VALUES (gen_random_uuid(), :s, 'test', :c, :st, :f, "
                    "'succeeded')"
                ),
                {"s": SESSION, "c": CAMPAIGN, "st": _now(), "f": _now()},
            )

    await _in_scratch(engine, check)


async def test_an_unknown_purpose_is_refused(engine):
    async def check(conn):
        with pytest.raises(IntegrityError):
            await conn.execute(
                text(
                    "INSERT INTO session_usage "
                    "(id, session_id, purpose, campaign_id, started_at, "
                    "finished_at, status) "
                    "VALUES (gen_random_uuid(), :s, 'gossip', :c, :st, :f, "
                    "'succeeded')"
                ),
                {"s": SESSION, "c": CAMPAIGN, "st": _now(), "f": _now()},
            )

    await _in_scratch(engine, check)


async def test_deleting_the_test_sets_recording_test_id_null_and_keeps_the_row(engine):
    async def check(conn):
        row_id = await _insert_test_row(conn)
        await conn.execute(
            text("DELETE FROM recording_tests WHERE id = :t"), {"t": TEST}
        )
        row = (
            await conn.execute(
                text(
                    "SELECT recording_test_id, purpose FROM session_usage "
                    "WHERE id = :i"
                ),
                {"i": row_id},
            )
        ).one()
        assert row == (None, "test")

    await _in_scratch(engine, check)


async def test_deleting_the_session_cascades_the_usage_row(engine):
    """Unchanged behaviour: a ``session`` row still goes with its session."""

    async def check(conn):
        row_id = await _insert_session_row(conn)
        await conn.execute(text("DELETE FROM sessions WHERE id = :s"), {"s": SESSION})
        count = (
            await conn.execute(
                text("SELECT count(*) FROM session_usage WHERE id = :i"),
                {"i": row_id},
            )
        ).scalar_one()
        assert count == 0

    await _in_scratch(engine, check)


# ── up / down / up with seeded rows ─────────────────────────────────────────


async def test_up_down_up_with_seeded_rows(engine):
    """A session row and a test row: the test row is gone after the
    downgrade and ``NOT NULL`` is back on ``session_id``; upgrading again
    lets a fresh test row back in."""
    module = _module()
    schema = f"migtu_{uuid.uuid4().hex[:8]}"
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            await _create_pre_migration_schema(conn)
            await _run_alembic(conn, module.upgrade)

            session_row = await _insert_session_row(conn)
            await _insert_test_row(conn)

            # ── down: the test row goes, NOT NULL comes back ──────────────
            await _run_alembic(conn, module.downgrade)

            rows = (await conn.execute(text("SELECT id FROM session_usage"))).all()
            assert [r[0] for r in rows] == [session_row]

            with pytest.raises(IntegrityError):
                await conn.execute(
                    text(
                        "INSERT INTO session_usage "
                        "(id, session_id, campaign_id, started_at, "
                        "finished_at, status) VALUES (gen_random_uuid(), "
                        "NULL, :c, :st, :f, 'succeeded')"
                    ),
                    {"c": CAMPAIGN, "st": _now(), "f": _now()},
                )
        finally:
            await transaction.rollback()


async def test_downgrade_then_upgrade_again_admits_a_fresh_test_row(engine):
    module = _module()
    schema = f"migtu_{uuid.uuid4().hex[:8]}"
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            await _create_pre_migration_schema(conn)
            await _run_alembic(conn, module.upgrade)

            await _insert_session_row(conn)
            await _insert_test_row(conn)

            await _run_alembic(conn, module.downgrade)
            await _run_alembic(conn, module.upgrade)

            fresh_id = await _insert_test_row(conn)
            purpose = (
                await conn.execute(
                    text("SELECT purpose FROM session_usage WHERE id = :i"),
                    {"i": fresh_id},
                )
            ).scalar_one()
            assert purpose == "test"
        finally:
            await transaction.rollback()
