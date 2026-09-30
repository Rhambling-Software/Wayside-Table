"""The hot half, rests, and hero points at the start of a session (lane 11
PR 11, #737; D209; contract §3.8 routes #7, #8 and #14, and the session hook).

On the built-in Pathfinder 2e and D&D 5e definitions, in the discussions
tests' Amberwake (see :mod:`tests.discussions.world`): Priya plays Ossian
Vale, Marcus plays Wren Halloway; Dana is a GM.
"""

from __future__ import annotations

import copy
import uuid

from sqlalchemy import func, select

from app.models.content_pack import ContentPack
from app.models.lore_entry import LoreEntry, LoreType
from app.models.reference_entry import ReferenceEntry
from app.models.sheet import CharacterSheet, CharacterSheetVersion
from app.services import game_system_service, session_service, sheet_definitions_service
from app.services import sheet_rest
from app.sheets.validator import validate
from tests.sheets.test_sheets_server import TEST_CHARACTER

# ── The world ────────────────────────────────────────────────────────────────


async def _system(db, world, key: str) -> uuid.UUID:
    await sheet_definitions_service.ensure_builtin(db)
    system_id = game_system_service.BUILTIN_SYSTEMS[key]["id"]
    world.campaign.game_system_id = system_id
    await db.flush()
    return system_id


def _base(world) -> str:
    return f"/api/campaigns/{world.campaign.id}"


async def _page(db, world, character: str) -> LoreEntry:
    page = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=LoreType.player_character,
        title=character,
        body="",
    )
    db.add(page)
    await db.flush()
    world.characters[character].lore_entry_id = page.id
    await db.flush()
    return page


async def _sheet(api, who, page, **body) -> dict:
    r = await api(who, "POST", f"{_base(api.world)}/lore/{page.id}/sheet", json=body)
    assert r.status_code == 201, r.text
    return r.json()


async def _set_hot(db, sheet: dict, resources: dict) -> None:
    row = await db.get(CharacterSheet, uuid.UUID(sheet["id"]))
    row.resources = resources
    await db.flush()


async def _versions(db, sheet: dict) -> int:
    return await db.scalar(
        select(func.count())
        .select_from(CharacterSheetVersion)
        .where(CharacterSheetVersion.sheet_id == uuid.UUID(sheet["id"]))
    )


async def _rest(api, who, sheet, rest, **body):
    return await api(
        who,
        "POST",
        f"{_base(api.world)}/sheets/{sheet['id']}/rest",
        json={"rest": rest, **body},
    )


async def _read(api, who, sheet):
    r = await api(who, "GET", f"{_base(api.world)}/lore/{sheet['lore_entry_id']}/sheet")
    assert r.status_code == 200, r.text
    return r.json()


WREN = {
    "name": "Wren Halloway",
    "level": 6,
    "ancestry": "Human",
    "ancestry.hp": 8,
    "class": "Druid",
    "class.hp": 8,
    "abilities.con.mod": 1,
    "abilities.wis.mod": 4,
    "spellcasting.tradition": "primal",
    "spellcasting.type": "prepared",
    "spellcasting.attribute": "wis",
    "spellcasting.rank": 1,
    "slots.1.count": 3,
    "slots.3.count": 2,
    "focus.max_points": 2,
}
WREN_SPELLS = [
    {"field": "spells", "name": "Lightning Bolt", "kind": "spell",
     "fields": {"rank": 3, "prepared": True, "expended": True}},
    {"field": "spells", "name": "Heal", "kind": "spell",
     "fields": {"rank": 3, "prepared": True}},
    {"field": "spells", "name": "Runic Weapon", "kind": "spell",
     "fields": {"rank": 1, "prepared": True, "expended": True}},
]  # fmt: skip
OSSIAN = {
    "name": "Ossian Vale",
    "level": 6,
    "ancestry.hp": 8,
    "class.hp": 8,
    "abilities.con.mod": 2,
}


async def _wren(api, db, world) -> dict:
    await _system(db, world, "pf2e")
    page = await _page(db, world, "Wren Halloway")
    return await _sheet(api, "marcus", page, data=WREN, entries=WREN_SPELLS)


