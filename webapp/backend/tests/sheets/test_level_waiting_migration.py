"""``c1007a1b2c3d``: a level a milestone campaign's GM has handed to the
player (D255, #1007).

The harness builds its schema with ``create_all``, so these run the
migration's real ``upgrade()`` and ``downgrade()`` against seeded rows in a
scratch schema, as ``tests/test_transcript_bin_migration`` does. There is no
backfill to decide: nothing was waiting before this revision, so the thing to
prove is that the upgrade marks no existing sheet, that the bell's CHECK takes
the new kind, and that the downgrade leaves a schema the older code can use.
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
VERSIONS = BACKEND_ROOT / "alembic" / "versions"
MIGRATION = VERSIONS / "c1007a1b2c3d_level_waiting.py"

COLUMNS = ("level_waiting_to", "level_waiting_at", "level_waiting_by")


def _load(path: Path, name: str):
    spec = util.spec_from_file_location(name, path)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _module():
    return _load(MIGRATION, "c1007a1b2c3d")


def _values(sql: str) -> tuple[str, ...]:
    return tuple(part.strip().strip("'") for part in sql.split(","))


def test_this_migration_sits_where_it_was_written():
    """Its place in the chain. The "one head" pin follows the newest
    migration: it came here from ``tests/test_transcript_bin_migration.py``
    with ``c1007a1b2c3d``, and moved on to
    ``tests/export/test_import_jobs_migration.py`` with ``d1054a2b3c4e``
    (#1054)."""
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_revision("c1007a1b2c3d").down_revision == "b680d1e2f3a4"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.add_column(" not in source
    assert "op.drop_column(" not in source
    assert "sa.Enum(" not in source


def test_the_check_is_the_union_and_the_models_list():
    """The CHECK this writes is the list in force, so it is the model's; and
    the downgrade narrows back to exactly what the last widen on the chain
    wrote (``8a7b8c9d0e1f``, lane 8 PR 5)."""
    from app.models.notification import NOTIFICATION_KINDS, SUBJECT_TYPES

    module = _module()
    # The union in force then: the model's, without ``a125c0b1e5e1``'s kind
    # (``tests/export/test_import_jobs_migration`` holds that one).
    # ``voices_to_name`` came later still (``e1541a1b2c3d``, #1541).
    assert _values(module.KINDS_SQL) == tuple(
        k
        for k in NOTIFICATION_KINDS
        if k
        not in (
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
        )
    )
    before = _load(VERSIONS / "8a7b8c9d0e1f_handouts_reveals.py", "m8a7b8c9d0e1f")
    assert _values(module.KINDS_SQL_BEFORE) == _values(before.KINDS_SQL)
    assert module.LEVEL_KINDS == ("level_waiting",)
    # Its subject, a character's page, was already allowed.
    assert "lore_entry" in SUBJECT_TYPES
    assert "lore_entry" in _values(before.SUBJECT_TYPES_SQL)


def test_the_model_has_the_columns_the_migration_adds():
    """``create_all`` builds the test schema from the model, so a column the
    migration adds and the model lacks (or the reverse) would go unseen."""
    from app.models.sheet import CharacterSheet, CharacterSheetVersion

    module = _module()
    assert tuple(name for name, _ddl in module.COLUMNS) == COLUMNS
    table = CharacterSheet.__table__
    for column in COLUMNS:
        assert table.c[column].nullable is True
        assert table.c[column].server_default is None
    assert table.c["level_waiting_at"].type.timezone is True
    (fk,) = table.c["level_waiting_by"].foreign_keys
    assert fk.column.table.name == "users"
    assert fk.ondelete == "SET NULL"
    # Not sheet content: a version carries none of it.
    for column in COLUMNS:
        assert column not in CharacterSheetVersion.__table__.c


async def _run(engine, *steps) -> dict:
    """Seed a pre-#1007 schema, apply *steps*, return what is left.

    In a scratch schema inside one transaction that is always rolled back.
    """
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    schema = f"mig1007_{uuid.uuid4().hex[:8]}"
    gm, sheet = uuid.uuid4(), uuid.uuid4()
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            await conn.execute(text("CREATE TABLE users (id UUID PRIMARY KEY)"))
            await conn.execute(
                text(
                    "CREATE TABLE character_sheets ("
                    " id UUID PRIMARY KEY, version INTEGER NOT NULL)"
                )
            )
            await conn.execute(
                text(
                    "CREATE TABLE notifications ("
                    " id UUID PRIMARY KEY, kind TEXT NOT NULL,"
                    " CONSTRAINT ck_notifications_kind"
                    f" CHECK (kind IN ({module.KINDS_SQL_BEFORE})))"
                )
            )
            await conn.execute(text("INSERT INTO users VALUES (:i)"), {"i": gm})
            await conn.execute(
                text("INSERT INTO character_sheets VALUES (:i, 3)"), {"i": sheet}
            )
            await conn.execute(
                text("INSERT INTO notifications VALUES (:i, 'handout_shown')"),
                {"i": uuid.uuid4()},
            )

            for step in steps:

                def apply(sync_conn, step=step):
                    context = MigrationContext.configure(sync_conn)
                    with Operations.context(context):
                        step(module, gm, sheet)

                await conn.run_sync(apply)

            sheets = await conn.execute(text("SELECT * FROM character_sheets"))
            kinds = await conn.execute(text("SELECT kind FROM notifications"))
            out = {
                "gm": gm,
                "sheet": dict(sheets.one()._mapping),
                "kinds": sorted(k for (k,) in kinds.all()),
            }
            try:
                async with conn.begin_nested():
                    await conn.execute(
                        text("INSERT INTO notifications VALUES (:i, 'level_waiting')"),
                        {"i": uuid.uuid4()},
                    )
                out["takes_the_kind"] = True
            except IntegrityError:
                out["takes_the_kind"] = False
            return out
        finally:
            await transaction.rollback()


def _upgrade(module, _gm, _sheet):
    module.upgrade()


def _downgrade(module, _gm, _sheet):
    module.downgrade()


def _mark_and_tell(_module, gm, sheet):
    from alembic import op

    op.execute(
        "UPDATE character_sheets SET level_waiting_to = 4, "
        f"level_waiting_at = now(), level_waiting_by = '{gm}' WHERE id = '{sheet}'"
    )
    op.execute(f"INSERT INTO notifications VALUES ('{uuid.uuid4()}', 'level_waiting')")


async def test_before_it_the_bell_refuses_the_kind(engine):
    out = await _run(engine)
    assert out["takes_the_kind"] is False
    assert set(out["sheet"]) == {"id", "version"}


async def test_upgrade_marks_no_sheet_and_the_bell_takes_the_kind(engine):
    out = await _run(engine, _upgrade)
    for column in COLUMNS:
        assert out["sheet"][column] is None
    # Nothing else moved.
    assert out["sheet"]["version"] == 3
    assert out["kinds"] == ["handout_shown"]
    assert out["takes_the_kind"] is True


async def test_the_columns_hold_a_mark(engine):
    out = await _run(engine, _upgrade, _mark_and_tell)
    assert out["sheet"]["level_waiting_to"] == 4
    assert out["sheet"]["level_waiting_by"] == out["gm"]
    assert out["sheet"]["level_waiting_at"] is not None
    assert out["kinds"] == ["handout_shown", "level_waiting"]


async def test_downgrade_drops_the_mark_and_its_bell_rows_and_nothing_else(engine):
    """A level that was waiting is then simply not waiting; the rows the
    narrower CHECK could not hold are gone, and every other row stays."""
    out = await _run(engine, _upgrade, _mark_and_tell, _downgrade)
    assert set(out["sheet"]) == {"id", "version"}
    assert out["sheet"]["version"] == 3
    assert out["kinds"] == ["handout_shown"]
    assert out["takes_the_kind"] is False


async def test_up_down_up_is_clean(engine):
    """``ADD COLUMN IF NOT EXISTS`` and ``DROP COLUMN IF EXISTS``: re-runnable."""
    out = await _run(engine, _upgrade, _upgrade)
    assert out["sheet"]["level_waiting_to"] is None

    out = await _run(engine, _upgrade, _downgrade, _downgrade, _upgrade)
    for column in COLUMNS:
        assert out["sheet"][column] is None
    assert out["takes_the_kind"] is True


@pytest.mark.parametrize("column", COLUMNS)
def test_no_export_reads_the_mark(column):
    """It does not travel: an exported sheet, and a campaign's export, come
    back unmarked. (A campaign's export carries no sheet at all.)"""
    import inspect

    from app.routers import campaign_export
    from app.services import sheet_service

    assert column not in inspect.getsource(sheet_service.export)
    assert column not in inspect.getsource(campaign_export.export_campaign)
