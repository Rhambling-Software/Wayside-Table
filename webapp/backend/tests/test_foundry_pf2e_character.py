"""The pf2e character map, against the stripped iconic fixtures (#1249)."""

import copy
import json
from pathlib import Path

from app.foundry.adapters import pf2e_character as C

FIXTURES = Path(__file__).parent / "fixtures" / "foundry_pf2e"


def actor(name: str) -> dict:
    return json.loads((FIXTURES / f"{name}.json").read_text())


def prepared(a: dict, **mods) -> dict:
    """What the module reports: the stored actor plus prepared values."""
    a = copy.deepcopy(a)
    a["system"]["abilities"] = {k: {"mod": mods.get(k, 1)} for k in C.ABILITIES}
    return a


def as_module_reads(a: dict) -> dict:
    """The actor as a play frame carries it: only the item types and the item
    paths the server asked for."""

    def kept(item: dict) -> dict:
        out: dict = {}
        for spec in C.PLAY_ITEM_PATHS:
            *way, last = spec["path"].split(".")
            src, dst = item, out
            for key in way:
                src = src.get(key) if isinstance(src, dict) else None
            if not isinstance(src, dict) or last not in src:
                continue
            for key in way:
                dst = dst.setdefault(key, {})
            dst[last] = src[last]
        return out

    items = [i for i in a["items"] if i["type"] in C.PLAY_ITEM_TYPES_WATCHED]
    return {**copy.deepcopy(a), "items": [kept(i) for i in items]}


def names(rows):
    return {r["name"] for r in rows}


def test_seelah_five_projection():
    p = C.project_build(prepared(actor("seelah5"), str=4, dex=2, con=3, wis=1, cha=3))
    s = p["scalars"]
    assert s["level"] == 5
    assert s["class"] == "Champion"
    assert s["ancestry"]
    assert s["abilities.str.mod"] == 4
    assert s["skills.intimidation.rank"] == 2
    assert "Iomedae" == s["deity"]
    feats = names(p["lists"]["feats"])
    assert {"Toughness", "Divine Grace", "Intimidating Glare"} <= feats
    # granted items are not read: pf2e puts them back
    assert all(not r["name"] == "Champion's Aura" for r in p["lists"]["feats"])
    inv = names(p["lists"]["inventory"])
    assert {"Half Plate", "Sturdy Shield (Minor)"} <= inv
    # coins are the ledger's, consumables are play state
    assert not any("Pieces" in n for n in inv)
    assert p["extras"]["consumables"]


def test_feat_slot_and_level_come_from_location():
    p = C.project_build(prepared(actor("seelah5")))
    toughness = next(r for r in p["lists"]["feats"] if r["name"] == "Toughness")
    assert toughness["fields"] == {"slot": "general", "level": 3}
    glare = next(r for r in p["lists"]["feats"] if r["name"] == "Intimidating Glare")
    assert glare["fields"] == {"slot": "skill", "level": 2}


def test_feiya_spellcasting_picks_the_class_entry():
    p = C.project_build(prepared(actor("feiya5")))
    s = p["scalars"]
    assert s["spellcasting.type"] == "prepared"
    assert s["spellcasting.tradition"] == "occult"
    assert s["slots.1.count"] == 3 and s["slots.3.count"] == 2
    assert p["lists"]["cantrips"] and p["lists"]["spells"]
    prepared_rows = [r for r in p["lists"]["spells"] if r["fields"].get("prepared")]
    assert prepared_rows
    assert any("Mentalist" in n for n in p["notes"])  # the staff's entry is reported
    assert p["lists"]["focus_spells"]


def test_seoni_is_spontaneous():
    p = C.project_build(prepared(actor("seoni5")))
    assert p["scalars"]["spellcasting.type"] == "spontaneous"
    assert p["scalars"]["slots.1.count"] == 4


def test_a_half_boost_is_partial():
    a = prepared(actor("seelah5"))
    a["system"]["abilities"]["str"]["mod"] = 4.5
    p = C.project_build(a)
    assert p["scalars"]["abilities.str.mod"] == 4
    assert p["scalars"]["abilities.str.partial"] is True