async def _ossian(api, db, world) -> dict:
    await _system(db, world, "pf2e")
    page = await _page(db, world, "Ossian Vale")
    return await _sheet(api, "priya", page, data=OSSIAN)


# ── The vocabulary ───────────────────────────────────────────────────────────


def test_the_builtin_rests_use_the_vocabulary():
    for key in ("pf2e", "dnd5e"):
        document = sheet_definitions_service.builtin_files()
        found = [
            f for f in document if f.system_key == key and f.entity_kind == "character"
        ]
        assert found and validate(found[0].definition).ok


def _with_rest(ops: list) -> dict:
    document = copy.deepcopy(TEST_CHARACTER)
    document["fields"]["uses"] = {
        "type": "rows",
        "label": "Uses",
        "row": {"name": {"type": "str"}, "spent": {"type": "int", "default": 0}},
    }
    document["rests"] = {"long": {"label": "Long", "ops": ops}}
    return document


def test_a_rest_op_that_does_not_fit_is_refused():
    ok = validate(
        _with_rest(
            [
                {"op": "restore", "path": "hp"},
                {"op": "set", "path": "hp.temp", "value": 0},
                {"op": "set", "path": "dying", "value": "0"},
                {
                    "op": "rows",
                    "path": "uses",
                    "column": "spent",
                    "value": 0,
                    "where": "row.spent > 0",
                },
                {"op": "condition", "slug": "drained", "add": -1},
            ]  # fmt: skip
        )
    )
    assert ok.ok, ok.to_dict()
    bad = [
        {"op": "refill", "path": "hp"},  # not an op
        {"op": "set", "path": "hp"},  # no value
        {"op": "restore", "path": "level"},  # not a resource
        {"op": "rows", "path": "uses", "column": "spnt", "value": 0},
        {"op": "restore", "path": "hp", "value": "@nope + 1"},
        {"op": "condition", "slug": "drained"},  # add or remove
    ]
    for op in bad:
        report = validate(_with_rest([op]))
        assert not report.ok, op


# ── PF2e: daily preparations, Refocus (IS-412, IS-460) ──────────────────────


async def test_daily_preparations_restore_hp_slots_focus_and_ease_conditions(
    api, world, db
):
    sheet = await _wren(api, db, world)
    assert sheet["values"]["hp.max"] == 62
    await _set_hot(
        db,
        sheet,
        {
            "hp": {"current": 30, "temp": 4},
            "slots.3.left": {"current": 0},
            "slots.1.left": {"current": 1},
            "focus": {"current": 0},
            "hero": {"current": 2},
            "conditions": {
                "drained": {"value": 2},
                "doomed": {"value": 1},
                "fatigued": {"value": None},
                "frightened": {"value": 1},
            },
        },
    )

    # The dialog: what each rest would give back, before it is taken.
    r = await api("marcus", "GET", f"{_base(world)}/sheets/{sheet['id']}/rests")
    assert r.status_code == 200, r.text
    rests = {x["rest"]: x for x in r.json()}
    assert set(rests) == {"daily", "refocus"}  # never the session start's
    daily = rests["daily"]
    assert (daily["label"], daily["hint"], daily["available"]) == (
        "Daily preparations",
        "after 8 hours of rest",
        True,
    )
    lines = {line["path"]: line for line in daily["changes"]}
    assert lines["hp"] == {
        "path": "hp",
        "label": "Hit Points",
        "before": 30,
        "after": 36,
        "max": 50,  # drained 2 takes 2 × level off the max
        "note": "Con 1 × level 6",
    }
    assert (lines["slots.*.left"]["label"], lines["slots.*.left"]["before"]) == (
        "Spell slots",
        1,
    )
    assert lines["slots.*.left"]["after"] == 5
    assert lines["spells"]["before"] == "2 expended"
    assert lines["hero"]["unchanged"] is True
    assert lines["hero"]["note"] == "1 comes back at the start of each session"

    # A preview changes nothing.
    r = await _rest(api, "marcus", sheet, "daily", preview=True)
    assert r.status_code == 200, r.text
    assert r.json()["resources_rev"] == 0

    r = await _rest(api, "marcus", sheet, "daily")
    assert r.status_code == 200, r.text
    body = r.json()
    res = body["resources"]
    assert res["hp"] == {"current": 36, "temp": 4}
    assert res["slots.3.left"] == {"current": 2}
    assert res["slots.1.left"] == {"current": 3}
    assert res["focus"] == {"current": 2}
    assert res["hero"] == {"current": 2}  # hero points come at session start
    assert res["conditions"] == {"drained": {"value": 1}, "frightened": {"value": 1}}
    assert body["resources_rev"] == 1
    assert all(v == {"expended": False} for v in body["rows"]["spells"].values())
    # A rest is the hot half: no version.
    after = await _read(api, "marcus", sheet)
    assert after["version"] == sheet["version"]
    assert await _versions(db, sheet) == 1
    assert not any(e["fields"].get("expended") for e in after["entries"])


