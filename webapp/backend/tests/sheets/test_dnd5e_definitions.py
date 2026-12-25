"""The built-in D&D 5e (SRD 5.2.1) definitions (lane 11 PR 5b, #737; D220).

Both definitions validate with no errors and no warnings, every fixture under
``builtin/dnd5e/fixtures/`` evaluates to what it expects (the lane 9
drawing's Tam Ridley among them), and the pieces the evaluator does not
check — the licence sentence, the legacy stat-block keys, the projection
from a character, the generators and the level table — are pinned here.
"""

from __future__ import annotations

import copy
import json
import random
from pathlib import Path

import pytest

from app.sheets import dice
from app.sheets import expr as E
from app.sheets.evaluator import _Run, compile_definition
from app.sheets.validator import BUILTIN_DIR, load_builtin, run_fixture, validate

DND5E = BUILTIN_DIR / "dnd5e"
FIXTURE_DIR = DND5E / "fixtures"
FIXTURES = {
    p.name: json.loads(p.read_text(encoding="utf-8"))
    for p in sorted(FIXTURE_DIR.glob("*.json"))
}
LEGACY_SCHEMA = (
    Path(E.__file__).parent.parent / "game_systems" / "dnd5e" / "schema_v1.json"
)
SRD_NOTICE = (
    'This work includes material from the System Reference Document 5.2.1 ("SRD 5.2.1") '
    "by Wizards of the Coast LLC, available at https://www.dndbeyond.com/srd. The SRD 5.2.1 "
    "is licensed under the Creative Commons Attribution 4.0 International License, available "
    "at https://creativecommons.org/licenses/by/4.0/legalcode."
)


def _fixtures_for(kind: str) -> dict[str, dict]:
    return {n: f for n, f in FIXTURES.items() if f["definition"] == f"dnd5e/{kind}"}


def _run(definition: dict, fixture: dict) -> _Run:
    """An evaluation of one fixture's sheet, for reading what ``values``
    does not carry (a resource's current value) or evaluating an expression
    over the sheet (``project_from``)."""
    sheet = {k: fixture.get(k) for k in ("data", "entries", "resources", "overrides")}
    return _Run(
        compile_definition(definition),
        sheet,
        fixture.get("reference") or {},
        fixture.get("ext") or {},
    )


# ── Validation and fixtures ─────────────────────────────────────────────────


@pytest.mark.parametrize("kind", ["character", "creature"])
def test_the_5e_definitions_validate_clean_with_their_fixtures(kind):
    definition = load_builtin(f"dnd5e/{kind}")
    mine = _fixtures_for(kind)
    report = validate(
        definition, fixtures=mine, expect_system="dnd5e", expect_kind=kind
    ).to_dict()
    assert report["errors"] == []
    assert report["warnings"] == []
    assert report["fixtures"]["failures"] == []
    assert report["fixtures"]["passed"] == len(mine)
    assert report["ok"]


def test_there_are_enough_fixtures_and_each_names_its_definition():
    assert len(FIXTURES) >= 6
    assert len(_fixtures_for("character")) >= 6
    assert len(_fixtures_for("creature")) >= 2
    for name, doc in FIXTURES.items():
        assert doc.get("definition") in ("dnd5e/character", "dnd5e/creature"), name
        assert doc.get("name") and doc.get("description"), name


@pytest.mark.parametrize("name", sorted(FIXTURES))
def test_each_fixture_passes(name):
    assert run_fixture(FIXTURES[name], file=name) == []


def test_a_wrong_expectation_fails():
    """The fixtures are not vacuous: Tam's AC is 18, and 19 is refused."""
    doc = copy.deepcopy(FIXTURES["tam-ridley-level-3.json"])
    doc["expect"]["values"]["ac"] = 19
    failures = run_fixture(doc, file="mutated")
    assert [f["path"] for f in failures] == ["values.ac"]


def test_the_system_key_is_the_existing_game_system_folder():
    assert LEGACY_SCHEMA.is_file()
    for kind in ("character", "creature"):
        assert load_builtin(f"dnd5e/{kind}")["sheet"]["system"] == "dnd5e"


# ── Tam Ridley, as drawn ────────────────────────────────────────────────────


