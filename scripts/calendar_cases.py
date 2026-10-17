#!/usr/bin/env python3
"""Build (or check) ``webapp/frontend/src/calendar/cases.json`` (#126, C5).

That file holds the test cases both calendar engines (Python and JavaScript)
must agree on. **The expected values never come from either engine.** They
come from three independent sources:

* brute-force enumeration: an ``Oracle`` that walks the calendar one day at a
  time, so sort numbers, dates and weekdays are counted rather than computed
  by the engines' closed-form arithmetic;
* ``datetime``, for the Gregorian calendar;
* strings and numbers written by hand in this file.

    python scripts/calendar_cases.py           # rewrite cases.json
    python scripts/calendar_cases.py --check   # fail if cases.json differs

Run it from anywhere; it needs only the standard library and the preset files.
It is not run by CI.
"""

import copy
import datetime as dt
import json
import random
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PRE = ROOT / "webapp/backend/app/world_calendar_presets"
OUT = ROOT / "webapp/frontend/src/calendar/cases.json"
rnd = random.Random(126)


def D(y, m=0, d=1, p="day", about=False):
    return {"y": y, "m": m, "d": d, "precision": p, "about": about}


cals = {
    k: json.loads((PRE / f"{k}.json").read_text())
    for k in ["twelve_thirty", "twelve_thirty_festivals", "gregorian", "blank"]
}


def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def fest(name, outside=False):
    e = {"id": slug(name), "name": name, "days": 1, "kind": "festival"}
    if outside:
        e["outside_week"] = True
    return e


harptos_names = "Hammer Alturiak Cheiron Tarsakh Mirtul Kythorn Flamerule Eleasis Eleint Marpenoth Uktar Nightal".split()
hm = []
after = {
    0: "Midwinter",
    3: "Greengrass",
    6: "Midsummer",
    8: "Highharvestide",
    10: "Feast of the Moon",
}
for i, n in enumerate(harptos_names):
    hm.append({"id": slug(n), "name": n, "days": 30})
    if i in after:
        hm.append(fest(after[i], outside=True))
    if i == 6:
        hm.append(
            {
                "id": "shieldmeet",
                "name": "Shieldmeet",
                "days": 1,
                "kind": "leap",
                "outside_week": True,
                "rules": [{"every": 4, "offset": 0, "skip": False}],
            }
        )
cals["harptos_like"] = {
    "name": "Harptos-shaped",
    "months": hm,
    "week": {"length": 10, "names": None, "offset": 0},
    "moons": [{"name": "Selune", "cycle_days": 30.4375, "full_on": D(1, 0, 1)}],
    "era": {"label": "DR", "before_label": "before DR"},
    "format": {"order": "dmy"},
}
cals["two_moons_13"] = {
    "name": "Thirteen months, two moons",
    "months": [
        {"id": f"moonth-{i}", "name": f"Moonth {i}", "days": 28} for i in range(1, 14)
    ],
    "week": {
        "length": 5,
        "names": ["Ash", "Birch", "Cedar", "Dogwood", "Elm"],
        "offset": 2,
    },
    "moons": [
        {"name": "Greater", "cycle_days": 28, "full_on": D(3, 4, 10)},
        {"name": "Lesser", "cycle_days": 13.5, "full_on": D(1, 0, 1)},
    ],
    "era": {"label": "AE", "before_label": "BE"},
    "format": {"order": "mdy"},
}
cals["uneven_two_leaps"] = {
    "name": "Uneven months, two leap rules",
    "months": [
        {"id": "alpha", "name": "Alpha", "days": 31},
        {"id": "beta", "name": "Beta", "days": 17},
        {
            "id": "gap",
            "name": "Gap Day",
            "days": 1,
            "kind": "leap",
            "rules": [
                {"every": 3, "offset": 1, "skip": False},
                {"every": 9, "offset": 1, "skip": True},
                {"every": 27, "offset": 1, "skip": False},
            ],
        },
        {"id": "gamma", "name": "Gamma", "days": 40},
        {"id": "delta", "name": "Delta", "days": 5},
        {
            "id": "night",
            "name": "Long Night",
            "days": 1,
            "kind": "leap",
            "rules": [{"every": 5, "offset": 2, "skip": False}],
        },
    ],
    "week": {"length": 6, "names": None, "offset": 4},
    "moons": [],
    "era": {"label": "Y", "before_label": "before Y"},
    "format": {"order": "dmy"},
}

