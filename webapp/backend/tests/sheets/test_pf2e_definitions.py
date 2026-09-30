"""The Pathfinder 2e (Remaster) definitions (lane 11 PR 5a, #737; contract
§3.2, §3.5, §4 row 5a).

Both built-in definitions validate with no errors and no warnings, every
fixture under ``builtin/pf2e/fixtures/`` passes (they carry the drawing's own
numbers), the creature block can take over every key of today's stat blocks
(``legacy_map``) and be made from a character (``project_from``), and the
licence and setting-noun rules of the spec's §8 hold.
"""

from __future__ import annotations

import copy
import json
import re

import pytest

from app.sheets.evaluator import evaluate
from app.sheets.validator import BUILTIN_DIR, load_builtin, run_fixture, validate

PF2E = BUILTIN_DIR / "pf2e"
FIXTURES = sorted((PF2E / "fixtures").glob("*.json"))
LEGACY_SCHEMA = BUILTIN_DIR.parents[1] / "game_systems" / "pf2e" / "schema_v1.json"


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _fixtures_for(kind: str) -> dict:
    return {
        p.name: doc
        for p in FIXTURES
        if (doc := _load(p)).get("definition") in (None, f"pf2e/{kind}")
    }


def _fixture(name: str) -> dict:
    return _load(PF2E / "fixtures" / name)


# ── Validation and fixtures ──────────────────────────────────────────────────


@pytest.mark.parametrize("kind", ["character", "creature"])
def test_the_pf2e_definitions_validate_clean(kind):
    fixtures = _fixtures_for(kind)
    report = validate(
        load_builtin(f"pf2e/{kind}"),
        fixtures=fixtures,
        expect_system="pf2e",
        expect_kind=kind,
    )
    result = report.to_dict()
    assert result["errors"] == []
    assert result["warnings"] == []
    assert result["fixtures"]["failed"] == 0, result["fixtures"]["failures"]
    assert result["fixtures"]["passed"] == len(fixtures) >= 2
    assert report.ok


@pytest.mark.parametrize("path", FIXTURES, ids=[p.stem for p in FIXTURES])
def test_pf2e_fixture(path):
    doc = _load(path)
    assert doc.get("name") and doc.get("description"), "a fixture says what it is"
    assert doc.get("definition") in ("pf2e/character", "pf2e/creature")
    assert run_fixture(doc, file=path.name) == []


def test_there_are_at_least_six_fixtures_covering_both_kinds():
    kinds = [_load(p)["definition"] for p in FIXTURES]
    assert len(FIXTURES) >= 6
    assert "pf2e/character" in kinds and "pf2e/creature" in kinds


def test_the_drawings_statistics_still_is_pinned():
    """Guards the fixture itself: loosening Ossian's expectations would let a
    wrong definition through, so the drawn numbers are named here too."""
    expect = _fixture("ossian-vale-level-6.json")["expect"]
    values = expect["values"]
    drawn = {
        "ac": 23,
        "hp.max": 68,
        "saves.fortitude.total": 12,
        "saves.reflex.total": 16,
        "saves.will.total": 12,
        "perception.total": 12,
        "class_dc.total": 22,
        "bulk.total": 4.9,
        "bulk.encumbered_at": 5,
        "bulk.max": 10,
        "invested.count": 1,
        "invested.max": 10,
    }
    for path, value in drawn.items():
        assert values[path] == value, path
    assert values["strikes"][0]["attack"] == 13
    assert values["strikes"][0]["damage"] == "2d6+4 P"
    assert len([k for k in values if k.startswith("skills.")]) == 16
    assert expect["derivations"]["ac"] == [
        ["10", 10],
        ["Dex", 4],
        ["Prof", 8, "Trained, light"],
        ["Item", 1],
    ]
    frightened = _fixture("ossian-vale-frightened-off-guard.json")["expect"]
    assert frightened["values"]["saves.reflex.total"] == 15
    assert frightened["modifiers"]["ac"] == [
        ["Frightened 1", -1, True],
        ["Off-guard", -2, True],
    ]
    # The varying attribute term reads as drawn ("Dex 4"), HP reads by level.
    derivations = expect["derivations"]
    assert derivations["class_dc.total"][1] == ["Dex", 4]
    assert derivations["strikes[0].attack"][0] == ["Dex", 4]
    assert derivations["hp.max"] == [
        ["Ancestry", 8],
        ["6 levels", 60, "Class 8 + Con 2 each"],
    ]