def test_no_prepared_abilities_is_noted_not_an_error():
    p = C.project_build(actor("samo1"))
    assert "abilities.str.mod" not in p["scalars"]
    assert p["notes"]


def test_the_level_up_is_the_recorded_diff():
    one = C.project_build(prepared(actor("seelah1")))
    five = C.project_build(prepared(actor("seelah5")))
    lines = C.diff_lines(one, five)
    added = {(x["field"], x["name"]) for x in lines if x["kind"] == "added"}
    removed = {x["name"] for x in lines if x["kind"] == "removed"}
    feats_added = {n for f, n in added if f == "feats"}
    # Nine feats were added in all: six chosen ones, two class features the
    # class lists, and Blessed Shield, which another feature granted (derived).
    assert len(feats_added) == 6
    assert {"Toughness", "Mercy (Mercy of the Mind)", "Divine Grace"} <= feats_added
    features = {
        x["name"]
        for x in lines
        if x["kind"] == "added" and x["field"] == "class_features"
    }
    assert features == {"Blessing of the Devoted", "Weapon Expertise"}
    assert {"Half Plate", "Sturdy Shield (Minor)", "Longbow"} <= {
        n for f, n in added if f == "inventory"
    }
    assert {"Scale Mail", "Steel Shield", "Shortbow"} <= removed
    values = {x["path"]: (x["from"], x["to"]) for x in lines if x["kind"] == "value"}
    assert values["level"] == (1, 5)
    assert values["skills.intimidation.rank"] == (0, 2)
    assert values["skills.thievery.rank"] == (0, 2)


def test_hash_ignores_play_state_and_notes():
    a = prepared(actor("feiya5"))
    h = C.build_hash(C.project_build(a))
    b = copy.deepcopy(a)
    b["system"]["attributes"]["hp"]["value"] = 1
    b["system"]["resources"]["heroPoints"]["value"] = 0
    for item in b["items"]:
        if item["type"] == "consumable":
            item["system"]["quantity"] = 0
    assert C.build_hash(C.project_build(b)) == h
    c = copy.deepcopy(a)
    c["system"]["details"]["level"]["value"] = 6
    assert C.build_hash(C.project_build(c)) != h


def test_play_state():
    a = prepared(actor("feiya5"))
    a["system"]["attributes"]["hp"] = {"value": 30, "temp": 4, "max": 53}
    a["system"]["resources"]["heroPoints"]["value"] = 2
    a["items"].append(
        {
            "_id": "cond1",
            "type": "condition",
            "name": "Frightened",
            "system": {"slug": "frightened", "value": {"value": 2}},
        }
    )
    a["items"].append(
        {
            "_id": "cond2",
            "type": "condition",
            "name": "Dying",
            "system": {"slug": "dying", "value": {"value": 9}},
        }
    )
    play = C.play_state(as_module_reads(a))
    assert play["hp"] == {"current": 30, "temp": 4, "max": 53}
    assert play["hero"] == 2
    assert play["conditions"] == {"frightened": 2}
    assert play["tracks"] == {"dying": 4}  # clamped to the track
    assert play["qty"]


def test_play_state_drops_bad_values():
    a = {
        "system": {"attributes": {"hp": {"value": "x", "max": -3}}},
        "items": [
            {
                "type": "condition",
                "system": {"slug": "Bad Slug!", "value": {"value": 1}},
            },
            "junk",
        ],
    }
    assert C.play_state(a) == {"conditions": {}, "tracks": {}}


def prepared_entry(a: dict) -> dict:
    return next(
        i
        for i in a["items"]
        if i["type"] == "spellcastingEntry"
        and i["system"]["prepared"]["value"] == "prepared"
    )


def test_prepared_spell_expended():
    a = prepared(actor("feiya5"))
    first = prepared_entry(a)["system"]["slots"]["slot1"]["prepared"]
    first[0]["expended"] = True
    play = C.play_state(as_module_reads(a))
    spell = next(i for i in a["items"] if i["_id"] == first[0]["id"])
    copies = sum(p.get("id") == first[0]["id"] for p in first)
    assert play["expended"][C.norm_name(spell["name"])][1] == [1, copies]


