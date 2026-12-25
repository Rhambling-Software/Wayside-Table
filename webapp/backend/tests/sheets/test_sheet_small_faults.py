"""Small faults in the sheets: imports, old stat blocks and the limits on what
a definition may cost (#1706, #1707)."""

from __future__ import annotations

import copy
import json
import logging
import time
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.models.lore_entry import LoreEntry, LoreType
from app.models.milestone import Milestone
from app.models.sheet import CharacterSheet, CharacterSheetVersion
from app.services import (
    sheet_archive,
    sheet_import,
    sheet_rest,
    sheet_service,
    sheet_values,
)
from app.sheets import evaluator, expr, legacy
from app.sheets.importers import pathbuilder
from app.sheets.validator import validate
from tests.sheets.test_pathbuilder_import import (
    BUILD,
    _build,
    _post,
    _sheet_row,
    _world,
)
from tests.sheets.test_sheets_creation import _system
from tests.sheets.test_sheets_levelup import (
    _apply,
    _award,
    _base,
    _ossian,
    _preview,
    _read,
    _step,
)

HUGE = 10**400


def _row(sheet, name):
    return next(r for r in sheet.entries if r["name"] == name)


# ── Importing a build again ──────────────────────────────────────────────────


async def test_importing_again_keeps_what_was_written_on_the_rows(api, world, db):
    page = await _world(db, world)
    first = (await _post(api, "priya", page, tail="?commit=1", code="484225")).json()
    sheet = await _sheet_row(db, page)
    items = [r for r in sheet.entries if r["field"] == "inventory"]
    gear = next(r for r in items if r["name"] == "Writing Set")["name"]
    weapon = next(r for r in items if "attack +" in (r["fields"].get("notes") or ""))
    entries = copy.deepcopy(sheet.entries)
    for row in entries:
        if row["name"] == gear:
            row["fields"].update(
                where="stowed", invested=False, notes="From Grandmother"
            )
    sheet.entries = entries
    await db.flush()

    doc = _build(level=9)
    doc["build"]["weapons"][0]["attack"] = 31
    r = await _post(
        api,
        "priya",
        page,
        doc,
        tail=f"?commit=1&expected_version={first['version']}",
        code="484225",
    )
    assert r.status_code == 200, r.text
    await db.refresh(sheet)
    fields = _row(sheet, gear)["fields"]
    assert fields["notes"] == "From Grandmother"
    assert fields["where"] == "stowed" and fields["invested"] is False
    # The importer's own notes are the new build's.
    assert "attack +31" in " ".join(
        r["fields"].get("notes") or "" for r in sheet.entries
    )
    assert _row(sheet, weapon["name"])["fields"]["notes"]


def test_rows_of_one_name_get_their_own_notes_back_in_order():
    def row(i, **fields):
        return {
            "id": str(i),
            "field": "inventory",
            "kind": "item",
            "name": "Dagger",
            "fields": fields,
        }

    stays = row(3, notes="By hand")
    rows = [row(1, notes="Mum's"), row(2, notes="attack +9; runes: Flaming"), stays]
    kept = sheet_import._written_on(rows, [stays])
    assert list(kept.values()) == [[{"notes": "Mum's"}, {}]]


@pytest.mark.parametrize(
    ("notes", "mine"),
    [
        ("Pathbuilder: +1 Rapier; attack +17; damage bonus +4", False),
        ("runes: Flaming, Frost; material: Cold Iron", False),
        ("attack +17; lent to Bram", True),
        ("Won from a dragon", True),
        ("attack +17\nlent to Bram", True),
    ],
)
def test_only_the_importers_own_notes_are_replaced(notes, mine):
    row = {"field": "inventory", "kind": "item", "name": "x", "fields": {}}
    row["fields"]["notes"] = notes
    [[kept]] = sheet_import._written_on([row], []).values()
    assert ("notes" in kept) is mine


# ── A file no reader expected ────────────────────────────────────────────────


