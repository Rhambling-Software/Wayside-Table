"""The shared conformance fixtures (lane 11, contract §3.5).

Every file under ``app/sheets/conformance/`` runs here and, verbatim, in the
browser's ``src/sheets/conformance.test.js``; the format is described in
``app/sheets/conformance/README.md``. A missing directory fails, it is never
skipped.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.sheets import expr as E
from app.sheets.evaluator import values_equal
from app.sheets.validator import load_builtin, run_fixture, validate

CONFORMANCE = Path(E.__file__).with_name("conformance")
EXPR_FILES = sorted((CONFORMANCE / "expr").glob("*.json"))
SHEET_FILES = sorted((CONFORMANCE / "sheet").glob("*.json"))


def _expr_cases():
    for path in EXPR_FILES:
        doc = json.loads(path.read_text(encoding="utf-8"))
        for i, case in enumerate(doc["cases"]):
            yield pytest.param(case, doc.get("context"), id=f"{path.stem}[{i}]")


def _all_cases() -> list[dict]:
    out = []
    for path in EXPR_FILES:
        out.extend(json.loads(path.read_text(encoding="utf-8"))["cases"])
    return out


def test_the_fixture_directories_exist():
    assert EXPR_FILES, "conformance/expr is missing"
    assert SHEET_FILES, "conformance/sheet is missing"


@pytest.mark.parametrize(("case", "file_context"), list(_expr_cases()))
def test_expression_case(case, file_context):
    context = case["context"] if "context" in case else file_context
    if "error" in case:
        with pytest.raises(E.ExprError) as caught:
            E.evaluate_in_context(case["expr"], context)
        assert caught.value.code == case["error"], caught.value.message
        if "at" in case:
            assert caught.value.at == case["at"], caught.value.message
    else:
        got = E.evaluate_in_context(case["expr"], context)
        assert values_equal(
            case["expect"], got
        ), f"{case['expr']!r}: expected {case['expect']!r}, got {got!r}"


def test_the_expression_set_is_big_enough_and_covers_the_language():
    cases = _all_cases()
    assert len(cases) >= 80
    text = " ".join(c["expr"] for c in cases)
    for name in E.FUNCTIONS:
        assert f"{name}(" in text, f"no case calls {name}()"
    for op in [
        "+",
        "-",
        "*",
        "/",
        "%",
        "==",
        "!=",
        "<",
        "<=",
        ">",
        ">=",
        " and ",
        " or ",
        "not ",
    ]:
        assert op in text, f"no case uses {op!r}"
    codes = {c["error"] for c in cases if "error" in c}
    for code in (
        "parse",
        "unknown_function",
        "arity",
        "dice_not_allowed",
        "bad_path",
        "not_a_rank",
        "unknown_table",
    ):
        assert code in codes, f"no case expects {code}"


@pytest.mark.parametrize("path", SHEET_FILES, ids=[p.stem for p in SHEET_FILES])
def test_sheet_case(path):
    doc = json.loads(path.read_text(encoding="utf-8"))
    assert doc.get("name") and doc.get("description"), "a sheet case says what it is"
    assert run_fixture(doc, file=path.name) == []


@pytest.mark.parametrize("path", SHEET_FILES, ids=[p.stem for p in SHEET_FILES])
def test_sheet_case_definitions_validate(path):
    doc = json.loads(path.read_text(encoding="utf-8"))
    definition = doc["definition"]
    if isinstance(definition, str):
        definition = load_builtin(definition)
    report = validate(definition)
    errors = [i.to_dict() for i in report.errors]
    if doc.get("invalid_definition"):
        assert (
            errors
        ), "a case marked invalid_definition must be refused by the validator"
    else:
        assert errors == []


def test_at_least_six_sheet_cases():
    assert len(SHEET_FILES) >= 6
