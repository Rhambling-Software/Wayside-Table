"""``c9006a1b2c3d``: character sheets and Foundry (#1249, D367, D369).

The harness builds its schema with ``create_all``, so this runs the migration's
real ``upgrade()`` and ``downgrade()`` in a scratch schema holding the four
tables it touches as the previous head left them: upgrade, downgrade, upgrade.
"""

import uuid
from importlib import util
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent
MIGRATION = (
    BACKEND_ROOT / "alembic" / "versions" / "c9006a1b2c3d_foundry_character_sheets.py"
)


def _module():
    spec = util.spec_from_file_location("c9006a1b2c3d", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_it_revises_the_public_form_migration_and_follows_the_house_style():
    module = _module()
    assert module.down_revision == "c8005a1b2c3d"
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.create_table(" not in source and "sa.Enum(" not in source


PREVIOUS = """
CREATE TABLE foundry_commands (
    id UUID PRIMARY KEY, kind TEXT NOT NULL, source_type TEXT NOT NULL,
    CONSTRAINT ck_foundry_commands_kind CHECK (kind IN ('create_actor',
        'update_actor', 'create_journal', 'update_journal')),
    CONSTRAINT ck_foundry_commands_source_type CHECK (source_type IN
        ('generation_result', 'lore_entry', 'reference_entry'))
);
CREATE TABLE foundry_links (
    id UUID PRIMARY KEY, source_type TEXT NOT NULL,
    CONSTRAINT ck_foundry_links_source_type CHECK (source_type IN
        ('generation_result', 'lore_entry', 'reference_entry'))
);
CREATE TABLE campaign_characters (
    id UUID PRIMARY KEY, foundry_link_source TEXT,
    CONSTRAINT ck_campaign_characters_foundry_link_source
        CHECK (foundry_link_source IN ('auto', 'gm'))
);
CREATE TABLE character_sheet_versions (
    id UUID PRIMARY KEY, kind TEXT NOT NULL,
    CONSTRAINT ck_character_sheet_versions_kind CHECK (kind IN ('save',
        'creation', 'level_before', 'level_up', 'restore', 'conversion',
        'import', 'migration'))
)
"""


async def test_upgrade_downgrade_upgrade(engine):
    module = _module()
    schema = f"mig_fs_{uuid.uuid4().hex[:8]}"

    def run(sync_conn, step):
        with Operations.context(MigrationContext.configure(sync_conn)):
            getattr(module, step)()

    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            for statement in PREVIOUS.split(";\n"):
                await conn.execute(text(statement))

            async def columns(table):
                return set(
                    (
                        await conn.execute(
                            text(
                                "SELECT column_name FROM information_schema.columns"
                                " WHERE table_schema = :s AND table_name = :t"
                            ),
                            {"s": schema, "t": table},
                        )
                    ).scalars()
                )

            async def accepts(sql, **params):
                sp = await conn.begin_nested()
                try:
                    await conn.execute(text(sql), params)
                except IntegrityError:
                    await sp.rollback()
                    return False
                await sp.commit()
                return True

            await conn.run_sync(run, "upgrade")
            assert {
                "foundry_build",
                "foundry_build_hash",
                "foundry_build_at",
                "baseline_build",
                "baseline_hash",
                "play_at",
                "report",
            } <= await columns("foundry_links")
            for kind in ("create_character", "update_character", "set_play"):
                assert await accepts(
                    "INSERT INTO foundry_commands VALUES (:i, :k, 'character_sheet')",
                    i=uuid.uuid4(),
                    k=kind,
                )
            assert not await accepts(
                "INSERT INTO foundry_commands VALUES (:i, 'bogus', 'character_sheet')",
                i=uuid.uuid4(),
            )
            assert await accepts(
                "INSERT INTO foundry_links (id, source_type) VALUES (:i, 'character_sheet')",
                i=uuid.uuid4(),
            )
            assert await accepts(
                "INSERT INTO campaign_characters VALUES (:i, 'sent')", i=uuid.uuid4()
            )
            assert await accepts(
                "INSERT INTO character_sheet_versions VALUES (:i, 'foundry')",
                i=uuid.uuid4(),
            )
            report = (
                await conn.execute(text("SELECT report FROM foundry_links"))
            ).scalar_one()
            assert report == []

            await conn.run_sync(run, "downgrade")
            assert "baseline_hash" not in await columns("foundry_links")
            remaining = (
                await conn.execute(
                    text(
                        "SELECT count(*) FROM foundry_commands WHERE kind IN"
                        " ('create_character', 'update_character', 'set_play')"
                    )
                )
            ).scalar_one()
            assert remaining == 0
            assert (
                await conn.execute(text("SELECT count(*) FROM foundry_links"))
            ).scalar_one() == 0
            assert (
                await conn.execute(
                    text("SELECT foundry_link_source FROM campaign_characters")
                )
            ).scalar_one() == "gm"
            assert (
                await conn.execute(text("SELECT kind FROM character_sheet_versions"))
            ).scalar_one() == "import"
            assert not await accepts(
                "INSERT INTO foundry_commands VALUES (:i, 'set_play', 'lore_entry')",
                i=uuid.uuid4(),
            )

            await conn.run_sync(run, "upgrade")
            assert "baseline_hash" in await columns("foundry_links")
        finally:
            await transaction.rollback()