def test_every_prepared_spell_is_told_spent_or_not():
    play = C.play_state(as_module_reads(prepared(actor("feiya5"))))
    assert play["expended"]
    assert all(
        spent == 0 and ready > 0
        for ranks in play["expended"].values()
        for spent, ready in ranks.values()
    )


def test_a_slot_whose_spell_is_not_told_says_nothing_about_spells():
    """An older watch, or a frame that had no room, has the slots without the
    spells: that is not "nothing is spent"."""
    a = as_module_reads(prepared(actor("feiya5")))
    a["items"] = [i for i in a["items"] if i["type"] != "spell"]
    assert "expended" not in C.play_state(a)


def test_one_untold_spell_is_enough_to_say_nothing():
    """Counts that leave a slot out would unmark a copy that is spent."""
    a = as_module_reads(prepared(actor("feiya5")))
    refs = prepared_entry(a)["system"]["slots"]["slot1"]["prepared"]
    gone = next(r["id"] for r in refs if r.get("id"))
    a["items"] = [i for i in a["items"] if i.get("_id") != gone]
    assert any(i["type"] == "spell" for i in a["items"])
    assert "expended" not in C.play_state(a)


def test_stacks_of_one_name_are_told_apart():
    stack = {"type": "consumable", "name": "Healing Potion"}
    a = {
        "system": {},
        "items": [
            {**stack, "_id": "p1", "system": {"quantity": 3}},
            {**stack, "_id": "p2", "system": {"quantity": 2}},
        ],
    }
    assert C.play_state(a)["qty"] == {"healing potion": [3, 2]}


def test_payload_has_no_play_paths():
    data = {
        "name": "Seelah",
        "level": 5,
        "class.key_attribute": "str",
        "abilities.str.mod": 4,
        "skills.athletics.rank": 2,
        "size": "Medium",
        "languages": ["Common", "Celestial"],
    }
    rows = [
        {
            "id": "r1",
            "field": "feats",
            "name": "Toughness",
            "fields": {"slot": "general", "level": 3},
            "compendium": {"pack": "pf2e.feats-srd", "id": "AmP0qu7c5dlBSath"},
            "foundry_type": "feat",
        },
        {
            "id": "r2",
            "field": "inventory",
            "name": "Dagger",
            "fields": {"qty": 2, "where": "held"},
            "compendium": {"pack": "pf2e.equipment-srd", "id": "rQWaJhI5Bko5x14Z"},
            "foundry_type": "weapon",
        },
        {
            "id": "r3",
            "field": "feats",
            "name": "Homebrew",
            "fields": {},
            "compendium": None,
        },
    ]
    create = C.character_payload(
        link="L",
        data=data,
        rows=rows,
        singles={"class": {"pack": "pf2e.classes", "id": "X"}},
        create=True,
        manual=False,
    )
    update = C.character_payload(
        link="L", data=data, rows=rows, singles={}, create=False, manual=False
    )
    assert create["document"]["type"] == "character"
    assert create["document"]["system"]["abilities"]["str"]["mod"] == 4
    assert create["play_init"]["hero"] == 1
    assert "type" not in update["document"]
    assert "abilities" not in update["document"]["system"]  # not a manual actor
    assert "play_init" not in update
    text = json.dumps(update)
    for forbidden in ("attributes", "resources", "heroPoints", "expended", "condition"):
        assert forbidden not in text
    feat = next(i for i in update["items"] if i["row"] == "r1")
    assert feat["system"] == {"location": "general-3"}
    dagger = next(i for i in update["items"] if i["row"] == "r2")
    assert dagger["system"]["equipped"]["carryType"] == "held"
    # No rules record: sent by name, for the module to look up (#1440).
    homebrew = next(i for i in update["items"] if i["row"] == "r3")
    assert homebrew["compendium"] is None and homebrew["lookup"] is True
    assert homebrew["type"] == "feat"
    assert update["skipped"] == []
    assert update["keep"] == ["r1", "r2", "r3"]


