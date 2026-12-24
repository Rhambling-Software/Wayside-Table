"""``8b8c9d0e1f2a``: the map (lane 8 PR 6, #734, §3.9).

The suite builds its schema with ``create_all``, so nothing else runs this
migration. These hold the up/down/up round trip to real rows: an atlas, a
map with an image and its tiles marked ready, a GM-only marker that has been
revealed, a travel link, and a trail stop.
"""

from __future__ import annotations

import uuid
from importlib import util
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text

BACKEND_ROOT = Path(__file__).resolve().parents[2]
MIGRATION = BACKEND_ROOT / "alembic" / "versions" / "8b8c9d0e1f2a_maps.py"
#: A later migration with a foreign key to ``maps`` (#1279). The real chain
#: downgrades it first, so the round trip below does too.
LATER = BACKEND_ROOT / "alembic" / "versions" / "e1279a0b1c2d_page_infobox.py"

TABLES = (
    "atlases",
    "atlas_audience_people",
    "maps",
    "map_audience_people",
    "map_markers",
    "map_marker_audience_people",
    "map_links",
    "trail_stops",
)


def _module(path=MIGRATION, name="m8b8c9d0e1f2a"):
    spec = util.spec_from_file_location(name, path)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_this_migration_is_still_in_the_chain():
    """The "one head" pin follows the newest migration (see
    test_notifications). It moved here from ``tests/wiki/test_handouts_migration``
    when this landed on lane 8 PR 5's ``8a7b8c9d0e1f``, and moved on to
    ``tests/wiki/test_handout_reveal_messages_migration`` with ``8c9d0e1f2a3b``
    (lane 8, #896)."""
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_revision("8b8c9d0e1f2a").down_revision == "8a7b8c9d0e1f"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.create_table(" not in source
    assert "op.add_column(" not in source
    assert "sa.Enum(" not in source
    assert "\nfrom app" not in source and "\nimport app" not in source


def _values(sql: str) -> tuple[str, ...]:
    return tuple(part.strip().strip("'") for part in sql.split(","))


def test_the_migration_and_the_model_agree_on_their_lists():
    from app.models import map as map_models

    module = _module()
    assert _values(module.AUDIENCE_KINDS_SQL) == _values(
        map_models.MAP_AUDIENCE_CHECK_SQL.removeprefix(
            "audience_kind IN ("
        ).removesuffix(")")
    )
    assert _values(module.TILE_STATUSES_SQL) == _values(
        map_models.TILE_STATUS_CHECK_SQL.removeprefix("tiles_status IN (").removesuffix(
            ")"
        )
    )
    assert _values(module.MARKER_KINDS_SQL) == _values(
        map_models.MARKER_KIND_CHECK_SQL.removeprefix("kind IN (").removesuffix(")")
    )


def test_it_touches_no_notification_check():
    """Unlike PR 5's handout kind, a map reveal writes no bell row — see the
    migration's own docstring. Checked against the code only (after the
    triple-quoted docstring), which mentions both CHECK names in passing."""
    source = MIGRATION.read_text(encoding="utf-8")
    code = source.split('"""', 2)[2]
    assert "ck_notifications_kind" not in code
    assert "ck_notifications_subject_type" not in code


async def _run(db, fn, module=None):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = module or _module()
    # The rows these tests add are checked now: a migration has a transaction
    # of its own, with no checks waiting from before it (#1672).
    await db.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
    conn = await db.connection()

    def apply(sync_conn):
        context = MigrationContext.configure(sync_conn)
        with Operations.context(context):
            return fn(module, sync_conn)

    return await conn.run_sync(apply)


async def _down(db):
    """Down past this migration, the later one first, as the chain would."""
    await _run(db, lambda module, conn: module.downgrade(), _module(LATER, "me1279"))
    await _run(db, lambda module, conn: module.downgrade())


async def _up(db):
    await _run(db, lambda module, conn: module.upgrade())
    await _run(db, lambda module, conn: module.upgrade(), _module(LATER, "me1279"))


async def _tables(db) -> set[str]:
    rows = await db.execute(
        text(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
            "AND tablename = ANY(:t)"
        ),
        {"t": list(TABLES)},
    )
    return {r[0] for r in rows.all()}


async def test_up_down_and_up_again(db):
    assert await _tables(db) == set(TABLES)

    await _down(db)
    assert await _tables(db) == set()

    await _up(db)
    assert await _tables(db) == set(TABLES)


async def _indexes(db, tables: tuple[str, ...]) -> dict[str, str]:
    rows = await db.execute(
        text(
            "SELECT indexname, indexdef FROM pg_indexes "
            "WHERE schemaname = current_schema() AND tablename = ANY(:t)"
        ),
        {"t": list(tables)},
    )
    return dict(rows.all())


async def test_the_migrations_indexes_are_the_models(db):
    """Take this migration down and up inside the test's transaction and
    every index the models declare on these tables must come back exactly as
    ``create_all`` built it, partial ``WHERE`` included."""
    from app.database import Base

    declared = {
        index.name for table in TABLES for index in Base.metadata.tables[table].indexes
    }
    model = await _indexes(db, TABLES)
    assert declared <= set(model), declared - set(model)
    # The bin's indexes (#1263) come from the migration that adds the bin's
    # columns (f1263a0b1c2d), not from this one.
    later = {
        "ix_atlases_campaign_live",
        "ix_atlases_deleted_at",
        "ix_maps_campaign_live",
        "ix_maps_deleted_at",
    }
    model = {name: sql for name, sql in model.items() if name not in later}

    await _down(db)
    await _up(db)

    assert set((await _indexes(db, TABLES)).keys()) == set(model.keys())


async def test_up_down_up_with_seeded_rows(db, world):
    """Real rows: an atlas, a map with an image and ready tiles, a GM-only
    marker that has been revealed, a travel link, and a trail stop — every
    one of them gone after the downgrade, and the tables come back empty on
    the way up (this migration backfills nothing; there is no earlier map
    data to carry over)."""
    w = world

    atlas_id = uuid.uuid4()
    await db.execute(
        text(
            "INSERT INTO atlases (id, campaign_id, name, audience_kind, created_at) "
            "VALUES (:i, :c, 'The Amber Coast', 'table', now())"
        ),
        {"i": atlas_id, "c": w.campaign.id},
    )

    map_id = uuid.uuid4()
    await db.execute(
        text(
            "INSERT INTO maps (id, campaign_id, atlas_id, name, image_path, "
            "width, height, bytes, tiles_status, audience_kind, created_at) "
            "VALUES (:i, :c, :a, 'The Drowned Halls', :p, 4096, 2048, 2000000, "
            "'ready', 'gm', now())"
        ),
        {
            "i": map_id,
            "c": w.campaign.id,
            "a": atlas_id,
            "p": f"campaigns/{w.campaign.id}/maps/{map_id}/original.jpg",
        },
    )

    marker_id = uuid.uuid4()
    await db.execute(
        text(
            "INSERT INTO map_markers (id, map_id, x, y, kind, label, "
            "audience_kind, revealed_at, created_at) "
            "VALUES (:i, :m, 120.5, 80.25, 'place', 'Mercy Adlam', 'party', "
            "now(), now())"
        ),
        {"i": marker_id, "m": map_id},
    )
    other_marker_id = uuid.uuid4()
    await db.execute(
        text(
            "INSERT INTO map_markers (id, map_id, x, y, kind, label, "
            "audience_kind, created_at) "
            "VALUES (:i, :m, 10, 10, 'portal', 'The tide gate', 'table', now())"
        ),
        {"i": other_marker_id, "m": map_id},
    )

    link_id = uuid.uuid4()
    await db.execute(
        text(
            "INSERT INTO map_links (id, from_marker_id, to_marker_id, note, "
            "audience_kind) VALUES (:i, :f, :t, 'The flooded stair', 'table')"
        ),
        {"i": link_id, "f": marker_id, "t": other_marker_id},
    )

    from app.services.party_service import ensure_main_party

    party = await ensure_main_party(db, w.campaign.id)
    stop_id = uuid.uuid4()
    await db.execute(
        text(
            "INSERT INTO trail_stops (id, party_id, session_id, marker_id, "
            "days_on_road, created_at) VALUES (:i, :p, :s, :m, 12, now())"
        ),
        {"i": stop_id, "p": party.id, "s": w.played.id, "m": marker_id},
    )
    await db.commit()

    # ── down ─────────────────────────────────────────────────────────────
    await _down(db)
    assert await _tables(db) == set()

    # ── up again ─────────────────────────────────────────────────────────
    await _up(db)
    assert await _tables(db) == set(TABLES)

    # The tables come back empty: this migration has no backfill.
    for table in TABLES:
        count = (await db.execute(text(f"SELECT count(*) FROM {table}"))).scalar_one()
        assert count == 0

    # A fresh row proves every CHECK and both use_alter foreign keys came
    # back intact.
    fresh_atlas = uuid.uuid4()
    await db.execute(
        text(
            "INSERT INTO atlases (id, campaign_id, name, audience_kind, "
            "created_at) VALUES (:i, :c, 'Fresh', 'table', now())"
        ),
        {"i": fresh_atlas, "c": w.campaign.id},
    )
    fresh_map = uuid.uuid4()
    await db.execute(
        text(
            "INSERT INTO maps (id, campaign_id, atlas_id, name, "
            "tiles_status, audience_kind, created_at) "
            "VALUES (:i, :c, :a, 'Fresh map', 'none', 'table', now())"
        ),
        {"i": fresh_map, "c": w.campaign.id, "a": fresh_atlas},
    )
    await db.execute(
        text("UPDATE atlases SET root_map_id = :m WHERE id = :i"),
        {"m": fresh_map, "i": fresh_atlas},
    )
    fresh_marker = uuid.uuid4()
    await db.execute(
        text(
            "INSERT INTO map_markers (id, map_id, x, y, kind, label, "
            "audience_kind, created_at) "
            "VALUES (:i, :m, 0, 0, 'note', 'A note', 'table', now())"
        ),
        {"i": fresh_marker, "m": fresh_map},
    )
    await db.execute(
        text("UPDATE maps SET parent_marker_id = :mk WHERE id = :i"),
        {"mk": fresh_marker, "i": fresh_map},
    )
    root = (
        await db.execute(
            text("SELECT root_map_id FROM atlases WHERE id = :i"), {"i": fresh_atlas}
        )
    ).scalar_one()
    assert root == fresh_map
    parent = (
        await db.execute(
            text("SELECT parent_marker_id FROM maps WHERE id = :i"), {"i": fresh_map}
        )
    ).scalar_one()
    assert parent == fresh_marker


async def test_the_kind_check_refuses_an_unknown_marker_kind(db, world):
    import pytest
    from sqlalchemy.exc import IntegrityError

    w = world
    atlas_id = uuid.uuid4()
    await db.execute(
        text(
            "INSERT INTO atlases (id, campaign_id, name, audience_kind, created_at) "
            "VALUES (:i, :c, 'A', 'table', now())"
        ),
        {"i": atlas_id, "c": w.campaign.id},
    )
    map_id = uuid.uuid4()
    await db.execute(
        text(
            "INSERT INTO maps (id, campaign_id, atlas_id, name, tiles_status, "
            "audience_kind, created_at) VALUES (:i, :c, :a, 'M', 'none', "
            "'table', now())"
        ),
        {"i": map_id, "c": w.campaign.id, "a": atlas_id},
    )

    with pytest.raises(IntegrityError):
        await db.execute(
            text(
                "INSERT INTO map_markers (id, map_id, x, y, kind, label) "
                "VALUES (gen_random_uuid(), :m, 0, 0, 'nonsense', 'x')"
            ),
            {"m": map_id},
        )
    await db.rollback()


async def test_the_trail_stop_check_needs_a_marker_or_a_map_position(db, world):
    import pytest
    from sqlalchemy.exc import IntegrityError

    from app.services.party_service import ensure_main_party

    w = world
    party = await ensure_main_party(db, w.campaign.id)

    with pytest.raises(IntegrityError):
        await db.execute(
            text(
                "INSERT INTO trail_stops (id, party_id) "
                "VALUES (gen_random_uuid(), :p)"
            ),
            {"p": party.id},
        )
    await db.rollback()
