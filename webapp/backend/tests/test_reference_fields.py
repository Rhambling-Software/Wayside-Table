"""A reference entry's structured ``fields`` (lane 11 PR 6, #737; contract §3.3).

Three layers:

* **The adapters** map a small sample record to exactly the ``fields`` the
  sheet definitions read — Foundry pf2e (``foundry_maps/pf2e.py``), Open5e
  (``open5e.py``, SRD 5.2.1 shapes), and a native ``.qbpack`` record that
  carries its own (``questboard.py``). The samples are shaped like the upstream
  data (field names and nesting are real, checked against the Foundry pf2e
  repository and the Open5e v2 API on 2026-09-30); their prose is short and
  written here.
* **The pipeline** keeps fields that fit and demotes ones that do not to
  ``extra["unvalidated_fields"]`` with a warning, as it does for stats.
* **The mini character packs** (``tests/fixtures/packs/``) import through the
  real import service with no warnings, and their entries, read back from the
  database, make the definitions' own fixtures come out the same: Ossian's
  AC 23 and Strikes from the pack's rapier, dagger and leather armour; Tam's
  AC 18 and attacks from its longsword, javelin, chain mail and shield.
"""

from __future__ import annotations

import copy
import io
import json
import zipfile
from pathlib import Path

import pytest
from sqlalchemy import select

from app.models.content_pack import ContentPack
from app.models.reference_entry import ReferenceEntry
from app.reference import import_service
from app.reference.adapters import open5e
from app.reference.adapters.base import KINDS
from app.reference.adapters import foundry
from app.reference.adapters.foundry_maps import pf2e as pf2e_map
from app.reference.adapters.questboard import QuestboardAdapter
from app.reference.affirmation import AFFIRMATION_VERSION
from app.reference.export_service import export_pack
from app.reference.fields import check, price_in_copper
from app.sheets.evaluator import evaluate
from app.sheets.validator import load_builtin
from tests.content_pack_support import (
    MINI_PACK_FOR,
    json_array_bytes,
    manifest,
    mini_pack_bytes,
    mini_pack_records,
    qbpack_bytes,
)

BUILTIN = Path(__file__).resolve().parents[1] / "app" / "sheets" / "builtin"


# ── The shape check ───────────────────────────────────────────────────────────


def test_the_new_kinds_are_known():
    assert "ancestry" in KINDS
    assert "heritage" in KINDS


def test_fields_that_fit_pass_through_untouched():
    fields = {
        "category": "weapon",
        "bulk": 0.1,
        "weapon": {
            "category": "simple",
            "damage": {"dice": 1, "die": "d4", "type": "piercing"},
            "traits": ["agile", "finesse"],
            "range": None,
        },
        "something_else": {"kept": True},
    }
    assert check("item", fields) == (fields, None)
    assert check("item", {}) == ({}, None)
    assert check("item", None) == ({}, None)
    # A kind with no shape table takes any object.
    assert check("rule", {"anything": [1, "two"]}) == ({"anything": [1, "two"]}, None)


@pytest.mark.parametrize(
    ("kind", "fields", "problem"),
    [
        ("item", {"weapon": {"damage": {"die": "6"}}}, "weapon.damage.die"),
        ("item", {"bulk": "L"}, "fields.bulk is a number"),
        ("item", {"weapon": {"properties": ["Finesse"]}}, "lower-case"),
        ("item", {"armor": {"check_penalty": 2}}, "penalty"),
        ("class", {"hit_die": "d10"}, "sides as a number"),
        ("feat", {"actions": "2"}, "one, two, three, free, reaction"),
        ("condition", {"modifiers": [{"value": "-2"}]}, "target"),
        ("item", ["not", "an", "object"], "not an object"),
    ],
)
def test_fields_that_do_not_fit_are_named(kind, fields, problem):
    clean, found = check(kind, fields)
    assert clean == {}
    assert problem in found


def test_prices_in_copper():
    assert price_in_copper({"gp": 1, "sp": 5}) == 150
    assert price_in_copper({"pp": 1}) == 1000
    assert price_in_copper({}) is None
    assert price_in_copper(None) is None


# ── Foundry pf2e ──────────────────────────────────────────────────────────────

ORC = {"license": "ORC", "remaster": True, "title": "Pathfinder Player Core"}


def _doc(name: str, type_: str, system: dict, **extra) -> dict:
    system = {"publication": ORC, **system}
    return {
        "_id": f"id{name[:10]}",
        "name": name,
        "type": type_,
        "system": system,
        **extra,
    }


def _pf2e_record(doc: dict):
    """One Foundry document through the adapter's own record builder."""
    return foundry._document_record(doc, "sample.json", pf2e_map, [], [])