@pytest.mark.parametrize("value", [float("inf"), float("nan"), HUGE, -HUGE, 1e300])
def test_a_number_past_any_sheet_is_not_a_number(value):
    assert pathbuilder._whole(value) is None
    assert pathbuilder._whole(8.0) == 8 and pathbuilder._whole(-3) == -3


@pytest.mark.parametrize("value", [7, True, "text", {"a": 1}])
def test_a_build_whose_inner_lists_are_not_lists_is_still_read(value):
    doc = copy.deepcopy(BUILD)
    doc["build"]["weapons"][0]["runes"] = value
    doc["build"]["spellCasters"] = [
        {
            "name": "Wizard",
            "magicTradition": "arcane",
            "spellcastingType": "prepared",
            "ability": "int",
            "proficiency": 2,
            "spells": value,
        }
    ]
    assert pathbuilder.from_json(doc, code=None).data["name"] == "Skell Eton"


async def test_a_reader_that_fails_is_a_422_and_the_log_has_no_text_of_the_file(
    api, world, db, monkeypatch, caplog
):
    page = await _world(db, world)

    def broken(*_a, **_kw):
        raise KeyError("Skell Eton's secret")

    monkeypatch.setattr(pathbuilder, "from_json", broken)
    with caplog.at_level(logging.WARNING, logger="app.services.sheet_import"):
        r = await _post(api, "priya", page)
    assert r.status_code == 422
    assert r.json()["detail"] == sheet_import.NOT_READ
    assert "KeyError" in caplog.text and "secret" not in caplog.text


def test_a_whole_number_no_float_can_hold_is_not_a_number():
    assert sheet_values._number(HUGE) is False
    assert legacy._number(HUGE) is None
    assert sheet_values._number(12) and legacy._number(12) == 12


# ── Export and import ────────────────────────────────────────────────────────


def test_which_build_a_sheet_came_from_travels_with_it():
    ref = {"kind": "pathbuilder", "id": 484225, "name": "Skell Eton", "extra": "no"}
    out = sheet_archive._source_ref_out(ref, {}, {})
    assert out == {"kind": "pathbuilder", "id": "484225", "name": "Skell Eton"}
    back, _page = sheet_archive._source_ref_in(json.loads(json.dumps(out)), "A sheet")
    assert back == out
    # A Foundry actor belongs to a world that stays behind.
    actor = {"kind": "foundry", "id": "abc", "name": "Skell"}
    assert "kind" not in sheet_archive._source_ref_out(actor, {}, {})
    assert "kind" not in sheet_archive._source_ref_in(actor, "A sheet")[0]
    # Nor does a name too long to be one.
    assert (
        "name" not in sheet_archive._source_ref_in({**out, "name": "x" * 201}, "A")[0]
    )


def test_a_row_stays_the_imports_own():
    row = {"id": "r1", "field": "inventory", "kind": "item", "name": "Rope"}
    said = {**row, "source": "pathbuilder"}
    assert sheet_archive._entry_in(said, "A sheet", set())["source"] == "pathbuilder"
    for other in ("foundry", 7, None):
        kept = sheet_archive._entry_in({**row, "source": other}, "A sheet", set())
        assert "source" not in kept


# ── An old stat block ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("value", "aside"),
    [
        ("25 feet", False),
        ("25 ft.", False),
        ("25", False),
        (25, False),
        ("25 feet, fly 60 feet", True),
        ("25 (20 in armor)", True),
    ],
)
def test_a_speed_with_more_to_say_is_kept_aside_too(value, aside):
    fields = {"speed": {"type": "quantity", "unit": "feet"}}
    data, unmapped = legacy.convert(fields, {"spd": "speed"}, {"spd": value})
    assert data == {"speed": 25}
    assert unmapped == ({"spd": value} if aside else {})


# ── What a definition may cost ───────────────────────────────────────────────


def _definition(fields, **extra):
    return {
        "sheet": {
            "id": "t",
            "system": "test",
            "entity_kind": "character",
            "version": 1,
            "name": "T",
        },
        "fields": fields,
        "reminders": [{"title": "Rule", "text": "A printed rule."}],
        "imports": {"generic": {}},
        **extra,
    }


