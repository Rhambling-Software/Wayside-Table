"""The definition validator's checks, did-you-mean, fixtures report, the
published JSON Schema, and the generic definition (lane 11, §3.2, §3.6)."""

from __future__ import annotations

import copy
import json

import pytest

from app.sheets.definition_model import SCHEMA_PATH, digest, json_schema
from app.sheets.validator import BUILTIN_DIR, load_builtin, validate


def _definition(fields: dict | None = None, **extra) -> dict:
    return {
        "sheet": {
            "id": "t",
            "system": "test",
            "entity_kind": "character",
            "version": 1,
            "name": "T",
        },
        "fields": fields or {},
        "reminders": [{"title": "Rule", "text": "A printed rule."}],
        "imports": {"generic": {}},
        **extra,
    }


def _codes(report) -> list[str]:
    return [i.code for i in report.errors]


def _only_error(report):
    assert len(report.errors) == 1, [i.to_dict() for i in report.errors]
    return report.errors[0]


# ── The generic definition ──────────────────────────────────────────────────


@pytest.mark.parametrize("kind", ["character", "creature"])
def test_the_generic_definitions_validate_clean(kind):
    definition = load_builtin(f"generic/{kind}")
    fixtures = {
        p.name: json.loads(p.read_text(encoding="utf-8"))
        for p in (BUILTIN_DIR / "generic" / "fixtures").glob("*.json")
    }
    report = validate(
        definition, fixtures=fixtures, expect_system="generic", expect_kind=kind
    )
    assert report.to_dict()["errors"] == []
    assert report.to_dict()["warnings"] == []
    assert (
        report.fixtures["failed"] == 0
        and report.fixtures["passed"] == len(fixtures) >= 2
    )
    assert report.ok


def test_every_builtin_definition_and_its_fixtures_pass():
    for path in sorted(BUILTIN_DIR.glob("*/*.json")):
        if path.name == "browse.json":
            continue  # the rules browser's filters (#1242), not a sheet definition
        definition = json.loads(path.read_text(encoding="utf-8"))
        fixtures = {
            p.name: json.loads(p.read_text(encoding="utf-8"))
            for p in (path.parent / "fixtures").glob("*.json")
        }
        mine = {
            name: doc
            for name, doc in fixtures.items()
            if doc.get("definition") in (None, f"{path.parent.name}/{path.stem}")
        }
        report = validate(definition, fixtures=mine)
        assert report.ok, (path, report.to_dict())


def test_the_generic_definitions_have_no_computed_fields_or_modifiers():
    for kind in ("character", "creature"):
        d = load_builtin(f"generic/{kind}")
        assert not d.get("modifiers")
        assert all(f["type"] != "computed" for f in d["fields"].values())
        assert set(d["fields"]) == {
            "name",
            "concept",
            "attributes",
            "resources",
            "tracks",
            "saves_skills",
            "inventory",
            "formulas",
            "notes",
        }
    creature = load_builtin("generic/creature")
    assert all(f.get("audience") == "gm" for f in creature["fields"].values())


# ── The published schema ─────────────────────────────────────────────────────


def test_the_committed_json_schema_is_current():
    committed = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    assert committed == json_schema(), "run: python -m app.sheets.definition_model"


def test_digest_is_canonical():
    a = {"b": 1, "a": [1, {"y": 2, "x": "é"}]}
    b = {"a": [1, {"x": "é", "y": 2}], "b": 1}
    assert digest(a) == digest(b)
    assert len(digest(a)) == 64


# ── 1. Structure and limits ──────────────────────────────────────────────────


def test_not_an_object():
    assert _codes(validate([1, 2])) == ["schema"]