def test_a_foundry_weapon_maps_to_what_a_strike_reads():
    rapier = _doc(
        "Rapier",
        "weapon",
        {
            "bulk": {"value": 1},
            "category": "martial",
            "group": "sword",
            "damage": {"damageType": "piercing", "dice": 1, "die": "d6"},
            "level": {"value": 0},
            "price": {"value": {"gp": 2}},
            "range": None,
            "runes": {"potency": 0, "property": [], "striking": 0},
            "traits": {"rarity": "common", "value": ["deadly-d8", "disarm", "finesse"]},
            "usage": {"value": "held-in-one-hand"},
            "description": {"value": "<p>A thin duelling blade.</p>"},
        },
    )
    record = _pf2e_record(rapier)
    assert record.kind == "item"
    assert record.fields == {
        "category": "weapon",
        "level": 0,
        "price_cp": 200,
        "bulk": 1,
        "usage": "held-in-one-hand",
        "traits": ["deadly-d8", "disarm", "finesse"],
        "weapon": {
            "category": "martial",
            "group": "sword",
            "damage": {"dice": 1, "die": "d6", "type": "piercing"},
            "traits": ["deadly-d8", "disarm", "finesse"],
            "range": None,
            "hands": 1,
        },
        "description": "A thin duelling blade.",
    }
    assert check("item", record.fields)[1] is None


def test_a_ranged_weapon_keeps_its_range_and_a_rune_its_number():
    bow = _doc(
        "Shortbow",
        "weapon",
        {
            "bulk": {"value": 1},
            "category": "martial",
            "damage": {"damageType": "piercing", "dice": 1, "die": "d6"},
            "range": 60,
            "reload": {"value": "0"},
            "runes": {"potency": 1, "property": [], "striking": 1},
            "traits": {"value": ["deadly-d10"]},
            "usage": {"value": "held-in-one-plus-hands"},
        },
    )
    fields = _pf2e_record(bow).fields
    assert fields["weapon"]["range"] == 60
    assert fields["weapon"]["reload"] == "0"
    assert fields["weapon"]["hands"] == "1+"
    assert fields["runes"] == {"potency": 1, "striking": 1, "property": []}


def test_legacy_weapon_data_reads_the_same():
    """Pre-remaster exports: light Bulk as "L", runes as names."""
    legacy = _doc(
        "Old Dagger",
        "weapon",
        {
            "weight": {"value": "L"},
            "category": "simple",
            "damage": {"damageType": "piercing", "dice": 1, "die": "d4"},
            "potencyRune": {"value": 1},
            "strikingRune": {"value": "greaterStriking"},
            "traits": {"value": ["agile"]},
        },
    )
    fields = _pf2e_record(legacy).fields
    assert fields["bulk"] == 0.1
    assert fields["runes"] == {"potency": 1, "striking": 2, "property": []}


def test_foundry_armour_ammunition_and_a_shield():
    leather = _doc(
        "Leather Armor",
        "armor",
        {
            "acBonus": 1,
            "bulk": {"value": 1},
            "category": "light",
            "checkPenalty": -1,
            "dexCap": 4,
            "group": "leather",
            "price": {"value": {"gp": 2}},
            "runes": {"potency": 0, "property": [], "resilient": 0},
            "speedPenalty": 0,
            "strength": 0,
            "traits": {"value": []},
        },
    )
    assert _pf2e_record(leather).fields["armor"] == {
        "category": "light",
        "group": "leather",
        "ac_bonus": 1,
        "dex_cap": 4,
        "check_penalty": -1,
        "speed_penalty": 0,
        "strength": 0,
    }
    arrows = _doc(
        "Arrows",
        "ammo",
        {
            "bulk": {"value": 0.1},
            "price": {"per": 10, "value": {"sp": 1}},
            "traits": {"value": ["consumable"]},
        },
    )
    fields = _pf2e_record(arrows).fields
    assert _pf2e_record(arrows).kind == "item"
    assert fields["category"] == "consumable"
    assert (fields["bulk"], fields["bulk_per"]) == (0.1, 10)
    assert (fields["price_cp"], fields["price_per"]) == (10, 10)

    shield = _doc(
        "Wooden Shield",
        "shield",
        {"acBonus": 2, "bulk": {"value": 1}, "hardness": 3, "hp": {"max": 12}},
    )
    fields = _pf2e_record(shield).fields
    assert fields["category"] == "shield"
    assert fields["shield"] == {"ac_bonus": 2, "hardness": 3, "hp": 12, "bt": 6}


