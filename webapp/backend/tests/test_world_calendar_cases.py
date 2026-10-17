"""The shared calendar test cases, run through the Python engine (#126, C5).

``webapp/frontend/src/calendar/cases.json`` is read here by a path relative to
the repository root (the backend test recipe mounts the whole repo) and by
``engine.test.js`` in the browser's engine; if the two disagree on any case,
CI fails. The file is the only copy: it lives beside the JavaScript because the
frontend test recipe mounts the frontend directory but only one folder of the
backend.

Expected values in the file were worked out by brute-force enumeration of days,
by ``datetime`` for Gregorian, and by hand for text, never by the engine.
"""

import json
import math
from pathlib import Path

import pytest

from app.schemas.world_calendar import CalendarDefinition
from app.services import world_calendar as engine

CASES_PATH = (
    Path(__file__).resolve().parents[3]
    / "webapp"
    / "frontend"
    / "src"
    / "calendar"
    / "cases.json"
)
DATA = json.loads(CASES_PATH.read_text(encoding="utf-8"))
CALENDARS = DATA["calendars"]

#: JSON function name -> engine call taking (definition, *args).
FUNCTIONS = {
    "days_in_year": engine.days_in_year,
    "entries_in_year": lambda d, y: [
        e["name"] for _i, e in engine.entries_in_year(d, y)
    ],
    "to_sort": engine.to_sort,
    "from_sort": engine.from_sort,
    "round_trip": lambda d, n: engine.to_sort(d, engine.from_sort(d, n)),
    "validate_date": engine.validate_date,
    "add_days": engine.add_days,
    "session_range": engine.session_range,
    "weekday": engine.weekday,
    "moon_phases": engine.moon_phases,
    "format_date": engine.format_date,
    "format_range": engine.format_range,
    "check_change": engine.check_change,
    "remap_dates": engine.remap_dates,
    "named_age_between": lambda _d, a, b: engine.named_age_between(a, b),
}


def _resolve(arg):
    if isinstance(arg, dict) and set(arg) == {"$calendar"}:
        return CALENDARS[arg["$calendar"]]
    return arg


def _matches(actual, expected) -> bool:
    """Equal, floats to 1e-9; a dict ``expected`` is a subset of ``actual``."""
    if isinstance(expected, bool) or expected is None:
        return actual is expected or actual == expected
    if isinstance(expected, (int, float)):
        return isinstance(actual, (int, float)) and math.isclose(
            actual, expected, rel_tol=0, abs_tol=1e-9
        )
    if isinstance(expected, str):
        return actual == expected
    if isinstance(expected, list):
        return (
            isinstance(actual, (list, tuple))
            and len(actual) == len(expected)
            and all(_matches(a, e) for a, e in zip(actual, expected))
        )
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(
            k in actual and _matches(actual[k], v) for k, v in expected.items()
        )
    raise AssertionError(f"unexpected expectation {expected!r}")


def test_there_are_enough_cases():
    assert len(DATA["cases"]) >= 150
    assert len({c["id"] for c in DATA["cases"]}) == len(DATA["cases"])
    assert {c["fn"] for c in DATA["cases"]} == set(FUNCTIONS)


@pytest.mark.parametrize("key", DATA["presets"])
def test_embedded_presets_are_the_shipped_files(key):
    assert CALENDARS[key] == engine.load_preset(key)


@pytest.mark.parametrize("name", sorted(CALENDARS))
def test_every_calendar_in_the_cases_is_a_valid_definition(name):
    CalendarDefinition.model_validate(CALENDARS[name])


@pytest.mark.parametrize("case", DATA["cases"], ids=[c["id"] for c in DATA["cases"]])
def test_case(case):
    defn = CALENDARS[case["calendar"]] if case["calendar"] else None
    args = [_resolve(a) for a in case["args"]]
    fn = FUNCTIONS[case["fn"]]
    if case.get("error"):
        with pytest.raises(engine.CalendarError):
            fn(defn, *args)
        return
    actual = fn(defn, *args)
    assert _matches(
        actual, case["expect"]
    ), f"{case.get('note', '')}: got {actual!r}, expected {case['expect']!r}"
