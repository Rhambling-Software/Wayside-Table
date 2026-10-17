"""Validation of the calendar definition format (#126, C2)."""

import copy

import pytest
from pydantic import ValidationError

from app.schemas.world_calendar import CalendarDefinition, WorldDate
from app.services import world_calendar as engine


def _ids(d: dict) -> dict:
    """Give every entry without an id one (the editor does this for real)."""
    for i, e in enumerate(d["months"]):
        e.setdefault("id", f"e{i}")
    return d


def _base() -> dict:
    return {
        "months": [
            {"id": "one", "name": "One", "days": 30},
            {"id": "two", "name": "Two", "days": 30},
        ],
        "week": {"length": 7, "names": None, "offset": 0},
        "era": {"label": "E", "before_label": "before E"},
    }


def _bad(mutate, fragment: str):
    d = _base()
    mutate(d)
    _ids(d)
    with pytest.raises(ValidationError) as exc:
        CalendarDefinition.model_validate(d)
    assert fragment in str(exc.value)


@pytest.mark.parametrize("key", engine.PRESET_KEYS)
def test_every_shipped_preset_is_valid(key):
    CalendarDefinition.model_validate(engine.load_preset(key))


def test_presets_are_generic():
    # Q183 (a): no setting's names in a preset.
    text = " ".join(
        (engine.PRESETS_DIR / f"{k}.json").read_text(encoding="utf-8").lower()
        for k in engine.PRESET_KEYS
    )
    for word in ("harptos", "mirtul", "golarion", "absalom", "hammer", "alturiak"):
        assert word not in text


def test_preset_shapes():
    tt = engine.load_preset("twelve_thirty")
    assert [m["days"] for m in tt["months"]] == [30] * 12
    assert tt["week"] == {"length": 7, "names": None, "offset": 0}
    f = engine.load_preset("twelve_thirty_festivals")
    names = [m["name"] for m in f["months"]]
    assert names.index("Festival 1") == 1 and names.index("Festival 3") == 9
    assert names[names.index("Festival 3") + 1] == "Leap Day"
    assert f["week"]["length"] == 10
    assert engine.days_in_year(f, 1) == 365 and engine.days_in_year(f, 4) == 366
    assert engine.days_in_year(tt, 1) == 360
    assert engine.load_preset("gregorian")["format"]["order"] == "mdy"
    with pytest.raises(engine.CalendarError):
        engine.load_preset("harptos")


def test_load_preset_returns_a_copy():
    a = engine.load_preset("blank")
    a["months"].clear()
    assert engine.load_preset("blank")["months"]


def test_defaults_fill_in():
    c = CalendarDefinition.model_validate(
        {"months": [{"id": "only", "name": "Only", "days": 10}]}
    )
    assert c.week.length == 7 and c.era.label == "" and c.format.order == "dmy"


def test_no_months():
    _bad(lambda d: d.update(months=[]), "at least 1")


def test_only_leap_entries():
    def m(d):
        d["months"] = [
            {
                "name": "L",
                "days": 1,
                "kind": "leap",
                "rules": [{"every": 4, "offset": 0, "skip": False}],
            }
        ]

    _bad(m, "always present")


def test_duplicate_names():
    _bad(
        lambda d: d["months"].append({"name": "one", "days": 5}), "names must be unique"
    )


def test_month_length_bounds():
    _bad(lambda d: d["months"][0].update(days=0), "greater than or equal to 1")
    _bad(lambda d: d["months"][0].update(days=1001), "less than or equal to 1000")


def test_blank_name():
    _bad(lambda d: d["months"][0].update(name="   "), "cannot be blank")


def test_festival_must_be_one_day():
    _bad(
        lambda d: d["months"].append({"name": "F", "days": 2, "kind": "festival"}),
        "exactly 1 day",
    )


def test_leap_needs_rules():
    _bad(
        lambda d: d["months"].append({"name": "L", "days": 1, "kind": "leap"}),
        "needs at least one rule",
    )


def test_rules_only_on_leap():
    _bad(
        lambda d: d["months"][0].update(
            rules=[{"every": 4, "offset": 0, "skip": False}]
        ),
        "not a leap day",
    )


