"""``d0e1f2a3b4c5``: a shipped backup's remote gets its own column (#753).

The test harness builds its schema with ``create_all``, so nothing else in the
suite runs this migration. CI's ``alembic upgrade head`` proves it applies to
an empty database; these run its real ``upgrade()`` and ``downgrade()`` against
seeded rows, which is where the decisions are — which rows move, and what a
downgrade gives back.
"""

from __future__ import annotations

import uuid
from importlib import util
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text

BACKEND_ROOT = Path(__file__).resolve().parent.parent
MIGRATION = (
    BACKEND_ROOT
    / "alembic"
    / "versions"
    / "d0e1f2a3b4c5_backup_log_remote_destination.py"
)


def _module():
    spec = util.spec_from_file_location("d0e1f2a3b4c5", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_this_migration_is_still_in_the_chain():
    """Where this revision sits.

    The "one head" pin follows the newest migration (see test_notifications):
    it lived here until ``e1f2a3b4c5d6`` (#791) landed on top, and moved to
    ``test_audio_processed_at_migration``.
    """
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_revision("d0e1f2a3b4c5").down_revision == "b8c9d0e1f2a3"
    assert scripts.get_revision("e1f2a3b4c5d6").down_revision == "d0e1f2a3b4c5"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.add_column(" not in source
    assert "sa.Enum(" not in source


LOCAL = "/app/backups/questboard_20260901T030000Z.dump"
NAMED_REMOTE = "s3-backups:bucket/questboard"
INLINE_REMOTE = ":s3,<redacted>:bucket"


async def _run(engine, seed_rows, *steps) -> list[dict]:
    """Seed a pre-#753 ``backup_logs``, apply *steps*, return the rows.

    In a scratch schema inside one transaction that is always rolled back, so
    the shared test schema (built by ``create_all``, already post-#753) is
    never touched. The table carries only the columns the migration touches.
    """
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    schema = f"mig753_{uuid.uuid4().hex[:8]}"
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            await conn.execute(
                text("CREATE TABLE backup_logs (id UUID PRIMARY KEY, destination TEXT)")
            )
            for row_id, destination in seed_rows:
                await conn.execute(
                    text("INSERT INTO backup_logs VALUES (:id, :d)"),
                    {"id": row_id, "d": destination},
                )

            for step in steps:

                def apply(sync_conn, step=step):
                    context = MigrationContext.configure(sync_conn)
                    with Operations.context(context):
                        step(module)

                await conn.run_sync(apply)

            columns = {
                name
                for (name,) in (
                    await conn.execute(
                        text(
                            "SELECT column_name FROM information_schema.columns "
                            "WHERE table_schema = :s AND table_name = 'backup_logs'"
                        ),
                        {"s": schema},
                    )
                ).all()
            }
            select_cols = "id, destination" + (
                ", remote_destination" if "remote_destination" in columns else ""
            )
            rows = await conn.execute(text(f"SELECT {select_cols} FROM backup_logs"))
            return [dict(r._mapping) for r in rows.all()]
        finally:
            await transaction.rollback()


def _upgrade(module):
    module.upgrade()


def _downgrade(module):
    module.downgrade()


def _write_a_post_753_row(module):
    """What the task writes after #753: both, side by side."""
    from alembic import op

    op.execute(
        f"INSERT INTO backup_logs (id, destination, remote_destination) VALUES "
        f"('{POST_753_ID}', '{LOCAL}', '{NAMED_REMOTE}')"
    )


POST_753_ID = uuid.UUID("00000000-0000-0000-0000-000000000753")


def _by_id(rows):
    return {row["id"]: row for row in rows}


async def test_upgrade_moves_only_remote_specs_out_of_destination(engine):
    local, named, inline, failed = (uuid.uuid4() for _ in range(4))

    rows = _by_id(
        await _run(
            engine,
            [
                (local, LOCAL),
                (named, NAMED_REMOTE),
                (inline, INLINE_REMOTE),
                (failed, None),
            ],
            _upgrade,
        )
    )

    # A local path stays exactly where it was; nothing was shipped.
    assert rows[local]["destination"] == LOCAL
    assert rows[local]["remote_destination"] is None
    # A shipped row's only fact was the remote: it moves, and destination is
    # NULL rather than a non-path a reader could try to open.
    assert rows[named]["destination"] is None
    assert rows[named]["remote_destination"] == NAMED_REMOTE
    assert rows[inline]["destination"] is None
    assert rows[inline]["remote_destination"] == INLINE_REMOTE
    # A failed run recorded nothing, and still records nothing.
    assert rows[failed]["destination"] is None
    assert rows[failed]["remote_destination"] is None


async def test_upgrade_then_downgrade_gives_back_exactly_what_was_there(engine):
    local, named, failed = (uuid.uuid4() for _ in range(3))
    seed = [(local, LOCAL), (named, NAMED_REMOTE), (failed, None)]

    rows = _by_id(await _run(engine, seed, _upgrade, _downgrade))

    assert "remote_destination" not in rows[local]
    assert {row_id: row["destination"] for row_id, row in rows.items()} == dict(seed)


async def test_downgrade_keeps_a_new_rows_local_path(engine):
    """A row written after #753 has both; the older schema has room for one.

    The local path is kept, because the older code reads that column as a path
    (the read-back opens it) and the redacted remote is only ever displayed.
    """
    rows = _by_id(await _run(engine, [], _upgrade, _write_a_post_753_row, _downgrade))

    assert rows[POST_753_ID]["destination"] == LOCAL


async def test_upgrade_is_safe_to_run_twice(engine):
    """``ADD COLUMN IF NOT EXISTS``, and a second pass finds nothing to move."""
    local, named = uuid.uuid4(), uuid.uuid4()

    rows = _by_id(
        await _run(engine, [(local, LOCAL), (named, NAMED_REMOTE)], _upgrade, _upgrade)
    )

    assert rows[local]["destination"] == LOCAL
    assert rows[named]["destination"] is None
    assert rows[named]["remote_destination"] == NAMED_REMOTE
