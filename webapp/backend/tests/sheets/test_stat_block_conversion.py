"""Today's stat blocks become sheets (lane 11 PR 7, #737; D205, IS-432).

* The data migration ``11b2c3d4e5f6``, run on this suite's database (built
  with ``create_all``) through its own ``run_upgrade``/``run_downgrade``; CI's
  migration job runs the real ``alembic upgrade head``. Its converter is a
  frozen copy of :mod:`app.sheets.legacy`, held equal here.
* Who reads a converted block, through the sheet route and through
  ``LoreEntryResponse.stats`` (D205: kept as it was; no leak).
* The projection rebuilt lazily on read, by the CLI's pass, and how long a
  campaign's fifty blocks take.
* The compat shim (``LoreEntryCreate/Update.stats`` into the sheet), the
  importer's check, and drafts that target the creature definition (route #20).

The campaign is the discussions tests' Amberwake (:mod:`tests.discussions.world`),
linked here to PF2e: Dana is a GM; Priya plays Ossian (the party); Ines's only
character is retired and Ade plays no one (members outside the party).
"""

from __future__ import annotations

import json
import re
import time
import uuid
from contextlib import asynccontextmanager
from importlib import util
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import func, select

from app.models.game_system import GameSystem
from app.models.game_system_schema import GameSystemSchema
from app.models.lore_entry import LoreEntry, LoreType
from app.models.lore_entry_draft import LoreDraftStatus, LoreEntryDraft
from app.models.sheet import CharacterSheet, CharacterSheetVersion, SheetDefinition
from app.services import game_system_service, sheet_definitions_service, sheet_service
from app.sheets import legacy
from app.sheets import rebuild_projections as cli

BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent
MIGRATION = (
    BACKEND_ROOT / "alembic" / "versions" / "11b2c3d4e5f6_stat_blocks_become_sheets.py"
)
SCHEMAS = BACKEND_ROOT / "app" / "game_systems"
BUILTIN = BACKEND_ROOT / "app" / "sheets" / "builtin"

PF2E_VALUES = {
    "armor_class": 21,
    "hit_points": 58,
    "creature_level": 4,
    "perception": 11,
    "speed": "25 feet",
    "strength": 3,
    "dexterity": 4,
    "constitution": 2,
    "intelligence": 1,
    "wisdom": 2,
    "charisma": 0,
    "size": "Medium",
}
DND5E_VALUES = {
    "armor_class": 15,
    "hit_points": 22,
    "speed": "30 ft.",
    "challenge_rating": "0.5",
    "strength": 12,
    "dexterity": 14,
    "constitution": 10,
    "intelligence": 8,
    "wisdom": 11,
    "charisma": 9,
    "size": "Small",
    "creature_type": "Humanoid",
}
STARFALL_SCHEMA = {
    "creature": {
        "groups": [
            {
                "key": "core",
                "label": "Core",
                "fields": [
                    {"key": "Hull Points", "label": "Hull", "type": "int", "min": 0},
                    {
                        "key": "class",
                        "label": "Class",
                        "type": "enum",
                        "choices": ["A", "B"],
                    },
                    {"key": "crew", "label": "Crew", "type": "list[str]"},
                ],
            }
        ]
    }
}


def _module():
    spec = util.spec_from_file_location("m11b2c3d4e5f6", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MIG = _module()


def envelope(system: str, values: dict, visibility: str) -> dict:
    return {
        "system": system,
        "schema_version": 1,
        "values": dict(values),
        "visibility": visibility,
    }


def _base(world) -> str:
    return f"/api/campaigns/{world.campaign.id}"


async def _run(db, fn):
    conn = await db.connection()
    return await conn.run_sync(fn)


async def _pf2e(db, world):
    await game_system_service.ensure_builtin_systems(db)
    await game_system_service.ensure_builtin_schemas(db)
    world.campaign.game_system_id = game_system_service.PF2E_SYSTEM_ID
    await db.flush()


async def _page(db, world, title, entry_type=LoreType.npc, stats=None, **kw):
    entry = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=entry_type,
        title=title,
        body=kw.pop("body", ""),
        stats=stats,
        **kw,
    )
    db.add(entry)
    await db.flush()
    return entry