def test_a_foundry_feat_carries_its_cost_traits_and_text():
    feat = _doc(
        "Nimble Dodge",
        "feat",
        {
            "actionType": {"value": "reaction"},
            "actions": {"value": None},
            "category": "class",
            "level": {"value": 1},
            "prerequisites": {"value": [{"value": "trained in Acrobatics"}]},
            "traits": {"rarity": "common", "value": ["rogue"]},
            "description": {
                "value": "<p><strong>Trigger</strong> You are attacked.</p>"
            },
            "rules": [{"key": "FlatModifier", "selector": "ac", "value": 2}],
        },
    )
    record = _pf2e_record(feat)
    assert record.fields == {
        "level": 1,
        "category": "class",
        "prerequisites": ["trained in Acrobatics"],
        "actions": "reaction",
        "traits": ["rogue"],
        "description": "**Trigger** You are attacked.",
    }
    # The rule elements are not translated; they stay in `extra`.
    assert record.extra["system"]["rules"]

    passive = _doc(
        "Toughness",
        "feat",
        {
            "actionType": {"value": "passive"},
            "category": "general",
            "level": {"value": 1},
        },
    )
    assert "actions" not in _pf2e_record(passive).fields
    two = _doc(
        "Sudden Charge",
        "feat",
        {"actionType": {"value": "action"}, "actions": {"value": 2}},
    )
    assert _pf2e_record(two).fields["actions"] == "two"


def test_a_foundry_spell():
    spell = _doc(
        "Electric Arc",
        "spell",
        {
            "area": None,
            "defense": {"save": {"basic": True, "statistic": "reflex"}},
            "duration": {"sustained": False, "value": ""},
            "level": {"value": 1},
            "range": {"value": "30 feet"},
            "target": {"value": "1 or 2 creatures"},
            "time": {"value": "2"},
            "traits": {
                "traditions": ["arcane", "primal"],
                "value": ["cantrip", "concentrate", "electricity", "manipulate"],
            },
        },
    )
    fields = _pf2e_record(spell).fields
    assert fields == {
        "rank": 1,
        "traditions": ["arcane", "primal"],
        "actions": "two",
        "range": "30 feet",
        "targets": "1 or 2 creatures",
        "defense": "basic Reflex",
        "cantrip": True,
        "focus": False,
        "traits": ["cantrip", "concentrate", "electricity", "manipulate"],
    }
    burst = _doc(
        "Burst",
        "spell",
        {"area": {"type": "burst", "value": 20}, "time": {"value": "1 to 3"}},
    )
    fields = _pf2e_record(burst).fields
    assert fields["area"] == "20-foot burst"
    assert fields["actions"] == "1 to 3"


def test_a_foundry_class():
    rogue = _doc(
        "Rogue",
        "class",
        {
            "ancestryFeatLevels": {"value": [1, 5]},
            "classFeatLevels": {"value": [1, 2]},
            "skillFeatLevels": {"value": [1, 2]},
            "generalFeatLevels": {"value": [3]},
            "skillIncreaseLevels": {"value": [2, 3]},
            "attacks": {"advanced": 0, "martial": 1, "simple": 1, "unarmed": 1},
            "defenses": {"heavy": 0, "light": 1, "medium": 0, "unarmored": 1},
            "hp": 8,
            "keyAbility": {"value": ["dex"]},
            "perception": 2,
            "savingThrows": {"fortitude": 1, "reflex": 2, "will": 2},
            "spellcasting": 0,
            "trainedSkills": {"additional": 7, "value": ["stealth"]},
            "items": {
                "a": {"level": 1, "name": "Sneak Attack"},
                "b": {"level": 1, "name": "Surprise Attack"},
                "c": {"level": 3, "name": "Deny Advantage"},
            },
        },
    )
    fields = _pf2e_record(rogue).fields
    assert fields["hp"] == 8
    assert fields["key_attribute"] == ["dex"]
    assert fields["saves"] == {"fortitude": 1, "reflex": 2, "will": 2}
    assert fields["skills"] == {"trained": ["stealth"], "additional": 7}
    assert fields["attacks"]["martial"] == 1
    assert fields["defenses"]["light"] == 1
    assert fields["levels"]["1"] == {
        "grants": ["Sneak Attack", "Surprise Attack"],
        "choose": [
            {"kind": "feat", "category": "ancestry"},
            {"kind": "feat", "category": "class"},
            {"kind": "feat", "category": "skill"},
        ],
    }
    assert fields["levels"]["3"]["grants"] == ["Deny Advantage"]
    assert {"kind": "skill_increase"} in fields["levels"]["3"]["choose"]
    assert list(fields["levels"]) == ["1", "2", "3", "5"]


