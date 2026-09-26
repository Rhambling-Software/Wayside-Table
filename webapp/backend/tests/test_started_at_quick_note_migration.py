"""``d4e6f8a0b2c3``: when a session began, and the quick note's versions (#731).

The suite builds its schema with ``create_all``, so nothing else runs this
migration. These run its real ``upgrade()`` and ``downgrade()`` in a scratch
schema against seeded rows, as ``test_audio_deleted_at_migration`` does: a
session in progress gets its confirmed time as its start and nothing else is
invented, the versions' CHECK takes ``quick_note``, and a downgrade gives back
the tables that were there without losing a version.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from importlib import util
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.models.session_note import NOTE_VERSION_SOURCES

BACKEND_ROOT = Path(__file__).resolve().parent.parent
MIGRATION = (
    BACKEND_ROOT
    / "alembic"
    / "versions"
    / "d4e6f8a0b2c3_session_started_at_quick_note.py"
)
DUE = datetime(2026, 9, 18, 19, 0, tzinfo=timezone.utc)


def _module():
    spec = util.spec_from_file_location("d4e6f8a0b2c3", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_this_migration_is_still_in_the_chain():
    """The "one head" pin follows the newest migration (see test_notifications).

    It moved here from ``test_shelf_cards_migration`` when this landed on top
    of ``c3d5e7f9a1b2`` (lane 5, re-chained at merge: it was written on top of
    ``a9b0c1d2e3f5`` beside scenes), and on to ``test_drop_scene_text_migration``
    when ``e5f7a9b1c3d4`` (lane 5 PR 4b) landed on top of this.
    """
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_revision("e5f7a9b1c3d4").down_revision == "d4e6f8a0b2c3"
    assert scripts.get_revision("d4e6f8a0b2c3").down_revision == "c3d5e7f9a1b2"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.add_column(" not in source
    assert "op.create_table(" not in source
    assert "sa.Enum(" not in source


def test_the_check_spells_the_same_list_as_the_model():
    module = _module()
    assert module.SOURCES_SQL == ", ".join(f"'{s}'" for s in NOTE_VERSION_SOURCES)
    assert module.OLD_SOURCES_SQL == ", ".join(
        f"'{s}'" for s in NOTE_VERSION_SOURCES if s != "quick_note"
    )


async def _in_scratch(engine, steps, check) -> None:
    """Pre-#731 ``sessions`` and ``session_note_versions`` in a scratch schema,
    seeded, *steps* applied, then *check* run on the connection.

    One transaction, always rolled back, so the shared test schema (already
    post-#731, from ``create_all``) is never touched.
    """
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    schema = f"mig731_{uuid.uuid4().hex[:8]}"
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            await conn.execute(
                text(
                    "CREATE TABLE sessions ("
                    " id UUID PRIMARY KEY,"
                    " status TEXT NOT NULL,"
                    " confirmed_time TIMESTAMPTZ,"
                    " title TEXT)"
                )
            )
            await conn.execute(
                text(
                    "CREATE TABLE session_note_versions ("
                    " id UUID PRIMARY KEY,"
                    " text TEXT NOT NULL,"
                    " source TEXT NOT NULL,"
                    " CONSTRAINT ck_session_note_versions_source CHECK (source IN"
                    " ('edit', 'put_back', 'legacy', 'migrated', 'moved')))"
                )
            )
            await conn.execute(
                text("CREATE TABLE campaigns (id UUID PRIMARY KEY, name TEXT)")
            )
            await conn.execute(
                text("INSERT INTO campaigns VALUES (:id, 'The Amberwake Accord')"),
                {"id": uuid.uuid4()},
            )
            for status, title in (
                ("in_progress", "The Salt Stair"),
                ("completed", "The Drowned Halls"),
                ("confirmed", "The Ember Vault"),
            ):
                await conn.execute(
                    text("INSERT INTO sessions VALUES (:id, :status, :due, :title)"),
                    {"id": uuid.uuid4(), "status": status, "due": DUE, "title": title},
                )
            await conn.execute(
                text("INSERT INTO session_note_versions VALUES (:id, 'Prep.', 'edit')"),
                {"id": uuid.uuid4()},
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


async def _columns(conn) -> set[str]:
    rows = await conn.execute(
        text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = 'sessions'"
        )
    )
    return {r[0] for r in rows.all()}


async def test_upgrade_stamps_only_a_session_in_progress(engine):
    async def check(conn):
        assert "started_at" in await _columns(conn)
        rows = (
            await conn.execute(text("SELECT title, started_at FROM sessions"))
        ).all()
        started = {title: at for title, at in rows}
        # Put in play by the poller at its confirmed time: that is its start.
        assert started["The Salt Stair"] == DUE
        # A finished session's start was never recorded; nothing is invented.
        assert started["The Drowned Halls"] is None
        assert started["The Ember Vault"] is None

    await _in_scratch(engine, [lambda m: m.upgrade()], check)


async def test_upgrade_lets_a_version_be_a_quick_note(engine):
    async def check(conn):
        await conn.execute(
            text(
                "INSERT INTO session_note_versions "
                "VALUES (:id, '[0:12:40] Ilse took the lantern', 'quick_note')"
            ),
            {"id": uuid.uuid4()},
        )
        with pytest.raises(DBAPIError):
            async with conn.begin_nested():
                await conn.execute(
                    text(
                        "INSERT INTO session_note_versions "
                        "VALUES (:id, 'x', 'scribble')"
                    ),
                    {"id": uuid.uuid4()},
                )

    await _in_scratch(engine, [lambda m: m.upgrade()], check)


async def test_the_old_check_refused_a_quick_note(engine):
    """The swap is needed: before it, a quick note's version cannot be kept."""

    async def check(conn):
        with pytest.raises(DBAPIError):
            async with conn.begin_nested():
                await conn.execute(
                    text(
                        "INSERT INTO session_note_versions "
                        "VALUES (:id, 'x', 'quick_note')"
                    ),
                    {"id": uuid.uuid4()},
                )

    await _in_scratch(engine, [], check)


async def test_downgrade_keeps_every_version_and_gives_back_the_tables(engine):
    async def check(conn):
        assert "started_at" not in await _columns(conn)
        rows = (
            await conn.execute(text("SELECT text, source FROM session_note_versions"))
        ).all()
        # A quick note's version is a save by that person: it stays, as an edit.
        assert {tuple(r) for r in rows} == {
            ("Prep.", "edit"),
            ("[0:12:40] Ilse took the lantern", "edit"),
        }
        titles = (await conn.execute(text("SELECT title FROM sessions"))).scalars()
        assert set(titles) == {"The Salt Stair", "The Drowned Halls", "The Ember Vault"}

    def upgrade_with_a_quick_note(m):
        m.upgrade()
        m.op.execute(
            "INSERT INTO session_note_versions "
            "VALUES ('00000000-0000-4000-8000-000000000731', "
            "'[0:12:40] Ilse took the lantern', 'quick_note')"
        )

    await _in_scratch(
        engine, [upgrade_with_a_quick_note, lambda m: m.downgrade()], check
    )


async def test_upgrade_is_safe_to_run_twice(engine):
    async def check(conn):
        assert "started_at" in await _columns(conn)

    await _in_scratch(engine, [lambda m: m.upgrade(), lambda m: m.upgrade()], check)


# ── D123: campaigns.recording_start_window_minutes ───────────────────────────


def test_the_window_constants_match_the_models():
    from app.models.campaign import (
        RECORDING_START_WINDOW_DEFAULT_MINUTES,
        RECORDING_START_WINDOW_MAX_MINUTES,
    )

    module = _module()
    assert module.WINDOW_DEFAULT == RECORDING_START_WINDOW_DEFAULT_MINUTES == 30
    assert module.WINDOW_MAX == RECORDING_START_WINDOW_MAX_MINUTES == 1440


async def _campaign_columns(conn) -> set[str]:
    rows = await conn.execute(
        text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = 'campaigns'"
        )
    )
    return {r[0] for r in rows.all()}


