"""``c5d6e7f8a9b1``: saved corrections (D31) and summary versions (IS-379, D51).

The suite builds its schema with ``create_all``, so nothing else runs this
migration. These run its real ``upgrade()`` and ``downgrade()`` in a scratch
schema against seeded rows, which is where the decisions are: the backfill
never puts a ``legacy`` row after the one showing, the newest row is always the
session's summary, running it twice adds nothing, and a downgrade gives back
exactly what was there.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from importlib import util
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.models.session_pending_correction import PENDING_CORRECTION_ACTIONS
from app.models.session_summary_version import SUMMARY_VERSION_SOURCES
from app.schemas.session_beat import MAX_REWRITE_CHARS

BACKEND_ROOT = Path(__file__).resolve().parent.parent
MIGRATION = (
    BACKEND_ROOT
    / "alembic"
    / "versions"
    / "c5d6e7f8a9b1_pending_corrections_and_summary_versions.py"
)


def _module():
    spec = util.spec_from_file_location("c5d6e7f8a9b1", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_this_migration_is_the_one_head():
    """The "one head" pin follows the newest migration (see test_notifications).

    It moved here from ``test_audio_processed_at_migration`` when this landed
    on top of ``e1f2a3b4c5d6``. Another lane 4 PR adds a revision on the same
    parent; whichever merges second is re-chained and moves this pin. A second
    head is how a deploy ends up with half a schema, and Alembic reports it as
    a warning rather than an error.
    """
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert list(scripts.get_heads()) == ["c5d6e7f8a9b1"]
    assert scripts.get_revision("c5d6e7f8a9b1").down_revision == "e1f2a3b4c5d6"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.add_column(" not in source
    assert "op.create_table(" not in source
    assert "sa.Enum(" not in source


def test_the_checks_spell_the_same_lists_as_the_models():
    """The CHECK is what constrains the column, so the model's tuple has to be
    the same list or one of them is wrong."""
    module = _module()
    assert module.ACTIONS_SQL == ", ".join(f"'{a}'" for a in PENDING_CORRECTION_ACTIONS)
    assert module.SOURCES_SQL == ", ".join(f"'{s}'" for s in SUMMARY_VERSION_SOURCES)
    assert module.MAX_REWRITE_CHARS == MAX_REWRITE_CHARS


PROCESSED = datetime(2026, 5, 2, 21, 30, tzinfo=timezone.utc)
FIRST_REWRITE = PROCESSED + timedelta(days=1)
SECOND_REWRITE = PROCESSED + timedelta(days=2)
REPROCESSED = PROCESSED + timedelta(days=5)
TITLE_EDITED = PROCESSED + timedelta(days=9)


async def _in_scratch_schema(engine, seed, *steps, after=None) -> dict:
    """Seed a pre-lane-4 schema, apply *steps*, return what the test reads.

    One transaction, always rolled back, in a schema of its own, so the shared
    test schema (``create_all``, already post-migration) is never touched. The
    tables carry only the columns the migration reads or references.
    """
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    schema = f"mig_l4c_{uuid.uuid4().hex[:8]}"
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            for ddl in (
                "CREATE TABLE users (id UUID PRIMARY KEY)",
                "CREATE TABLE sessions ("
                " id UUID PRIMARY KEY,"
                " summary TEXT,"
                " transcript_updated_at TIMESTAMPTZ,"
                " updated_at TIMESTAMPTZ NOT NULL)",
                "CREATE TABLE summarisation_runs ("
                " id UUID PRIMARY KEY,"
                " session_id UUID NOT NULL REFERENCES sessions (id)"
                "   ON DELETE CASCADE,"
                " recomposed_from_run_id UUID REFERENCES summarisation_runs (id),"
                " previous_summary TEXT,"
                " created_at TIMESTAMPTZ NOT NULL)",
                "CREATE TABLE session_beats ("
                " id UUID PRIMARY KEY,"
                " run_id UUID NOT NULL REFERENCES summarisation_runs (id)"
                "   ON DELETE CASCADE)",
            ):
                await conn.execute(text(ddl))
            await seed(conn)

            for step in steps:

                def apply(sync_conn, step=step):
                    context = MigrationContext.configure(sync_conn)
                    with Operations.context(context):
                        step(module)

                await conn.run_sync(apply)

            return await after(conn) if after else {}
        finally:
            await transaction.rollback()


def _upgrade(module):
    module.upgrade()


def _downgrade(module):
    module.downgrade()


async def _session(conn, *, summary, touched, updated):
    session_id = uuid.uuid4()
    await conn.execute(
        text("INSERT INTO sessions VALUES (:id, :s, :tu, :u)"),
        {"id": session_id, "s": summary, "tu": touched, "u": updated},
    )
    return session_id


async def _run(conn, session_id, *, at, from_run=None, previous=None):
    run_id = uuid.uuid4()
    await conn.execute(
        text("INSERT INTO summarisation_runs VALUES (:id, :sid, :src, :prev, :at)"),
        {"id": run_id, "sid": session_id, "src": from_run, "prev": previous, "at": at},
    )
    return run_id


async def _versions(conn) -> dict:
    rows = await conn.execute(
        text(
            "SELECT session_id, text, source, created_at, run_id, created_by, "
            "correction_count, restored_from_id "
            "FROM session_summary_versions ORDER BY session_id, created_at"
        )
    )
    out: dict = {}
    for row in rows.mappings().all():
        out.setdefault(row["session_id"], []).append(dict(row))
    return out


async def test_the_backfill_keeps_every_text_in_order_and_ends_on_the_summary(engine):
    ids: dict = {}

    async def seed(conn):
        # Processed once and never regenerated: one row, when it was written.
        ids["plain"] = await _session(
            conn,
            summary="Ossian Vale sealed the Amberwake Accord.",
            touched=PROCESSED,
            updated=TITLE_EDITED,
        )
        # Regenerated twice after processing. transcript_updated_at is the
        # processing time, which is *older* than both regenerates: taken alone
        # it would put the summary showing today behind the texts it replaced.
        ids["rewritten"] = await _session(
            conn, summary="Third text.", touched=PROCESSED, updated=TITLE_EDITED
        )
        pipeline = await _run(conn, ids["rewritten"], at=PROCESSED)
        first = await _run(
            conn,
            ids["rewritten"],
            at=FIRST_REWRITE,
            from_run=pipeline,
            previous="First text.",
        )
        await _run(
            conn,
            ids["rewritten"],
            at=SECOND_REWRITE,
            from_run=first,
            previous="Second text.",
        )
        # Regenerated, then reprocessed: the reprocess is newer than the
        # regenerate, so it keeps its own time.
        ids["reprocessed"] = await _session(
            conn, summary="Reprocessed.", touched=REPROCESSED, updated=REPROCESSED
        )
        source = await _run(conn, ids["reprocessed"], at=PROCESSED)
        await _run(
            conn,
            ids["reprocessed"],
            at=FIRST_REWRITE,
            from_run=source,
            previous="Before the regenerate.",
        )
        # Never processed — a hand-typed summary: updated_at stands in.
        ids["typed"] = await _session(
            conn, summary="Typed by Dana Whitlock.", touched=None, updated=TITLE_EDITED
        )
        # No summary now: no rows, even with a regenerate in its history, so a
        # list never says it is showing a text the session does not show.
        ids["cleared"] = await _session(
            conn, summary=None, touched=PROCESSED, updated=PROCESSED
        )
        cleared_run = await _run(conn, ids["cleared"], at=PROCESSED)
        await _run(
            conn,
            ids["cleared"],
            at=FIRST_REWRITE,
            from_run=cleared_run,
            previous="Gone.",
        )

    versions = await _in_scratch_schema(engine, seed, _upgrade, after=_versions)

    assert [(v["text"], v["created_at"]) for v in versions[ids["plain"]]] == [
        ("Ossian Vale sealed the Amberwake Accord.", PROCESSED)
    ]
    assert [(v["text"], v["created_at"]) for v in versions[ids["rewritten"]]] == [
        ("First text.", FIRST_REWRITE),
        ("Second text.", SECOND_REWRITE),
        ("Third text.", SECOND_REWRITE + timedelta(microseconds=1)),
    ]
    assert [(v["text"], v["created_at"]) for v in versions[ids["reprocessed"]]] == [
        ("Before the regenerate.", FIRST_REWRITE),
        ("Reprocessed.", REPROCESSED),
    ]
    assert [(v["text"], v["created_at"]) for v in versions[ids["typed"]]] == [
        ("Typed by Dana Whitlock.", TITLE_EDITED)
    ]
    assert ids["cleared"] not in versions

    for session_rows in versions.values():
        for row in session_rows:
            assert row["source"] == "legacy"
            assert row["run_id"] is None
            assert row["created_by"] is None
            assert row["correction_count"] is None
            assert row["restored_from_id"] is None


async def test_the_newest_row_is_always_the_summary(engine):
    """The invariant "showing" rests on, over a spread of shapes."""
    summaries: dict = {}

    async def seed(conn):
        for n in range(6):
            touched = PROCESSED + timedelta(hours=n) if n % 2 else None
            session_id = await _session(
                conn, summary=f"Summary {n}.", touched=touched, updated=PROCESSED
            )
            summaries[session_id] = f"Summary {n}."
            previous = await _run(conn, session_id, at=PROCESSED)
            for k in range(n):
                previous = await _run(
                    conn,
                    session_id,
                    at=PROCESSED + timedelta(days=k + 1),
                    from_run=previous,
                    previous=f"Before {k}.",
                )

    versions = await _in_scratch_schema(engine, seed, _upgrade, after=_versions)

    for session_id, summary in summaries.items():
        rows = versions[session_id]
        assert rows[-1]["text"] == summary
        # Strictly newest: a tie would leave "showing" to the planner.
        for older in rows[:-1]:
            assert older["created_at"] < rows[-1]["created_at"]


async def test_upgrade_is_safe_to_run_twice(engine):
    async def seed(conn):
        session_id = await _session(
            conn, summary="Once.", touched=PROCESSED, updated=PROCESSED
        )
        source = await _run(conn, session_id, at=PROCESSED)
        await _run(
            conn, session_id, at=FIRST_REWRITE, from_run=source, previous="Before."
        )

    versions = await _in_scratch_schema(
        engine, seed, _upgrade, _upgrade, after=_versions
    )

    (rows,) = versions.values()
    assert [r["text"] for r in rows] == ["Before.", "Once."]


async def test_upgrade_then_downgrade_gives_back_exactly_what_was_there(engine):
    seeded: dict = {}

    async def seed(conn):
        seeded["id"] = await _session(
            conn, summary="Kept.", touched=PROCESSED, updated=TITLE_EDITED
        )

    async def after(conn):
        tables = await conn.execute(
            text(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = current_schema()"
            )
        )
        sessions = await conn.execute(text("SELECT * FROM sessions"))
        return {
            "tables": {row[0] for row in tables.all()},
            "sessions": [dict(r) for r in sessions.mappings().all()],
        }

    result = await _in_scratch_schema(engine, seed, _upgrade, _downgrade, after=after)

    assert result["tables"] == {
        "users",
        "sessions",
        "summarisation_runs",
        "session_beats",
    }
    assert result["sessions"] == [
        {
            "id": seeded["id"],
            "summary": "Kept.",
            "transcript_updated_at": PROCESSED,
            "updated_at": TITLE_EDITED,
        }
    ]


@pytest.mark.parametrize(
    "statement",
    [
        # Not one of the five actions.
        "INSERT INTO session_pending_corrections "
        "(session_id, base_run_id, beat_id, action) "
        "VALUES (:sid, :rid, :bid, 'delete')",
        # A rewrite longer than a recompose request would take.
        "INSERT INTO session_pending_corrections "
        "(session_id, base_run_id, beat_id, action, summary) "
        f"VALUES (:sid, :rid, :bid, 'rewrite', repeat('x', {MAX_REWRITE_CHARS + 1}))",
        # The same action on the same beat twice.
        "INSERT INTO session_pending_corrections "
        "(session_id, base_run_id, beat_id, action) "
        "VALUES (:sid, :rid, :bid, 'strike'), (:sid, :rid, :bid, 'strike')",
        # Not one of the sources.
        "INSERT INTO session_summary_versions (session_id, text, source) "
        "VALUES (:sid, 'x', 'restore')",
        # A version with no text.
        "INSERT INTO session_summary_versions (session_id, text, source) "
        "VALUES (:sid, NULL, 'gm_edit')",
    ],
    ids=["action", "too-long", "duplicate", "source", "no-text"],
)
async def test_the_constraints_hold(engine, statement):
    async def seed(conn):
        pass

    async def after(conn):
        session_id = await _session(
            conn, summary="x", touched=PROCESSED, updated=PROCESSED
        )
        run_id = await _run(conn, session_id, at=PROCESSED)
        beat_id = uuid.uuid4()
        await conn.execute(
            text("INSERT INTO session_beats VALUES (:id, :rid)"),
            {"id": beat_id, "rid": run_id},
        )
        with pytest.raises(DBAPIError):
            async with conn.begin_nested():
                await conn.execute(
                    text(statement), {"sid": session_id, "rid": run_id, "bid": beat_id}
                )
        return {}

    await _in_scratch_schema(engine, seed, _upgrade, after=after)


async def test_deleting_a_run_or_a_session_takes_its_rows_with_it(engine):
    """Corrections to a beat that no longer exists have nothing to correct; a
    version outlives the run that composed it, which it only names."""

    async def seed(conn):
        pass

    async def after(conn):
        session_id = await _session(
            conn, summary="x", touched=PROCESSED, updated=PROCESSED
        )
        run_id = await _run(conn, session_id, at=PROCESSED)
        beat_id = uuid.uuid4()
        await conn.execute(
            text("INSERT INTO session_beats VALUES (:id, :rid)"),
            {"id": beat_id, "rid": run_id},
        )
        await conn.execute(
            text(
                "INSERT INTO session_pending_corrections "
                "(session_id, base_run_id, beat_id, action) "
                "VALUES (:sid, :rid, :bid, 'strike')"
            ),
            {"sid": session_id, "rid": run_id, "bid": beat_id},
        )
        await conn.execute(
            text(
                "INSERT INTO session_summary_versions "
                "(session_id, text, source, run_id) "
                "VALUES (:sid, 'x', 'pipeline', :rid)"
            ),
            {"sid": session_id, "rid": run_id},
        )
        await conn.execute(
            text("DELETE FROM summarisation_runs WHERE id = :rid"), {"rid": run_id}
        )
        pending = await conn.scalar(
            text("SELECT count(*) FROM session_pending_corrections")
        )
        version_run = await conn.scalar(
            text("SELECT run_id FROM session_summary_versions")
        )
        await conn.execute(
            text("DELETE FROM sessions WHERE id = :sid"), {"sid": session_id}
        )
        versions = await conn.scalar(
            text("SELECT count(*) FROM session_summary_versions")
        )
        return {"pending": pending, "version_run": version_run, "versions": versions}

    result = await _in_scratch_schema(engine, seed, _upgrade, after=after)

    assert result == {"pending": 0, "version_run": None, "versions": 0}