def test_too_many_repeated_fields_are_counted_not_made(monkeypatch):
    from app.sheets import validator

    monkeypatch.setattr(
        validator, "_compile", lambda *a: pytest.fail("expanded before counting")
    )
    report = validate(
        _definition(
            {},
            repeat={
                "many": {
                    "keys": [f"k{i}" for i in range(1000)],
                    "fields": {f"f{i}": {"type": "int"} for i in range(500)},
                }
            },
        )
    )
    assert report.field_count == 500_000
    assert [e.code for e in report.errors] == ["limit"]


@pytest.mark.parametrize(
    "src",
    [
        "sum(@list[*], sum(@list[*], sum(@list[*], row.n)))",
        "any(@list[*], any(@list[*], any(@list[*], row.n > 5)))",
        'sum(@list[*], count(@list[*], join(@list[*].n, "") == "x"))',
    ],
)
def test_a_costly_expression_ends_soon(src):
    d = _definition(
        {
            "list": {"type": "rows", "row": {"n": {"type": "int"}}},
            "huge": {"type": "computed", "expr": src},
        }
    )
    began = time.perf_counter()
    out = evaluator.evaluate(d, {"data": {"list": [{"n": 1}] * 400}})
    assert time.perf_counter() - began < 20
    assert out["values"]["huge"] is None
    assert {"path": "huge", "code": "runtime"} in out["errors"]


def test_one_expression_has_the_same_limits():
    many = {"data": {"list": [{"n": 1}] * 400}}
    out = expr.evaluate_in_context("sum(@list[*], sum(@list[*], row.n))", many)
    assert out == 160_000
    costly = "sum(@list[*], sum(@list[*], sum(@list[*], row.n)))"
    assert expr.evaluate_in_context(costly, many) is None
    long = {"data": {"t": "x" * 15_000}}
    assert expr.evaluate_in_context("concat(@t, @t)", long) is None


def test_each_evaluation_has_its_own_allowance():
    d = _definition(
        {
            "list": {"type": "rows", "row": {"n": {"type": "int"}}},
            "total": {"type": "computed", "expr": "sum(@list[*], count(@list[*]))"},
        }
    )
    sheet = {"data": {"list": [{"n": 1}] * 300}}
    for _ in range(4):
        assert evaluator.evaluate(d, sheet)["values"]["total"] == 90_000


# ── A player's own level (D415) ──────────────────────────────────────────────


async def _priyas(api, world, db, **source_ref):
    """Ossian's sheet, made with *source_ref*: ``(row, as Priya reads it)``."""
    made, _ids = await _ossian(api, world, db)
    row = await db.get(CharacterSheet, uuid.UUID(made["id"]))
    row.source_ref = source_ref
    await db.flush()
    return row, await _read(api, "priya", world, made)


async def _patch(api, who, world, sheet, **body):
    return await api(
        who,
        "PATCH",
        f"{_base(world)}/sheets/{sheet['id']}",
        json={"expected_version": sheet["version"], **body},
    )


async def test_a_player_types_their_level_on_a_sheet_filled_in_by_hand(api, world, db):
    _row_, sheet = await _priyas(api, world, db)
    assert sheet["level_held"] is None
    r = await _patch(api, "priya", world, sheet, data={"level": 9})
    assert r.status_code == 200 and r.json()["data"]["level"] == 9


@pytest.mark.parametrize("made", ["kind", "creation", "converted_from"])
async def test_elsewhere_a_typed_level_is_the_gms(api, world, db, made):
    row, sheet = await _priyas(api, world, db, **{made: {"by": "x"}})
    assert sheet["level_held"] == "level"
    for body in ({"data": {"level": 9}}, {"data": {"level": None}}):
        r = await _patch(api, "priya", world, sheet, **body)
        assert r.status_code == 403
        assert r.json()["detail"] == sheet_service.LEVEL_HELD
    # The rest of the sheet is still theirs, with the level sent as it is.
    r = await _patch(api, "priya", world, sheet, data={"level": 6, "name": "Oss"})
    assert r.status_code == 200, r.text
    read = await _read(api, "dana", world, sheet)
    assert read["level_held"] is None
    r = await _patch(api, "dana", world, read, data={"level": 9})
    assert r.status_code == 200 and r.json()["data"]["level"] == 9