async def test_upgrade_gives_every_campaign_the_default_window(engine):
    async def check(conn):
        window = (
            await conn.execute(
                text("SELECT recording_start_window_minutes FROM campaigns")
            )
        ).scalar_one()
        assert window == 30
        for good in (0, 1440):
            await conn.execute(
                text("UPDATE campaigns SET recording_start_window_minutes = :m"),
                {"m": good},
            )
        for bad in (-1, 1441, None):
            with pytest.raises(DBAPIError):
                async with conn.begin_nested():
                    await conn.execute(
                        text(
                            "UPDATE campaigns SET recording_start_window_minutes = :m"
                        ),
                        {"m": bad},
                    )

    await _in_scratch(engine, [lambda m: m.upgrade()], check)


async def test_downgrade_drops_the_window(engine):
    async def check(conn):
        columns = await _campaign_columns(conn)
        assert "recording_start_window_minutes" not in columns
        assert "name" in columns

    await _in_scratch(engine, [lambda m: m.upgrade(), lambda m: m.downgrade()], check)


async def test_upgrade_twice_keeps_one_window_check(engine):
    async def check(conn):
        checks = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM pg_constraint c "
                    "JOIN pg_namespace n ON n.oid = c.connamespace "
                    "WHERE n.nspname = current_schema() "
                    "AND c.conname = 'ck_campaigns_recording_start_window_minutes'"
                )
            )
        ).scalar_one()
        assert checks == 1

    await _in_scratch(engine, [lambda m: m.upgrade(), lambda m: m.upgrade()], check)