async def test_refocus_gives_one_focus_point_and_is_off_without_a_pool(api, world, db):
    sheet = await _wren(api, db, world)
    await _set_hot(db, sheet, {"focus": {"current": 0}})
    r = await _rest(api, "marcus", sheet, "refocus")
    assert r.status_code == 200, r.text
    assert r.json()["resources"]["focus"] == {"current": 1}
    r = await _rest(api, "marcus", sheet, "refocus")
    assert r.json()["resources"]["focus"] == {"current": 2}
    r = await _rest(api, "marcus", sheet, "refocus")
    assert r.json()["resources"]["focus"] == {"current": 2}  # never past the pool

    ossian = await _ossian(api, db, world)
    r = await api("priya", "GET", f"{_base(world)}/sheets/{ossian['id']}/rests")
    refocus = next(x for x in r.json() if x["rest"] == "refocus")
    assert (refocus["available"], refocus["why"]) == (
        False,
        "Ossian has no focus points",
    )
    r = await _rest(api, "priya", ossian, "refocus")
    assert r.status_code == 422
    assert r.json()["detail"] == "Ossian has no focus points"
    r = await _rest(api, "priya", ossian, "session")
    assert r.status_code == 422
    r = await _rest(api, "priya", ossian, "nap")
    assert r.status_code == 422


# ── 5e: short rest spends Hit Point Dice; long rest gives them all back ─────


async def _tam(api, db, world, resources: dict, data: dict | None = None) -> dict:
    system_id = await _system(db, world, "dnd5e")
    pack = ContentPack(
        scope="instance",
        system_id=system_id,
        key=f"srd-{uuid.uuid4().hex[:6]}",
        name="SRD 5.2.1",
        format="questboard",
        status="active",
        licence={"id": "cc-by-4.0", "notice": "SRD 5.2.1, CC BY 4.0."},
    )
    db.add(pack)
    await db.flush()
    fighter = ReferenceEntry(
        pack_id=pack.id,
        system_id=system_id,
        kind="class",
        slug="fighter",
        name="Fighter",
        fields={"hit_die": 10},
    )
    db.add(fighter)
    await db.flush()
    page = await _page(db, world, "Ossian Vale")
    sheet = await _sheet(
        api,
        "priya",
        page,
        data={
            "name": "Tam Ridley",
            "level": 3,
            "abilities.con.score": 14,
            "hp_levels": [
                {"level": 2, "method": "roll", "value": 8},
                {"level": 3, "method": "roll", "value": 7},
            ],
            "limited_uses": [
                {"name": "Second Wind", "max": 2, "spent": 1, "recharge": "short"},
                {"name": "Action Surge", "max": 1, "spent": 1, "recharge": "long"},
            ],
            **(data or {}),
        },
        entries=[{"field": "class", "ref": {"entry_id": str(fighter.id)}}],
    )
    if not data:
        assert sheet["values"]["hp.max"] == 31
    assert sheet["values"]["hit_dice.max"] == 3
    await _set_hot(db, sheet, resources)
    return sheet