# Variants used by the check_change cases. Entries keep their ids across edits.
v = copy.deepcopy(cals["twelve_thirty_festivals"])
v["months"].insert(4, fest("Spring Day", outside=True))
cals["tt_fest_added_before_m4"] = v
v = copy.deepcopy(cals["twelve_thirty_festivals"])
v["months"][0], v["months"][2] = v["months"][2], v["months"][0]
cals["tt_fest_swap_m1_m2"] = v
v = copy.deepcopy(cals["twelve_thirty_festivals"])
del v["months"][17]
cals["tt_fest_month12_removed"] = v
v = copy.deepcopy(cals["twelve_thirty_festivals"])
v["months"].insert(0, fest("New Year"))
cals["tt_fest_added_front"] = v
v = copy.deepcopy(cals["twelve_thirty_festivals"])
v["months"][3]["days"] = 20
cals["tt_fest_month3_short"] = v
v = copy.deepcopy(cals["twelve_thirty_festivals"])
del v["months"][1]
cals["tt_fest_festival1_removed"] = v
v = copy.deepcopy(cals["twelve_thirty_festivals"])
v["months"][0]["name"] = "Renamed"
v["era"]["label"] = "NE"
v["week"]["length"] = 8
cals["tt_fest_renamed"] = v
v = copy.deepcopy(cals["twelve_thirty_festivals"])
v["months"][10]["rules"] = [{"every": 8, "offset": 0, "skip": False}]
cals["tt_fest_leap_every_8"] = v
v = copy.deepcopy(cals["gregorian"])
v["months"][2]["rules"] = [{"every": 4, "offset": 0, "skip": False}]
cals["greg_no_century_rule"] = v
v = copy.deepcopy(cals["gregorian"])
v["months"][1]["days"] = 27
cals["greg_short_february"] = v


class Oracle:
    def __init__(s, defn, lo, hi):
        s.defn = defn
        s.days = []
        s.index = {}
        for y in list(range(lo, 0)) + list(range(1, hi + 1)):
            a = y if y > 0 else y + 1
            for i, e in enumerate(defn["months"]):
                present = True
                if e.get("kind") == "leap":
                    present = False
                    for r in e["rules"]:
                        if (a - r["offset"]) % r["every"] == 0:
                            present = not r["skip"]
                if present:
                    for d in range(1, e["days"] + 1):
                        s.index[(y, i, d)] = len(s.days)
                        s.days.append((y, i, d))
        s.zero = s.index[
            (
                1,
                next(
                    i for i, e in enumerate(defn["months"]) if e.get("kind") != "leap"
                ),
                1,
            )
        ]
        outside = {i for i, e in enumerate(defn["months"]) if e.get("outside_week")}
        s.outside = [m in outside for _y, m, _d in s.days]
        s.inside_prefix = [0]
        for out_of_week in s.outside:
            s.inside_prefix.append(s.inside_prefix[-1] + (0 if out_of_week else 1))

    def weekday(s, n):
        """[index, name] counting only in-week days from day zero, or None."""
        i = n + s.zero
        if s.outside[i]:
            return None
        week = s.defn["week"]
        idx = (s.inside_prefix[i] - s.inside_prefix[s.zero] + week["offset"]) % week[
            "length"
        ]
        return [idx, week["names"][idx] if week["names"] else None]

    def sort(s, y, m, d):
        return s.index[(y, m, d)] - s.zero

    def date(s, n):
        y, m, d = s.days[n + s.zero]
        return D(y, m, d)


ORACLE_RANGE = {"gregorian": (-401, 2100)}
cases = []


def add(cal, fn, args, expect=None, error=False, note=""):
    c = {"id": f"{cal}:{fn}:{len(cases)}", "calendar": cal, "fn": fn, "args": args}
    if error:
        c["error"] = True
    else:
        c["expect"] = expect
    if note:
        c["note"] = note
    cases.append(c)


