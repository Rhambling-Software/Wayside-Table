"""The in-world calendar engine (#126, design C2, C4, C5, C6).

Pure functions over a calendar *definition* (the plain dict form of
``app.schemas.world_calendar.CalendarDefinition``; the format is described in
that module). There is no database, no clock and no I/O here, apart from
reading the shipped presets.

``webapp/frontend/src/calendar/engine.js`` is the same arithmetic in
JavaScript, and ``world_calendar_cases.json`` (``webapp/frontend/src/calendar/
cases.json``) is run through both. Change one, change the other.

A *date* is ``{"y", "m", "d", "precision": "day"|"month"|"year", "about": bool}``.
``m`` is an index into the definition's ``months`` list (festival and leap days
have an index of their own). Month precision ignores ``d`` and year precision
ignores ``m`` and ``d``; either sorts at the first day of the period.

**Years and sort numbers.** Year 1 is the first year of the era; the year before
it is -1 (there is no year 0). The sort number of a day is the count of days
since the first day of year 1, so earlier days are negative. Leap rules are
evaluated on the astronomical year (1 -> 1, -1 -> 0, -2 -> -1), which makes the
proleptic Gregorian calendar come out right.
"""

from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path
from typing import Any

MAX_YEAR = 100_000

#: Moon phase names, in order of the cycle from the new moon.
MOON_PHASES = (
    "new",
    "waxing crescent",
    "first quarter",
    "waxing gibbous",
    "full",
    "waning gibbous",
    "last quarter",
    "waning crescent",
)

PRESETS_DIR = Path(__file__).resolve().parent.parent / "world_calendar_presets"
PRESET_KEYS = ("twelve_thirty", "twelve_thirty_festivals", "gregorian", "blank")


class CalendarError(ValueError):
    """A date or a request the calendar cannot honour."""


# --------------------------------------------------------------------------
# Presets
# --------------------------------------------------------------------------


def load_preset(key: str) -> dict[str, Any]:
    """A fresh copy of a shipped preset definition."""
    if key not in PRESET_KEYS:
        raise CalendarError(f"unknown calendar preset '{key}'")
    return json.loads((PRESETS_DIR / f"{key}.json").read_text(encoding="utf-8"))


# --------------------------------------------------------------------------
# Years and leap rules
# --------------------------------------------------------------------------


def _astro(y: int) -> int:
    """Astronomical year: year 1 -> 1, year -1 -> 0 (no year 0 in the calendar)."""
    return y if y > 0 else y + 1


def _year_of(a: int) -> int:
    return a if a >= 1 else a - 1


def _rules_key(entry: dict) -> tuple:
    return tuple(
        (int(r["every"]), int(r.get("offset", 0)), bool(r.get("skip", False)))
        for r in entry.get("rules") or ()
    )


@lru_cache(maxsize=256)
def _leap_table(rules: tuple) -> tuple[int, tuple[int, ...]]:
    """(period, prefix) where prefix[i] counts the leap years among a in [0, i)."""
    period = 1
    for every, _o, _s in rules:
        period = period * every // math.gcd(period, every)
    prefix = [0]
    for a in range(period):
        present = False
        for every, offset, skip in rules:
            if (a - offset) % every == 0:
                present = not skip
        prefix.append(prefix[-1] + (1 if present else 0))
    return period, tuple(prefix)


def _leap_before(rules: tuple, n: int) -> int:
    """How many astronomical years a in [0, n) the rules make leap (n may be negative)."""
    period, prefix = _leap_table(rules)
    q, r = divmod(n, period)
    return q * prefix[period] + prefix[r]


def _leap_present(rules: tuple, a: int) -> bool:
    return _leap_before(rules, a + 1) - _leap_before(rules, a) == 1


def _is_present(entry: dict, y: int) -> bool:
    if entry.get("kind", "month") != "leap":
        return True
    return _leap_present(_rules_key(entry), _astro(y))


def entries_in_year(defn: dict, y: int) -> list[tuple[int, dict]]:
    """The (index, entry) pairs present in year ``y``, in order."""
    return [(i, e) for i, e in enumerate(defn["months"]) if _is_present(e, y)]