@pytest.mark.parametrize(
    ("fields", "where"),
    [
        ({"x": {"type": "int", "max_expr": "1"}}, "fields.x"),
        ({"x": {"type": "computed"}}, "fields.x"),
        ({"x": {"type": "spaceship"}}, "fields.x.type"),
        ({"x": {"type": "int", "colour": "red"}}, "fields.x"),
        (
            {"x": {"type": "rows", "row": {"y": {"type": "computed", "expr": "1"}}}},
            "fields.x",
        ),
        ({"x": {"type": "resource", "max": 3, "max_expr": "3"}}, "fields.x"),
    ],
)
def test_structure_errors_point_at_the_field(fields, where):
    report = validate(_definition(fields))
    assert report.errors and all(i.code == "schema" for i in report.errors)
    assert any(i.where.startswith(where) for i in report.errors), [
        i.to_dict() for i in report.errors
    ]


def test_unknown_top_level_key_and_bad_entity_kind():
    d = _definition()
    d["colour"] = "red"
    d["sheet"]["entity_kind"] = "vehicle"
    report = validate(d)
    assert {i.where for i in report.errors} == {"colour", "sheet.entity_kind"}


def test_structure_errors_fail_every_fixture():
    d = _definition({"x": {"type": "nope"}})
    report = validate(d, fixtures={"a.json": {"expect": {}}})
    assert report.fixtures["failed"] == 1 and not report.ok


def test_system_and_kind_must_match_the_pack():
    report = validate(_definition(), expect_system="pf2e", expect_kind="creature")
    assert _codes(report) == ["mismatch", "mismatch"]


def test_size_limit():
    d = _definition({"x": {"type": "str", "hint": "x" * (600 * 1024)}})
    assert _codes(validate(d)) == ["limit"]


def test_nesting_limit():
    deep: dict = {}
    node = deep
    for _ in range(70):
        node["n"] = {}
        node = node["n"]
    d = _definition(imports={"generic": deep})
    assert _codes(validate(d)) == ["limit"]


def test_field_count_limit_counts_after_repeat_expansion():
    d = _definition(
        repeat={
            "many": {
                "keys": [f"k{i}" for i in range(1001)],
                "fields": {"a": {"type": "int"}, "b": {"type": "int"}},
            }
        }
    )
    report = validate(d)
    assert report.field_count == 2002
    assert "limit" in _codes(report)


# ── 2–4. Expressions, paths, dice ────────────────────────────────────────────


def test_parse_error_has_where_and_offset():
    err = _only_error(
        validate(_definition({"x": {"type": "computed", "expr": "1 + (2"}}))
    )
    assert (err.code, err.where, err.at) == ("parse", 'fields["x"].expr', 6)


def test_dice_are_refused_in_every_expression_kind():
    d = _definition(
        {
            "a": {"type": "computed", "expr": "1d6"},
            "b": {"type": "int", "when": "2d4 > 3"},
            "c": {"type": "resource", "max_expr": "4d8"},
            "inv": {"type": "entries", "filter": "entry.x > 1d4"},
        },
        modifiers=[{"target": "a", "value": "1d4"}],
    )
    report = validate(d)
    assert _codes(report) == ["dice_not_allowed"] * 5
    assert {i.where for i in report.errors} == {
        'fields["a"].expr',
        'fields["b"].when',
        'fields["c"].max_expr',
        'fields["inv"].filter',
        "modifiers[0]",
    }


def test_unknown_path_suggests_the_nearest_field():
    d = _definition(
        {"hp_bonus": {"type": "computed", "expr": "@abilitys.dex.mod + 1"}},
        repeat={
            "abilities": {
                "keys": ["str", "dex"],
                "fields": {"mod": {"type": "modifier"}},
            }
        },
    )
    err = _only_error(validate(d))
    assert err.code == "unknown_path"
    assert err.path == "@abilitys.dex.mod"
    assert err.suggestion == "@abilities.dex.mod"
    assert err.to_dict()["suggestion"] == "@abilities.dex.mod"


def test_unknown_path_with_nothing_close_has_no_suggestion():
    err = _only_error(
        validate(_definition({"x": {"type": "computed", "expr": "@zzzzzz"}}))
    )
    assert err.code == "unknown_path" and err.suggestion is None


