"""The evaluator beyond the shared fixtures: it never throws, it caches by
digest, and its compile finds what the validator reports (lane 11, §3.4)."""

from __future__ import annotations

import copy

import pytest

from app.sheets.evaluator import (
    CompiledDefinition,
    compile_definition,
    did_you_mean,
    evaluate,
    glob_match,
    levenshtein,
    values_equal,
)


def _definition(fields: dict, **extra) -> dict:
    return {
        "sheet": {
            "id": "t",
            "system": "test",
            "entity_kind": "character",
            "version": 1,
            "name": "T",
        },
        "fields": fields,
        **extra,
    }


def test_a_cycle_that_slipped_past_the_validator_is_null_not_a_crash():
    d = _definition(
        {
            "a": {"type": "computed", "expr": "@b + 1"},
            "b": {"type": "computed", "expr": "@a + 1"},
            "c": {"type": "computed", "expr": "5"},
        }
    )
    cd = compile_definition(d)
    assert [i.code for i in cd.issues] == ["cycle"]
    result = evaluate(d, {"data": {}})
    assert result["values"]["c"] == 5
    assert result["errors"], "a cycle is reported"
    assert all(e["code"] == "runtime" for e in result["errors"])


def test_a_when_that_reads_its_own_field_is_absent_not_a_crash():
    d = _definition({"x": {"type": "int", "when": "@x > 0"}})
    result = evaluate(d, {"data": {"x": 3}})
    assert result["absent"] == ["x"]
    assert {"path": "x", "code": "runtime"} in result["errors"]


def test_a_modifier_that_reads_its_own_target_is_skipped_with_an_error():
    d = _definition(
        {"ac": {"type": "computed", "expr": "10"}},
        modifiers=[{"label": "Loop", "target": "ac", "value": "@ac"}],
    )
    result = evaluate(d, {"data": {}})
    assert result["values"]["ac"] == 10
    assert result["errors"]


def test_bad_modifiers_carried_by_entries_are_skipped_and_reported():
    d = _definition(
        {
            "inv": {"type": "entries", "kinds": ["item"]},
            "ac": {"type": "computed", "expr": "10"},
        }
    )
    sheet = {
        "entries": [
            {
                "id": "r1",
                "field": "inv",
                "kind": "item",
                "ref": {"entry_id": "e1"},
            }
        ]
    }
    reference = {
        "e1": {
            "kind": "item",
            "name": "Cursed ring",
            "fields": {
                "modifiers": [
                    {"target": "ac", "value": "1d4"},
                    {"target": "ac", "value": "1 +"},
                    {"target": "ac", "value": "2", "mode": "explode"},
                    "not a modifier",
                    {"target": "ac", "value": "1", "stack": "item"},
                ]
            },
        }
    }
    result = evaluate(d, sheet, reference)
    assert result["values"]["ac"] == 11
    assert {e["path"] for e in result["errors"]} == {
        "entries[r1].modifiers[0]",
        "entries[r1].modifiers[1]",
        "entries[r1].modifiers[2]",
        "entries[r1].modifiers[3]",
    }
    assert result["derivations"]["ac"]["modifiers"] == [
        {
            "label": "Cursed ring",
            "value": 1,
            "stack": "item",
            "mode": "add",
            "applied": True,
        }
    ]


@pytest.mark.parametrize(
    "sheet",
    [
        None,
        {},
        {"data": None, "entries": None, "resources": None, "overrides": None},
        {"data": "nope", "entries": "nope", "resources": [], "overrides": 3},
        {
            "entries": [
                1,
                "x",
                None,
                {"field": 3, "ref": "x", "fields": [], "snapshot": 2},
            ]
        },
        {"resources": {"conditions": ["frightened"], "hp": "lots"}},
        {"resources": {"conditions": {"frightened": 2, "sick": None}}},
        {"data": {"lores": "not a list", "level": {"a": 1}}},
    ],
)
def test_malformed_sheets_never_raise(sheet):
    d = _definition(
        {
            "level": {"type": "int"},
            "lores": {"type": "rows", "row": {"name": {"type": "str"}}},
            "inv": {"type": "entries"},
            "hp": {"type": "resource", "max_expr": "@level * 2"},
            "total": {
                "type": "computed",
                "expr": "sum(@lores[*].rank) + @level + @hp + count(@inv[*])",
            },
            "fright": {"type": "computed", "expr": "@conditions.frightened.value"},
        }
    )
    result = evaluate(d, sheet, {"x": 1}, {"xp_awarded": "a lot"})
    assert set(result) == {"values", "derivations", "absent", "errors"}


def test_condition_given_as_a_bare_number_reads_as_its_value():
    d = _definition({"f": {"type": "computed", "expr": "@conditions.frightened.value"}})
    assert (
        evaluate(d, {"resources": {"conditions": {"frightened": 2}}})["values"]["f"]
        == 2
    )