def test_foundry_ancestry_heritage_and_background():
    human = _doc(
        "Human",
        "ancestry",
        {
            "additionalLanguages": {"count": 1, "value": []},
            "boosts": {
                "0": {"value": ["cha", "con", "dex", "int", "str", "wis"]},
                "1": {"value": ["str", "dex", "con", "int", "wis", "cha"]},
                "2": {"value": []},
            },
            "flaws": {"0": {"value": []}},
            "hp": 8,
            "languages": {"value": ["common"]},
            "size": "med",
            "speed": 25,
            "traits": {"value": ["human", "humanoid"]},
            "vision": "normal",
        },
    )
    record = _pf2e_record(human)
    assert record.kind == "ancestry"
    assert record.fields == {
        "hp": 8,
        "size": "Medium",
        "speed": 25,
        "boosts": ["free", "free"],
        "flaws": [],
        "languages": {"given": ["common"], "additional": 1},
        "traits": ["human", "humanoid"],
    }
    dwarf = _doc(
        "Dwarf",
        "ancestry",
        {
            "boosts": {
                "0": {"value": ["con"]},
                "1": {"value": ["wis"]},
                "2": {"value": ["str", "dex", "con", "int", "wis", "cha"]},
            },
            "flaws": {"0": {"value": ["cha"]}},
            "vision": "darkvision",
        },
    )
    fields = _pf2e_record(dwarf).fields
    assert fields["boosts"] == ["con", "wis", "free"]
    assert fields["flaws"] == ["cha"]
    assert fields["vision"] == "darkvision"

    heritage = _doc(
        "Skilled Human",
        "heritage",
        {"ancestry": {"name": "Human", "slug": "human"}, "traits": {"value": []}},
    )
    record = _pf2e_record(heritage)
    assert record.kind == "heritage"
    assert record.fields == {"ancestry": "human", "traits": []}

    sailor = _doc(
        "Sailor",
        "background",
        {
            "boosts": {
                "0": {"value": ["dex", "str"]},
                "1": {"value": ["cha", "con", "dex", "int", "str", "wis"]},
            },
            "items": {"x": {"level": 1, "name": "Underwater Marauder"}},
            "trainedSkills": {"lore": ["Sailing Lore"], "value": ["athletics"]},
        },
    )
    assert _pf2e_record(sailor).fields == {
        "boosts": [["dex", "str"], "free"],
        "skills": ["athletics"],
        "lore": ["Sailing Lore"],
        "feat": "underwater-marauder",
    }


def test_a_foundry_condition_becomes_modifiers():
    frightened = _doc(
        "Frightened",
        "condition",
        {"value": {"isValued": True, "value": 1}},
        rules=[],
    )
    frightened["system"]["rules"] = [
        {
            "key": "FlatModifier",
            "selector": "all",
            "slug": "frightened",
            "type": "status",
            "value": "-@item.badge.value",
        }
    ]
    assert _pf2e_record(frightened).fields == {
        "value": True,
        "modifiers": [
            {"target": "all", "mode": "add", "value": "-row.value", "stack": "status"}
        ],
    }
    off_guard = _doc(
        "Off-Guard",
        "condition",
        {
            "value": {"isValued": False},
            "rules": [
                {
                    "key": "FlatModifier",
                    "selector": "ac",
                    "type": "circumstance",
                    "value": -2,
                },
                # Predicated, or aimed at something the definition has no
                # target for: left in `extra`, not guessed at.
                {
                    "key": "FlatModifier",
                    "selector": "ac",
                    "predicate": ["x"],
                    "value": -1,
                },
                {"key": "FlatModifier", "selector": "stealth", "value": -1},
            ],
        },
    )
    assert _pf2e_record(off_guard).fields == {
        "value": False,
        "modifiers": [
            {"target": "ac", "mode": "add", "value": "-2", "stack": "circumstance"}
        ],
    }


def test_the_fields_of_a_creature_are_left_to_the_block():
    creature = _doc(
        "Ash Wisp",
        "npc",
        {"details": {"level": {"value": 1}}, "attributes": {"ac": {"value": 15}}},
    )
    record = _pf2e_record(creature)
    assert record.kind == "creature"
    assert record.fields == {}


# ── Open5e (SRD 5.2.1 shapes) ─────────────────────────────────────────────────

SRD = {"name": "System Reference Document 5.2", "key": "srd-2024"}


def _o5e(record: dict):
    mapped = open5e.map_record({"document": SRD, **record})
    assert mapped is not None
    return mapped


def _prop(name, kind=None, detail=None):
    return {"property": {"name": name, "type": kind, "desc": "…"}, "detail": detail}