orc = {}
for name in [
    "twelve_thirty",
    "twelve_thirty_festivals",
    "gregorian",
    "blank",
    "harptos_like",
    "two_moons_13",
    "uneven_two_leaps",
]:
    lo, hi = ORACLE_RANGE.get(name, (-40, 130))
    o = orc[name] = Oracle(cals[name], lo, hi)
    defn = cals[name]
    ns = set()
    # year edges
    for y in (-3, -2, -1, 1, 2, 3, 4, 8):
        first = o.sort(
            *[
                y,
                next(
                    i for i, e in enumerate(defn["months"]) if e.get("kind") != "leap"
                ),
                1,
            ]
        )
        ns.add(first)
        ns.add(first - 1)
    yrs = [k for k in o.index if k[0] == 4]
    ns.add(o.index[yrs[-1]] - o.zero)
    for _ in range(9):
        ns.add(rnd.randint(-(o.zero - 5), len(o.days) - o.zero - 5))
    for n in sorted(ns):
        y, m, d = o.days[n + o.zero]
        add(name, "to_sort", [D(y, m, d)], n)
        add(name, "from_sort", [n], D(y, m, d))
    for n in sorted(ns)[::5]:
        add(name, "round_trip", [n], n)
    # month / year precision sort at the first day
    add(
        name,
        "to_sort",
        [D(2, 0, 9, "month")],
        o.sort(2, 0, 1),
        note="month precision ignores d",
    )
    add(name, "to_sort", [D(3, 0, 1, "year")], o.sort(3, 0, 1), note="year precision")
    add(name, "to_sort", [D(-1, 0, 1, "year")], o.sort(-1, 0, 1), note="year before 1")
    add(name, "to_sort", [D(1, 0, 1, "day")], 0, note="day zero")
    # days_in_year
    for y in (-4, -3, -1, 1, 2, 3, 4, 5, 8, 9, 27, 28):
        if (y, 0, 1) not in o.index:
            continue
        count = sum(1 for k in o.index if k[0] == y)
        add(name, "days_in_year", [y], count)
    # weekdays
    for n in sorted(ns)[:5] + [0, 1, -1]:
        add(name, "weekday", [o.date(n)], o.weekday(n))
    # the days around each outside-the-week day: the week skips them
    for y in (-4, -1, 1, 3, 4, 5):
        for i, e in enumerate(defn["months"]):
            if e.get("outside_week") and (y, i, 1) in o.index:
                n = o.sort(y, i, 1)
                for k in (-2, -1, 0, 1, 2):
                    add(
                        name,
                        "weekday",
                        [o.date(n + k)],
                        o.weekday(n + k),
                        note=f"around {e['name']} in year {y}",
                    )
    # errors
    add(name, "validate_date", [D(0, 0, 1)], error=True, note="there is no year 0")
    add(
        name,
        "validate_date",
        [D(1, len(defn["months"]), 1)],
        error=True,
        note="month index out of range",
    )
    add(
        name,
        "validate_date",
        [D(1, 0, defn["months"][0]["days"] + 1)],
        error=True,
        note="day beyond the month",
    )
    add(name, "validate_date", [D(1, 0, 0)], error=True, note="day 0")
    add(
        name,
        "validate_date",
        [D(1, 0, 1, "week")],
        error=True,
        note="unknown precision",
    )
    add(
        name,
        "validate_date",
        [D(-1, 0, 1)],
        expect=None,
        note="the year before 1 is fine",
    )
    add(
        name,
        "validate_date",
        [D(100001, 0, 1)],
        error=True,
        note="beyond the supported range",
    )
    add(name, "to_sort", [D(0, 0, 1)], error=True)
    add(name, "add_days", [D(1, 0, 1), 0], D(1, 0, 1))


# --- Gregorian facts against datetime ---
def gm(date):  # datetime.date -> engine date
    m = date.month - 1
    idx = m if m <= 1 else m + 1
    if date.month == 2 and date.day == 29:
        return D(date.year, 2, 1)
    return D(date.year, idx, date.day)


G = "gregorian"
for date in [
    dt.date(1970, 1, 1),
    dt.date(2000, 2, 28),
    dt.date(2000, 3, 1),
    dt.date(1900, 3, 1),
    dt.date(2024, 12, 31),
    dt.date(1, 1, 1),
    dt.date(2026, 10, 17),
    dt.date(1999, 12, 31),
    dt.date(2100, 3, 1),
    dt.date(1600, 2, 29),
]:
    add(G, "to_sort", [gm(date)], date.toordinal() - 1, note=f"datetime says {date}")
    add(
        G,
        "weekday",
        [gm(date)],
        [
            date.weekday(),
            [
                "Monday",
                "Tuesday",
                "Wednesday",
                "Thursday",
                "Friday",
                "Saturday",
                "Sunday",
            ][date.weekday()],
        ],
    )