def test_paths_that_resolve():
    d = _definition(
        {
            "level": {"type": "int"},
            "hp": {"type": "resource", "max_expr": "@level * 8"},
            "skill": {"type": "percentile", "derive": ["half"]},
            "inv": {"type": "entries", "kinds": ["item"]},
            "lores": {"type": "rows", "row": {"rank": {"type": "int"}}},
            "strikes": {
                "type": "derived_rows",
                "over": "@inv[*]",
                "columns": {"attack": {"expr": "entry.bonus"}},
            },
            "x": {
                "type": "computed",
                "expr": "@hp.current + @hp.max + @hp.temp + @skill.half + count(@entries.inv[*]) "
                "+ sum(@inv[*].fields.qty) + sum(@lores[*].rank) + max(@strikes[*].attack) "
                "+ @tables.t.1 + @ext.xp_awarded + @conditions.off_guard.value",
            },
        },
        tables={"t": {"1": 1}},
    )
    assert validate(d).errors == []


@pytest.mark.parametrize(
    ("expr", "suggestion"),
    [
        ("@lores[*].rnak", "@lores[*].rank"),
        ("@lroes[*].rank", "@lores[*]"),
        ("@entries.lores[*]", None),
        ("@inv[*].feilds", "@inv[*].fields"),
        ("@hp.maxx", "@hp.max"),
        ("@tables.t.2", "@tables.t.1"),
    ],
)
def test_list_and_sub_paths_are_checked(expr, suggestion):
    d = _definition(
        {
            "hp": {"type": "resource", "max": 10},
            "inv": {"type": "entries"},
            "lores": {"type": "rows", "row": {"rank": {"type": "int"}}},
            "x": {"type": "computed", "expr": expr},
        },
        tables={"t": {"1": 1}},
    )
    err = _only_error(validate(d))
    assert err.code == "unknown_path" and err.suggestion == suggestion


def test_rank_and_table_names():
    d = _definition(
        {
            "p": {"type": "int"},
            "r": {"type": "rank", "scale": "prof"},
            "a": {"type": "computed", "expr": "rank(@p)"},
            "b": {
                "type": "computed",
                "expr": 'lookup("nope", 1) + step("xp", 1) + rank(@r)',
            },
        },
        scales={"prof": {"names": ["u", "t"], "bonus": [0, 2]}},
        tables={"xp": {"1": 0}},
    )
    report = validate(d)
    assert sorted(_codes(report)) == ["not_a_rank", "unknown_table"]


def test_a_rank_field_names_a_real_scale():
    d = _definition(
        {"r": {"type": "rank", "scale": "porf"}},
        scales={"prof": {"names": ["u"], "bonus": [0]}},
    )
    err = _only_error(validate(d))
    assert (err.code, err.suggestion) == ("unknown_scale", "prof")


def test_repeat_template_errors_are_reported_once():
    d = _definition(
        repeat={
            "abilities": {
                "keys": ["str", "dex", "con"],
                "fields": {"mod": {"type": "computed", "expr": "@$nope"}},
            }
        }
    )
    err = _only_error(validate(d))
    assert (err.code, err.where) == (
        "bad_path",
        'repeat["abilities"].fields["mod"].expr',
    )


def test_duplicate_paths():
    d = _definition(
        {
            "abilities.str.mod": {"type": "int"},
            "hp": {"type": "resource"},
            "hp.max": {"type": "int"},
        },
        repeat={"abilities": {"keys": ["str"], "fields": {"mod": {"type": "int"}}}},
    )
    assert _codes(validate(d)) == ["duplicate", "duplicate"]


# ── 5–6. Cycles and derivations ──────────────────────────────────────────────


