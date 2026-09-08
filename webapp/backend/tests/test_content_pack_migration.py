"""The content-packs migration: one head, one chain, one search expression.

*Applying* the migration to a fresh database is checked by CI, which runs
``alembic upgrade head`` against an empty database before pytest (see the
``_reset_schema`` docstring in ``tests/conftest.py`` — the schema pytest finds
in CI is the migrated one). What CI cannot catch is a second head introduced by
two branches landing together, or the generated ``search_vector`` expression
drifting between the model and the migration that built it: the test harness
uses ``create_all``, so a migration that indexed something different from the
model would pass every other test in the suite and produce a differently ranked
search in production.
"""

from __future__ import annotations

import re
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

from app.models.reference_entry import SEARCH_VECTOR_SQL

BACKEND_ROOT = Path(__file__).resolve().parent.parent
MIGRATION = BACKEND_ROOT / "alembic" / "versions" / "1c2d3e4f5a6b_content_packs.py"


def _scripts() -> ScriptDirectory:
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    return ScriptDirectory.from_config(config)


def test_there_is_exactly_one_head():
    """Whatever the head is, there is one of it.

    The identity of the head moves every time a migration lands — ``#555``
    chained ``2d3e4f5a6b7c`` onto this one — so what this asserts is the
    property that actually matters, that no two branches introduced a second.
    ``tests/test_content_notices.py`` pins the current tip.
    """
    heads = list(_scripts().get_heads())
    assert len(heads) == 1, heads


def test_the_content_packs_migration_chains_on_the_previous_head():
    revision = _scripts().get_revision("1c2d3e4f5a6b")
    assert revision.down_revision == "0b1c2d3e4f5a"


def test_the_migration_creates_both_tables_and_its_indexes():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "CREATE TABLE content_packs" in source
    assert "CREATE TABLE reference_entries" in source
    for index in (
        "uq_content_packs_instance_key",
        "uq_content_packs_campaign_key",
        "ix_reference_entries_search_vector",
        "ix_reference_entries_system_id_kind",
        "ix_reference_entries_name_prefix",
    ):
        assert index in source, index


def test_the_search_vector_expression_matches_the_model():
    """The migration built the column; the model must describe the same one."""
    source = MIGRATION.read_text(encoding="utf-8")
    match = re.search(r"SEARCH_VECTOR_SQL = \(\n(.*?)\n\)\n", source, re.DOTALL)
    assert match, "the migration no longer defines SEARCH_VECTOR_SQL"
    migration_sql = "".join(
        line.strip().strip('"') for line in match.group(1).splitlines()
    )
    assert migration_sql == SEARCH_VECTOR_SQL


def test_the_enumerations_are_check_constraints_not_pg_enums():
    """The house rule: TEXT + CHECK, never ``sa.Enum`` (CLAUDE.md, #553 §3)."""
    source = MIGRATION.read_text(encoding="utf-8")
    assert "sa.Enum(" not in source
    assert "postgresql.ENUM" not in source
    assert "CHECK (scope IN ('instance', 'campaign'))" in source
    assert "CHECK (visibility IN ('members', 'gm'))" in source