async def test_no_other_way_round_raises_a_held_level(api, world, db):
    row, sheet = await _priyas(api, world, db, kind="pathbuilder")
    lift = {"modifiers": [{"target": "level", "value": "3"}]}
    add = {"field": "inventory", "kind": "item", "name": "Crown", "overrides": lift}
    r = await _patch(api, "priya", world, sheet, entries={"add": [add]})
    assert r.status_code == 403, r.text
    assert r.json()["detail"] == sheet_service.LEVEL_HELD
    url = f"{_base(world)}/sheets/{sheet['id']}"
    r = await api("priya", "POST", f"{url}/entries", json=add)
    assert r.status_code in (403, 422), r.text
    # Nor one that waits for something to happen at the table, or that names
    # the level only by a pattern.
    for mod in (
        {"target": "level", "value": "3", "when": "hp.current < 5"},
        {"target": "*", "value": "3", "when": "false"},
    ):
        later = {**add, "overrides": {"modifiers": [mod]}}
        r = await _patch(api, "priya", world, sheet, entries={"add": [later]})
        assert r.status_code == 403, r.text
    # The GM's own on a row stays, and is not theirs to double.
    one = {"target": "level", "value": "1", "when": "false"}
    given = {**add, "overrides": {"modifiers": [one]}}
    r = await _patch(api, "dana", world, sheet, entries={"add": [given]})
    assert r.status_code == 200, r.text
    sheet = await _read(api, "priya", world, sheet)
    crown = next(e for e in sheet["entries"] if e["name"] == "Crown")
    for mods, status in (([one, one], 403), ([one], 200)):
        change = {"id": crown["id"], "overrides": {"modifiers": mods}}
        r = await _patch(api, "priya", world, sheet, entries={"update": [change]})
        assert r.status_code == status, r.text
    sheet = r.json()
    # A row with a modifier of something else is theirs to add.
    add = {"field": "inventory", "kind": "item", "name": "Rope"}
    add["overrides"] = {"modifiers": [{"target": "hp.max", "value": "1"}]}
    r = await _patch(api, "priya", world, sheet, entries={"add": [add]})
    assert r.status_code == 200, r.text
    sheet = r.json()
    mine = next(e for e in sheet["entries"] if e["name"] == "Rope")
    r = await _patch(
        api,
        "priya",
        world,
        sheet,
        entries={"update": [{"id": mine["id"], "overrides": lift}]},
    )
    assert r.status_code == 403, r.text

    # The GM takes a level away: putting back the version before is theirs.
    sheet = await _read(api, "dana", world, sheet)
    high = await db.scalar(
        select(CharacterSheetVersion)
        .where(CharacterSheetVersion.sheet_id == row.id)
        .order_by(CharacterSheetVersion.number.desc())
        .limit(1)
    )
    r = await _patch(api, "dana", world, sheet, data={"level": 4})
    assert r.status_code == 200, r.text
    low = await db.scalar(
        select(CharacterSheetVersion)
        .where(CharacterSheetVersion.sheet_id == row.id)
        .order_by(CharacterSheetVersion.number.desc())
        .limit(1)
    )

    async def put_back(who, version):
        now = await _read(api, "dana", world, sheet)
        return await api(
            who,
            "POST",
            f"{url}/versions/{version.id}/restore",
            json={"expected_version": now["version"]},
        )

    r = await put_back("priya", high)
    assert r.status_code == 403, r.text
    assert (await _read(api, "dana", world, sheet))["data"]["level"] == 4
    r = await put_back("dana", high)
    assert r.status_code == 200 and r.json()["data"]["level"] == 6
    # Down is allowed.
    r = await put_back("priya", low)
    assert r.status_code == 200 and r.json()["data"]["level"] == 4


