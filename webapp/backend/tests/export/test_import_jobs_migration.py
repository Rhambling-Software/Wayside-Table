"""``d1054a2b3c4e``: campaign imports read by the worker, ``import_jobs`` (#1054).

The harness builds its schema with ``create_all``, so these run the
migration's real ``upgrade()`` and ``downgrade()`` in a scratch schema, as
``tests/sheets/test_level_waiting_migration`` does. The table is new, so
there is nothing to backfill: the things to prove are that what the
migration makes is what the model says (or ``create_all`` and a real
database would disagree unseen), that its CHECK and its foreign keys behave,
and that the downgrade leaves nothing of it.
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

BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent
MIGRATION = BACKEND_ROOT / "alembic" / "versions" / "d1054a2b3c4e_import_jobs.py"


def _module():
    spec = util.spec_from_file_location("d1054a2b3c4e", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_this_migration_is_the_one_head():
    """The "one head" pin follows the newest migration (it moved here from
    ``tests/sheets/test_level_waiting_migration.py`` with ``d1054a2b3c4e``;
    the head is now ``a1869b2c3d4e``, how summaries are written, #1869, which revises
    ``a1858b2c3d4e``, a GM's own random tables, #1858, which revises
    ``a1868b2c3d4e``, a run from the transcript, #1868, which revises
    ``a1151b2c3d4e``, being added to a campaign, #1151, which revises
    ``a1152b2c3d4e``, how full the server is, #1152, which revises
    ``a1857b2c3d4e``, the switch for AI features, #1857, which revises
    ``a1150b2c3d4e``, recordings that wait, #1150, which revises
    ``a1396b2c3d4e``, support tools, #1396, which revises
    ``a1435b2c3d4e``, no plan prices, #1143, which revises ``a1434b2c3d4e``,
    passkeys, which revises ``a1433b2c3d4e``, signing out everywhere, which revises
    ``a1432b2c3d4e``, signing in by email, all #1148, which revises
    ``a1431b2c3d4e``, read-only campaigns, which revises
    ``a1430b2c3d4e``, what an add-on is told, both #1143, which revises
    ``f1555a1b2c3d``, a break at the table, #1555, which
    revises ``f1775a1b2c3d``, a pairing's own tag for its picture
    links, #1775, which revises ``f1666a1b2c3d``, the schema the models describe, #1666,
    which revises ``f1643a1b2c3d``, when everyone had voted, #1643, which
    revises ``f1794a1b2c3d``, what a transcription found, #1794, which
    revises ``f1740a1b2c3d``, a pack's newer file being read, #1740,
    which revises ``f1672a1b2c3d``, a party that is an audience, #1672,
    which revises ``f1673a1b2c3d``, when a vote closes, #1673, which revises
    ``f1597a1b2c3d``, a card its pin's end took off, #1597, which revises ``f1609a1b2c3d``, the speech a transcript is missing, #1609,
    which revises ``f1644a1b2c3d``, an old version's audience, #1644, which
    revises ``f1636a1b2c3d``, when a vote opened, #1636, which revises
    ``f1727a1b2c3d``, the size of a recording's parts, #1727,
    which revises ``f1714a1b2c3d``, a quoted block's old records, #1714,
    which revises ``f1582a1b2c3d``, how an erasure ended, #1582, which
    revises ``f1634a1b2c3d``, decided attendance, #1634, which
    revises ``f1602a1b2c3d``, a failed backup's notification, #1602, which
    revises ``f1553a1b2c3d``, turns and lines on the screen, #1553,
    which revises ``f1552a1b2c3d``, the shared screen, #1552, which revises
    ``e1541a1b2c3d``, recording the room, #1541, which revises ``d1382a1b2c3d``, Foundry's clock and handouts, #1382,
    which revises ``b689a1b2c3d4``, a scene and its Foundry map, #689, which
    revises ``b1376a1b2c3d``, the pronoun mix, #1376)."""
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert list(scripts.get_heads()) == ["a1869b2c3d4e"]
    assert scripts.get_revision("a1869b2c3d4e").down_revision == "a1858b2c3d4e"
    assert scripts.get_revision("a1151b2c3d4e").down_revision == "a1152b2c3d4e"
    assert scripts.get_revision("a1152b2c3d4e").down_revision == "a1857b2c3d4e"
    assert scripts.get_revision("a1857b2c3d4e").down_revision == "a1150b2c3d4e"
    assert scripts.get_revision("a1150b2c3d4e").down_revision == "a1396b2c3d4e"
    assert scripts.get_revision("a1396b2c3d4e").down_revision == "a1435b2c3d4e"
    assert scripts.get_revision("f1555a1b2c3d").down_revision == "f1775a1b2c3d"
    assert scripts.get_revision("f1775a1b2c3d").down_revision == "f1666a1b2c3d"
    assert scripts.get_revision("f1666a1b2c3d").down_revision == "f1643a1b2c3d"
    assert scripts.get_revision("f1643a1b2c3d").down_revision == "f1794a1b2c3d"
    assert scripts.get_revision("f1794a1b2c3d").down_revision == "f1740a1b2c3d"
    assert scripts.get_revision("f1740a1b2c3d").down_revision == "f1672a1b2c3d"
    assert scripts.get_revision("f1673a1b2c3d").down_revision == "f1597a1b2c3d"
    assert scripts.get_revision("f1597a1b2c3d").down_revision == "f1609a1b2c3d"
    assert scripts.get_revision("f1609a1b2c3d").down_revision == "f1644a1b2c3d"
    assert scripts.get_revision("f1644a1b2c3d").down_revision == "f1636a1b2c3d"
    assert scripts.get_revision("f1636a1b2c3d").down_revision == "f1727a1b2c3d"
    assert scripts.get_revision("f1727a1b2c3d").down_revision == "f1714a1b2c3d"
    assert scripts.get_revision("f1714a1b2c3d").down_revision == "f1582a1b2c3d"
    assert scripts.get_revision("f1582a1b2c3d").down_revision == "f1634a1b2c3d"
    assert scripts.get_revision("f1634a1b2c3d").down_revision == "f1602a1b2c3d"
    assert scripts.get_revision("f1602a1b2c3d").down_revision == "f1553a1b2c3d"
    assert scripts.get_revision("f1553a1b2c3d").down_revision == "f1552a1b2c3d"
    assert scripts.get_revision("f1552a1b2c3d").down_revision == "e1541a1b2c3d"
    assert scripts.get_revision("e1541a1b2c3d").down_revision == "d1382a1b2c3d"
    assert scripts.get_revision("d1382a1b2c3d").down_revision == "b689a1b2c3d4"
    assert scripts.get_revision("b689a1b2c3d4").down_revision == "b1376a1b2c3d"
    assert scripts.get_revision("b1376a1b2c3d").down_revision == "f1513a1b2c3d"
    assert scripts.get_revision("f1513a1b2c3d").down_revision == "e1513a1b2c3d"
    assert scripts.get_revision("e1513a1b2c3d").down_revision == "d1377a1b2c3d"
    assert scripts.get_revision("d1054a2b3c4e").down_revision == "c1007a1b2c3d"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.create_table(" not in source
    assert "sa.Enum(" not in source
    assert "CREATE TYPE" not in source
    assert "def downgrade" in source and "DROP TABLE IF EXISTS import_jobs" in source


async def _run(engine, *steps) -> dict:
    """Make the two tables the migration refers to, apply *steps*, and say
    what is there. In a scratch schema, in a transaction always rolled back."""
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    schema = f"mig1054_{uuid.uuid4().hex[:8]}"
    user, campaign = uuid.uuid4(), uuid.uuid4()
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            await conn.execute(text("CREATE TABLE users (id UUID PRIMARY KEY)"))
            await conn.execute(text("CREATE TABLE campaigns (id UUID PRIMARY KEY)"))
            await conn.execute(text("INSERT INTO users VALUES (:i)"), {"i": user})
            await conn.execute(
                text("INSERT INTO campaigns VALUES (:i)"), {"i": campaign}
            )

            seen: dict = {"user": user, "campaign": campaign}
            for step in steps:
                if callable(step) and getattr(step, "is_sql", False):
                    await step(conn, seen)
                    continue

                def apply(sync_conn, step=step):
                    context = MigrationContext.configure(sync_conn)
                    with Operations.context(context):
                        step(module)

                await conn.run_sync(apply)

            seen["exists"] = (
                await conn.execute(
                    text("SELECT to_regclass(:name) IS NOT NULL"),
                    {"name": f"{schema}.import_jobs"},
                )
            ).scalar()
            if seen["exists"]:
                seen["columns"] = {
                    name: (kind, nullable == "YES")
                    for name, kind, nullable in (
                        await conn.execute(
                            text(
                                "SELECT column_name, data_type, is_nullable"
                                " FROM information_schema.columns"
                                " WHERE table_schema = :s AND table_name = 'import_jobs'"
                            ),
                            {"s": schema},
                        )
                    ).all()
                }
                seen["indexes"] = set(
                    (
                        await conn.execute(
                            text(
                                "SELECT indexname FROM pg_indexes"
                                " WHERE schemaname = :s AND tablename = 'import_jobs'"
                            ),
                            {"s": schema},
                        )
                    ).scalars()
                )
            return seen
        finally:
            await transaction.rollback()


def _sql(fn):
    fn.is_sql = True
    return fn


def _up(module):
    module.upgrade()


def _down(module):
    module.downgrade()


async def test_the_upgrade_makes_the_table_the_model_describes(engine):
    from sqlalchemy.dialects import postgresql

    from app.models.import_job import IMPORT_STATUSES, ImportJob

    seen = await _run(engine, _up)
    assert seen["exists"] is True
    table = ImportJob.__table__
    # ``kind`` and ``clone_args`` came later, with ``a125c0b1e5e1`` (#125).
    later = {"kind", "clone_args"}
    assert set(seen["columns"]) == set(table.c.keys()) - later
    for column in table.c:
        if column.name in later:
            continue
        kind, nullable = seen["columns"][column.name]
        assert nullable is column.nullable, column.name
        compiled = column.type.compile(dialect=postgresql.dialect()).lower()
        assert kind.split()[0] in compiled or compiled.split()[0] in kind, column.name
    assert seen["indexes"] == {
        "import_jobs_pkey",
        "ix_import_jobs_user_created",
        "ix_import_jobs_status",
    }
    assert {index.name for index in table.indexes} == {
        "ix_import_jobs_user_created",
        "ix_import_jobs_status",
    }
    # The CHECK's list is the model's.
    source = MIGRATION.read_text(encoding="utf-8")
    for status in IMPORT_STATUSES:
        assert f"'{status}'" in source
    (check,) = [c for c in table.constraints if c.name == "ck_import_jobs_status"]
    for status in IMPORT_STATUSES:
        assert f"'{status}'" in str(check.sqltext)


async def test_a_status_outside_the_list_is_refused_and_the_keys_hold(engine):
    @_sql
    async def rows(conn, seen):
        job = uuid.uuid4()
        await conn.execute(
            text(
                "INSERT INTO import_jobs (id, user_id, status, campaign_id)"
                " VALUES (:i, :u, 'done', :c)"
            ),
            {"i": job, "u": seen["user"], "c": seen["campaign"]},
        )
        # The defaults the model leans on.
        row = (
            await conn.execute(
                text("SELECT created_at, heartbeat_at, result FROM import_jobs")
            )
        ).one()
        assert row.created_at is not None and row.heartbeat_at is not None
        assert row.result is None
        # A state that is not one.
        savepoint = await conn.begin_nested()
        with pytest.raises(IntegrityError):
            await conn.execute(
                text(
                    "INSERT INTO import_jobs (id, user_id, status) VALUES (:i, :u, 'reading')"
                ),
                {"i": uuid.uuid4(), "u": seen["user"]},
            )
        await savepoint.rollback()
        # The campaign goes: the job stays, without it.
        await conn.execute(text("DELETE FROM campaigns"))
        assert (
            await conn.execute(text("SELECT campaign_id FROM import_jobs"))
        ).scalar() is None
        # The person goes: their jobs go with them.
        await conn.execute(text("DELETE FROM users"))
        assert (
            await conn.execute(text("SELECT count(*) FROM import_jobs"))
        ).scalar() == 0

    await _run(engine, _up, rows)


async def test_the_downgrade_leaves_nothing_and_the_upgrade_runs_again(engine):
    assert (await _run(engine, _up, _down))["exists"] is False
    again = await _run(engine, _up, _down, _up)
    assert again["exists"] is True
    assert "planned_campaign_id" in again["columns"]


async def test_the_templates_migration_adds_the_job_kind_and_takes_it_away(engine):
    """``a125c0b1e5e1``'s columns on ``import_jobs``: up, down, up again."""
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    spec = util.spec_from_file_location(
        "a125c0b1e5e1",
        BACKEND_ROOT / "alembic" / "versions" / "a125c0b1e5e1_campaign_templates.py",
    )
    templates = util.module_from_spec(spec)
    spec.loader.exec_module(templates)
    schema = f"mig125_{uuid.uuid4().hex[:8]}"
    user = uuid.uuid4()

    async def columns(conn) -> dict:
        return {
            row.column_name: row.column_default
            for row in (
                await conn.execute(
                    text(
                        "SELECT column_name, column_default FROM"
                        " information_schema.columns WHERE table_schema = :s"
                        " AND table_name = 'import_jobs'"
                    ),
                    {"s": schema},
                )
            )
        }

    def run(step):
        def apply(sync_conn):
            with Operations.context(MigrationContext.configure(sync_conn)):
                step()

        return apply

    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            await conn.execute(text("CREATE TABLE users (id UUID PRIMARY KEY)"))
            await conn.execute(text("CREATE TABLE campaigns (id UUID PRIMARY KEY)"))
            await conn.execute(
                text("CREATE TABLE campaign_invites (id UUID PRIMARY KEY)")
            )
            # The bell, as it stood before (``c1007a1b2c3d``'s CHECKs).
            await conn.execute(
                text(
                    "CREATE TABLE notifications (id UUID PRIMARY KEY, kind TEXT,"
                    " subject_type TEXT)"
                )
            )
            await conn.execute(text("INSERT INTO users VALUES (:i)"), {"i": user})
            await conn.run_sync(run(_module().upgrade))
            # A job from before the migration is an import.
            await conn.execute(
                text(
                    "INSERT INTO import_jobs (id, user_id, status) VALUES (:i, :u, 'done')"
                ),
                {"i": uuid.uuid4(), "u": user},
            )
            for _ in range(2):
                await conn.run_sync(run(templates.upgrade))
                assert {"kind", "clone_args"} <= set(await columns(conn))
                assert (
                    await conn.execute(text("SELECT kind FROM import_jobs"))
                ).scalar() == "import"
                savepoint = await conn.begin_nested()
                with pytest.raises(IntegrityError):
                    await conn.execute(
                        text(
                            "INSERT INTO import_jobs (id, user_id, status, kind)"
                            " VALUES (:i, :u, 'waiting', 'upload')"
                        ),
                        {"i": uuid.uuid4(), "u": user},
                    )
                await savepoint.rollback()
                # The invitation's kind and subject are allowed now, a made-up
                # one still is not.
                await conn.execute(
                    text(
                        "INSERT INTO notifications VALUES"
                        " (:i, 'campaign_invitation', 'campaign_invite')"
                    ),
                    {"i": uuid.uuid4()},
                )
                savepoint = await conn.begin_nested()
                with pytest.raises(IntegrityError):
                    await conn.execute(
                        text(
                            "INSERT INTO notifications VALUES (:i, 'nonsense', 'campaign')"
                        ),
                        {"i": uuid.uuid4()},
                    )
                await savepoint.rollback()
                await conn.run_sync(run(templates.downgrade))
                assert not {"kind", "clone_args"} & set(await columns(conn))
                # The downgrade took the invitation rows with it and narrowed
                # the CHECKs, which then refuse them.
                assert (
                    await conn.execute(text("SELECT count(*) FROM notifications"))
                ).scalar() == 0
                savepoint = await conn.begin_nested()
                with pytest.raises(IntegrityError):
                    await conn.execute(
                        text(
                            "INSERT INTO notifications VALUES"
                            " (:i, 'campaign_invitation', 'campaign_invite')"
                        ),
                        {"i": uuid.uuid4()},
                    )
                await savepoint.rollback()
        finally:
            await transaction.rollback()


def test_the_notification_checks_are_the_union_and_the_models_lists():
    """What ``a125c0b1e5e1`` writes into the bell's CHECKs is the model's, and
    its downgrade narrows to exactly the last widen of each on the chain."""
    from app.models.notification import NOTIFICATION_KINDS, SUBJECT_TYPES

    versions = BACKEND_ROOT / "alembic" / "versions"

    def values(sql: str) -> tuple[str, ...]:
        return tuple(v.strip().strip("'") for v in sql.split(","))

    def load(name: str):
        spec = util.spec_from_file_location(name, next(versions.glob(f"{name}_*.py")))
        module = util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    templates = load("a125c0b1e5e1")
    # Widened again since by ``e1541a1b2c3d`` (#1541), then by
    # ``f1602a1b2c3d`` (#1602), ``f1582a1b2c3d`` (#1582) and ``f1636a1b2c3d``
    # (#1636), whose kinds are the model's now.
    room = load("e1541a1b2c3d")
    backup = load("f1602a1b2c3d")
    erasure = load("f1582a1b2c3d")
    undecided = load("f1636a1b2c3d")
    support = load("a1396b2c3d4e")
    switch = load("a1857b2c3d4e")
    load_told = load("a1152b2c3d4e")
    added = load("a1151b2c3d4e")
    assert (*added.KINDS_BEFORE, "added_to_campaign") == NOTIFICATION_KINDS
    assert (*load_told.KINDS_BEFORE, "server_filling_up") == added.KINDS_BEFORE
    assert (*switch.KINDS_BEFORE, *switch.NEW_KINDS) == load_told.KINDS_BEFORE
    assert (*support.KINDS_BEFORE, *support.NEW_KINDS) == switch.KINDS_BEFORE
    assert (*undecided.KINDS_BEFORE, undecided.NEW_KIND) == support.KINDS_BEFORE
    assert (*erasure.KINDS_BEFORE, *erasure.ERASURE_KINDS) == undecided.KINDS_BEFORE
    assert (*backup.KINDS_BEFORE, "backup_failed") == erasure.KINDS_BEFORE
    assert (*load_told.SUBJECT_TYPES_BEFORE, "server_load") == SUBJECT_TYPES
    assert (*backup.SUBJECT_TYPES_BEFORE, "backup_log") == (
        load_told.SUBJECT_TYPES_BEFORE
    )
    assert values(room.KINDS_SQL) == backup.KINDS_BEFORE
    assert values(room.KINDS_SQL_BEFORE) == values(templates.KINDS_SQL)
    assert values(templates.KINDS_SQL) == tuple(
        k
        for k in NOTIFICATION_KINDS
        if k
        not in (
            "voices_to_name",
            "backup_failed",
            *erasure.ERASURE_KINDS,
            undecided.NEW_KIND,
            *support.NEW_KINDS,
            *switch.NEW_KINDS,
            "server_filling_up",
            "added_to_campaign",
        )
    )
    assert values(templates.SUBJECT_TYPES_SQL) == backup.SUBJECT_TYPES_BEFORE
    assert values(templates.KINDS_SQL_BEFORE) == values(load("c1007a1b2c3d").KINDS_SQL)
    assert values(templates.SUBJECT_TYPES_SQL_BEFORE) == values(
        load("8a7b8c9d0e1f").SUBJECT_TYPES_SQL
    )