async def _starfall(db) -> GameSystem:
    system = GameSystem(
        key=f"starfall-{uuid.uuid4().hex[:6]}",
        name="Starfall",
        short_name="SF",
        is_builtin=False,
        is_active=True,
    )
    db.add(system)
    await db.flush()
    db.add(
        GameSystemSchema(
            system_id=system.id, version=1, status="active", definition=STARFALL_SCHEMA
        )
    )
    await db.flush()
    return system


async def _seed(db, world) -> dict[str, LoreEntry]:
    """One of each shape the upgrade meets."""
    await _pf2e(db, world)
    starfall = await _starfall(db)
    pages = {
        "public": await _page(
            db, world, "Odile Marsh", stats=envelope("pf2e", PF2E_VALUES, "public")
        ),
        "gm": await _page(
            db,
            world,
            "Salt Wight",
            LoreType.creature,
            stats=envelope("pf2e", PF2E_VALUES, "gm"),
        ),
        "private": await _page(
            db, world, "Pell", stats=envelope("pf2e", PF2E_VALUES, "player_private")
        ),
        "trashed": await _page(
            db,
            world,
            "Trashed Tam",
            stats=envelope("pf2e", PF2E_VALUES, "gm"),
            deleted_at=world.trashed_article.deleted_at,
        ),
        "weak": await _page(
            db,
            world,
            "Weak Wen",
            stats=envelope("pf2e", {**PF2E_VALUES, "strength": -8}, "gm"),
        ),
        "dnd5e": await _page(
            db, world, "Tam Ridley", stats=envelope("dnd5e", DND5E_VALUES, "public")
        ),
        "pack": await _page(
            db,
            world,
            "Void Skiff",
            LoreType.creature,
            stats=envelope(
                starfall.key,
                {"Hull Points": 30, "class": "A", "crew": ["Io"]},
                "public",
            ),
        ),
        "gone": await _page(
            db, world, "Old Stranger", stats=envelope("gone", {"hit_dice": 3}, "gm")
        ),
        "settlement": await _page(
            db,
            world,
            "Amberwake",
            LoreType.settlement,
            stats=envelope("pf2e", {"armor_class": 1}, "public"),
        ),
        "character": await _page(
            db,
            world,
            "Ossian Vale",
            LoreType.player_character,
            stats=envelope("pf2e", {"armor_class": 20}, "gm"),
        ),
        "none": await _page(db, world, "No Block"),
    }
    pages["starfall"] = starfall  # type: ignore[assignment]
    return pages


async def _sheet(db, page) -> CharacterSheet | None:
    return await db.scalar(
        select(CharacterSheet)
        .where(CharacterSheet.lore_entry_id == page.id)
        .execution_options(populate_existing=True)
    )


# ── The migration's shape ────────────────────────────────────────────────────


def test_this_migration_follows_the_one_before_it():
    """The "one head" pin follows the newest migration: it moved here from
    ``test_sheets_migration`` with ``11b2c3d4e5f6``, and on to
    ``11c3d4e5f6a7`` (lane 11 PR 8, a system's ``created_by_pack``)."""
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)
    # The one-head pin moved on to ``11d4e5f6a7b8`` (lane 11 PR 12,
    # tests/sheets/test_sheets_reveal.py); the older chain stays pinned here.
    assert scripts.get_revision("11c3d4e5f6a7").down_revision == "11b2c3d4e5f6"
    assert scripts.get_revision("11b2c3d4e5f6").down_revision == "11a1b2c3d4e5"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert not re.search(r"^\s*(from|import) app\b", source, re.M)  # frozen
    assert "op.add_column(" not in source and "op.create_table(" not in source


def test_the_frozen_maps_are_the_definitions_and_cover_every_old_key():
    for key in ("pf2e", "dnd5e"):
        creature = json.loads((BUILTIN / key / "creature.json").read_text("utf-8"))
        assert MIG.LEGACY_MAPS[key] == creature["legacy_map"]
        schema = json.loads((SCHEMAS / key / "schema_v1.json").read_text("utf-8"))
        for section in ("npc", "creature"):
            keys = {f["key"] for g in schema[section]["groups"] for f in g["fields"]}
            assert keys == set(MIG.LEGACY_MAPS[key]), (key, section)
        text_keys = {
            f["key"]
            for g in schema["creature"]["groups"]
            for f in g["fields"]
            if f["type"] != "int"
        }
        assert MIG.LEGACY_TEXT_KEYS[key] == text_keys
    assert MIG.BUILTIN_SYSTEMS == {
        k: str(v["id"]) for k, v in game_system_service.BUILTIN_SYSTEMS.items()
    }
    assert MIG.AUDIENCE_OF == legacy.AUDIENCE_OF