def test_tam_ridleys_hot_values_as_drawn():
    """HP 24 of 31, 2 of 3 Hit Point Dice (d10), no death saves marked —
    the hot half, which ``values`` does not carry."""
    definition = load_builtin("dnd5e/character")
    run = _run(definition, FIXTURES["tam-ridley-level-3.json"])
    assert run.get("hp.current") == 24
    assert run.get("hp.max") == 31
    assert run.get("hp.temp") == 0
    assert run.get("hit_dice.current") == 2
    assert run.get("hit_dice.max") == 3
    assert run.get("hit_die.name") == "d10"
    assert run.get("death_saves.successes") == 0
    assert run.get("death_saves.failures") == 0


# ── Licence (spec §8) ───────────────────────────────────────────────────────


@pytest.mark.parametrize("kind", ["character", "creature"])
def test_the_srd_attribution_sentence_is_exact(kind):
    licence = load_builtin(f"dnd5e/{kind}")["sheet"]["licence"]
    assert licence["id"] == "cc-by-4.0"
    assert licence["url"] == "https://creativecommons.org/licenses/by/4.0/legalcode"
    assert licence["notice"] == SRD_NOTICE


def test_nothing_comes_from_5etools():
    for path in [*DND5E.glob("*.json"), *FIXTURE_DIR.glob("*.json")]:
        assert "5etools" not in path.read_text(encoding="utf-8").lower(), path


# ── The creature: legacy keys and the projection ────────────────────────────


def test_the_legacy_map_covers_every_key_of_the_old_5e_schema():
    legacy = json.loads(LEGACY_SCHEMA.read_text(encoding="utf-8"))
    keys = {
        field["key"]
        for kind in legacy.values()
        for group in kind["groups"]
        for field in group["fields"]
    }
    legacy_map = load_builtin("dnd5e/creature")["legacy_map"]
    assert keys == set(legacy_map)


def test_project_from_reads_real_character_paths():
    character = compile_definition(load_builtin("dnd5e/character"))
    for path, src in load_builtin("dnd5e/creature")["project_from"][
        "character"
    ].items():
        compiled = E.compile_expr(src)
        for node in compiled.paths():
            _, issue = character.resolve(node)
            assert issue is None, (path, src, issue and issue.message)


def test_projecting_tam_gives_the_projected_block_fixture():
    character = load_builtin("dnd5e/character")
    creature = load_builtin("dnd5e/creature")
    run = _run(character, FIXTURES["tam-ridley-level-3.json"])
    projected = {}
    for path, src in creature["project_from"]["character"].items():
        value = E.compile_expr(src).evaluate(run)
        if value is not None:
            projected[path] = E.normalise(value)
    assert projected == FIXTURES["creature-projected-from-tam.json"]["data"]


# ── Creation and levelling ──────────────────────────────────────────────────


def _methods(definition: dict, generator: str) -> dict[str, dict]:
    return {m["id"]: m for m in definition["generators"][generator]["methods"]}


def test_ability_score_generators():
    methods = _methods(load_builtin("dnd5e/character"), "abilities.*.score")
    assert methods["standard_array"]["values"] == [15, 14, 13, 12, 10, 8]
    assert methods["standard_array"]["assign"] == "free"
    buy = methods["point_buy"]
    assert (buy["budget"], buy["floor"], buy["ceil"]) == (27, 8, 15)
    assert buy["cost"] == {
        "8": 0,
        "9": 1,
        "10": 2,
        "11": 3,
        "12": 4,
        "13": 5,
        "14": 7,
        "15": 9,
    }
    # The drawing's point-buy still: 15, 14, 13, 8, 12, 10 spends all 27.
    assert sum(buy["cost"][str(v)] for v in (15, 14, 13, 8, 12, 10)) == 27
    roll = methods["roll"]
    assert (roll["expr"], roll["times"], roll["reroll"]) == ("4d6kh3", 6, "none")
    result = dice.roll(roll["expr"], rng=random.Random(7))
    kept = [d for d in result["terms"][0]["dice"] if not d["dropped"]]
    dropped = [d for d in result["terms"][0]["dice"] if d["dropped"]]
    assert len(kept) == 3 and len(dropped) == 1
    assert dropped[0]["value"] <= min(d["value"] for d in kept)
    assert result["total"] == sum(d["value"] for d in kept)