def test_a_cycle_is_named():
    d = _definition(
        {
            "a": {"type": "computed", "expr": "@b + 1"},
            "b": {"type": "computed", "expr": "@c + 1"},
            "c": {"type": "computed", "expr": "@a + 1"},
        }
    )
    err = _only_error(validate(d))
    assert err.code == "cycle"
    assert err.message == "a cycle: a → b → c → a"


def test_a_cycle_through_a_when_and_a_modifier():
    d = _definition(
        {
            "x": {"type": "computed", "expr": "@y"},
            "y": {"type": "computed", "expr": "1", "selectors": ["checks.y"]},
            "z": {"type": "int", "when": "@z_on"},
            "z_on": {"type": "computed", "expr": "@z > 0"},
        },
        modifiers=[{"target": "checks.*", "value": "@x"}],
    )
    report = validate(d)
    assert _codes(report) == ["cycle", "cycle"]
    messages = {i.message for i in report.errors}
    assert "a cycle: x → y → x" in messages
    assert "a cycle: z → z_on → z" in messages


def test_derivation_label_count_must_match_the_terms():
    d = _definition(
        {
            "ac": {
                "type": "computed",
                "expr": "10 + @d + (1 + 2)",
                "derivation": ["10", "Dex"],
            }
        }
    )
    d["fields"]["d"] = {"type": "int"}
    err = _only_error(validate(d))
    assert (err.code, err.where) == ("derivation_terms", 'fields["ac"].derivation')


def test_derivation_notes_are_expressions():
    d = _definition(
        {
            "ac": {
                "type": "computed",
                "expr": "10",
                "derivation": [{"label": "10", "note": "rank_name(@nope)"}],
            }
        }
    )
    assert sorted(_codes(validate(d))) == ["not_a_rank", "unknown_path"]


# ── Sheet-page column layout (#1513) ─────────────────────────────────────────


def _layout_definition(page: dict) -> dict:
    return _definition(
        {"name": {"type": "str"}},
        views={"sheet": [{"page": "P", **page}]},
    )


def _group(**kw) -> dict:
    return {"title": "G", "blocks": [{"field": "name"}], **kw}


def test_a_sheet_page_accepts_column_and_span_inside_its_columns():
    d = _layout_definition(
        {
            "layout": "sheet",
            "groups": [
                _group(column=1, span=3),
                _group(column=2),
                _group(column=2, span=2),
                _group(column=3),
                _group(),
            ],
        }
    )
    assert _codes(validate(d)) == []
    two = _layout_definition(
        {"layout": "sheet", "columns": 2, "groups": [_group(column=2, span=1)]}
    )
    assert _codes(validate(two)) == []


@pytest.mark.parametrize(
    "page, where",
    [
        (
            {"layout": "sheet", "groups": [_group(column=3, span=2)]},
            "views.sheet[0].groups[0]",
        ),
        (
            {"layout": "sheet", "columns": 2, "groups": [_group(column=3)]},
            "views.sheet[0].groups[0]",
        ),
        (
            {"layout": "sheet", "columns": 2, "groups": [_group(span=3)]},
            "views.sheet[0].groups[0]",
        ),
        ({"groups": [_group(column=2)]}, "views.sheet[0].groups[0].column"),
        (
            {"layout": "flow", "groups": [_group(span=2)]},
            "views.sheet[0].groups[0].span",
        ),
        ({"columns": 2, "groups": [_group()]}, "views.sheet[0].columns"),
    ],
)
def test_a_group_that_does_not_fit_or_a_flow_page_with_columns_is_an_error(page, where):
    err = _only_error(validate(_layout_definition(page)))
    assert (err.code, err.where) == ("layout", where)


@pytest.mark.parametrize(
    "page",
    [
        {"layout": "grid", "groups": []},
        {"layout": "sheet", "columns": 4, "groups": []},
        {"layout": "sheet", "groups": [_group(column=0)]},
        {"layout": "sheet", "groups": [_group(span=4)]},
    ],
)
def test_layout_values_outside_the_model_are_schema_errors(page):
    assert validate(_layout_definition(page)).errors