def test_an_open5e_weapon_item():
    record = _o5e(
        {
            "key": "srd-2024_longsword",
            "name": "Longsword",
            "desc": "A longsword.",
            "category": {"name": "Weapon", "key": "weapon"},
            "weapon": {
                "name": "Longsword",
                "damage_type": {"name": "Slashing", "key": "slashing"},
                "damage_dice": "1d8",
                "properties": [
                    _prop("Sap", "Mastery"),
                    _prop("Versatile", None, "1d10"),
                ],
                "is_simple": False,
                "is_martial": True,
            },
            "armor": None,
            "weight": "3.000",
            "weight_unit": "lb",
            "cost": "15.00",
        }
    )
    assert record.kind == "item"
    assert record.fields == {
        "category": "weapon",
        "weapon": {
            "category": "martial_melee",
            "damage": {"dice": "1d8", "type": "Slashing"},
            "properties": ["versatile"],
            "mastery": "sap",
            "versatile": "1d10",
        },
        "cost_cp": 1500,
        "weight_lb": 3,
    }
    assert check("item", record.fields)[1] is None


def test_open5e_ranged_and_thrown_weapons():
    shortbow = _o5e(
        {
            "key": "srd-2024_shortbow",
            "name": "Shortbow",
            "category": {"key": "weapon"},
            "weapon": {
                "damage_type": {"name": "Piercing"},
                "damage_dice": "1d6",
                "properties": [
                    _prop("Ammunition", None, "Range 80/320; Arrow"),
                    _prop("Two-Handed"),
                    _prop("Vex", "Mastery"),
                ],
                "is_simple": True,
            },
            "weight": "2.000",
            "cost": "25.00",
        }
    )
    assert shortbow.fields["weapon"] == {
        "category": "simple_ranged",
        "damage": {"dice": "1d6", "type": "Piercing"},
        "properties": ["ammunition", "two-handed"],
        "range": "80/320",
        "mastery": "vex",
    }
    javelin = _o5e(
        {
            "key": "srd-2024_javelin",
            "name": "Javelin",
            "damage_dice": "1d6",
            "damage_type": {"name": "Piercing"},
            "properties": [_prop("Thrown", None, "Range 30/120")],
            "range": 30,
            "long_range": 120,
            "is_simple": True,
        }
    )
    assert javelin.fields["weapon"]["category"] == "simple_melee"
    assert javelin.fields["weapon"]["range"] == "30/120"
    dart = _o5e(
        {
            "key": "srd-2024_dart",
            "name": "Dart",
            "category": {"key": "weapon"},
            "weapon": {
                "damage_dice": "1d4",
                "damage_type": {"name": "Piercing"},
                "properties": [_prop("Finesse"), _prop("Thrown", None, "Range 20/60")],
                "is_simple": True,
            },
        }
    )
    assert dart.fields["weapon"]["category"] == "simple_ranged"


def test_open5e_armour_and_the_shield_it_files_as_heavy():
    chain = _o5e(
        {
            "key": "srd-2024_chain-mail",
            "name": "Chain Mail",
            "category": {"name": "Armor", "key": "armor"},
            "armor": {
                "category": "heavy",
                "ac_base": 16,
                "ac_add_dexmod": False,
                "ac_cap_dexmod": None,
                "grants_stealth_disadvantage": True,
                "strength_score_required": 13,
            },
            "weight": "55.000",
            "cost": "75.00",
        }
    )
    assert chain.fields == {
        "category": "armor",
        "armor": {
            "category": "heavy",
            "base_ac": 16,
            "dex_cap": 0,
            "str_min": 13,
            "stealth_disadvantage": True,
        },
        "cost_cp": 7500,
        "weight_lb": 55,
    }
    shield = _o5e(
        {
            "key": "srd-2024_shield",
            "name": "Shield",
            "category": {"key": "armor"},
            "armor": {"category": "heavy", "ac_base": 2, "ac_add_dexmod": False},
            "weight": "6.000",
            "cost": "10.00",
        }
    )
    assert shield.fields["armor"] == {"category": "shield", "base_ac": 2}
    breastplate = _o5e(
        {
            "key": "srd-2024_breastplate",
            "name": "Breastplate",
            "category": "medium",
            "ac_base": 14,
            "ac_add_dexmod": True,
            "ac_cap_dexmod": 2,
        }
    )
    assert breastplate.fields["armor"] == {
        "category": "medium",
        "base_ac": 14,
        "dex_cap": 2,
    }