# leap years at the boundaries: is Feb 29 present
for y, leap in [
    (1900, False),
    (2000, True),
    (2100, False),
    (2024, True),
    (2023, False),
    (1600, True),
    (1, False),
    (4, True),
    (-1, True),
    (-5, True),
    (-2, False),
    (-4, False),
]:
    add(
        G,
        "days_in_year",
        [y],
        366 if leap else 365,
        note=f"{y} {'is' if leap else 'is not'} a leap year",
    )
    if leap:
        add(G, "validate_date", [D(y, 2, 1)], expect=None)
    else:
        add(G, "validate_date", [D(y, 2, 1)], error=True, note="no 29 February")
add(G, "entries_in_year", [2000], [e["name"] for e in cals[G]["months"]])
add(
    G,
    "entries_in_year",
    [1900],
    [e["name"] for e in cals[G]["months"] if e["name"] != "Leap Day"],
)
add(G, "add_days", [D(1999, 12, 31), 1], D(2000, 0, 1))
add(G, "add_days", [D(2000, 1, 28), 1], D(2000, 2, 1), note="Feb 29 is its own entry")
add(G, "add_days", [D(1900, 1, 28), 1], D(1900, 3, 1))
add(G, "add_days", [D(2000, 3, 1), -1], D(2000, 2, 1), note="back to the leap day")
add(
    G,
    "add_days",
    [D(1, 0, 1), -1],
    D(-1, 12, 31),
    note="the day before year 1 is the last day of year -1",
)
add(
    G,
    "add_days",
    [D(2026, 10, 1, "month", True), 14],
    D(2026, 10, 15, "day", True),
    note="month precision counts from the first, about kept",
)
# moon
add(
    G,
    "moon_phases",
    [D(2000, 0, 21)],
    [{"name": "Moon", "phase": "full", "fraction": 0.5}],
)
add(
    G,
    "moon_phases",
    [D(2000, 1, 5)],
    [{"name": "Moon", "phase": "new", "fraction": (15 / 29.530588853 + 0.5) % 1}],
    note="15 days on",
)

# --- formatting ---
H = "harptos_like"


def hi_idx(n):
    return [e["name"] for e in cals[H]["months"]].index(n)