def test_singles_without_a_rules_record_are_looked_up_by_name():
    out = C.character_payload(
        link="L",
        data={"name": "A", "class": "Champion", "ancestry": "Human"},
        rows=[],
        singles={"class": {"pack": "pf2e.classes", "id": "X"}, "ancestry": None},
        create=False,
        manual=False,
    )
    by_row = {i["row"]: i for i in out["items"]}
    assert by_row["single:class"]["compendium"] == {"pack": "pf2e.classes", "id": "X"}
    assert "lookup" not in by_row["single:class"]
    assert by_row["single:ancestry"] == {
        "row": "single:ancestry",
        "type": "ancestry",
        "name": "Human",
        "compendium": None,
        "lookup": True,
    }
    assert "single:heritage" not in by_row  # the sheet names none


def test_a_manual_actor_takes_abilities_on_update():
    out = C.character_payload(
        link="L",
        data={"name": "A", "abilities.str.mod": 3},
        rows=[],
        singles={},
        create=False,
        manual=True,
    )
    assert out["document"]["system"]["abilities"]["str"]["mod"] == 3


def test_projection_validation():
    p = C.project_build(prepared(actor("kyra7")))
    assert C.validate_projection(p) is p
    assert C.validate_projection({"scalars": {}}) is None
    assert C.validate_projection("x") is None
    big = dict(p, notes=["x" * 100] * 1000)
    assert C.validate_projection(big) is None


def test_hero_reset_command():
    cmd = C.hero_reset_command("abc", 1, "sess")
    assert cmd["values"] == [{"path": C.HERO_PATH, "value": 1}]


def test_every_fixture_projects():
    for f in sorted(FIXTURES.glob("*.json")):
        p = C.project_build(prepared(json.loads(f.read_text())))
        assert p["scalars"]["level"] >= 1
        assert len(json.dumps(p)) < C.MAX_PROJECTION_BYTES


def test_runes_come_from_the_row_else_the_name():
    assert C.runes_of({"potency": 1, "striking": 1}, "Rapier") == {
        "potency": 1,
        "striking": 1,
    }
    assert C.runes_of(None, "+1 striking rapier") == {"potency": 1, "striking": 1}
    assert C.runes_of(None, "+2 greater striking longsword") == {
        "potency": 2,
        "striking": 2,
    }
    assert C.runes_of(None, "+1 resilient leather armor") == {
        "potency": 1,
        "resilient": 1,
    }
    assert C.runes_of(None, "+3 rapier") == {"potency": 3}
    assert C.runes_of(None, "Rapier") == {}
    # Out of range or the wrong type: left out.
    assert C.runes_of({"potency": 9, "striking": "x", "resilient": 2}, "") == {
        "resilient": 2
    }


def test_an_inventory_row_carries_its_runes():
    out = C.character_payload(
        link="L",
        data={"name": "A"},
        rows=[
            {
                "id": "r1",
                "field": "inventory",
                "name": "+1 striking rapier",
                "fields": {"qty": 1, "where": "held"},
                "runes": {"potency": 1, "striking": 1},
                "compendium": {"pack": "pf2e.equipment-srd", "id": "R1"},
                "foundry_type": "weapon",
            }
        ],
        singles={},
        create=False,
        manual=False,
    )
    [item] = out["items"]
    assert item["system"]["runes"] == {"potency": 1, "striking": 1}


def test_the_payload_carries_the_sheets_chosen_names_as_answers():
    out = C.character_payload(
        link="L",
        data={"name": "A", "class.subclass": "Thief"},
        rows=[
            {"id": "r1", "field": "feats", "name": "Nimble Dodge", "fields": {}},
            {"id": "r2", "field": "class_features", "name": "Sneak Attack"},
            {"id": "r3", "field": "inventory", "name": "Dagger", "fields": {}},
            {"id": "r4", "field": "feats", "name": "nimble  dodge", "fields": {}},
        ],
        singles={},
        create=False,
        manual=False,
    )
    # The subclass first, then feats and class features, once each; no gear.
    assert out["answers"] == ["Thief", "Nimble Dodge", "Sneak Attack"]