# ── Levels and the campaign's history ────────────────────────────────────────


async def _reached(db, n):
    return (
        await db.scalars(
            select(Milestone).where(Milestone.title.endswith(f"reached level {n}"))
        )
    ).all()


async def _level_7(api, world, db):
    made, ids = await _ossian(api, world, db)
    await _award(db, world, 1000)
    sheet = await _read(api, "priya", world, made)
    choices = {
        "feat_skill": {"entry_id": ids["feat/cat-fall"]},
        "feat_general": {"entry_id": ids["feat/fleet"]},
        "skill_increase": "deception",
    }
    return await _apply(api, "priya", world, sheet, choices=choices), choices


async def _put_back(api, world, db, sheet):
    before = await db.scalar(
        select(CharacterSheetVersion).where(
            CharacterSheetVersion.sheet_id == uuid.UUID(sheet["id"]),
            CharacterSheetVersion.kind == "level_before",
        )
    )
    r = await api(
        "priya",
        "POST",
        f"{_base(world)}/sheets/{sheet['id']}/versions/{before.id}/restore",
        json={"expected_version": sheet["version"]},
    )
    assert r.status_code == 200, r.text
    return r.json()


async def test_a_level_put_back_leaves_the_history_and_comes_back_once(api, world, db):
    sheet, choices = await _level_7(api, world, db)
    assert len(await _reached(db, 7)) == 1
    back = await _put_back(api, world, db, sheet)
    assert await _reached(db, 7) == []
    await _apply(api, "priya", world, back, choices=choices)
    assert len(await _reached(db, 7)) == 1


async def test_a_history_entry_somebody_wrote_on_stays_and_is_used_again(
    api, world, db
):
    sheet, choices = await _level_7(api, world, db)
    [row] = await _reached(db, 7)
    row.description = "On the bridge at Amberwake."
    await db.flush()
    back = await _put_back(api, world, db, sheet)
    assert [r.id for r in await _reached(db, 7)] == [row.id]
    await _apply(api, "priya", world, back, choices=choices)
    assert len(await _reached(db, 7)) == 2


async def test_a_level_typed_down_and_reached_again_is_one_entry(api, world, db):
    sheet, choices = await _level_7(api, world, db)
    [row] = await _reached(db, 7)
    stored = await db.get(CharacterSheet, uuid.UUID(sheet["id"]))
    stored.data = {
        **stored.data,
        "level": 6,
        "xp.spent": 0,
        "skills.deception.rank": 2,
    }
    await db.flush()
    again = await _read(api, "dana", world, sheet)
    preview = await _preview(api, "dana", world, again, choices={})
    choices = {
        **{s["id"]: choices.get(s["id"]) for s in preview["steps"]},
        "feat_skill": {"name": "A skill feat typed by hand"},
        "feat_general": {"name": "A general feat typed by hand"},
        "skill_increase": "deception",
    }
    choices = {k: v for k, v in choices.items() if v}
    out = await _apply(api, "dana", world, again, choices=choices)
    assert out["milestone"]["id"] == str(row.id)
    assert len(await _reached(db, 7)) == 1


async def test_a_feat_step_takes_only_a_feat(api, world, db):
    made, ids = await _ossian(api, world, db)
    await _award(db, world, 1000)
    sheet = await _read(api, "priya", world, made)
    other = next(v for k, v in sorted(ids.items()) if not k.startswith("feat/"))
    preview = await _preview(
        api, "priya", world, sheet, choices={"feat_general": {"entry_id": other}}
    )
    step = _step(preview, "feat_general")
    assert step["done"] is False and step["blocking"] == "That isn't a feat."


# ── One that fails doesn't stop the others ───────────────────────────────────