add(H, "format_date", [D(1492, hi_idx("Mirtul"), 15)], "15 Mirtul, 1492 DR")
add(H, "format_date", [D(1492, hi_idx("Midsummer"), 1)], "Midsummer, 1492 DR")
add(H, "format_date", [D(1492, hi_idx("Shieldmeet"), 1)], "Shieldmeet, 1492 DR")
add(
    H,
    "format_date",
    [D(1491, hi_idx("Shieldmeet"), 1)],
    error=True,
    note="1491 is not a leap year",
)
add(H, "format_date", [D(800, 0, 1, "year", True)], "about 800 DR")
add(H, "format_date", [D(1492, hi_idx("Mirtul"), 1, "month")], "Mirtul 1492 DR")
add(
    H,
    "format_date",
    [D(1492, hi_idx("Mirtul"), 1, "month", True)],
    "about Mirtul 1492 DR",
)
add(H, "format_date", [D(-200, 0, 1, "year")], "200 before DR")
add(H, "format_date", [D(-1, 0, 3)], "3 Hammer, 1 before DR")
add(
    H,
    "format_date",
    [D(1492, hi_idx("Greengrass"), 1, "month")],
    "Greengrass, 1492 DR",
    note="a festival has no month form",
)
add(
    H,
    "format_date",
    [D(1492, hi_idx("Mirtul"), 15, "day", True)],
    "about 15 Mirtul, 1492 DR",
)
Mi = hi_idx("Mirtul")
Ky = hi_idx("Kythorn")
add(H, "format_range", [D(1492, Mi, 3), D(1492, Mi, 5)], "3–5 Mirtul, 1492 DR")
add(
    H,
    "format_range",
    [D(1492, Mi, 30), D(1492, Ky, 2)],
    "30 Mirtul – 2 Kythorn, 1492 DR",
)
add(H, "format_range", [D(1492, Mi, 3), D(1492, Mi, 3)], "3 Mirtul, 1492 DR")
add(
    H,
    "format_range",
    [D(1491, hi_idx("Nightal"), 30), D(1492, 0, 2)],
    "30 Nightal, 1491 DR – 2 Hammer, 1492 DR",
)
add(
    H,
    "format_range",
    [D(1492, hi_idx("Flamerule"), 30), D(1492, hi_idx("Midsummer"), 1)],
    "30 Flamerule – Midsummer, 1492 DR",
)
add(
    H,
    "format_range",
    [D(1492, hi_idx("Midsummer"), 1), D(1492, hi_idx("Shieldmeet"), 1)],
    "Midsummer – Shieldmeet, 1492 DR",
)
add(
    H,
    "format_range",
    [D(1492, hi_idx("Midsummer"), 1), D(1492, hi_idx("Midsummer"), 1)],
    "Midsummer, 1492 DR",
)
add(
    H,
    "format_range",
    [D(-2, Mi, 29), D(-1, 0, 2)],
    "29 Mirtul, 2 before DR – 2 Hammer, 1 before DR",
)
add(
    H,
    "format_range",
    [D(1492, Mi, 1, "month"), D(1492, Ky, 1, "month")],
    "Mirtul 1492 DR – Kythorn 1492 DR",
)
add(
    H,
    "format_range",
    [D(1492, Mi, 3), D(1492, Mi, 1, "month")],
    "3 Mirtul, 1492 DR – Mirtul 1492 DR",
    note="mixed precision is two full dates",
)
add(
    G,
    "format_date",
    [D(2000, 2, 1)],
    "February 29, 2000 AD",
    note="leap entry reads_as",
)
add(G, "format_date", [D(2026, 10, 17)], "October 17, 2026 AD")
add(G, "format_date", [D(2026, 10, 1, "month")], "October 2026 AD")
add(
    G,
    "format_date",
    [D(2000, 2, 1, "month")],
    "February 2000 AD",
    note="the leap day belongs to February",
)
add(G, "format_date", [D(-43, 3, 15)], "March 15, 43 BC")
add(G, "format_date", [D(-43, 3, 15, "day", True)], "about March 15, 43 BC")
add(
    G,
    "format_range",
    [D(2000, 1, 28), D(2000, 2, 1)],
    "February 28–29, 2000 AD",
    note="Feb 28 and the leap day read as one month",
)
add(
    G, "format_range", [D(2000, 1, 28), D(2000, 3, 2)], "February 28 – March 2, 2000 AD"
)
add(G, "format_range", [D(2026, 10, 17), D(2026, 10, 19)], "October 17–19, 2026 AD")
add(
    G,
    "format_range",
    [D(2026, 12, 30), D(2027, 0, 2)],
    "December 30, 2026 AD – January 2, 2027 AD",
)
T = "twelve_thirty"
add(T, "format_date", [D(5, 2, 9)], "9 Month 3, 5")
add(T, "format_date", [D(-5, 2, 9)], "9 Month 3, 5 before")
add(T, "format_range", [D(5, 2, 9), D(5, 2, 12)], "9–12 Month 3, 5")
add(T, "format_range", [D(5, 2, 29), D(5, 3, 2)], "29 Month 3 – 2 Month 4, 5")
add("blank", "format_date", [D(1, 0, 1)], "1 Month 1, 1")
two = "two_moons_13"
add(two, "format_date", [D(4, 12, 28)], "Moonth 13 28, 4 AE")
add(two, "format_range", [D(4, 12, 20), D(4, 12, 28)], "Moonth 13 20–28, 4 AE")
add(
    two, "format_range", [D(4, 11, 28), D(4, 12, 2)], "Moonth 12 28 – Moonth 13 2, 4 AE"
)


# --- session_range: every branch (Q184 a) ---
def sr(cal, start, amount, unit, pm, end_expect):
    s = dict(start)
    s["about"] = False
    add(cal, "session_range", [start, amount, unit, pm], [s, end_expect])


