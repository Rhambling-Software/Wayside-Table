"""``f1634a1b2c3d``: which attendance was decided, and which was an RSVP (#1634).

The rest of the suite builds its schema with ``create_all``, so this runs the
real ``upgrade()`` and ``downgrade()`` on seeded rows.
"""

from __future__ import annotations

import uuid
from importlib import util
from pathlib import Path

from sqlalchemy import text

MIGRATION = (
    Path(__file__).resolve().parent.parent
    / "alembic"
    / "versions"
    / "f1634a1b2c3d_attended_set_at.py"
)

# name: (session status, session is in the future, attended, RSVP)
ROWS = {
    "gm_marked": ("confirmed", False, True, None),
    "gm_marked_absent": ("confirmed", False, False, None),
    "completed_yes": ("completed", False, True, "yes"),
    "completed_no": ("completed", False, False, "no"),
    "played_not_completed": ("confirmed", False, True, "yes"),
    "reaction_before_session": ("confirmed", True, True, "yes"),
    "web_rsvp": ("confirmed", True, False, "yes"),
    "web_maybe": ("confirmed", False, False, "maybe"),
}


async def _run(engine, *steps) -> dict[str, dict]:
    """Seed old rows in a scratch schema, apply *steps*, return rows by name."""
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    spec = util.spec_from_file_location("f1634a1b2c3d", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    schema = f"mig1634_{uuid.uuid4().hex[:8]}"
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            for statement in (
                f"CREATE SCHEMA {schema}",
                f"SET LOCAL search_path TO {schema}",
                "CREATE TABLE sessions"
                " (id TEXT PRIMARY KEY, status TEXT, confirmed_time TIMESTAMPTZ)",
                "CREATE TABLE session_attendance (session_id TEXT, attended BOOLEAN"
                " NOT NULL, rsvp_status TEXT, noted_at TIMESTAMPTZ NOT NULL)",
            ):
                await conn.execute(text(statement))
            for name, (status, future, attended, rsvp) in ROWS.items():
                await conn.execute(
                    text(
                        "INSERT INTO sessions VALUES (:n, :s, now() +"
                        " CASE WHEN :f THEN interval '3 days' ELSE interval '-3 days' END)"
                    ),
                    {"n": name, "s": status, "f": future},
                )
                await conn.execute(
                    text("INSERT INTO session_attendance VALUES (:n, :a, :r, now())"),
                    {"n": name, "a": attended, "r": rsvp},
                )
            for step in steps:

                def apply(sync_conn, step=step):
                    with Operations.context(MigrationContext.configure(sync_conn)):
                        getattr(module, step)()

                await conn.run_sync(apply)
            rows = await conn.execute(text("SELECT * FROM session_attendance"))
            return {r["session_id"]: dict(r) for r in rows.mappings()}
        finally:
            await transaction.rollback()


async def test_only_an_undecided_rsvp_is_left_undecided(engine):
    rows = await _run(engine, "upgrade")

    undecided = {n for n, r in rows.items() if r["attended_set_at"] is None}
    assert undecided == {"reaction_before_session", "web_rsvp", "web_maybe"}
    assert not any(rows[name]["attended"] for name in undecided)
    for name in rows.keys() - undecided:
        assert rows[name]["attended"] is ROWS[name][2]
        assert rows[name]["attended_set_at"] == rows[name]["noted_at"]
    assert {n: r["rsvp_status"] for n, r in rows.items()} == {
        n: row[3] for n, row in ROWS.items()
    }


async def test_downgrade_keeps_what_was_decided(engine):
    rows = await _run(engine, "upgrade", "downgrade")

    assert "attended_set_at" not in rows["gm_marked"]
    for name in rows.keys() - {"web_rsvp"}:
        assert rows[name]["attended"] is ROWS[name][2], name
    # The old code read "yes" on Discord as attended, so that is what it gets.
    assert rows["web_rsvp"]["attended"] is True