def days_in_year(defn: dict, y: int) -> int:
    return sum(int(e["days"]) for _i, e in entries_in_year(defn, y))


def _base_days(defn: dict) -> int:
    return sum(
        int(e["days"]) for e in defn["months"] if e.get("kind", "month") != "leap"
    )


def _days_before_a(defn: dict, a: int) -> int:
    """Days from the first day of year 1 to the first day of astronomical year ``a``."""
    total = (a - 1) * _base_days(defn)
    for e in defn["months"]:
        if e.get("kind", "month") == "leap":
            rules = _rules_key(e)
            total += (_leap_before(rules, a) - _leap_before(rules, 1)) * int(e["days"])
    return total


# --------------------------------------------------------------------------
# Dates
# --------------------------------------------------------------------------


def _norm(date: dict) -> dict:
    return {
        "y": date["y"],
        "m": date.get("m", 0),
        "d": date.get("d", 1),
        "precision": date.get("precision", "day"),
        "about": bool(date.get("about", False)),
    }


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def validate_date(defn: dict, date: dict) -> None:
    """Raise ``CalendarError`` unless ``date`` exists in this calendar.

    Refuses year 0, a year beyond +-100000, an unknown precision, a month index
    out of range, a leap entry in a year the rules leave it out of, and a day
    beyond the entry's length.
    """
    dt = _norm(date)
    y = dt["y"]
    if not _is_int(y) or y == 0 or abs(y) > MAX_YEAR:
        raise CalendarError("the year must be a whole number other than 0")
    if dt["precision"] not in ("day", "month", "year"):
        raise CalendarError(f"unknown precision '{dt['precision']}'")
    if dt["precision"] == "year":
        return
    m = dt["m"]
    if not _is_int(m) or not 0 <= m < len(defn["months"]):
        raise CalendarError(f"there is no month number {m}")
    entry = defn["months"][m]
    if not _is_present(entry, y):
        raise CalendarError(f"{entry['name']} does not occur in year {y}")
    if dt["precision"] == "month":
        return
    d = dt["d"]
    if not _is_int(d) or not 1 <= d <= int(entry["days"]):
        raise CalendarError(
            f"{entry['name']} has {entry['days']} days; there is no day {d}"
        )


def to_sort(defn: dict, date: dict) -> int:
    """The sort number (days since the first day of year 1) of a date.

    Month and year precision give the first day of the month or year.
    """
    validate_date(defn, date)
    dt = _norm(date)
    y = dt["y"]
    n = _days_before_a(defn, _astro(y))
    if dt["precision"] == "year":
        return n
    for i, e in entries_in_year(defn, y):
        if i == dt["m"]:
            break
        n += int(e["days"])
    if dt["precision"] == "day":
        n += dt["d"] - 1
    return n


def from_sort(defn: dict, n: int) -> dict:
    """The day-precision date for a sort number."""
    if not _is_int(n):
        raise CalendarError("a sort number is a whole number")
    avg = float(_base_days(defn))
    for e in defn["months"]:
        if e.get("kind", "month") == "leap":
            period, prefix = _leap_table(_rules_key(e))
            avg += int(e["days"]) * prefix[period] / period
    a = math.floor(n / avg) + 1
    if abs(a) > MAX_YEAR + 2:
        raise CalendarError("that day is outside the supported range of years")
    while _days_before_a(defn, a) > n:
        a -= 1
    while _days_before_a(defn, a + 1) <= n:
        a += 1
    y = _year_of(a)
    if abs(y) > MAX_YEAR:
        raise CalendarError("that day is outside the supported range of years")
    rem = n - _days_before_a(defn, a)
    for i, e in entries_in_year(defn, y):
        if rem < int(e["days"]):
            return {"y": y, "m": i, "d": rem + 1, "precision": "day", "about": False}
        rem -= int(e["days"])
    raise CalendarError("internal error: the day fell off the year")  # pragma: no cover