def test_an_open5e_class_reads_its_core_traits_table():
    table = "\n".join(
        [
            "|||",
            "|---|---|",
            "|Primary Ability|Strength or Dexterity|",
            "|Hit Point Die|D10 per Fighter level|",
            "|Saving Throw Proficiencies|Strength and Constitution|",
            "|Skill Proficiencies|Choose 2: Acrobatics, Animal Handling, Athletics, or Survival|",
            "|Weapon Proficiencies|Simple and Martial weapons|",
            "|Armor Training|Light, Medium, and Heavy armor and Shields|",
        ]
    )
    record = _o5e(
        {
            "key": "srd-2024_fighter",
            "name": "Fighter",
            "desc": "",
            "hit_dice": "D10",
            "caster_type": "NONE",
            "subclass_of": None,
            # The API's own list disagrees with the book; the table wins.
            "saving_throws": [{"name": "Dexterity"}, {"name": "Strength"}],
            "features": [
                {
                    "name": "Core Fighter Traits",
                    "feature_type": "CORE_TRAITS_TABLE",
                    "desc": table,
                    "gained_at": [],
                },
                {
                    "name": "Second Wind",
                    "feature_type": "CLASS_LEVEL_FEATURE",
                    "gained_at": [{"level": 1}],
                },
                {
                    "name": "Fighter Subclass",
                    "feature_type": "CLASS_LEVEL_FEATURE",
                    "gained_at": [{"level": 3}],
                },
                {
                    "name": "Ability Score Improvement",
                    "feature_type": "CLASS_LEVEL_FEATURE",
                    "gained_at": [{"level": 8}, {"level": 4}],
                },
                {
                    "name": "Proficiency Bonus",
                    "feature_type": "PROFICIENCY_BONUS",
                    "gained_at": [],
                },
            ],
        }
    )
    assert record.kind == "class"
    assert record.fields == {
        "hit_die": 10,
        "primary_ability": ["str", "dex"],
        "saves": ["str", "con"],
        "skill_choices": {
            "choose": 2,
            "from": ["acrobatics", "animal_handling", "athletics", "survival"],
        },
        "weapon_training": ["simple", "martial"],
        "armor_training": ["light", "medium", "heavy", "shields"],
        "levels": {
            "1": {"grants": ["Second Wind"]},
            "3": {"grants": ["Fighter Subclass"]},
            "4": {"grants": ["Ability Score Improvement"]},
            "8": {"grants": ["Ability Score Improvement"]},
        },
        "subclass_level": 3,
    }
    assert check("class", record.fields)[1] is None


def test_an_open5e_species_is_an_ancestry():
    record = _o5e(
        {
            "key": "srd-2024_human",
            "name": "Human",
            "desc": "",
            "is_subspecies": False,
            "subspecies_of": None,
            "traits": [
                {
                    "name": "Size",
                    "type": "SIZE",
                    "desc": "Medium (about 4–7 feet tall) or Small (about 2–4 feet tall)",
                },
                {"name": "Speed", "type": "SPEED", "desc": "30 feet"},
                {"name": "Resourceful", "type": None, "desc": "…"},
                {"name": "Skillful", "type": None, "desc": "…"},
            ],
        }
    )
    assert record.kind == "ancestry"
    assert record.fields == {
        "size": "Medium",
        "size_choices": ["Medium", "Small"],
        "speed": 30,
        "traits": ["Resourceful", "Skillful"],
    }


def test_an_open5e_background_feat_spell_and_condition():
    soldier = _o5e(
        {
            "key": "srd-2024_soldier",
            "name": "Soldier",
            "desc": "",
            "benefits": [
                {
                    "name": "Ability Scores",
                    "type": "ability_score",
                    "desc": "Strength, Dexterity, Constitution",
                },
                {
                    "name": "Feat",
                    "type": "feat",
                    "desc": 'Savage Attacker (see "Feats")',
                },
                {
                    "name": "Skill Proficiencies",
                    "type": "skill_proficiency",
                    "desc": "Athletics and Intimidation",
                },
                {
                    "name": "Tool Proficiency",
                    "type": "tool_proficiency",
                    "desc": "Choose one kind of Gaming Set",
                },
            ],
        }
    )
    assert soldier.kind == "background"
    assert soldier.fields == {
        "ability_scores": ["str", "dex", "con"],
        "feat": "savage-attacker",
        "skills": ["athletics", "intimidation"],
        "tool": "Choose one kind of Gaming Set",
    }
    feat = _o5e(
        {
            "key": "srd-2024_grappler",
            "name": "Grappler",
            "desc": "",
            "prerequisite": "Level 4+",
            "type": "General",
            "benefits": [{"desc": "…"}],
        }
    )
    assert feat.kind == "feat"
    assert feat.fields == {"category": "general", "prerequisites": ["Level 4+"]}
    spell = _o5e(
        {
            "key": "srd-2024_bolt",
            "name": "Bolt",
            "desc": "A bolt.",
            "level": 3,
            "school": {"name": "Evocation", "key": "evocation"},
            "casting_time": "action",
            "range_text": "150 feet",
            "range": 150,
            "verbal": True,
            "somatic": True,
            "material": False,
            "duration": "instantaneous",
            "concentration": False,
            "ritual": False,
            "classes": [{"name": "Wizard", "key": "srd-2024_wizard"}],
        }
    )
    assert spell.fields == {
        "level": 3,
        "school": "evocation",
        "casting_time": "action",
        "range": "150 feet",
        "components": ["V", "S"],
        "duration": "instantaneous",
        "concentration": False,
        "ritual": False,
        "classes": ["wizard"],
    }
    # v2 files conditions under its own "core" document with one text per
    # ruleset; the SRD 5.2.1's is the one shown.
    condition = open5e.map_record(
        {
            "key": "exhaustion",
            "name": "Exhaustion",
            "document": {"key": "core"},
            "descriptions": [
                {"desc": "Older wording.", "document": "srd-2014"},
                {"desc": "Each level is -2 to D20 Tests.", "document": "srd-2024"},
            ],
        }
    )
    assert condition.kind == "condition"
    assert condition.body_md == "Each level is -2 to D20 Tests."
    assert condition.fields == {"value": True}


