"""The dnd5e character map (#1399, docs/design/foundry-dnd5e.md §5-§7): pure.

The Foundry side is ``tests/fixtures/foundry_dnd5e/wren3.json``, an invented
level-3 Ranger read off the "[test] 5e" world and stripped of every
description (see the NOTICE beside it).
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

from app.foundry.adapters import dnd5e_character as D

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "foundry_dnd5e"


def wren() -> dict:
    return json.loads((FIXTURE / "wren3.json").read_text())


#: Wren as a Wayside Table 5e sheet.
DATA = {
    "name": "[test] Wren Ashby",
    "level": 3,
    "abilities.str.score": 12,
    "abilities.dex.score": 16,
    "abilities.con.score": 14,
    "abilities.int.score": 10,
    "abilities.wis.score": 14,
    "abilities.cha.score": 8,
    "abilities.str.save_prof": True,
    "abilities.dex.save_prof": True,
    "skills.perception.prof": "proficient",
    "skills.stealth.prof": "proficient",
    "skills.survival.prof": "proficient",
    "size": "Medium",
    "speed.base": 30,
    "languages": ["Common", "Elvish"],
    "weapon_training": ["simple", "martial"],
    "armor_training": ["light", "medium", "shields"],
    "spellcasting.ability": "wis",
    "spellcasting.progression": "half",
    "heroic_inspiration": True,
    "hp_levels": [{"level": 2, "method": "roll", "value": 7}],
}
ROWS = [
    {"id": "c1", "field": "class", "name": "Ranger", "fields": {"subclass": "Hunter"}},
    {"id": "s1", "field": "species", "name": "Human", "fields": {}},
    {"id": "b1", "field": "background", "name": "Soldier", "fields": {}},
    {"id": "f1", "field": "feats", "name": "Alert", "fields": {"level": 1}},
    {
        "id": "i1",
        "field": "inventory",
        "name": "Longbow",
        "fields": {"qty": 1, "equipped": True},
        "compendium": {"pack": "dnd5e.equipment24", "id": "phbwepLongbow000"},
    },
    {
        "id": "p1",
        "field": "spells",
        "name": "Cure Wounds",
        "fields": {"prepared": True},
    },
    {"id": "p2", "field": "cantrips", "name": "Druidcraft", "fields": {}},
    {"id": "x1", "field": "features", "name": "Favored Enemy", "fields": {}},
]


# ── Reading an actor ─────────────────────────────────────────────────────────


def test_the_projection_reads_the_build_and_leaves_granted_features_out():
    p = D.project_build(wren())
    s = p["scalars"]
    assert s["level"] == 3 and s["name"] == "[test] Wren Ashby"
    assert s["abilities.dex.score"] == 16 and s["abilities.dex.save_prof"] is True
    assert s["abilities.wis.save_prof"] is False
    assert s["skills.stealth.prof"] == "proficient"
    assert s["skills.arcana.prof"] == "none"
    assert s["size"] == "Medium" and s["speed.base"] == 30
    assert s["languages"] == ["Common", "Elvish"]
    assert s["weapon_training"] == ["simple", "martial"]
    assert s["armor_training"] == ["light", "medium", "shields"]
    assert s["spellcasting.ability"] == "wis"
    assert s["spellcasting.progression"] == "half"
    lists = p["lists"]
    assert [r["name"] for r in lists["class"]] == ["Ranger"]
    assert lists["class"][0]["fields"] == {"subclass": "Hunter"}
    assert [r["name"] for r in lists["species"]] == ["Human"]
    assert [r["name"] for r in lists["background"]] == ["Soldier"]
    # Class features carry advancementOrigin: the class grants them.
    assert lists["feats"] == []
    names = {r["name"] for r in lists["inventory"]}
    assert {"Longbow", "Shortsword", "Studded Leather Armor"} <= names
    # Consumables are play state once sent; a feature's own Hunter's Mark is
    # left out, the one the sheet chose is not.
    assert {r["name"] for r in p["extras"]["consumables"]} == {
        "Arrows",
        "Potion of Healing",
    }
    assert [r["name"] for r in lists["spells"]].count("Hunter's Mark") == 1
    # The compendium id travels as the row's source, for the read-in's match.
    bow = next(r for r in lists["inventory"] if r["name"] == "Longbow")
    assert bow["source"] == "phbwepLongbow000"
    assert D.validate_projection(p) is p


def test_a_feat_a_background_granted_is_still_the_characters():
    actor = wren()
    actor["items"].append(
        {
            "_id": "ft1",
            "name": "Savage Attacker",
            "type": "feat",
            "system": {"type": {"value": "feat"}},
            "flags": {"dnd5e": {"advancementOrigin": "bg.adv"}},
        }
    )
    p = D.project_build(actor)
    assert [r["name"] for r in p["lists"]["feats"]] == ["Savage Attacker"]


def test_the_hash_ignores_play_state():
    a, b = wren(), wren()
    b["system"]["attributes"]["hp"]["value"] = 3
    for item in b["items"]:
        if item["type"] == "consumable":
            item["system"]["quantity"] = 0
    assert D.build_hash(D.project_build(a)) == D.build_hash(D.project_build(b))
    b["system"]["abilities"]["str"]["value"] = 13
    assert D.build_hash(D.project_build(a)) != D.build_hash(D.project_build(b))


def test_a_wrong_type_is_left_out_never_an_error():
    actor = wren()
    actor["system"]["abilities"]["str"]["value"] = "twelve"
    actor["system"]["skills"]["ste"]["value"] = None
    actor["items"].append("not an item")
    p = D.project_build(actor)
    assert "abilities.str.score" not in p["scalars"]
    assert "skills.stealth.prof" not in p["scalars"]


# ── Play state ───────────────────────────────────────────────────────────────


def test_play_state_reads_hp_slots_death_saves_conditions_and_counts():
    actor = wren()
    actor["system"]["attributes"]["hp"] = {"value": 20, "temp": 5, "max": 28}
    actor["system"]["attributes"]["death"] = {"success": 2, "failure": 7}
    actor["system"]["attributes"]["exhaustion"] = 2
    actor["system"]["attributes"]["inspiration"] = True
    actor["system"]["spells"] = {
        "spell1": {"value": 1, "max": 3},
        "spell2": {"value": 0, "max": 0},
        "pact": {"value": 1, "max": 0},
    }
    actor["statuses"] = ["prone", "dead", "concentrating"]
    play = D.play_state(actor)
    assert play["hp"] == {"current": 20, "temp": 5, "max": 28}
    # A level Foundry has no slots of is not reported.
    assert play["resources"] == {"spell_slots.1": 1}
    assert play["tracks"] == {"death_saves.successes": 2, "death_saves.failures": 3}
    assert play["conditions"] == {"exhaustion": 2, "prone": 1}
    assert play["inspiration"] is True
    assert play["qty"] == {"arrows": [20], "potion of healing": [1]}


# ── Sending ──────────────────────────────────────────────────────────────────


def test_the_payload_writes_build_values_and_the_class_with_its_hit_points():
    p = D.character_payload(link="L1", data=DATA, rows=ROWS, create=True)
    assert p["system"] == "dnd5e" and p["rules"] == "2024"
    doc = p["document"]
    assert doc["type"] == "character"
    assert doc["flags"] == {"quest-board": {"link": "L1"}}
    sys_ = doc["system"]
    assert sys_["abilities"]["dex"] == {"value": 16, "proficient": 1}
    assert sys_["abilities"]["wis"] == {"value": 14, "proficient": 0}
    assert sys_["skills"]["ste"] == {"value": 1}
    assert sys_["skills"]["arc"] == {"value": 0}
    assert sys_["traits"]["size"] == "med"
    assert sys_["traits"]["languages"] == {"value": ["common", "elvish"], "custom": ""}
    assert sys_["traits"]["weaponProf"] == {"value": ["sim", "mar"]}
    assert sys_["traits"]["armorProf"] == {"value": ["lgt", "med", "shl"]}
    assert sys_["attributes"] == {"spellcasting": "wis"}
    # Nothing of play state, and no coins, ever.
    flat = json.dumps(p)
    for word in ("currency", "hp.value", '"hp": {"value', "exhaustion", "death"):
        assert word not in flat
    cls = p["class"]
    assert cls["name"] == "Ranger" and cls["levels"] == 3 and cls["lookup"] is True
    assert cls["subclass"] == "Hunter"
    # Level 1 the maximum, level 2 its roll, level 3 no row: the average (D372).
    assert cls["hp"] == {"1": "max", "2": 7, "3": "avg"}
    assert p["report_notes"] == [{"kind": "hp_average", "levels": [3]}]
    # And said to Foundry, which keeps a roll it already has there (#1770).
    assert cls["hp_default"] == [3]
    items = {i["name"]: i for i in p["items"]}
    assert items["Human"]["type"] == "race" and items["Soldier"]["type"] == "background"
    assert items["Alert"] == {
        "row": "f1",
        "type": "feat",
        "name": "Alert",
        "compendium": None,
        "lookup": True,
    }
    assert items["Longbow"]["compendium"] == {
        "pack": "dnd5e.equipment24",
        "id": "phbwepLongbow000",
    }
    assert "lookup" not in items["Longbow"]
    assert items["Longbow"]["system"] == {
        "quantity": 1,
        "equipped": True,
        "attuned": False,
    }
    assert items["Cure Wounds"]["spell"] == {"method": "spell", "prepared": 1}
    assert items["Druidcraft"]["spell"] == {"method": "spell", "prepared": 1}
    # Features are the class's to grant: never sent as rows.
    assert "Favored Enemy" not in items
    assert p["keep"] == sorted(["c1", "s1", "b1", "f1", "i1", "p1", "p2"])
    assert p["play_init"] == {"full_hp": True, "full_slots": True, "inspiration": True}


def test_an_update_has_no_type_and_no_play_init():
    p = D.character_payload(link="L1", data=DATA, rows=ROWS, create=False)
    assert "type" not in p["document"] and "play_init" not in p


def test_a_warlocks_spells_are_pact_magic():
    data = {**DATA, "spellcasting.progression": "pact"}
    p = D.character_payload(link="L1", data=data, rows=ROWS, create=False)
    items = {i["name"]: i for i in p["items"]}
    assert items["Cure Wounds"]["spell"]["method"] == "pact"
    assert items["Druidcraft"]["spell"]["method"] == "spell"


def test_the_rules_edition_travels_and_anything_else_reads_as_2024():
    assert (
        D.character_payload(link="L", data=DATA, rows=ROWS, create=False, rules="2014")[
            "rules"
        ]
        == "2014"
    )
    assert (
        D.character_payload(link="L", data=DATA, rows=ROWS, create=False, rules="1981")[
            "rules"
        ]
        == "2024"
    )
    assert D.rules_of(None) == "2024"


def test_hit_points_by_level():
    value, average = D.hit_points_value(
        5,
        [
            {"level": 2, "method": "roll", "value": 9},
            {"level": 3, "method": "fixed", "value": 6},
            {"level": 4, "method": "roll", "value": 99},
        ],
    )
    # A fixed row is the average; a roll out of range is too, and only a level
    # with no row at all is noted.
    assert value == {"1": "max", "2": 9, "3": "avg", "4": "avg", "5": "avg"}
    assert average == [5]
    assert D.hit_points_value(1, None) == ({"1": "max"}, [])


def test_a_language_dnd5e_has_no_key_for_is_custom():
    data = {**DATA, "languages": ["Common", "Thieves' Cant", "Old Marrish"]}
    p = D.character_payload(link="L", data=data, rows=[], create=False)
    assert p["document"]["system"]["traits"]["languages"] == {
        "value": ["cant", "common"],
        "custom": "Old Marrish",
    }
    assert p["class"] is None and "report_notes" not in p


def test_a_second_class_or_species_is_skipped_not_sent():
    rows = ROWS + [
        {"id": "c2", "field": "class", "name": "Rogue", "fields": {}},
        {"id": "s2", "field": "species", "name": "Elf", "fields": {}},
    ]
    p = D.character_payload(link="L", data=DATA, rows=rows, create=False)
    assert p["class"]["name"] == "Ranger"
    assert set(p["skipped"]) == {"Rogue", "Elf"}
    assert "Elf" not in {i["name"] for i in p["items"]}


# ── The sheet beside Foundry ─────────────────────────────────────────────────


def test_a_sheet_that_matches_foundry_has_nothing_to_change():
    actor = wren()
    entries = (
        [
            {"field": "class", "name": "Ranger", "fields": {"subclass": "Hunter"}},
            {"field": "species", "name": "Human", "fields": {}},
            {"field": "background", "name": "Soldier", "fields": {}},
        ]
        + [
            {"field": "inventory", "name": n, "fields": {"qty": 1}}
            for n in (
                "Longbow",
                "Shortsword",
                "Studded Leather Armor",
                "Explorer's Pack",
            )
        ]
        + [
            {"field": "spells", "name": n, "fields": {"prepared": False}}
            for n in ("Cure Wounds", "Goodberry", "Hunter's Mark")
        ]
    )
    data = {
        k: v for k, v in DATA.items() if k not in ("heroic_inspiration", "hp_levels")
    }
    sheet = D.sheet_projection(data, entries)
    assert D.diff_lines(D.project_build(actor), sheet) == []
    # A skill the sheet leaves unsaid is "none", as Foundry says it.
    assert sheet["scalars"]["skills.arcana.prof"] == "none"


def test_the_first_link_preview_keeps_foundrys_class_and_rows():
    foundry = D.project_build(wren())
    entries = [
        {"field": "class", "name": "Rogue", "fields": {}},
        {"field": "feats", "name": "Alert", "fields": {}},
    ]
    lines = D.diff_lines(foundry, D.sheet_projection(DATA, entries))
    kept, notes = D.what_a_send_changes(lines, foundry)
    assert "kept:class" in notes and "kept_items" in notes
    assert not any(line.get("field") == "class" for line in kept)
    assert any(line.get("name") == "Alert" for line in kept)


def test_only_a_dnd5e_pack_is_a_compendium_reference():
    ref = {
        "format": "foundry",
        "id": "phbwepLongbow000",
        "path": "packs/dnd5e/equipment24/x.json",
    }
    assert D.compendium_for_item(ref) == {
        "pack": "dnd5e.equipment24",
        "id": "phbwepLongbow000",
    }
    assert D.compendium_for_item({**ref, "format": "open5e"}) is None
    assert D.compendium_for_item({**ref, "id": "../../x"}) is None
    assert D.compendium_for_item(None) is None


def test_the_request_names_paths_the_module_accepts():
    import re

    path_re = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]{0,99}$")
    for spec in (D.build_request(), D.watch_request()):
        assert len(spec["paths"]) <= 80 and len(spec["item_paths"]) <= 80
        assert len(spec["item_types"]) <= 30
        for f in spec["paths"] + spec["item_paths"]:
            assert path_re.match(f["path"]), f
    assert copy.deepcopy(D.build_request()) == D.build_request()