SAMPLES = [
    ({"type": "int", "min": 0, "max": 70}, 21),
    ({"type": "int", "min": 0, "max": 70}, "21"),
    ({"type": "int", "min": 0, "max": 70}, 99),
    ({"type": "int"}, True),
    ({"type": "modifier", "min": -5, "max": 15}, -8),
    ({"type": "modifier", "min": -5, "max": 15}, 4.0),
    ({"type": "quantity", "min": 0}, "25 feet"),
    ({"type": "quantity", "min": 0}, "fly 30 feet"),
    ({"type": "quantity", "min": 0}, 30),
    ({"type": "str", "max_length": 5}, "30 ft."),
    ({"type": "str"}, 12),
    ({"type": "enum", "choices": ["1/8", "1/2", "1"]}, "0.5"),
    ({"type": "enum", "choices": ["Small", "Medium"]}, "medium"),
    ({"type": "enum", "choices": ["Beast"], "free": True}, "Humanoid"),
    ({"type": "enum", "choices": ["Beast"]}, "Humanoid"),
    ({"type": "tags"}, "Io, Kel"),
    ({"type": "tags"}, ["Io", 3]),
    ({"type": "bool"}, "yes"),
    ({"type": "rows"}, [1]),
]


@pytest.mark.parametrize("spec,value", SAMPLES)
def test_the_frozen_converter_is_the_apps(spec, value):
    assert MIG.coerce(spec, value) == legacy.coerce(spec, value)


def test_the_frozen_explosion_and_visibility_are_the_apps():
    kw = dict(
        system_key="Star Fall",
        system_name="Starfall",
        schema_definition=STARFALL_SCHEMA,
    )
    assert MIG.explode(**kw) == legacy.explode(**kw)
    for key in ("pf2e", "dnd5e", "generic"):
        doc = json.loads((BUILTIN / key / "creature.json").read_text("utf-8"))
        fields = legacy.expand_fields(doc)
        assert MIG.expand_fields(doc) == fields
        for vis in ("public", "gm", "player_private", None):
            assert MIG.field_visibility(vis, doc, fields) == legacy.field_visibility(
                vis, doc, fields
            )
    values = {"hit_dice": 3, "mood": "grim", "tags": ["a", "b"], "empty": ""}
    assert MIG.generic_data(values) == legacy.generic_data(values)
    assert MIG.schema_labels(STARFALL_SCHEMA) == legacy.schema_labels(STARFALL_SCHEMA)


def test_an_exploded_schema_is_a_valid_definition():
    from app.sheets.validator import validate

    document = legacy.explode(
        system_key="starfall", system_name="Starfall", schema_definition=STARFALL_SCHEMA
    )
    assert document["legacy_map"] == {
        "Hull Points": "hull_points",
        "class": "class",
        "crew": "crew",
    }
    report = validate(document)
    assert not report.errors, report.to_dict()


# ── The upgrade ──────────────────────────────────────────────────────────────


async def test_the_upgrade_converts_each_block_keeping_who_could_see_it(api, world, db):
    pages = await _seed(db, world)
    before = {k: p.stats for k, p in pages.items() if isinstance(p, LoreEntry)}
    counts = await _run(db, MIG.run_upgrade)
    assert counts["converted"] == 8
    assert counts["generic"] == 1 and counts["unmapped"] == 1
    assert counts["generated"] == 1

    # Every other page type is left alone; stats itself is untouched.
    for key in ("settlement", "character", "none"):
        assert await _sheet(db, pages[key]) is None
    for key, page in pages.items():
        if isinstance(page, LoreEntry):
            await db.refresh(page)
            assert page.stats == before[key], key

    # Kept: the old envelope, who saw it, and what didn't fit.
    odile = await _sheet(db, pages["public"])
    assert odile.source_ref == {"legacy": before["public"]}
    assert odile.field_visibility["*"] == {"kind": "table"}
    assert odile.field_visibility["gm_notes"] == {"kind": "gm"}  # off the block
    assert (await _sheet(db, pages["gm"])).field_visibility == {"*": {"kind": "gm"}}
    assert (await _sheet(db, pages["private"])).field_visibility == {
        "*": {"kind": "gm"}
    }
    assert await _sheet(db, pages["trashed"]) is not None
    weak = await _sheet(db, pages["weak"])
    assert weak.source_ref["legacy_unmapped"] == {"strength": -8}
    assert "abilities.str.mod" not in weak.data
    versions = await db.scalar(
        select(func.count()).where(
            CharacterSheetVersion.sheet_id == odile.id,
            CharacterSheetVersion.kind == "conversion",
        )
    )
    assert versions == 1

    # The pack's system got a generated definition; the unknown one the generic.
    skiff = await _sheet(db, pages["pack"])
    definition = await db.get(SheetDefinition, skiff.definition_id)
    assert definition.source == "generated"
    assert skiff.data == {
        "name": "Void Skiff",
        "hull_points": 30,
        "class": "A",
        "crew": ["Io"],
    }
    stranger = await _sheet(db, pages["gone"])
    assert stranger.data["attributes"] == [{"label": "Hit dice", "value": "3"}]