# ── Paper pages, group styles and rules editions (#1513) ──────────────────────


def test_a_paper_page_accepts_areas_inside_its_twelve_columns():
    d = _layout_definition(
        {
            "layout": "paper",
            "groups": [
                _group(area={"col": 1, "span": 12}),
                _group(area={"col": 4, "span": 3, "row": 2, "rows": 3}),
                _group(area={"col": 12}, style="box"),
                _group(style="boxes"),
            ],
        }
    )
    assert _codes(validate(d)) == []
    narrow = _layout_definition(
        {
            "layout": "paper",
            "columns": 6,
            "groups": [_group(area={"col": 5, "span": 2})],
        }
    )
    assert _codes(validate(narrow)) == []


@pytest.mark.parametrize(
    "page, where",
    [
        (
            {"layout": "paper", "groups": [_group(area={"col": 11, "span": 3})]},
            "views.sheet[0].groups[0].area",
        ),
        (
            {
                "layout": "paper",
                "columns": 6,
                "groups": [_group(area={"col": 5, "span": 3})],
            },
            "views.sheet[0].groups[0].area",
        ),
        (
            {"layout": "sheet", "groups": [_group(area={"col": 1})]},
            "views.sheet[0].groups[0].area",
        ),
        ({"groups": [_group(area={"col": 1})]}, "views.sheet[0].groups[0].area"),
        (
            {"layout": "paper", "groups": [_group(column=2)]},
            "views.sheet[0].groups[0].column",
        ),
        ({"layout": "sheet", "columns": 4, "groups": []}, "views.sheet[0].columns"),
        (
            {"groups": [_group(style="box")]},
            "views.sheet[0].groups[0].style",
        ),
    ],
)
def test_paper_placement_errors(page, where):
    err = _only_error(validate(_layout_definition(page)))
    assert (err.code, err.where) == ("layout", where)


@pytest.mark.parametrize(
    "group",
    [
        _group(area={"col": 0}),
        _group(area={"col": 13}),
        _group(area={"col": 1, "span": 0}),
        _group(area={"col": 1, "row": 0}),
        _group(area={"col": 1, "rows": 0}),
        _group(area={"col": 1, "extra": 1}),
        _group(style="fancy"),
    ],
)
def test_paper_values_outside_the_model_are_schema_errors(group):
    page = {"layout": "paper", "groups": [group]}
    assert validate(_layout_definition(page)).errors


def test_sheet_editions_are_validated_like_the_sheet_view():
    def d(editions):
        return _definition(
            {"name": {"type": "str"}},
            views={"sheet": [], "sheet_editions": editions},
        )

    good = d({"2014": [{"page": "P", "layout": "paper", "groups": [_group()]}]})
    assert _codes(validate(good)) == []
    bad = d(
        {
            "2024": [
                {
                    "page": "P",
                    "layout": "paper",
                    "groups": [_group(area={"col": 12, "span": 2})],
                }
            ]
        }
    )
    err = _only_error(validate(bad))
    assert (err.code, err.where) == (
        "layout",
        "views.sheet_editions.2024[0].groups[0].area",
    )
    unknown = d({"2014": [{"page": "P", "groups": [{"blocks": [{"field": "nope"}]}]}]})
    err = _only_error(validate(unknown))
    assert err.where == "views.sheet_editions.2014[0].groups[0].blocks[0].field"


# ── 7. References ────────────────────────────────────────────────────────────