def test_reads_as_only_on_leap_and_must_point_at_a_month():
    _bad(
        lambda d: d["months"][0].update(reads_as={"month_index": 1, "day": 3}),
        "only a leap day",
    )
    rule = [{"every": 4, "offset": 0, "skip": False}]

    def far(d):
        d["months"].append(
            {
                "name": "L",
                "days": 1,
                "kind": "leap",
                "rules": rule,
                "reads_as": {"month_index": 9, "day": 3},
            }
        )

    _bad(far, "out of range")

    def fest(d):
        d["months"].append({"name": "F", "days": 1, "kind": "festival"})
        d["months"].append(
            {
                "name": "L",
                "days": 1,
                "kind": "leap",
                "rules": rule,
                "reads_as": {"month_index": 2, "day": 3},
            }
        )

    _bad(fest, "must point at a month")


def test_rule_bounds_and_period():
    _bad(
        lambda d: d["months"].append(
            {"name": "L", "days": 1, "kind": "leap", "rules": [{"every": 0}]}
        ),
        "greater than or equal to 1",
    )
    big = [{"every": 101, "offset": 0}, {"every": 103, "offset": 0}]
    _bad(
        lambda d: d["months"].append(
            {"name": "L", "days": 1, "kind": "leap", "rules": big}
        ),
        "repeat only every",
    )


def test_week_names_must_match_length():
    _bad(
        lambda d: d["week"].update(length=3, names=["a", "b"]), "3 days but 2 day names"
    )
    _bad(lambda d: d["week"].update(offset=7), "less than the week length")
    _bad(lambda d: d["week"].update(length=0), "greater than or equal to 1")


def test_moon_cycle_and_anchor():
    def moon(**kw):
        m = {"name": "M", "cycle_days": 29.5, "full_on": {"y": 1, "m": 0, "d": 1}}
        m.update(kw)
        return m

    _bad(lambda d: d.update(moons=[moon(cycle_days=0)]), "greater than 0")
    _bad(lambda d: d.update(moons=[moon(cycle_days=float("inf"))]), "")
    _bad(lambda d: d.update(moons=[moon(full_on={"y": 1, "m": 0, "d": 31})]), "full_on")
    _bad(
        lambda d: d.update(moons=[moon(full_on={"y": 0, "m": 0, "d": 1})]), "no year 0"
    )
    _bad(
        lambda d: d.update(
            moons=[moon(full_on={"y": 1, "m": 0, "d": 1, "precision": "year"})]
        ),
        "exact day",
    )
    ok = _base()
    ok["moons"] = [moon(), moon(name="N", cycle_days=13.25)]
    _ids(ok)
    CalendarDefinition.model_validate(ok)


def test_unknown_keys_and_order():
    _bad(lambda d: d.update(colour="red"), "Extra inputs")
    _bad(lambda d: d.update(format={"order": "ymd"}), "dmy")


def test_world_date_model():
    assert WorldDate(y=-3, m=0, d=1).precision == "day"
    for bad in (
        {"y": 0, "m": 0, "d": 1},
        {"y": 1, "m": -1, "d": 1},
        {"y": 1, "m": 0, "d": 0},
        {"y": 10**6, "m": 0, "d": 1},
    ):
        with pytest.raises(ValidationError):
            WorldDate(**bad)


def test_engine_accepts_the_dumped_model():
    d = CalendarDefinition.model_validate(engine.load_preset("gregorian")).model_dump()
    assert engine.to_sort(d, {"y": 1970, "m": 0, "d": 1}) == 719162


def test_year_zero_and_range_refused_by_the_engine():
    g = engine.load_preset("blank")
    with pytest.raises(engine.CalendarError):
        engine.to_sort(g, {"y": 0, "m": 0, "d": 1})
    with pytest.raises(engine.CalendarError):
        engine.from_sort(g, 10**12)
    # input is not mutated
    d = {"y": 1, "m": 0, "d": 1}
    before = copy.deepcopy(d)
    engine.add_days(g, d, 5)
    assert d == before


def test_entry_ids():
    def no_id(d):
        d["months"][0].pop("id")

    d = _base()
    no_id(d)
    with pytest.raises(ValidationError, match="id"):
        CalendarDefinition.model_validate(d)
    _bad(lambda d: d["months"][1].update(id="one"), "ids must be unique")
    _bad(lambda d: d["months"][1].update(id="has space"), "pattern")
    _bad(lambda d: d["months"][1].update(id="x" * 25), "at most 24")


def test_outside_week():
    _bad(
        lambda d: d["months"][0].update(outside_week=True),
        "only a festival or leap day",
    )
    d = _base()
    d["months"].append(
        {"id": "f", "name": "F", "days": 1, "kind": "festival", "outside_week": True}
    )
    assert CalendarDefinition.model_validate(d).months[2].outside_week is True
    f = engine.load_preset("twelve_thirty_festivals")
    for e in f["months"]:
        assert e.get("outside_week", False) == (e.get("kind", "month") != "month")