# ── The creature block: legacy stat blocks, projection, drafts, reveal ─────


def test_legacy_map_covers_every_key_of_the_old_pf2e_schema():
    schema = _load(LEGACY_SCHEMA)
    keys = {
        field["key"]
        for entity in schema.values()
        for group in entity["groups"]
        for field in group["fields"]
    }
    legacy_map = load_builtin("pf2e/creature")["legacy_map"]
    assert len(keys) == 12
    assert set(legacy_map) == keys


def test_a_character_projects_to_a_block():
    """Every ``project_from.character`` expression resolves against the
    character definition, and Ossian projects to the drawing's numbers
    ("level 6, AC 23, HP 68, the strikes with their numbers")."""
    character = load_builtin("pf2e/character")
    creature = load_builtin("pf2e/creature")
    mapping = creature["project_from"]["character"]
    probe = copy.deepcopy(character)
    names = {}
    for i, (target, src) in enumerate(mapping.items()):
        assert target in creature["fields"] or re.fullmatch(
            r"(abilities\.\w+\.mod|saves\.\w+\.value|hp\.max)", target
        ), target
        names[f"projected.{i}"] = target
        probe["fields"][f"projected.{i}"] = {"type": "computed", "expr": src}
    report = validate(probe)
    assert [i.to_dict() for i in report.errors] == []

    doc = _fixture("ossian-vale-level-6.json")
    sheet = {k: doc.get(k) for k in ("data", "entries", "resources", "overrides")}
    result = evaluate(probe, sheet, doc.get("reference"), doc.get("ext"))
    assert result["errors"] == []
    block = {names[k]: v for k, v in result["values"].items() if k in names}
    assert block["name"] == "Ossian Vale"
    assert block["level"] == 6
    assert block["ac"] == 23
    assert block["hp.max"] == 68
    assert block["perception"] == 12
    assert block["saves.reflex.value"] == 16
    assert block["abilities.dex.mod"] == 4
    assert [(s["name"], s["attack"], s["damage"]) for s in block["strikes"]] == [
        ("+1 striking rapier", 13, "2d6+4 P"),
        ("Shortbow", 12, "1d6 P"),
        ("Dagger", 12, "1d4+4 P/S"),
    ]
    assert {"name": "Stealth", "value": 16} in block["skills"]
    assert block["lores"][0] == {"name": "Sailing Lore", "value": 9}
    assert "Nimble Dodge" in [a["name"] for a in block["defensive_abilities"]]
    assert "Sneak Attack 2d6" in [a["name"] for a in block["offensive_abilities"]]


def test_gm_notes_are_never_revealed_and_drafts_name_real_fields():
    creature = load_builtin("pf2e/creature")
    assert creature["fields"]["gm_notes"]["audience"] == "gm"
    revealed = {f for group in creature["reveal"] for f in group["fields"]}
    assert "gm_notes" not in revealed
    drawn_checklist = {
        "identity",
        "perception",
        "languages",
        "skills",
        "attributes",
        "defenses",
        "strikes_names",
        "strikes_numbers",
        "abilities",
    }
    assert drawn_checklist <= {group["id"] for group in creature["reveal"]}
    assert "gm_notes" not in creature["draft_fields"]
    assert (
        "strikes" in creature["draft_fields"] and "hp.max" in creature["draft_fields"]
    )


def test_the_block_is_in_monster_core_order():
    block = load_builtin("pf2e/creature")["views"]["block"]
    labels = [
        item["type"] if item["type"] == "heading" else item.get("label") or item["type"]
        for item in block
    ]
    order = [
        "heading",
        "traits",
        "Perception",
        "Languages",
        "Skills",
        "inline",
        "Items",
        "saves",
        "HP",
        "Speed",
        "Strikes",
        "Spells",
    ]
    positions = [labels.index(name) for name in order]
    assert positions == sorted(positions)


# ── The character: the parts that are not numbers ───────────────────────────


def test_the_sheet_has_the_four_drawn_pages():
    character = load_builtin("pf2e/character")
    pages = character["views"]["sheet"]
    assert [p["page"] for p in pages] == [
        "Statistics",
        "Abilities & inventory",
        "Notes & actions",
        "Spells",
    ]
    assert pages[3].get("when"), "the Spells page is only for a caster"
    assert all(p.get("when") is None for p in pages[:3])