def add_days(defn: dict, date: dict, n: int) -> dict:
    """The day ``n`` days after ``date`` (negative for before), as a day-precision date.

    A month- or year-precision date counts from its first day. ``about`` is kept.
    """
    if not _is_int(n):
        raise CalendarError("the number of days must be a whole number")
    out = from_sort(defn, to_sort(defn, date) + n)
    out["about"] = bool(date.get("about", False))
    return out


def session_range(
    defn: dict, start: dict, amount: float, unit: str, past_midnight: bool = False
) -> tuple[dict, dict]:
    """The (start, end) days a session covered (Q184 a).

    * ``unit == "days"``: days count the start day, so ``amount`` days end on
      ``start + (amount - 1)`` ("2 days" from the 3rd ends on the 4th).
      ``amount`` is a whole number, 1 or more. ``past_midnight`` has no effect.
    * ``unit == "hours"``: ``amount`` is greater than 0. The end is
      ``start + floor(amount / 24) + (1 if past_midnight else 0)`` days, so under
      24 hours stays on the start day unless the session ran past midnight, 24
      to 47 hours ends on the next day (the one after if it ran past midnight),
      and so on.

    ``start`` must be a day-precision date. Both ends come back as day dates
    without ``about``.
    """
    if _norm(start)["precision"] != "day":
        raise CalendarError("a session starts on an exact day")
    validate_date(defn, start)
    if unit == "days":
        if not _is_int(amount) or amount < 1:
            raise CalendarError("days covered must be a whole number, 1 or more")
        extra = amount - 1
    elif unit == "hours":
        if (
            isinstance(amount, bool)
            or not isinstance(amount, (int, float))
            or not amount > 0
        ):
            raise CalendarError("hours covered must be more than 0")
        extra = math.floor(amount / 24) + (1 if past_midnight else 0)
    else:
        raise CalendarError("the unit is 'hours' or 'days'")
    s = _norm(start)
    s["about"] = False
    return s, add_days(defn, s, extra)


# --------------------------------------------------------------------------
# Weekday and moons
# --------------------------------------------------------------------------


def _outside(entry: dict) -> bool:
    return entry.get("kind", "month") != "month" and bool(
        entry.get("outside_week", False)
    )


def _outside_before_a(defn: dict, a: int) -> int:
    """Outside-the-week days from the first day of year 1 to the start of year ``a``."""
    total = 0
    for e in defn["months"]:
        if not _outside(e):
            continue
        if e["kind"] == "festival":
            total += (a - 1) * int(e["days"])
        else:
            rules = _rules_key(e)
            total += (_leap_before(rules, a) - _leap_before(rules, 1)) * int(e["days"])
    return total


def weekday(defn: dict, date: dict) -> tuple[int, str | None] | None:
    """(index, name or None) of the weekday, or None for an outside-week day.

    Festival and leap entries with ``outside_week`` set have no weekday and are
    skipped by the week count, so the day after continues the week from the day
    before. Every other day, including festival days that are not outside the
    week, counts. ``week.offset`` is the weekday index of the first in-week day
    at or after day zero. Month and year precision use their first day.
    """
    validate_date(defn, date)
    dt = _norm(date)
    y = dt["y"]
    present = entries_in_year(defn, y)
    target = present[0][0] if dt["precision"] == "year" else dt["m"]
    if _outside(defn["months"][target]):
        return None
    a = _astro(y)
    pos = _days_before_a(defn, a) - _outside_before_a(defn, a)
    for i, e in present:
        if i == target:
            break
        if not _outside(e):
            pos += int(e["days"])
    if dt["precision"] == "day":
        pos += dt["d"] - 1
    week = defn.get("week") or {"length": 7, "names": None, "offset": 0}
    idx = (pos + int(week.get("offset", 0))) % int(week["length"])
    names = week.get("names")
    return idx, (names[idx] if names else None)