# ── A native record's fields, through the pipeline ────────────────────────────


def _native(tmp_path, records, name="native.json"):
    path = tmp_path / name
    path.write_bytes(json_array_bytes(records))
    meta, stream = QuestboardAdapter().read(path, system_hint="pf2e")
    return meta, list(stream)


def test_a_native_record_carries_its_fields(tmp_path):
    _meta, [record] = _native(
        tmp_path,
        [{"kind": "item", "name": "Hook", "fields": {"category": "gear", "bulk": 0.1}}],
    )
    assert record.fields == {"category": "gear", "bulk": 0.1}


async def test_the_pipeline_keeps_good_fields_and_demotes_bad_ones(
    db, game_systems, tmp_path
):
    meta, records = _native(
        tmp_path,
        [
            {
                "kind": "item",
                "name": "Hook",
                "fields": {"category": "gear", "bulk": 0.1},
            },
            {"kind": "class", "name": "Oddity", "fields": {"hit_die": "d10"}},
            {"kind": "item", "name": "Odder", "fields": "not an object"},
        ],
    )
    outcome = await import_service.normalise(
        db, meta, records, system=game_systems["pf2e"], default_visibility="members"
    )
    by_name = {row["name"]: row for row in outcome.rows}
    assert by_name["Hook"]["fields"] == {"category": "gear", "bulk": 0.1}
    assert by_name["Oddity"]["fields"] == {}
    assert by_name["Oddity"]["extra"]["unvalidated_fields"] == {"hit_die": "d10"}
    assert by_name["Odder"]["extra"]["unvalidated_fields"] == "not an object"
    assert any("fields.hit_die" in w for w in outcome.warnings)
    assert any("not an object" in w for w in outcome.warnings)


async def _import_bytes(db, system, data: bytes, filename: str) -> ContentPack:
    pack, warnings, mode = await import_service.import_pack(
        db,
        data=data,
        filename=filename,
        url=None,
        scope="instance",
        campaign_id=None,
        system_key=system,
        format_hint=None,
        default_visibility="members",
        user=None,
        affirmed=True,
        affirmation_version=AFFIRMATION_VERSION,
    )
    assert mode == "sync"
    assert warnings == []
    return pack


async def test_fields_round_trip_through_export(db, game_systems):
    records = [
        {
            "kind": "item",
            "slug": "hook",
            "name": "Hook",
            "fields": {"category": "gear", "bulk": 0.1},
        }
    ]
    pack = await _import_bytes(
        db,
        "pf2e",
        qbpack_bytes(records, pack_manifest=manifest(system_key="pf2e")),
        "hooks.qbpack",
    )
    data, _manifest = await export_pack(db, pack)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        line = archive.read("records.jsonl").decode("utf-8").splitlines()[0]
    assert json.loads(line)["fields"] == {"category": "gear", "bulk": 0.1}


# ── The mini character packs ──────────────────────────────────────────────────

#: Kinds whose every record in a mini pack must carry fields.
FIELDED = (
    "item",
    "feat",
    "spell",
    "class",
    "ancestry",
    "heritage",
    "background",
    "condition",
)


@pytest.mark.parametrize("system", sorted(MINI_PACK_FOR))
def test_every_mini_pack_record_fits_its_kind(system):
    records = mini_pack_records(system)
    assert 55 <= len(records) <= 75
    kinds = {record["kind"] for record in records}
    assert {
        "class",
        "ancestry",
        "background",
        "feat",
        "item",
        "spell",
        "condition",
    } <= kinds
    for record in records:
        assert record["kind"] in KINDS
        if record["kind"] in FIELDED:
            clean, problem = check(record["kind"], record["fields"])
            assert problem is None, (record["name"], problem)
            assert clean, record["name"]