def test_the_standard_array_fixture_uses_the_array():
    doc = FIXTURES["rogue-level-1-standard-array.json"]
    scores = sorted(
        (v for k, v in doc["data"].items() if k.endswith(".score")), reverse=True
    )
    assert scores == [15, 14, 13, 12, 10, 8]


def test_hit_points_at_a_new_level_roll_or_take_the_fixed_value():
    definition = load_builtin("dnd5e/character")
    methods = _methods(definition, "hp_levels")
    rolled = dice.roll(
        methods["roll"]["expr"],
        rng=random.Random(1),
        resolve=lambda p: 10 if p == "hit_die" else None,
    )
    assert rolled["resolved"] == "1d10"
    assert 1 <= rolled["total"] <= 10
    fixed = E.evaluate_in_context(methods["fixed"]["expr"], {"data": {"hit_die": 10}})
    assert fixed == 6  # the drawing: "take the fixed 6"


def test_levels_one_to_twenty():
    definition = load_builtin("dnd5e/character")
    levels = definition["levels"]
    assert set(levels) == {str(n) for n in range(2, 21)}
    for n, level in levels.items():
        assert level["hp"] == {"generator": "hp_levels"}, n
    asi = sorted(
        int(n)
        for n, level in levels.items()
        if any(c["kind"] == "asi_or_feat" for c in level.get("choose", []))
    )
    assert asi == [4, 8, 12, 16, 19]
    xp = definition["tables"]["xp_levels"]
    assert [xp[str(n)] for n in (1, 2, 3, 4, 5, 20)] == [
        0,
        300,
        900,
        2700,
        6500,
        355000,
    ]
    assert all(xp[str(n)] < xp[str(n + 1)] for n in range(1, 20))
    assert definition["advancement"]["mode"] == "cumulative"
    for level in range(1, 21):
        pb = E.evaluate_in_context(
            definition["fields"]["proficiency_bonus"]["expr"],
            {"data": {"level": level}},
        )
        assert pb == 2 + (level - 1) // 4


def test_full_caster_slots_match_the_srd_table():
    tables = load_builtin("dnd5e/character")["tables"]
    expected = {
        1: [2],
        2: [3],
        3: [4, 2],
        4: [4, 3],
        5: [4, 3, 2],
        6: [4, 3, 3],
        7: [4, 3, 3, 1],
        8: [4, 3, 3, 2],
        9: [4, 3, 3, 3, 1],
        10: [4, 3, 3, 3, 2],
        11: [4, 3, 3, 3, 2, 1],
        12: [4, 3, 3, 3, 2, 1],
        13: [4, 3, 3, 3, 2, 1, 1],
        14: [4, 3, 3, 3, 2, 1, 1],
        15: [4, 3, 3, 3, 2, 1, 1, 1],
        16: [4, 3, 3, 3, 2, 1, 1, 1],
        17: [4, 3, 3, 3, 2, 1, 1, 1, 1],
        18: [4, 3, 3, 3, 3, 1, 1, 1, 1],
        19: [4, 3, 3, 3, 3, 2, 1, 1, 1],
        20: [4, 3, 3, 3, 3, 2, 2, 1, 1],
    }
    context = {"tables": tables}
    for level, slots in expected.items():
        got = [
            E.evaluate_in_context(f'step("spell_slots_{n}", {level})', context)
            for n in range(1, 10)
        ]
        assert got == slots + [0] * (9 - len(slots)), level


def test_rests_and_basic_actions():
    definition = load_builtin("dnd5e/character")
    long_ops = {(op["op"], op.get("path")) for op in definition["rests"]["long"]["ops"]}
    # SRD 5.2.1: a Long Rest gives back all Hit Points and all spent Hit Point Dice.
    assert ("restore", "hp") in long_ops
    assert ("restore", "hit_dice") in long_ops
    assert ("restore", "spell_slots.*") in long_ops
    short_ops = {
        (op["op"], op.get("path")) for op in definition["rests"]["short"]["ops"]
    }
    assert ("spend", "hit_dice") in short_ops
    names = [a["name"] for a in definition["actions"]["basic"]]
    assert names == [
        "Attack",
        "Dash",
        "Disengage",
        "Dodge",
        "Help",
        "Hide",
        "Influence",
        "Magic",
        "Ready",
        "Search",
        "Study",
        "Utilize",
    ]