def test_references_from_views_reveal_steps_and_the_rest():
    d = _definition(
        {
            "name": {"type": "str"},
            "level": {"type": "int", "generator": "levle"},
            "xp.current": {"type": "int"},
            "abilities.str.mod": {"type": "modifier"},
            "strikes": {"type": "rows", "row": {"name": {"type": "str"}}},
        },
        views={
            "sheet": [
                {
                    "page": "Stats",
                    "when": "@level > 0",
                    "groups": [
                        {
                            "blocks": [
                                {"field": "nmae"},
                                {"field": "abilities.*.mod"},
                                {"text": "hi"},
                            ]
                        }
                    ],
                }
            ],
            "block": [{"type": "heading", "field": "name", "group": "idnetity"}],
        },
        reveal=[
            {
                "id": "identity",
                "label": "Name",
                "fields": ["name", "strikes[*].name", "strikes[*].nope"],
            }
        ],
        steps=[
            {
                "id": "s",
                "label": "S",
                "fields": ["levl"],
                "choose": [{"choose": 1, "from": "@class.skills"}],
            }
        ],
        advancement={
            "kind": "xp",
            "current": "xp.current",
            "level": "lvl",
            "on_level": [{"op": "add", "path": "xp.current", "value": "-1000"}],
        },
        draft_fields=["abilities.*.mod", "abilities.*.score"],
        legacy_map={"armor_class": "ac"},
        generators={"level": {"methods": [{"kind": "fixed", "expr": "1"}]}},
    )
    report = validate(d)
    got = {(i.code, i.where, i.suggestion) for i in report.errors}
    assert got == {
        ("unknown_generator", 'fields["level"].generator', "level"),
        ("unknown_path", "views.sheet[0].groups[0].blocks[0].field", "name"),
        ("unknown_reveal", "views.block[0].group", "identity"),
        ("unknown_path", "reveal[0].fields[2]", None),
        ("unknown_path", "steps[0].fields[0]", "level"),
        ("unknown_path", "advancement.level", "level"),
        ("unknown_path", "draft_fields[1]", None),
        ("unknown_path", "legacy_map.armor_class", None),
    }


def test_generators_are_well_formed():
    d = _definition(
        {"abilities.str.score": {"type": "int"}, "hp.base": {"type": "int"}},
        generators={
            "abilities.*.score": {
                "methods": [
                    {"kind": "array", "values": [15, 14]},
                    {
                        "kind": "point_buy",
                        "budget": 27,
                        "floor": 8,
                        "ceil": 10,
                        "cost": {"8": 0, "9": 1},
                    },
                    {"kind": "roll", "expr": "4d6kh5"},
                    {"kind": "roll", "expr": "1d@hp.bsae"},
                ]
            },
            "hp.base": {"methods": [{"kind": "fixed", "expr": "3d6"}]},
            "nowhere": {"methods": [{"kind": "fixed", "expr": "1"}]},
        },
        levels={"2": {"hp": {"generator": "hp.bse"}}, "3": {"hp": "@hp.base + 1d4"}},
    )
    report = validate(d)
    got = sorted((i.code, i.where) for i in report.errors)
    assert got == sorted(
        [
            ("generator", "generators.abilities.*.score.methods[1].cost"),
            ("dice", "generators.abilities.*.score.methods[2].expr"),
            ("unknown_path", "generators.abilities.*.score.methods[3].expr"),
            ("dice_not_allowed", "generators.hp.base.methods[0].expr"),
            ("unknown_path", "generators.nowhere"),
            ("unknown_generator", "levels.2.hp.generator"),
            ("dice_not_allowed", "levels.3.hp"),
        ]
    )


# ── 8. Versions ──────────────────────────────────────────────────────────────


def test_a_pack_version_must_be_above_every_stored_version():
    d = _definition()
    d["sheet"]["version"] = 2
    assert _codes(validate(d, existing_versions=[1, 2])) == ["version"]
    assert _codes(validate(d, existing_versions=[1])) == []


# ── 9. Warnings ──────────────────────────────────────────────────────────────