async def test_a_converted_blocks_values_are_the_old_values(api, world, db):
    pages = await _seed(db, world)
    await _run(db, MIG.run_upgrade)
    r = await api("dana", "GET", f"{_base(world)}/lore/{pages['public'].id}/sheet")
    assert r.status_code == 200, r.text
    values = r.json()["values"]
    creature = json.loads((BUILTIN / "pf2e" / "creature.json").read_text("utf-8"))
    for key, path in creature["legacy_map"].items():
        want = 25 if key == "speed" else PF2E_VALUES[key]
        assert values[path] == want, (key, path)

    r = await api("dana", "GET", f"{_base(world)}/lore/{pages['dnd5e'].id}/sheet")
    values = r.json()["values"]
    assert values["ac"] == 15 and values["hp.max"] == 22
    assert values["cr"] == "1/2" and values["speed"] == "30 ft."
    assert values["abilities.str.score"] == 12 and values["abilities.str.mod"] == 1
    assert values["creature_type"] == "Humanoid"


@pytest.mark.parametrize(
    "key,readers",
    [
        ("public", {"dana": True, "priya": True, "ines": True, "ade": True}),
        ("gm", {"dana": True, "priya": False, "ines": False, "ade": False}),
        ("private", {"dana": True, "priya": False, "ines": False, "ade": False}),
    ],
)
async def test_who_reads_a_converted_block(api, world, db, key, readers):
    pages = await _seed(db, world)
    await _run(db, MIG.run_upgrade)
    page = pages[key]
    for who, sees in readers.items():
        # Through the sheet route.
        r = await api(who, "GET", f"{_base(world)}/lore/{page.id}/sheet")
        assert r.status_code == 200, (who, r.text)
        body = r.json()
        assert ("ac" in body["values"]) is sees, who
        assert ("ac" in body["data"]) is sees, who
        # Through the page (the projection is rebuilt on this first read).
        r = await api(who, "GET", f"{_base(world)}/lore/{page.id}")
        assert r.status_code == 200, (who, r.text)
        stats = r.json()["entry"]["stats"]
        if sees:
            assert stats["kind"] == "sheet" and stats["values"]["ac"] == 21, who
            assert ("legacy" in stats) is (who == "dana"), who
        else:
            assert stats is None, who
        # And in the list.
        r = await api(
            who, "GET", f"{_base(world)}/lore?entry_type={page.entry_type.value}"
        )
        listed = next(e for e in r.json() if e["id"] == str(page.id))
        assert (listed["stats"] is not None) is sees, who


async def test_the_upgrade_runs_twice_without_doing_anything_twice(api, world, db):
    await _seed(db, world)
    first = await _run(db, MIG.run_upgrade)
    sheets = await db.scalar(select(func.count(CharacterSheet.id)))
    second = await _run(db, MIG.run_upgrade)
    assert first["converted"] == 8
    assert (
        second["converted"] == 0 and second["builtin"] == 0 and second["generated"] == 0
    )
    assert await db.scalar(select(func.count(CharacterSheet.id))) == sheets