def moon_phases(defn: dict, date: dict) -> list[dict]:
    """Each moon's phase on ``date``: ``{"name", "phase", "fraction"}``.

    ``fraction`` is how far through its cycle the moon is, counted from the new
    moon: 0 is new, 0.5 full, just under 1 the last sliver. The phase name is
    the nearest of the eight in ``MOON_PHASES``, each covering an eighth of the
    cycle centred on its own point. A moon's ``full_on`` day is full.
    """
    n = to_sort(defn, date)
    out = []
    for moon in defn.get("moons") or []:
        anchor = to_sort(defn, moon["full_on"])
        t = (n - anchor) / float(moon["cycle_days"])
        f = (t - math.floor(t)) + 0.5
        if f >= 1:
            f -= 1
        idx = math.floor(f * 8 + 0.5) % 8
        out.append({"name": moon["name"], "phase": MOON_PHASES[idx], "fraction": f})
    return out


# --------------------------------------------------------------------------
# Reading dates
# --------------------------------------------------------------------------


def _year_text(defn: dict, y: int) -> str:
    era = defn.get("era") or {}
    if y > 0:
        return f"{y} {era.get('label', '')}".strip()
    return f"{-y} {era.get('before_label', '')}".strip()


def _reading(defn: dict, dt: dict) -> tuple[str, str, int | None, int]:
    """("day", month name, day, month index) or ("named", name, None, index)."""
    entry = defn["months"][dt["m"]]
    kind = entry.get("kind", "month")
    if kind == "month":
        return "day", entry["name"], dt["d"], dt["m"]
    ra = entry.get("reads_as")
    if kind == "leap" and ra:
        return (
            "day",
            defn["months"][ra["month_index"]]["name"],
            ra["day"],
            ra["month_index"],
        )
    return "named", entry["name"], None, dt["m"]


def _day_text(defn: dict, kind: str, name: str, day: int | None) -> str:
    if kind == "named":
        return name
    if (defn.get("format") or {}).get("order", "dmy") == "mdy":
        return f"{name} {day}"
    return f"{day} {name}"


def format_date(defn: dict, date: dict) -> str:
    """How a date reads: "15 Mirtul, 1492 DR" (day), "Mirtul 1492 DR" (month),
    "1492 DR" (year), "Midsummer, 1492 DR" (a festival or leap day by its own
    name), "200 before DR" (before year 1). With ``about``: "about 800 DR".
    The order of day and month follows ``format.order`` ("dmy" or "mdy")."""
    validate_date(defn, date)
    dt = _norm(date)
    year = _year_text(defn, dt["y"])
    if dt["precision"] == "year":
        text = year
    else:
        kind, name, day, _mi = _reading(defn, dt)
        if dt["precision"] == "month":
            text = f"{name}, {year}" if kind == "named" else f"{name} {year}"
        else:
            text = f"{_day_text(defn, kind, name, day)}, {year}"
    return f"about {text}" if dt["about"] else text


def format_range(defn: dict, start: dict, end: dict) -> str:
    """How a session's range reads: "3–5 Mirtul, 1492 DR" (en dash, no spaces),
    "30 Mirtul – 2 Kythorn, 1492 DR" across months, both dates in full across
    years, and just the one date when start and end are the same day. Ranges
    with a month- or year-precision end are written as two full dates."""
    validate_date(defn, start)
    validate_date(defn, end)
    s, e = _norm(start), _norm(end)
    if (s["y"], s["m"], s["d"], s["precision"]) == (
        e["y"],
        e["m"],
        e["d"],
        e["precision"],
    ):
        return format_date(defn, start)
    if s["precision"] != "day" or e["precision"] != "day" or s["y"] != e["y"]:
        return f"{format_date(defn, start)} – {format_date(defn, end)}"
    year = _year_text(defn, s["y"])
    k1, n1, d1, mi1 = _reading(defn, s)
    k2, n2, d2, mi2 = _reading(defn, e)
    if k1 == "day" and k2 == "day" and mi1 == mi2:
        if (defn.get("format") or {}).get("order", "dmy") == "mdy":
            return f"{n1} {d1}–{d2}, {year}"
        return f"{d1}–{d2} {n1}, {year}"
    return f"{_day_text(defn, k1, n1, d1)} – {_day_text(defn, k2, n2, d2)}, {year}"