sr(H, D(1492, Mi, 3), 1, "days", False, D(1492, Mi, 3))
sr(H, D(1492, Mi, 3), 2, "days", False, D(1492, Mi, 4))
sr(H, D(1492, Mi, 3), 3, "days", True, D(1492, Mi, 5))
sr(H, D(1492, Mi, 3), 30, "days", False, D(1492, Ky, 2))
sr(H, D(1492, Mi, 3), 4, "hours", False, D(1492, Mi, 3))
sr(H, D(1492, Mi, 3), 4, "hours", True, D(1492, Mi, 4))
sr(H, D(1492, Mi, 3), 23.5, "hours", False, D(1492, Mi, 3))
sr(H, D(1492, Mi, 3), 24, "hours", False, D(1492, Mi, 4))
sr(H, D(1492, Mi, 3), 24, "hours", True, D(1492, Mi, 5))
sr(H, D(1492, Mi, 3), 40, "hours", False, D(1492, Mi, 4))
sr(H, D(1492, Mi, 3), 40, "hours", True, D(1492, Mi, 5))
sr(H, D(1492, Mi, 3), 48, "hours", False, D(1492, Mi, 5))
sr(H, D(1492, Mi, 3), 0.5, "hours", False, D(1492, Mi, 3))
sr(H, D(1492, Mi, 30), 2, "days", False, D(1492, hi_idx("Kythorn"), 1))
sr(
    H,
    D(1492, hi_idx("Flamerule"), 30),
    2,
    "days",
    False,
    D(1492, hi_idx("Midsummer"), 1),
)
sr(
    H,
    D(1492, hi_idx("Flamerule"), 30),
    3,
    "days",
    False,
    D(1492, hi_idx("Shieldmeet"), 1),
)
sr(
    H,
    D(1491, hi_idx("Flamerule"), 30),
    3,
    "days",
    False,
    D(1491, hi_idx("Eleasis"), 1),
)
sr(
    H,
    D(1491, hi_idx("Nightal"), 30),
    2,
    "days",
    False,
    D(1492, 0, 1),
)
sr(H, D(1491, hi_idx("Nightal"), 30), 5, "hours", True, D(1492, 0, 1))
sr(G, D(2000, 1, 28), 3, "days", False, D(2000, 3, 1))
sr(G, D(1900, 1, 28), 2, "days", False, D(1900, 3, 1))
sr(G, D(-1, 12, 31), 2, "days", False, D(1, 0, 1))
add(H, "session_range", [D(1492, Mi, 3), 0, "days", False], error=True, note="0 days")
add(
    H,
    "session_range",
    [D(1492, Mi, 3), 1.5, "days", False],
    error=True,
    note="fractional days",
)
add(H, "session_range", [D(1492, Mi, 3), 0, "hours", False], error=True, note="0 hours")
add(H, "session_range", [D(1492, Mi, 3), -3, "hours", False], error=True)
add(
    H,
    "session_range",
    [D(1492, Mi, 3), 2, "weeks", False],
    error=True,
    note="unknown unit",
)
add(
    H,
    "session_range",
    [D(1492, Mi, 1, "month"), 2, "days", False],
    error=True,
    note="start must be an exact day",
)
add(
    H,
    "session_range",
    [D(1491, hi_idx("Shieldmeet"), 1), 2, "days", False],
    error=True,
    note="start on an absent leap day",
)
# the formatted range of a session, end to end
add(H, "format_range", [D(1492, Mi, 3), D(1492, Mi, 5)], "3–5 Mirtul, 1492 DR")

# --- moons ---
tw = "two_moons_13"
od = orc[tw]
anchor = od.sort(3, 4, 10)


def moons_at(big, small):
    return [
        {"name": "Greater", "phase": big[0], "fraction": big[1]},
        {"name": "Lesser", "phase": small[0], "fraction": small[1]},
    ]