def test_compile_is_cached_by_digest_and_evaluate_takes_a_compiled_definition():
    d = _definition({"x": {"type": "computed", "expr": "1"}})
    first = compile_definition(d)
    assert compile_definition(copy.deepcopy(d)) is first
    assert isinstance(first, CompiledDefinition)
    assert evaluate(first, {})["values"] == {"x": 1}
    changed = _definition({"x": {"type": "computed", "expr": "2"}})
    assert compile_definition(changed) is not first


def test_compile_orders_dependencies_first():
    d = _definition(
        {
            "c": {"type": "computed", "expr": "@b + 1"},
            "b": {"type": "computed", "expr": "@a + 1"},
            "a": {"type": "int"},
        }
    )
    order = compile_definition(d).order
    assert order.index("a") < order.index("b") < order.index("c")


def test_a_long_dependency_chain_evaluates_without_deep_recursion():
    fields = {"f0": {"type": "int", "default": 0}}
    for i in range(1, 1500):
        fields[f"f{i}"] = {"type": "computed", "expr": f"@f{i - 1} + 1"}
    # declared last-first, so evaluation relies on the topological order
    d = _definition(dict(reversed(list(fields.items()))))
    result = evaluate(d, {})
    assert result["values"]["f1499"] == 1499
    assert result["errors"] == []


def test_derivation_with_the_wrong_number_of_labels_is_an_issue_but_still_evaluates():
    d = _definition(
        {"x": {"type": "computed", "expr": "1 + 2 + 3", "derivation": ["A", "B"]}}
    )
    assert [i.code for i in compile_definition(d).issues] == ["derivation_terms"]
    terms = evaluate(d, {})["derivations"]["x"]["terms"]
    assert terms == [{"label": "A", "value": 1}, {"label": "B", "value": 2}]


def test_source_values_fall_back_to_defaults_and_pass_through():
    d = _definition(
        {
            "name": {"type": "str"},
            "level": {"type": "int", "default": 1},
            "brave": {"type": "bool", "default": False},
            "notes": {"type": "richtext", "wiki_section": "Notes"},
        }
    )
    values = evaluate(d, {"data": {"name": "Wren"}})["values"]
    assert values == {"name": "Wren", "level": 1, "brave": False}


def test_glob_matching_and_did_you_mean():
    assert glob_match(("checks", "*"), "checks.reflex")
    assert not glob_match(("checks", "*"), "checks.reflex.total")
    assert glob_match(("abilities", "*", "mod"), "abilities.dex.mod")
    assert not glob_match(("abilities", "*", "mod"), "abilities.dex.score")
    assert levenshtein("abilitys", "abilities") == 2
    assert levenshtein("kitten", "sitting") == 3
    assert (
        did_you_mean("abilitys.dex.mod", ["abilities.dex.mod", "abilities.str.mod"])
        == "abilities.dex.mod"
    )
    assert did_you_mean("zzz", ["abilities.dex.mod"]) is None
    assert did_you_mean("ab", ["ac", "ab1", "aa"]) == "aa"  # ties go alphabetically


def test_values_equal_is_strict_about_types():
    assert values_equal(1, 1.0000000001)
    assert not values_equal(1, True)
    assert not values_equal(True, 1)
    assert not values_equal(0, None)
    assert values_equal(None, None)
    assert values_equal([1, {"a": "x"}], [1.0, {"a": "x"}])
    assert not values_equal({"a": 1}, {"a": 1, "b": 2})
    assert values_equal(0.333333, 1 / 3)


def test_a_null_label_or_note_expression_keeps_the_label_and_leaves_no_note():
    d = _definition(
        {
            "name": {"type": "str"},
            "x": {
                "type": "computed",
                "expr": "1 + 2",
                "derivation": [
                    {"label": "A", "label_expr": "@name", "note_expr": "@name"},
                    {"label": "B", "label_expr": 'concat("B ", 2)', "note": "3"},
                ],
            },
        }
    )
    terms = evaluate(d, {"data": {}})["derivations"]["x"]["terms"]
    assert terms == [
        {"label": "A", "value": 1},
        {"label": "B 2", "value": 2, "note": "3"},
    ]
    terms = evaluate(d, {"data": {"name": "Dex"}})["derivations"]["x"]["terms"]
    assert terms[0] == {"label": "Dex", "value": 1, "note": "Dex"}


def test_a_label_expression_on_a_carried_modifier_sees_its_entry():
    d = _definition(
        {"inv": {"type": "entries"}, "ac": {"type": "computed", "expr": "10"}}
    )
    sheet = {
        "entries": [
            {"id": "r", "field": "inv", "kind": "item", "ref": {"entry_id": "e"}}
        ]
    }
    reference = {
        "e": {
            "kind": "item",
            "name": "Shield",
            "fields": {
                "raised": 2,
                "modifiers": [
                    {
                        "target": "ac",
                        "value": "entry.raised",
                        "label_expr": 'concat("Raised ", entry.raised)',
                    }
                ],
            },
        }
    }
    listing = evaluate(d, sheet, reference)["derivations"]["ac"]["modifiers"]
    assert [(m["label"], m["value"]) for m in listing] == [("Raised 2", 2)]