def test_basic_actions_have_costs_and_there_is_nothing_to_roll():
    character = load_builtin("pf2e/character")
    basic = {a["name"]: a for a in character["actions"]["basic"]}
    for name in (
        "Stride",
        "Step",
        "Strike",
        "Interact",
        "Seek",
        "Hide",
        "Sneak",
        "Take Cover",
        "Escape",
        "Ready",
        "Aid",
    ):
        assert name in basic, name
    for action in basic.values():
        assert action["cost"] in ("one", "two", "three", "free", "reaction")
        assert action["text"]
    # D85: no dice in play; PF2e creation has boosts, not rolls.
    methods = [m for gen in character["generators"].values() for m in gen["methods"]]
    assert [m["kind"] for m in methods] == ["boosts"]
    assert methods[0]["steps"] == ["ancestry", "background", "class", "free"]
    assert (methods[0]["free"], methods[0]["cap"], methods[0]["partial_above"]) == (
        4,
        4,
        4,
    )


def test_levels_one_to_twenty_and_xp_that_resets():
    character = load_builtin("pf2e/character")
    levels = character["levels"]
    assert sorted(levels, key=int) == [str(n) for n in range(1, 21)]
    assert [n for n, lv in levels.items() if lv.get("boosts")] == [
        "5",
        "10",
        "15",
        "20",
    ]
    general = [
        n
        for n, lv in levels.items()
        if {"kind": "feat", "category": "general"} in lv.get("choose", [])
    ]
    assert general == ["3", "7", "11", "15", "19"]
    increases = {
        n: c["max_rank"]
        for n, lv in levels.items()
        for c in lv.get("choose", [])
        if c["kind"] == "skill_increase"
    }
    assert increases["3"] == "Expert" and increases["7"] == "Master"
    assert increases["15"] == "Legendary" and "2" not in increases
    assert all(
        levels[str(n)]["hp"] == "@class.hp + @abilities.con.mod" for n in range(2, 21)
    )
    adv = character["advancement"]
    assert (adv["kind"], adv["mode"]) == ("xp", "reset")
    assert character["tables"]["advancement"]["xp_per_level"] == 1000


def test_rests_and_hero_points_at_session_start():
    rests = load_builtin("pf2e/character")["rests"]
    assert set(rests) == {"daily", "refocus", "session"}
    assert {"op": "set", "path": "hero", "value": "1"} in rests["session"]["ops"]
    assert any(op.get("path") == "focus" for op in rests["refocus"]["ops"])


def test_reminders_carry_the_proficiency_table():
    reminders = load_builtin("pf2e/character")["reminders"]
    proficiency = next(r for r in reminders if r["title"] == "Proficiency")
    assert proficiency["text"].startswith("Untrained +0 · Trained 2 + level")


# ── Licensing (spec §8) ─────────────────────────────────────────────────────

# Setting proper nouns that must never appear in a first-party definition.
SETTING_NOUNS = (
    "Golarion",
    "Absalom",
    "Varisia",
    "Cheliax",
    "Taldor",
    "Andoran",
    "Osirion",
    "Rahadoum",
    "Iomedae",
    "Sarenrae",
    "Desna",
    "Pharasma",
    "Gorum",
    "Aroden",
    "Abadar",
    "Asmodeus",
    "Lamashtu",
    "Rovagug",
    "Calistria",
    "Cayden",
    "Erastil",
    "Gozreh",
    "Irori",
    "Nethys",
    "Norgorber",
    "Shelyn",
    "Torag",
    "Urgathoa",
    "Zon-Kuthon",
    "Lost Omens",
    "Pathfinder Society",
    "Hellknight",
    "Aspis",
)


@pytest.mark.parametrize("kind", ["character", "creature"])
def test_orc_notice_and_no_setting_nouns(kind):
    definition = load_builtin(f"pf2e/{kind}")
    licence = definition["sheet"]["licence"]
    assert licence["id"] == "orc"
    assert "ORC License" in licence["notice"]
    assert "Paizo Inc." in licence["notice"]
    text = (PF2E / f"{kind}.json").read_text(encoding="utf-8").lower()
    for noun in SETTING_NOUNS:
        assert noun.lower() not in text, noun


def test_deity_is_free_text():
    assert load_builtin("pf2e/character")["fields"]["deity"]["type"] == "str"
