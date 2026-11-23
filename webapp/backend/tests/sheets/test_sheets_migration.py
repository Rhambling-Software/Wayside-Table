"""``11a1b2c3d4e5``: character sheets and stat blocks (lane 11 PR 3, #737).

The suite builds its schema with ``create_all``, so the server tests exercise
the models; CI's migration job runs the real ``alembic upgrade head``. These
pin the chain, and hold the migration's frozen lists equal to the models'.
"""

from __future__ import annotations

from importlib import util
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent
MIGRATION = BACKEND_ROOT / "alembic" / "versions" / "11a1b2c3d4e5_character_sheets.py"


def _module():
    spec = util.spec_from_file_location("m11a1b2c3d4e5", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _values(sql: str) -> tuple[str, ...]:
    return tuple(part.strip().strip("'") for part in sql.split(","))


def test_this_migration_follows_the_one_before_it():
    """The "one head" pin moved on with ``11b2c3d4e5f6`` (lane 11 PR 7, see
    ``test_stat_block_conversion``)."""
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_revision("11a1b2c3d4e5").down_revision == "a9430d1e2f3b"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.add_column(" not in source
    assert "op.create_table(" not in source
    assert "sa.Enum(" not in source
    assert "from app" not in source  # frozen: never the models' current shape


def test_the_kinds_check_is_the_list_in_the_adapters():
    from app.reference.adapters.base import KINDS

    module = _module()
    assert _values(module.KINDS_SQL) == KINDS
    assert set(_values(module.KINDS_SQL)) - set(_values(module.OLD_KINDS_SQL)) == {
        "ancestry",
        "heritage",
    }


def test_the_advancement_check_is_the_list_in_the_model():
    from app.models.campaign import ADVANCEMENT_MODES

    assert _values(_module().ADVANCEMENT_SQL) == ADVANCEMENT_MODES


def test_the_lists_in_the_migration_are_the_models():
    from app.models.sheet import ENTITY_KINDS, VERSION_KINDS

    source = MIGRATION.read_text(encoding="utf-8")
    assert "CHECK (entity_kind IN ('character', 'creature', 'group'))" in source
    assert ENTITY_KINDS == ("character", "creature", "group")
    # A kind a later migration added is in that migration's own list.
    later = {
        "foundry": MIGRATION.parent / "c9006a1b2c3d_foundry_character_sheets.py",
    }
    for kind in VERSION_KINDS:
        where = later[kind].read_text(encoding="utf-8") if kind in later else source
        assert f"'{kind}'" in where