async def test_a_short_rest_spends_hit_dice_on_what_the_table_rolled(api, world, db):
    sheet = await _tam(
        api, db, world, {"hp": {"current": 20}, "hit_dice": {"current": 2}}
    )
    r = await api("priya", "GET", f"{_base(world)}/sheets/{sheet['id']}/rests")
    short = next(x for x in r.json() if x["rest"] == "short")
    assert short["spend"] == {
        "path": "hit_dice",
        "label": "Hit Point Dice",
        "left": 2,
        "die": 10,
        "each": 2,
        "into": "hp",
    }
    # What the dice came to is the player's to say; the server rolls nothing.
    for spend, why in (
        ({"count": 1}, "spend.rolled"),
        ({"count": 1, "rolled": 11}, "spend.rolled"),  # 1d10
        ({"count": 1, "rolled": 0}, "spend.rolled"),
        ({"count": 3, "rolled": 12}, "spend.count"),  # only 2 left
    ):
        r = await _rest(api, "priya", sheet, "short", spend=spend)
        assert r.status_code == 422, (spend, r.text)
        assert r.json()["errors"][0]["path"] == why

    r = await _rest(
        api, "priya", sheet, "short", spend={"count": 1, "rolled": 6}, preview=True
    )
    assert r.status_code == 200, r.text
    lines = {x["path"]: x for x in r.json()["changes"]}
    assert (lines["hp"]["before"], lines["hp"]["after"], lines["hp"]["note"]) == (
        20,
        28,
        "6 rolled + 2",
    )
    assert r.json()["resources"]["hp"] == {"current": 20}  # a preview

    r = await _rest(api, "priya", sheet, "short", spend={"count": 1, "rolled": 6})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["resources"]["hp"] == {"current": 28}  # 6 + Con 2
    assert body["resources"]["hit_dice"] == {"current": 1}
    uses = {
        row["name"]: row["spent"]
        for row in (await _read(api, "priya", sheet))["data"]["limited_uses"]
    }
    assert uses == {"Second Wind": 0, "Action Surge": 1}  # only the short one
    assert body["rows"]["limited_uses"] == {"0": {"spent": 0}, "1": {"spent": 1}}
    assert await _versions(db, sheet) == 1

    # Never past the max; a rest with no dice spent still gives the rest back.
    r = await _rest(api, "priya", sheet, "short", spend={"count": 1, "rolled": 10})
    assert r.json()["resources"]["hp"] == {"current": 31}
    r = await _rest(api, "priya", sheet, "short")
    assert r.status_code == 200
    assert r.json()["resources"]["hit_dice"] == {"current": 0}


async def test_a_long_rest_restores_all_hp_and_all_hit_dice(api, world, db):
    sheet = await _tam(
        api,
        db,
        world,
        {
            "hp": {"current": 3, "temp": 5},
            "hit_dice": {"current": 0},
            "death_saves.successes": 2,
            "death_saves.failures": 1,
            "conditions": {"exhaustion": {"value": 2}},
        },
    )
    r = await _rest(api, "priya", sheet, "long")
    assert r.status_code == 200, r.text
    res = r.json()["resources"]
    assert res["hp"] == {"current": 31, "temp": 0}
    # SRD 5.2.1: all spent Hit Point Dice come back (not half, as in 2014).
    assert res["hit_dice"] == {"current": 3}
    assert res["death_saves.successes"] == 0
    assert res["death_saves.failures"] == 0
    assert res["conditions"] == {"exhaustion": {"value": 1}}  # one level fewer
    uses = {
        row["name"]: row["spent"]
        for row in (await _read(api, "priya", sheet))["data"]["limited_uses"]
    }
    assert uses == {"Second Wind": 0, "Action Surge": 0}


# ── Who may ─────────────────────────────────────────────────────────────────


async def test_the_player_rests_their_own_character_and_the_gm_any(api, world, db):
    sheet = await _ossian(api, db, world)
    assert (await _rest(api, "marcus", sheet, "daily")).status_code == 403
    assert (await _rest(api, "ade", sheet, "daily")).status_code == 403
    assert (await _rest(api, "kit", sheet, "daily")).status_code in (403, 404)
    r = await api("marcus", "GET", f"{_base(world)}/sheets/{sheet['id']}/rests")
    assert r.status_code == 403
    assert (await _rest(api, "priya", sheet, "daily")).status_code == 200
    assert (await _rest(api, "dana", sheet, "daily")).status_code == 200