def small(n):
    t = n / 13.5
    f = (t - int(t // 1)) + 0.5
    f = f - 1 if f >= 1 else f
    ph = [
        "new",
        "waxing crescent",
        "first quarter",
        "waxing gibbous",
        "full",
        "waning gibbous",
        "last quarter",
        "waning crescent",
    ][int(f * 8 + 0.5) % 8]
    return (ph, f)


for k, big in [
    (0, ("full", 0.5)),
    (14, ("new", 0.0)),
    (7, ("last quarter", 0.75)),
    (-7, ("first quarter", 0.25)),
    (3, ("waning gibbous", 3 / 28 + 0.5)),
    (-3, ("waxing gibbous", -3 / 28 + 0.5)),
    (28, ("full", 0.5)),
    (-28, ("full", 0.5)),
    (10, ("waning crescent", 10 / 28 + 0.5)),
    (-12, ("waxing crescent", -12 / 28 + 0.5)),
    (12, ("waning crescent", 12 / 28 + 0.5)),
]:
    n = anchor + k
    add(tw, "moon_phases", [od.date(n)], moons_at(big, small(n)))
add(
    H,
    "moon_phases",
    [D(1, 0, 1)],
    [{"name": "Selune", "phase": "full", "fraction": 0.5}],
)
add(
    H,
    "moon_phases",
    [D(1, 0, 16)],
    [{"name": "Selune", "phase": "new", "fraction": 15 / 30.4375 + 0.5}],
    note="half a cycle on, nearly new",
)
add(T, "moon_phases", [D(1, 0, 1)], [], note="no moons")

# --- check_change and remap_dates (C6): entries are matched by id ---
F = "twelve_thirty_festivals"
names = [e["name"] for e in cals[F]["months"]]


def fi(name):
    return names.index(name)


def cc(cal, dates, expect, note):
    add(F, "check_change", [{"$calendar": cal}, dates], expect, note=note)


cc(F, [D(3, 0, 5), D(3, fi("Festival 3"), 1)], {"invalid": [], "moved": 0}, "no change")
cc(
    "tt_fest_renamed",
    [D(3, 0, 5), D(3, 4, 7)],
    {"invalid": [], "moved": 0},
    "renaming moves nothing",
)
dates = [D(3, 0, 5), D(3, fi("Festival 3"), 1), D(2, 2, 9)]
cc(
    "tt_fest_added_front",
    dates,
    {"invalid": [], "moved": 3},
    "festival added first: every date keeps its day and moves",
)
cc(
    "tt_fest_added_front",
    [D(3, 0, 5, "year")],
    {"invalid": [], "moved": 1},
    "year precision still moves in later years",
)
add(
    F,
    "remap_dates",
    [{"$calendar": "tt_fest_added_front"}, dates],
    [D(3, 1, 5), D(3, fi("Festival 3") + 1, 1), D(2, 3, 9)],
    note="every index shifts by the new first entry",
)
add(
    F,
    "remap_dates",
    [{"$calendar": "tt_fest_added_front"}, [D(3, 0, 5, "year")]],
    [D(3, 0, 5, "year")],
    note="year precision is untouched",
)
# a festival inserted before a used month (year 1: only the later dates move)
used = [D(1, 2, 9), D(1, 4, 1), D(1, fi("Festival 2"), 1), D(1, fi("Festival 3"), 1)]
cc(
    "tt_fest_added_before_m4",
    used,
    {"invalid": [], "moved": 3},
    "festival inserted before month 4: dates keep their meaning, later ones move",
)
add(
    F,
    "remap_dates",
    [{"$calendar": "tt_fest_added_before_m4"}, used],
    [D(1, 2, 9), D(1, 5, 1), D(1, 6, 1), D(1, 10, 1)],
    note="indexes after the insertion shift by one",
)
# two months reordered: M1 <-> M2 (F1 stays between them)
swapped = [D(1, 0, 5), D(1, 1, 1), D(1, 2, 3), D(1, 3, 1)]
cc(
    "tt_fest_swap_m1_m2",
    swapped,
    {"invalid": [], "moved": 2},
    "reordering two months: dates follow their month, festival and month 3 stay",
)
add(
    F,
    "remap_dates",
    [{"$calendar": "tt_fest_swap_m1_m2"}, swapped],
    [D(1, 2, 5), D(1, 1, 1), D(1, 0, 3), D(1, 3, 1)],
    note="the two months swap indexes",
)
# removing an unused month (month 12 is last; year-2 dates move, year 1 before it do not)
cc(
    "tt_fest_month12_removed",
    [D(1, 0, 5), D(2, 0, 5)],
    {"invalid": [], "moved": 1},
    "removing an unused month moves only later years",
)
add(
    F,
    "remap_dates",
    [{"$calendar": "tt_fest_month12_removed"}, [D(1, 0, 5), D(2, 0, 5)]],
    [D(1, 0, 5), D(2, 0, 5)],
    note="earlier indexes are unchanged",
)
# removing a used month is refused
cc(
    "tt_fest_month12_removed",
    [D(1, 17, 30), D(1, 0, 5)],
    {"invalid": [D(1, 17, 30)], "moved": 0},
    "removing a month a date falls on is refused",
)
add(
    F,
    "remap_dates",
    [{"$calendar": "tt_fest_month12_removed"}, [D(1, 17, 30)]],
    error=True,
    note="no remapping onto a removed entry",
)
cc(
    "tt_fest_month3_short",
    [D(1, fi("Month 3"), 25), D(1, fi("Month 3"), 20), D(1, fi("Month 3"), 21)],
    {"invalid": [D(1, fi("Month 3"), 25), D(1, fi("Month 3"), 21)], "moved": 0},
    "making a month too short",
)
cc(
    "tt_fest_month3_short",
    [D(3, 4, 1)],
    {"invalid": [], "moved": 1},
    "a date in a later month shifts",
)
cc(
    "tt_fest_festival1_removed",
    [D(3, fi("Festival 1"), 1), D(1, 0, 1)],
    {"invalid": [D(3, fi("Festival 1"), 1)], "moved": 0},
    "removing a festival day that a date falls on",
)
cc(
    "tt_fest_festival1_removed",
    [D(1, 5, 1), D(1, 0, 1)],
    {"invalid": [], "moved": 1},
    "removing an unused festival day moves later dates",
)
add(
    F,
    "remap_dates",
    [{"$calendar": "tt_fest_festival1_removed"}, [D(1, 5, 1), D(1, 0, 1)]],
    [D(1, 4, 1), D(1, 0, 1)],
    note="indexes after the removed entry drop by one",
)
cc(
    "tt_fest_leap_every_8",
    [D(4, fi("Leap Day"), 1), D(8, fi("Leap Day"), 1)],
    {"invalid": [D(4, fi("Leap Day"), 1)], "moved": 1},
    "a leap rule that drops year 4's leap day; year 8's stays but moves a day",
)
cc(
    "tt_fest_leap_every_8",
    [D(3, 5, 1), D(7, 5, 1)],
    {"invalid": [], "moved": 1},
    "year 3 has no earlier leap day; year 7 loses the one in year 4",
)
add(
    "gregorian",
    "check_change",
    [
        {"$calendar": "greg_no_century_rule"},
        [D(1900, 2, 1), D(2000, 2, 1), D(1950, 5, 5)],
    ],
    {"invalid": [], "moved": 2},
    note="1900 gains a leap day: it was absent before so it is not counted, later dates move",
)
add(
    "gregorian",
    "check_change",
    [
        {"$calendar": "greg_short_february"},
        [D(2001, 1, 28), D(2001, 1, 27), D(2001, 3, 1)],
    ],
    {"invalid": [D(2001, 1, 28)], "moved": 2},
    note="shortening February moves everything after the first one",
)

# --- named ages ---
for a, b, e in [
    (10, 20, 15.0),
    (0, 1, 0.5),
    (-10, 10, 0.0),
    (5, 5, 5.0),
    (3, 4, 3.5),
    (None, 10, 9.0),
    (10, None, 11.0),
    (None, None, 0.0),
    (-8.5, -8, -8.25),
    (100000, 100001, 100000.5),
]:
    add(None, "named_age_between", [a, b], e)
add(
    None,
    "named_age_between",
    [20, 10],
    error=True,
    note="neighbours in the wrong order",
)
for i, c in enumerate(cases):
    c["id"] = f"{i:03d}:{c['calendar'] or 'none'}:{c['fn']}"
ABOUT = (
    "Shared test cases for the in-world calendar engine; run by "
    "tests/test_world_calendar_cases.py and src/calendar/engine.test.js. Expected "
    "values come from brute-force day enumeration, datetime and hand-written "
    "text, not from the engine; scripts/calendar_cases.py builds this file. "
    "Built-in presets are embedded and checked against the shipped files."
)
head = {
    "about": ABOUT,
    "presets": ["twelve_thirty", "twelve_thirty_festivals", "gregorian", "blank"],
    "calendars": cals,
}
txt = json.dumps(head, indent=1, ensure_ascii=False)
txt = (
    txt[:-2]
    + ',\n "cases": [\n'
    + ",\n".join("  " + json.dumps(c, ensure_ascii=False) for c in cases)
    + "\n ]\n}\n"
)

if "--check" in sys.argv:
    if not OUT.exists() or OUT.read_text(encoding="utf-8") != txt:
        print(
            f"{OUT.relative_to(ROOT)} is out of date: run scripts/calendar_cases.py",
            file=sys.stderr,
        )
        sys.exit(1)
    print(f"{OUT.relative_to(ROOT)} is up to date ({len(cases)} cases)")
else:
    OUT.write_text(txt, encoding="utf-8")
    print(len(cases), "cases")