async def test_a_sheet_that_fails_at_session_start_costs_nobody_else(
    api, world, db, monkeypatch
):
    made, _ids = await _ossian(api, world, db)
    good = await db.get(CharacterSheet, uuid.UUID(made["id"]))
    page = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=LoreType.player_character,
        title="Wren Halloway",
        body="",
    )
    db.add(page)
    await db.flush()
    r = await api("dana", "POST", f"{_base(world)}/lore/{page.id}/sheet", json={})
    assert r.status_code == 201, r.text
    bad_id = uuid.UUID(r.json()["id"])
    for sheet in (good, await db.get(CharacterSheet, bad_id)):
        sheet.resources = {**(sheet.resources or {}), "hero": {"current": 0}}
    await db.flush()
    real = sheet_rest.plan

    def plan(ctx, *a, **kw):
        if ctx.sheet.id == bad_id:
            raise RuntimeError("bad data")
        return real(ctx, *a, **kw)

    monkeypatch.setattr(sheet_rest, "plan", plan)
    done = await sheet_rest.session_started(db, world.campaign.id, uuid.uuid4())
    assert done == 1
    await db.refresh(good)
    assert good.resources["hero"] == {"current": 1}


async def _creature(api, db, world, title):
    page = LoreEntry(
        campaign_id=world.campaign.id, entry_type=LoreType.npc, title=title, body=""
    )
    db.add(page)
    await db.flush()
    r = await api("dana", "POST", f"{_base(world)}/lore/{page.id}/sheet", json={})
    assert r.status_code == 201, r.text
    page.stats = None
    await db.flush()
    return page


async def test_a_page_that_cannot_be_rebuilt_does_not_stop_the_others(
    api, world, db, monkeypatch
):
    ogre = await _creature(api, db, world, "Ogre")
    bad = await _creature(api, db, world, "Bad")
    troll = await _creature(api, db, world, "Troll")
    real = sheet_service.write_projection

    async def write(db_, ctx, *a, **kw):
        out = await real(db_, ctx, *a, **kw)
        if ctx.entry.title == "Bad":
            raise RuntimeError("bad data")
        return out

    monkeypatch.setattr(sheet_service, "write_projection", write)
    # What a page list does while it reads: the bad page is served as stored.
    assert await sheet_service.refresh_projections(db, [bad, ogre]) == 1
    assert bad.stats is None and ogre.stats["kind"] == "sheet"
    assert bad.title == "Bad"
    found = await sheet_service.rebuild_projections(db, campaign_id=world.campaign.id)
    assert (found["to_rebuild"], found["rebuilt"]) == (2, 1)
    await db.refresh(troll)
    assert troll.stats["kind"] == "sheet"


# ── Starting over ────────────────────────────────────────────────────────────


@pytest.mark.parametrize("why", ["history", "lock", "nothing"])
async def test_starting_over_keeps_a_sheet_with_history_or_a_lock(api, world, db, why):
    await _system(db, world, "pf2e")
    page = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=LoreType.player_character,
        title="Wren Halloway",
        body="",
    )
    db.add(page)
    await db.flush()
    world.characters["Wren Halloway"].lore_entry_id = page.id
    await db.flush()
    r = await api("marcus", "POST", f"{_base(world)}/lore/{page.id}/sheet", json={})
    sheet = r.json()
    if why == "history":
        for value in ("Druid", None):
            r = await _patch(api, "marcus", world, sheet, data={"class": value})
            assert r.status_code == 200, r.text
            sheet = r.json()
            # Saves in the same few minutes are one version: these are not.
            for version in await db.scalars(
                select(CharacterSheetVersion).where(
                    CharacterSheetVersion.sheet_id == uuid.UUID(sheet["id"])
                )
            ):
                version.created_at -= timedelta(days=1)
            await db.flush()
    if why == "lock":
        r = await _patch(api, "dana", world, sheet, locks={"level": True})
        assert r.status_code == 200, r.text
    r = await api(
        "marcus",
        "POST",
        f"{_base(world)}/sheets/creations",
        json={"lore_entry_id": str(page.id)},
    )
    assert r.status_code == (201 if why == "nothing" else 409), r.text
    kept = await db.scalar(
        select(CharacterSheet.id).where(CharacterSheet.id == uuid.UUID(sheet["id"]))
    )
    assert (kept is None) is (why == "nothing")