# ── Cast, the expended toggle: hot columns of a row (IS-412) ────────────────


async def test_cast_spends_a_slot_and_marks_the_spell_with_no_version(api, world, db):
    sheet = await _wren(api, db, world)
    heal = next(e for e in sheet["entries"] if e["name"] == "Heal")
    url = f"{_base(world)}/sheets/{sheet['id']}/resources"
    r = await api(
        "marcus",
        "POST",
        url,
        json={
            "ops": [
                {
                    "path": "spells",
                    "row": heal["id"],
                    "column": "expended",
                    "op": "set",
                    "value": True,
                },
                {"path": "slots.3.left", "op": "add", "value": -1},
            ]
        },  # fmt: skip
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["rows"]["spells"][heal["id"]] == {"expended": True}
    assert body["resources"]["slots.3.left"] == {"current": 1}
    assert await _versions(db, sheet) == 1
    # The table's poll carries it.
    r = await api("dana", "GET", url, params={"since_rev": 0})
    assert r.json()["rows"]["spells"][heal["id"]]["expended"] is True

    # Only a column a rest resets is changed at the table.
    r = await api(
        "marcus",
        "POST",
        url,
        json={"ops": [{"path": "spells", "row": heal["id"], "column": "prepared", "op": "set", "value": False}]},
    )  # fmt: skip
    assert r.status_code == 422
    r = await api(
        "marcus",
        "POST",
        url,
        json={"ops": [{"path": "spells", "row": "nope", "column": "expended", "op": "set", "value": False}]},
    )  # fmt: skip
    assert r.status_code == 422
    r = await api(
        "priya",
        "POST",
        url,
        json={"ops": [{"path": "spells", "row": heal["id"], "column": "expended", "op": "reset"}]},
    )  # fmt: skip
    assert r.status_code == 403  # Priya doesn't play Wren


# ── Hero points at the start of a session (D209) ───────────────────────────


async def test_hero_points_refill_once_when_the_session_starts(api, world, db):
    sheet = await _ossian(api, db, world)
    wren = await _wren(api, db, world)
    await _set_hot(db, sheet, {"hero": {"current": 0}, "hp": {"current": 40}})
    await _set_hot(db, wren, {"hero": {"current": 3}})

    state = await session_service.start_by_recording(db, world.upcoming.id)
    assert state is not None
    hot = (await _read(api, "priya", sheet))["resources"]
    assert hot["hero"] == {"current": 1}
    assert hot["hp"] == {"current": 40}
    assert "_rests" not in hot  # bookkeeping is never sent
    assert (await _read(api, "marcus", wren))["resources"]["hero"] == {"current": 1}
    rev = (await _read(api, "priya", sheet))["resources_rev"]

    # Spent during the session; a second Start of the same session changes nothing.
    await api(
        "priya",
        "POST",
        f"{_base(world)}/sheets/{sheet['id']}/resources",
        json={"ops": [{"path": "hero", "op": "set", "value": 0}]},
    )
    await session_service.start_by_recording(db, world.upcoming.id)
    assert (
        await sheet_rest.session_started(db, world.campaign.id, world.upcoming.id) == 0
    )
    after = await _read(api, "priya", sheet)
    assert after["resources"]["hero"] == {"current": 0}
    assert after["resources_rev"] == rev + 1
    assert after["version"] == sheet["version"]

    # The next session gives it back.
    assert await sheet_rest.session_started(db, world.campaign.id, uuid.uuid4()) == 2
    assert (await _read(api, "priya", sheet))["resources"]["hero"] == {"current": 1}


async def test_a_session_start_skips_a_definition_with_no_session_rest(api, world, db):
    await _tam(api, db, world, {"hp": {"current": 5}})
    assert await sheet_rest.session_started(db, world.campaign.id, uuid.uuid4()) == 0
    sheet = await db.scalar(
        select(CharacterSheet).where(CharacterSheet.campaign_id == world.campaign.id)
    )
    assert sheet.resources["hp"] == {"current": 5}


# ── Add a condition from the loaded content (IS-413) ────────────────────────


async def test_a_condition_comes_from_the_loaded_content(api, world, db):
    sheet = await _ossian(api, db, world)
    system_id = game_system_service.BUILTIN_SYSTEMS["pf2e"]["id"]
    pack = ContentPack(
        scope="instance",
        system_id=system_id,
        key=f"conditions-{uuid.uuid4().hex[:6]}",
        name="Conditions",
        format="questboard",
        status="active",
        licence={"id": "orc", "notice": "ORC."},
    )
    db.add(pack)
    await db.flush()
    sickened = ReferenceEntry(
        pack_id=pack.id,
        system_id=system_id,
        kind="condition",
        slug="sickened",
        name="Sickened",
        summary="You feel ill.",
    )
    db.add(sickened)
    await db.flush()
    url = f"{_base(world)}/sheets/{sheet['id']}"
    r = await api("priya", "GET", f"{url}/picker", params={"kind": "condition"})
    assert r.status_code == 200, r.text
    assert r.json()["accepts"] == ["condition"]
    assert [x["name"] for x in r.json()["results"]] == ["Sickened"]
    r = await api(
        "priya",
        "POST",
        f"{url}/resources",
        json={
            "ops": [
                {
                    "path": "conditions.sickened",
                    "op": "set",
                    "value": {"value": 1, "ref": {"entry_id": str(sickened.id)}},
                }
            ]
        },
    )
    assert r.status_code == 200, r.text
    cond = r.json()["resources"]["conditions"]["sickened"]
    assert (cond["value"], cond["ref"]["name"]) == (1, "Sickened")
    # Every check shows the penalty (the definition's sickened modifier).
    assert r.json()["values"]["saves.fortitude.total"] == (
        sheet["values"]["saves.fortitude.total"] - 1
    )


async def test_each_hit_die_spent_gives_at_least_one_hit_point(api, world, db):
    # Con 6 is −2: two dice that came to 2 would be −2 HP; SRD 5.2.1 gives at
    # least 1 per die, so the typed total is floored at the number of dice.
    sheet = await _tam(
        api,
        db,
        world,
        {"hp": {"current": 5}, "hit_dice": {"current": 3}},
        data={"abilities.con.score": 6},
    )
    r = await _rest(api, "priya", sheet, "short", spend={"count": 2, "rolled": 2})
    assert r.status_code == 200, r.text
    assert r.json()["resources"]["hp"] == {"current": 7}
    assert r.json()["resources"]["hit_dice"] == {"current": 1}


# ── A field the GM locked is the GM's at the table too ──────────────────────


async def test_a_locked_pool_refuses_the_player_at_the_table(api, world, db):
    sheet = await _ossian(api, db, world)
    r = await api(
        "dana",
        "PATCH",
        f"{_base(world)}/sheets/{sheet['id']}",
        json={"expected_version": sheet["version"], "locks": {"hp": True}},
    )
    assert r.status_code == 200, r.text
    url = f"{_base(world)}/sheets/{sheet['id']}/resources"
    r = await api(
        "priya", "POST", url, json={"ops": [{"path": "hp", "op": "add", "value": -1}]}
    )
    assert r.status_code == 403
    assert r.json()["detail"] == "Hit Points is locked by the GM."
    # Hero points are not locked: still hers.
    r = await api(
        "priya", "POST", url, json={"ops": [{"path": "hero", "op": "set", "value": 1}]}
    )
    assert r.status_code == 200
    await _set_hot(db, sheet, {"hp": {"current": 10}})
    r = await _rest(api, "priya", sheet, "daily")
    assert r.status_code == 403
    r = await _rest(api, "priya", sheet, "daily", preview=True)
    assert r.status_code == 403
    # The GM is never stopped by a lock.
    r = await api(
        "dana", "POST", url, json={"ops": [{"path": "hp", "op": "add", "value": -1}]}
    )
    assert r.status_code == 200
    assert (await _rest(api, "dana", sheet, "daily")).status_code == 200