@pytest.mark.parametrize("system", sorted(MINI_PACK_FOR))
def test_a_mini_pack_names_no_setting(system):
    """Mechanics only: the ORC excludes a setting's proper nouns, and the
    5e pack keeps to the SRD 5.2.1's. A few that would be easy to let in."""
    blob = json.dumps(mini_pack_records(system)).lower()
    for noun in (
        "golarion",
        "absalom",
        "varisia",
        "cheliax",
        "iomedae",
        "sarenrae",
        "desna",
        "pharasma",
        "gorum",
        "abadar",
        "inner sea",
        "pathfinder society",
        "faerûn",
        "faerun",
        "greyhawk",
        "waterdeep",
        "baldur",
        "mordenkainen",
        "tasha",
        "bigby",
    ):
        assert noun not in blob, noun


async def _import_mini(db, system: str) -> dict[tuple[str, str], ReferenceEntry]:
    data, filename = mini_pack_bytes(system)
    pack = await _import_bytes(db, system, data, filename)
    rows = (
        (
            await db.execute(
                select(ReferenceEntry).where(ReferenceEntry.pack_id == pack.id)
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == len(mini_pack_records(system))
    for row in rows:
        assert "unvalidated_fields" not in (row.extra or {})
    assert pack.licence["notice"]
    return {(row.kind, row.slug): row for row in rows}


def _with_pack_reference(
    fixture: dict, rows: dict[tuple[str, str], ReferenceEntry]
) -> dict:
    """The fixture, with every reference record it names by slug replaced by
    the imported pack's own fields."""
    doc = copy.deepcopy(fixture)
    for key, record in (doc.get("reference") or {}).items():
        row = rows[(record["kind"], record["slug"])]
        assert row.kind == record["kind"]
        # Only the fields: the names the fixtures expect are their own.
        doc["reference"][key] = {**record, "fields": row.fields}
    return doc


def _evaluate(doc: dict) -> dict:
    definition = load_builtin(doc["definition"])
    sheet = {k: doc.get(k) for k in ("data", "entries", "resources", "overrides")}
    return evaluate(definition, sheet, doc.get("reference"), doc.get("ext"))["values"]


def _fixture(name: str) -> dict:
    return json.loads((BUILTIN / name).read_text(encoding="utf-8"))


async def test_the_pf2e_mini_pack_makes_ossians_numbers(db, game_systems):
    rows = await _import_mini(db, "pf2e")
    fixture = _fixture("pf2e/fixtures/ossian-vale-level-6.json")
    values = _evaluate(_with_pack_reference(fixture, rows))
    expect = fixture["expect"]["values"]
    for path in (
        "ac",
        "armor.category",
        "armor.dex_cap",
        "armor.item",
        "armor.check_penalty",
        "armor.speed_penalty",
        "bulk.total",
        "bulk.encumbered",
        "invested.count",
        "speed.total",
        "skills.acrobatics.total",
        "skills.stealth.total",
    ):
        assert values[path] == expect[path], path
    # The Strikes: the rapier's runes are the row's override, the shortbow's
    # entry is gone (its snapshot), the dagger is the pack's.
    for got, want in zip(values["strikes"], expect["strikes"], strict=True):
        for key in ("name", "kind", "attack", "map2", "map3", "damage", "traits"):
            assert got[key] == want[key], (want["name"], key)
    potion = values["actions_from.items"][0]
    assert (potion["name"], potion["cost"], potion["qty"]) == (
        "Healing potion (minor)",
        "one",
        2,
    )


async def test_the_5e_mini_pack_makes_tams_numbers(db, game_systems):
    rows = await _import_mini(db, "dnd5e")
    fixture = _fixture("dnd5e/fixtures/tam-ridley-level-3.json")
    values = _evaluate(_with_pack_reference(fixture, rows))
    expect = fixture["expect"]["values"]
    for path in (
        "ac",
        "ac.armor",
        "ac.dex",
        "ac.shield",
        "hit_die",
        "hit_die.name",
        "hp.max",
        "armor_worn",
        "attacks",
        "carrying.weight",
        "speed",
    ):
        assert values[path] == expect[path], path


async def test_the_5e_mini_pack_makes_the_rogues_numbers(db, game_systems):
    """The standard-array rogue reads rapier, shortbow, dagger, greataxe and
    leather armour — finesse, ranged, thrown and an untrained martial."""
    rows = await _import_mini(db, "dnd5e")
    fixture = _fixture("dnd5e/fixtures/rogue-level-1-standard-array.json")
    values = _evaluate(_with_pack_reference(fixture, rows))
    for path, want in fixture["expect"]["values"].items():
        if path.startswith(("ac", "attacks", "armor_worn", "carrying")):
            assert values[path] == want, path
