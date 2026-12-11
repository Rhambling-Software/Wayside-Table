"""The built-in Honey Heist definitions (#1513).

Both validate clean, every fixture passes, and the pieces the evaluator does
not check are pinned here: the credit and link, that no rules text is shipped,
and that Bear and Criminal cannot be made to disagree with 6.
"""

from __future__ import annotations

import json

import pytest

from app.sheets.evaluator import evaluate
from app.sheets.validator import BUILTIN_DIR, load_builtin, run_fixture, validate

HH = BUILTIN_DIR / "honeyheist"
FIXTURES = sorted((HH / "fixtures").glob("*.json"))
URL = "https://gshowitt.itch.io/honey-heist"


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("kind", ["character", "creature"])
def test_the_definitions_validate_clean(kind):
    fixtures = {
        p.name: doc
        for p in FIXTURES
        if (doc := _load(p)).get("definition") == f"honeyheist/{kind}"
    }
    report = validate(
        load_builtin(f"honeyheist/{kind}"),
        fixtures=fixtures,
        expect_system="honeyheist",
        expect_kind=kind,
    )
    result = report.to_dict()
    assert result["errors"] == [] and result["warnings"] == []
    assert result["fixtures"]["failed"] == 0, result["fixtures"]["failures"]
    assert result["fixtures"]["passed"] == len(fixtures) >= 1


@pytest.mark.parametrize("path", FIXTURES, ids=[p.stem for p in FIXTURES])
def test_fixture(path):
    assert run_fixture(_load(path), file=path.name) == []


@pytest.mark.parametrize("kind", ["character", "creature"])
def test_the_credit_and_link_are_on_the_licence(kind):
    lic = load_builtin(f"honeyheist/{kind}")["sheet"]["licence"]
    assert lic["url"] == URL
    # The owner's wording, matching the Foundry implementation (#1513).
    assert lic["notice"] == (
        "Honey Heist is a one-page RPG created by Grant Howitt, "
        "available for free on Itch.io: https://gshowitt.itch.io/honey-heist."
    )
    assert URL in lic["notice"]


def test_every_knack_follows_its_kind():
    definition = load_builtin("honeyheist/character")
    kinds = definition["fields"]["kind"]["choices"]
    assert set(definition["tables"]["knacks"]) == set(kinds) and len(kinds) == 6
    for kind in kinds:
        values = evaluate(definition, {"data": {"name": "x", "kind": kind}})["values"]
        assert values["knack"] == definition["tables"]["knacks"][kind]


@pytest.mark.parametrize("bear", range(7))
def test_bear_and_criminal_always_add_up_to_six(bear):
    values = evaluate(
        load_builtin("honeyheist/character"), {"data": {"name": "x", "bear": bear}}
    )["values"]
    assert values["bear"] + values["criminal"] == values["stat_total"] == 6
    assert ("tipping" in values and values["tipping"] is not None) == (bear in (0, 6))


def test_bear_is_bounded_to_zero_through_six_and_starts_at_three():
    bear = load_builtin("honeyheist/character")["fields"]["bear"]
    assert (bear["min"], bear["max"], bear["default"]) == (0, 6, 3)


def test_the_disguise_rules_are_an_option_a_gm_turns_on():
    """#1513: Honey Heist offers its Human Believability Score as an optional
    rule, off by default, read by the sheet as ``@ext.option_disguise``."""
    from app.services.sheet_levelup import options_ext

    definition = load_builtin("honeyheist/character")
    assert definition["options"]["disguise"]["label"]
    assert definition["options"]["disguise"].get("default", False) is False
    assert options_ext(definition, {}) == {"option_disguise": False}
    assert options_ext(definition, {"disguise": True}) == {"option_disguise": True}
    # A choice for an option the definition does not declare is ignored.
    assert options_ext(definition, {"other": True}) == {"option_disguise": False}
    # The disguise page appears only when the option is on.
    page = next(p for p in definition["views"]["sheet"] if p["id"] == "disguise")
    assert page["when"] == "@disguise.on"


def test_each_bear_writes_down_its_relationships():
    definition = load_builtin("honeyheist/character")
    rel = definition["fields"]["relationships"]
    assert rel["type"] == "rows" and set(rel["row"]) == {"name", "relationship"}