def test_warnings_do_not_stop_a_definition():
    d = _definition(
        {"name": {"type": "str"}},
        views={"block": [{"type": "text", "field": "name"}]},
        modifiers=[{"target": "nothing.*", "value": "1"}],
    )
    del d["reminders"]
    del d["imports"]
    d["sheet"]["licence"] = {"id": "ORC", "name": "ORC License"}
    report = validate(d)
    assert report.errors == []
    assert sorted(i.code for i in report.warnings) == [
        "licence_notice",
        "no_generic_import",
        "no_heading",
        "no_reminders",
        "unused_modifier",
    ]
    assert report.ok


def test_a_creature_without_a_block_is_warned_and_cc_by_needs_a_notice():
    d = _definition()
    d["sheet"]["entity_kind"] = "creature"
    d["sheet"]["licence"] = {"id": "cc-by-4.0", "notice": "  "}
    assert sorted(i.code for i in validate(d).warnings) == [
        "licence_notice",
        "no_block",
    ]


# ── 10. Fixtures ─────────────────────────────────────────────────────────────


def test_fixtures_report_counts_and_failures():
    d = _definition({"x": {"type": "computed", "expr": "@y * 2"}, "y": {"type": "int"}})
    fixtures = {
        "b-good.json": {"data": {"y": 2}, "expect": {"values": {"x": 4}}},
        "a-bad.json": {
            "data": {"y": 2},
            "expect": {"values": {"x": 5}, "absent": ["y"]},
        },
    }
    report = validate(d, fixtures=fixtures)
    assert report.errors == []
    assert report.fixtures == {
        "passed": 1,
        "failed": 1,
        "failures": [
            {"file": "a-bad.json", "path": "values.x", "expected": 5, "got": 4},
            {
                "file": "a-bad.json",
                "path": "absent.y",
                "expected": "absent",
                "got": "present",
            },
        ],
    }
    assert not report.ok
    assert report.to_dict()["ok"] is False


def test_a_fixture_expecting_no_errors_fails_when_evaluation_reports_one():
    d = _definition({"x": {"type": "computed", "expr": "1"}})
    broken = copy.deepcopy(d)
    broken["fields"]["x"]["expr"] = "1 +"
    report = validate(broken, fixtures={"f.json": {"expect": {"values": {"x": None}}}})
    assert "parse" in _codes(report)
    assert report.fixtures["failures"][0]["path"] == "errors"


# ── Labels from expressions, first/last/join (PR 2b) ──────────────────────


def test_an_unknown_function_suggests_the_closest_name():
    d = _definition(
        {"x": {"type": "computed", "expr": "jion(@y)"}, "y": {"type": "int"}}
    )
    [err] = [i for i in validate(d).errors if i.code == "unknown_function"]
    assert err.suggestion == "join"
    d = _definition(
        {"x": {"type": "computed", "expr": "1"}},
        modifiers=[{"target": "x", "value": "1", "label_expr": "frist(@x)"}],
    )
    [err] = [i for i in validate(d).errors if i.code == "unknown_function"]
    assert err.suggestion == "first"


def test_label_expressions_parse_and_their_paths_resolve():
    d = _definition(
        {
            "x": {
                "type": "computed",
                "expr": "1 + 2",
                "derivation": [
                    {"label": "A", "label_expr": "@nope"},
                    {"label": "B", "note_expr": "1 +"},
                ],
            }
        },
        modifiers=[{"target": "x", "value": "1", "label_expr": "@missing"}],
    )
    got = {(i.code, i.where) for i in validate(d).errors}
    assert ("unknown_path", 'fields["x"].derivation[0].label_expr') in got
    assert ("parse", 'fields["x"].derivation[1].note_expr') in got
    assert ("unknown_path", "modifiers[0].label_expr") in got


@pytest.mark.parametrize(
    "item",
    [
        {"label": "A", "note": "1", "note_expr": "2"},
        {"label": "A"},
        {"label_expr": "1"},
    ],
)
def test_a_derivation_term_object_is_checked(item):
    d = _definition(
        {"x": {"type": "computed", "expr": "1 + 2", "derivation": [item, "B"]}}
    )
    assert "schema" in _codes(validate(d))