async def test_the_downgrade_removes_only_what_it_made(api, world, db):
    pages = await _seed(db, world)
    await _run(db, MIG.run_upgrade)
    # A sheet made on the server after the upgrade (PR 3's): not the migration's.
    other = await _page(db, world, "Made Later")
    r = await api("dana", "POST", f"{_base(world)}/lore/{other.id}/sheet", json={})
    assert r.status_code == 201, r.text
    # Odile is read (projection rebuilt) and edited through the old editor.
    r = await api(
        "dana",
        "PATCH",
        f"{_base(world)}/lore/{pages['public'].id}",
        json={
            "stats": {
                "values": {**PF2E_VALUES, "armor_class": 22},
                "visibility": "public",
            }
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["stats"]["kind"] == "sheet"

    await _run(db, MIG.run_downgrade)

    assert await _sheet(db, other) is not None
    for key in ("public", "gm", "dnd5e", "pack", "gone"):
        assert await _sheet(db, pages[key]) is None, key
    assert not await db.scalar(
        select(func.count(SheetDefinition.id)).where(
            SheetDefinition.source == "generated"
        )
    )
    await db.refresh(pages["public"])
    restored = pages["public"].stats
    assert restored["values"] == {**PF2E_VALUES, "armor_class": 22}
    assert restored["visibility"] == "public" and restored["system"] == "pf2e"
    await db.refresh(pages["gm"])
    assert pages["gm"].stats == envelope("pf2e", PF2E_VALUES, "gm")  # never rebuilt


# ── The projection, rebuilt ──────────────────────────────────────────────────


async def test_the_projection_is_rebuilt_on_first_read(api, world, db):
    pages = await _seed(db, world)
    await _run(db, MIG.run_upgrade)
    page = pages["public"]
    await db.refresh(page)
    assert page.stats["schema_version"] == 1  # still the envelope
    r = await api("priya", "GET", f"{_base(world)}/lore?entry_type=npc")
    assert r.status_code == 200
    await db.refresh(page)
    sheet = await _sheet(db, page)
    assert page.stats["kind"] == "sheet" and page.stats["sheet_id"] == str(sheet.id)
    assert page.stats["legacy"]["values"]["armor_class"] == 21


async def test_an_envelope_that_arrives_later_converts_on_first_read(api, world, db):
    """A campaign import can bring an old envelope after the upgrade."""
    await _pf2e(db, world)
    late = await _page(
        db, world, "Late Lurker", stats=envelope("pf2e", PF2E_VALUES, "gm")
    )
    r = await api("priya", "GET", f"{_base(world)}/lore/{late.id}")
    assert r.status_code == 200 and r.json()["entry"]["stats"] is None
    sheet = await _sheet(db, late)
    assert sheet.source_ref["legacy"] == envelope("pf2e", PF2E_VALUES, "gm")
    r = await api("dana", "GET", f"{_base(world)}/lore/{late.id}")
    assert r.json()["entry"]["stats"]["values"]["ac"] == 21
    # A page type with no creature sheet keeps its envelope as it is.
    town = await _page(
        db,
        world,
        "Amberwake",
        LoreType.settlement,
        stats=envelope("pf2e", {"armor_class": 1}, "public"),
    )
    r = await api("priya", "GET", f"{_base(world)}/lore/{town.id}")
    assert r.json()["entry"]["stats"] == envelope("pf2e", {"armor_class": 1}, "public")
    assert await _sheet(db, town) is None


async def test_the_cli_pass_dry_runs_then_converts_and_rebuilds(api, world, db, capsys):
    pages = await _seed(db, world)
    await _run(db, MIG.run_upgrade)
    # An envelope that arrives after the upgrade (a campaign import).
    late = await _page(
        db, world, "Late Lurker", stats=envelope("pf2e", PF2E_VALUES, "gm")
    )

    @asynccontextmanager
    async def same():
        yield db

    dry = await cli.run(
        session_factory=same, dry_run=True, campaign_id=world.campaign.id
    )
    assert dry["to_convert"] == 1 and dry["to_rebuild"] == 8
    assert dry["converted"] == dry["rebuilt"] == 0
    assert await _sheet(db, late) is None
    assert "Would convert 1 stat block(s) and rebuild 8 projection(s)." == cli._report(
        dry
    )

    done = await cli.run(session_factory=same)
    assert done["converted"] == 1 and done["rebuilt"] == 8
    assert (await _sheet(db, late)).source_ref["legacy"]["values"] == PF2E_VALUES
    for key in ("public", "gm", "pack", "gone"):
        await db.refresh(pages[key])
        assert pages[key].stats["kind"] == "sheet", key
    again = await cli.run(session_factory=same)
    assert again["to_convert"] == again["to_rebuild"] == 0


async def test_fifty_blocks_rebuild_in_well_under_a_second_each(api, world, db):
    await _pf2e(db, world)
    for i in range(50):
        await _page(
            db,
            world,
            f"Bandit {i}",
            stats=envelope("pf2e", PF2E_VALUES, "public" if i % 2 else "gm"),
        )
    started = time.perf_counter()
    counts = await _run(db, MIG.run_upgrade)
    converted_ms = (time.perf_counter() - started) * 1000
    started = time.perf_counter()
    found = await sheet_service.rebuild_projections(db, campaign_id=world.campaign.id)
    rebuilt_ms = (time.perf_counter() - started) * 1000
    started = time.perf_counter()
    idle = await sheet_service.rebuild_projections(db, campaign_id=world.campaign.id)
    idle_ms = (time.perf_counter() - started) * 1000
    print(
        f"\n[timing] convert 50: {converted_ms:.0f} ms; rebuild 50: {rebuilt_ms:.0f} ms "
        f"({rebuilt_ms / 50:.1f} ms each); nothing to do: {idle_ms:.1f} ms"
    )
    assert counts["converted"] == 50 and found["rebuilt"] == 50
    assert idle["to_rebuild"] == 0
    assert rebuilt_ms < 20_000


# ── The compat shim (until PR 13) ────────────────────────────────────────────


async def test_the_old_editor_writes_the_pages_sheet(api, world, db):
    await _pf2e(db, world)
    page = await _page(db, world, "Kettle Warden")
    url = f"{_base(world)}/lore/{page.id}"
    r = await api(
        "dana",
        "PATCH",
        url,
        json={"stats": {"values": PF2E_VALUES, "visibility": "gm"}},
    )
    assert r.status_code == 200, r.text
    stats = r.json()["stats"]
    assert stats["kind"] == "sheet" and stats["values"]["ac"] == 21
    assert stats["legacy"] == envelope("pf2e", PF2E_VALUES, "gm") | {
        "values": {**PF2E_VALUES, "speed": 25}
    }
    sheet = await _sheet(db, page)
    assert sheet.data["hp.max"] == 58 and sheet.source_ref == {}
    assert (await api("priya", "GET", url)).json()["entry"]["stats"] is None

    # A changed value, a cleared one, and the block shown to the table.
    values = {k: v for k, v in PF2E_VALUES.items() if k != "size"} | {"armor_class": 23}
    r = await api(
        "dana", "PATCH", url, json={"stats": {"values": values, "visibility": "public"}}
    )
    assert r.status_code == 200, r.text
    sheet = await _sheet(db, page)
    assert sheet.data["ac"] == 23 and "size" not in sheet.data
    assert sheet.field_visibility["*"] == {"kind": "table"}
    assert sheet.version == 2
    seen = (await api("priya", "GET", url)).json()["entry"]["stats"]
    assert seen["values"]["ac"] == 23 and "legacy" not in seen

    # A value that doesn't fit is the old editor's 400, and nothing changes.
    r = await api(
        "dana", "PATCH", url, json={"stats": {"values": {"armor_class": "high"}}}
    )
    assert r.status_code == 400
    r = await api("dana", "PATCH", url, json={"stats": {"values": {"armor_class": 99}}})
    assert r.status_code == 400 and "at most 70" in r.json()["detail"]
    assert (await _sheet(db, page)).data["ac"] == 23

    # A player can't write it at all.
    r = await api("priya", "PATCH", url, json={"stats": {"values": {"armor_class": 1}}})
    assert r.status_code == 403


async def test_the_old_editor_makes_a_block_on_a_new_page(api, world, db):
    await _pf2e(db, world)
    r = await api(
        "dana",
        "POST",
        f"{_base(world)}/lore",
        json={
            "entry_type": "creature",
            "title": "Reef Eel",
            "body": "",
            "stats": {"values": {"hit_points": 30}},
        },
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["stats"]["values"]["hp.max"] == 30
    assert body["sheet"]["entity_kind"] == "creature"


async def test_deleting_the_old_block_deletes_a_sheet_only_it_could_see(api, world, db):
    await _pf2e(db, world)
    page = await _page(db, world, "Gull")
    url = f"{_base(world)}/lore/{page.id}"
    r = await api("dana", "PATCH", url, json={"stats": {"values": {"armor_class": 14}}})
    assert r.status_code == 200
    sheet = await _sheet(db, page)
    # More on the sheet than the old editor shows: refused.
    r = await api(
        "dana",
        "PATCH",
        f"{_base(world)}/sheets/{sheet.id}",
        json={"expected_version": sheet.version, "data": {"senses": ["darkvision"]}},
    )
    assert r.status_code == 200, r.text
    r = await api("dana", "PATCH", url, json={"stats": None})
    assert r.status_code == 409
    assert await _sheet(db, page) is not None
    # Only the old editor's fields: the block, and its sheet, go.
    sheet = await _sheet(db, page)
    r = await api(
        "dana",
        "PATCH",
        f"{_base(world)}/sheets/{sheet.id}",
        json={"expected_version": sheet.version, "data": {"senses": None}},
    )
    assert r.status_code == 200, r.text
    r = await api("dana", "PATCH", url, json={"stats": None})
    assert r.status_code == 200, r.text
    assert r.json()["stats"] is None and r.json()["sheet"] is None
    assert await _sheet(db, page) is None


async def test_a_pack_system_gets_its_generated_definition_on_first_use(api, world, db):
    await game_system_service.ensure_builtin_systems(db)
    starfall = await _starfall(db)
    world.campaign.game_system_id = starfall.id
    await db.flush()
    page = await _page(db, world, "Void Skiff", LoreType.creature)
    r = await api(
        "dana",
        "PATCH",
        f"{_base(world)}/lore/{page.id}",
        json={"stats": {"values": {"Hull Points": 12, "class": "B"}}},
    )
    assert r.status_code == 200, r.text
    assert r.json()["stats"]["legacy"]["values"] == {"Hull Points": 12, "class": "B"}
    ref = await sheet_definitions_service.active_definition(db, starfall.id, "creature")
    assert ref.source == "generated" and ref.system_id == starfall.id


# ── The importer's check ─────────────────────────────────────────────────────


async def test_the_importer_checks_a_creature_against_the_creature_definition(db):
    from app.reference.adapters.base import NormalizedRecord
    from app.reference.import_service import _creature_fields, _validate_stats

    await game_system_service.ensure_builtin_systems(db)
    pf2e = await db.get(GameSystem, game_system_service.PF2E_SYSTEM_ID)
    generic = await db.get(GameSystem, game_system_service.GENERIC_SYSTEM_ID)
    creature = await _creature_fields(db, pf2e)
    assert creature is not None and await _creature_fields(db, generic) is None

    def rec(values):
        return NormalizedRecord(
            kind="creature",
            name="Eel",
            slug="eel",
            level=None,
            stats={"values": values},
        )

    ok, warning = _validate_stats(
        rec({"armor_class": 18, "speed": "30 feet"}),
        kind="creature",
        system=pf2e,
        creature=creature,
    )
    assert warning is None and ok["values"] == {"armor_class": 18, "speed": "30 feet"}
    _, warning = _validate_stats(
        rec({"armor_class": 99}), kind="creature", system=pf2e, creature=creature
    )
    assert "AC" in warning and "kept as data only" in warning
    _, warning = _validate_stats(
        rec({"armor_class": 18}), kind="spell", system=pf2e, creature=creature
    )
    assert "no fields for 'spell'" in warning
    _, warning = _validate_stats(
        rec({"wingspan": 4}), kind="creature", system=pf2e, creature=creature
    )
    assert "Unknown stat field 'wingspan'" in warning


# ── Drafts target the block (IS-432, route #20) ──────────────────────────────

_LLM_VALUES = {
    "level": 4,
    "ac": 21,
    "hp.max": 58,
    "perception": 11,
    "abilities.str.mod": 3,
    "strikes": [
        {"name": "Cutlass", "kind": "melee", "attack": 13, "damage": "1d8+6 slashing"}
    ],
}


def _llm(*responses):
    from app.providers.llm import LLMConfig

    cfg = LLMConfig(
        endpoint_url="http://fake",
        api_key="",
        model="",
        context_tokens=128_000,
        provider="",
    )
    mock = AsyncMock(side_effect=[json.dumps(r) for r in responses])
    return mock, (
        patch(
            "app.services.settings_service.get_llm_config",
            new=AsyncMock(return_value=cfg),
        ),
        patch("app.services.audio_service.generate_structured_text", new=mock),
    )


async def test_route_20_drafts_a_block_and_approval_writes_the_sheet(api, world, db):
    from app.tasks.reminder_tasks import run_lore_entry_draft_generation

    await _pf2e(db, world)
    page = await _page(db, world, "Odile Marsh", body="A smuggler.")
    url = f"{_base(world)}/lore/{page.id}/sheet/draft"
    assert (await api("priya", "POST", url, json={})).status_code == 403
    with patch("app.services.draft_service._enqueue_llm_task"):
        r = await api(
            "dana",
            "POST",
            url,
            json={"mode": "generate_statblock", "note": "level 4 smuggler"},
        )
    assert r.status_code == 201, r.text
    assert (
        r.json()["mode"] == "generate_statblock"
        and r.json()["last_directive"] == "level 4 smuggler"
    )
    draft_id = uuid.UUID(r.json()["id"])

    mock, (cfg, gen) = _llm({"values": {"ac": "high"}}, {"values": _LLM_VALUES})
    with cfg, gen:
        await run_lore_entry_draft_generation(db, draft_id)
    draft = await db.get(LoreEntryDraft, draft_id)
    await db.refresh(draft)
    assert draft.status == LoreDraftStatus.ready, draft.last_error
    assert mock.await_count == 2  # one retry with the problems as guidance
    prompt = mock.await_args_list[0].args[0]
    assert "strikes — Strikes: a JSON array of objects" in prompt
    assert "abilities.str.mod" in prompt
    assert draft.current_stats["kind"] == "sheet_draft"
    assert draft.current_stats["values"]["strikes"][0]["attack"] == 13
    assert draft.current_body == "A smuggler."

    r = await api(
        "dana", "POST", f"{_base(world)}/lore/{page.id}/drafts/{draft_id}/approve"
    )
    assert r.status_code == 200, r.text
    sheet = await _sheet(db, page)
    assert sheet.data["ac"] == 21 and sheet.data["strikes"][0]["name"] == "Cutlass"
    assert sheet.field_visibility == {"*": {"kind": "gm"}}
    await db.refresh(page)
    assert page.stats["kind"] == "sheet" and page.body == "A smuggler."
    assert (await api("priya", "GET", f"{_base(world)}/lore/{page.id}")).json()[
        "entry"
    ]["stats"] is None


async def test_an_approved_draft_saves_over_an_existing_sheet(api, world, db):
    from app.services import draft_service
    from app.tasks.reminder_tasks import run_lore_entry_draft_generation

    pages = await _seed(db, world)
    await _run(db, MIG.run_upgrade)
    page = pages["public"]
    with patch("app.services.draft_service._enqueue_llm_task"):
        r = await api(
            "dana", "POST", f"{_base(world)}/lore/{page.id}/sheet/draft", json={}
        )
    draft_id = uuid.UUID(r.json()["id"])
    _, (cfg, gen) = _llm({"values": {"ac": 24}})
    with cfg, gen:
        await run_lore_entry_draft_generation(db, draft_id)
    draft = await db.get(LoreEntryDraft, draft_id)
    await db.refresh(draft)
    await draft_service.approve_draft(db, draft, editor_id=world.id("dana"))
    sheet = await _sheet(db, page)
    assert sheet.data["ac"] == 24 and sheet.data["hp.max"] == 58  # the rest kept
    assert sheet.field_visibility["*"] == {"kind": "table"}  # its audiences kept
    assert sheet.version == 2


async def test_route_20_refuses_a_page_or_a_game_with_nothing_to_draft(api, world, db):
    town = await _page(db, world, "Amberwake", LoreType.settlement)
    npc = await _page(db, world, "Nobody")
    r = await api("dana", "POST", f"{_base(world)}/lore/{npc.id}/sheet/draft", json={})
    assert (
        r.status_code == 422
    )  # no linked system: the generic sheet has no draft fields
    assert r.json() == {"detail": "This campaign's game has no stat block to draft."}
    await _pf2e(db, world)
    r = await api("dana", "POST", f"{_base(world)}/lore/{town.id}/sheet/draft", json={})
    assert r.status_code == 422
    r = await api(
        "dana", "POST", f"{_base(world)}/lore/{uuid.uuid4()}/sheet/draft", json={}
    )
    assert r.status_code == 404