# --------------------------------------------------------------------------
# Changing a calendar (C6) and named ages (C10)
# --------------------------------------------------------------------------


def _ident(entry: dict, index: int) -> str:
    return entry.get("id") or f"#{index}"


def _derive_remap(old_defn: dict, new_defn: dict) -> dict[int, int | None]:
    """Old entry position -> new position, matched by entry ``id`` (None = gone)."""
    where = {_ident(e, i): i for i, e in enumerate(new_defn["months"])}
    return {i: where.get(_ident(e, i)) for i, e in enumerate(old_defn["months"])}


def remap_dates(old_defn: dict, new_defn: dict, dates: list[dict]) -> list[dict]:
    """The dates with ``m`` rewritten for the entries' new positions.

    Entries are matched by ``id``, so inserting, removing or reordering entries
    keeps every date on the day it names. Raises ``CalendarError`` for a date on
    an entry the new definition no longer has (``check_change`` reports those
    first). Year-precision dates do not depend on ``m`` and are unchanged. The
    input is not modified.
    """
    mapping = _derive_remap(old_defn, new_defn)
    out = []
    for date in dates:
        dt = dict(date)
        if _norm(date)["precision"] != "year":
            m = _norm(date)["m"]
            if m not in mapping:
                raise CalendarError(f"there is no month number {m}")
            if mapping[m] is None:
                raise CalendarError("the month or day it falls on was removed")
            dt["m"] = mapping[m]
        out.append(dt)
    return out


def check_change(old_defn: dict, new_defn: dict, dates_in_use: list[dict]) -> dict:
    """What changing the calendar would do to the dates stored against it (C6).

    Returns ``{"invalid": [...], "reasons": [...], "moved": n}``:

    * ``invalid``: the stored dates that no longer exist under ``new_defn`` (the
      GM must move or clear them; the save is refused), with a reason each. A
      date on an entry whose ``id`` is gone is invalid, and so is a day beyond
      a shortened month or on a leap day the new rules leave out;
    * ``moved``: how many still-valid dates get a different sort number.

    Entries are matched by ``id`` (see ``remap_dates``), so a date follows its
    entry when entries are inserted, removed or reordered. A date that was
    already invalid under ``old_defn`` is never counted as moved.
    """
    mapping = _derive_remap(old_defn, new_defn)
    invalid: list[dict] = []
    reasons: list[str] = []
    moved = 0
    for date in dates_in_use:
        dt = _norm(date)
        try:
            old_sort = to_sort(old_defn, dt)
        except CalendarError:
            old_sort = None
        new_dt = dict(dt)
        if dt["precision"] != "year" and dt["m"] in mapping:
            if mapping[dt["m"]] is None:
                invalid.append(date)
                reasons.append("the month or day it falls on was removed")
                continue
            new_dt["m"] = mapping[dt["m"]]
        try:
            new_sort = to_sort(new_defn, new_dt)
        except CalendarError as exc:
            invalid.append(date)
            reasons.append(str(exc))
            continue
        if old_sort is not None and old_sort != new_sort:
            moved += 1
    return {"invalid": invalid, "reasons": reasons, "moved": moved}


def named_age_between(sort_a: float | None, sort_b: float | None) -> float:
    """The sort position for a named age placed between two neighbours (Q187 b).

    It is the midpoint, so moving one age never renumbers the others. ``None``
    stands for no neighbour on that side: before the first item the position is
    ``sort_b - 1``, after the last ``sort_a + 1``, and ``0.0`` with no
    neighbours at all. ``sort_a`` after ``sort_b`` is refused. Equal neighbours
    return that same position (there is no room; the caller renumbers).
    """
    if sort_a is None and sort_b is None:
        return 0.0
    if sort_a is None:
        return float(sort_b) - 1.0
    if sort_b is None:
        return float(sort_a) + 1.0
    if sort_a > sort_b:
        raise CalendarError("the age goes after the earlier item, before the later one")
    return (float(sort_a) + float(sort_b)) / 2.0
