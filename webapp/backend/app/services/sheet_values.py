"""What a sheet may hold: one value checked against its field (lane 11 PR 3).

The server validates every **source** write against the sheet's definition
(contract §3.8, route #5): an unknown path, a value of the wrong type or out
of range is a 422 naming the path (``{path, message}``). Computed fields,
derived rows, prose (written on the page, D81) and the hot half (resources and
tracks, written at the table) are not writable here.

Owner answer L8: a choice field whose choices come from content (``from``)
also takes free text, kept as a name — the way a removed pack's row keeps its
name — so a hand-typed sheet can name a class nobody has loaded.

Pure: no database. ``check`` returns the value to store (numbers normalised)
and the problems found.
"""

from __future__ import annotations

import math
import re
import uuid
from collections.abc import Mapping
from typing import Any

from app.sheets import dice

#: Longest string a ``str`` field holds when its definition doesn't say.
STR_MAX = 1_000
#: …and a ``text`` field.
TEXT_MAX = 20_000
DICE_MAX = 200
ROWS_MAX = 500
TAGS_MAX = 100
ACTION_COSTS = ("free", "reaction", "one", "two", "three", "varies")
_DIE = re.compile(r"^d[0-9]{1,3}$")

#: Written elsewhere: why a PATCH may not set a field of this type.
NOT_WRITABLE = {
    "computed": "is worked out from the rest of the sheet",
    "derived_rows": "is worked out from the rest of the sheet",
    "entries": "is changed through its rows (entries)",
    "richtext": "is written on the page",
    "resource": "is changed at the table (resources)",
    "track": "is changed at the table (resources)",
}

Problems = list[tuple[str, str]]


def _number(value: Any) -> bool:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:  # a whole number no float can hold (#1707)
        return False


def _normal(value: float | int) -> float | int:
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def _range(spec: Mapping, value: float, where: str, problems: Problems) -> None:
    lo, hi = spec.get("min"), spec.get("max")
    if lo is not None and value < lo:
        problems.append((where, f"is at least {_normal(lo)}"))
    if hi is not None and value > hi:
        problems.append((where, f"is at most {_normal(hi)}"))


def _named(value: Any, where: str, problems: Problems) -> Any:
    """A choice from content: ``{"name", "entry_id"?, "slug"?, "pack_id"?}``."""
    name = value.get("name")
    if not isinstance(name, str) or not name.strip() or len(name) > STR_MAX:
        problems.append((where, "names what it is"))
        return None
    out = {"name": name.strip()}
    for key in ("entry_id", "pack_id"):
        raw = value.get(key)
        if raw is None:
            continue
        try:
            out[key] = str(uuid.UUID(str(raw)))
        except ValueError:
            problems.append((f"{where}.{key}", "is not an id"))
    slug = value.get("slug")
    if slug is not None:
        if not isinstance(slug, str) or len(slug) > 200:
            problems.append((f"{where}.slug", "is not a slug"))
        else:
            out["slug"] = slug
    unknown = set(value) - {"name", "entry_id", "pack_id", "slug"}
    if unknown:
        problems.append((where, f"has no {', '.join(sorted(unknown))}"))
    return out


def _choice(spec: Mapping, value: Any, where: str, problems: Problems) -> Any:
    if isinstance(value, Mapping):
        if not spec.get("from"):
            problems.append((where, "is one of its choices"))
            return None
        return _named(value, where, problems)
    if not isinstance(value, str):
        problems.append((where, "is text"))
        return None
    if len(value) > STR_MAX:
        problems.append((where, f"is at most {STR_MAX} characters"))
        return None
    choices = spec.get("choices")
    if choices and not spec.get("free") and not spec.get("from"):
        if value not in choices:
            problems.append((where, f"is one of: {', '.join(choices)}"))
            return None
    return value


def check(
    spec: Mapping[str, Any],
    value: Any,
    where: str,
    *,
    scales: Mapping[str, Any] | None = None,
    in_row: bool = False,
) -> tuple[Any, Problems]:
    """``(value to store, problems)`` for *value* written to a field with
    definition *spec*; *where* names it in the problems."""
    problems: Problems = []
    t = spec.get("type")
    if t in NOT_WRITABLE:
        problems.append((where, NOT_WRITABLE[t]))
        return None, problems

    if t == "int":
        if not _number(value) or float(value) != math.floor(value):
            problems.append((where, "is a whole number"))
            return None, problems
        _range(spec, value, where, problems)
        return int(value), problems
    if t in ("number", "quantity"):
        if not _number(value):
            problems.append((where, "is a number"))
            return None, problems
        _range(spec, value, where, problems)
        return _normal(value), problems
    if t in ("modifier", "dots"):
        if not _number(value) or float(value) != math.floor(value):
            problems.append((where, "is a whole number"))
            return None, problems
        lo = spec.get("min", 0 if t == "dots" else None)
        _range({"min": lo, "max": spec.get("max")}, value, where, problems)
        return int(value), problems
    if t == "percentile":
        if not _number(value):
            problems.append((where, "is a number"))
            return None, problems
        _range({"min": 0, "max": 100}, value, where, problems)
        return _normal(value), problems
    if t in ("str", "text"):
        if not isinstance(value, str):
            problems.append((where, "is text"))
            return None, problems
        limit = spec.get("max_length") or (STR_MAX if t == "str" else TEXT_MAX)
        if len(value) > limit:
            problems.append((where, f"is at most {limit} characters"))
        return value, problems
    if t == "bool":
        if not isinstance(value, bool):
            problems.append((where, "is yes or no"))
            return None, problems
        return value, problems
    if t == "enum":
        return _choice(spec, value, where, problems), problems
    if t == "tags":
        if not isinstance(value, list):
            problems.append((where, "is a list"))
            return None, problems
        if len(value) > TAGS_MAX:
            problems.append((where, f"holds at most {TAGS_MAX}"))
            return None, problems
        out = [
            _choice(spec, item, f"{where}[{i}]", problems)
            for i, item in enumerate(value)
        ]
        return out, problems
    if t == "die":
        steps = spec.get("steps")
        if not isinstance(value, str) or (
            value not in steps if steps else not _DIE.match(value)
        ):
            problems.append(
                (where, f"is one of: {', '.join(steps)}" if steps else "is a die (d8)")
            )
            return None, problems
        return value, problems
    if t == "dice_expr":
        if not isinstance(value, str) or len(value) > DICE_MAX:
            problems.append((where, f"is dice, at most {DICE_MAX} characters"))
            return None, problems
        if value.strip() and dice.validate(value) is not None:
            problems.append((where, "is dice, like 2d6+4"))
            return None, problems
        return value, problems
    if t == "rank":
        # The evaluator's ``rank()`` reads an ordinal or a name on the field's
        # scale (conformance README, "ranks"), so both are stored as given.
        names = ((scales or {}).get(spec.get("scale")) or {}).get("names") or []
        if isinstance(value, str):
            if value in names:
                return value, problems
        elif (
            _number(value)
            and float(value) == math.floor(value)
            and 0 <= value < max(len(names), 1)
        ):
            return int(value), problems
        top = max(len(names) - 1, 0)
        problems.append(
            (where, f"is a rank: 0–{top} or one of {', '.join(names)}")
            if names
            else (where, f"is a rank from 0 to {top}")
        )
        return None, problems
    if t == "action_cost":
        if isinstance(value, str) and value in ACTION_COSTS:
            return value, problems
        if _number(value) and value in (0, 1, 2, 3):
            return int(value), problems
        problems.append((where, "is an action cost"))
        return None, problems
    if t == "rows" and not in_row:
        return check_rows(spec.get("row") or {}, value, where, spec, scales=scales)
    problems.append((where, "can't be written"))
    return None, problems


def check_rows(
    row: Mapping[str, Any],
    value: Any,
    where: str,
    spec: Mapping[str, Any] | None = None,
    *,
    scales: Mapping[str, Any] | None = None,
) -> tuple[Any, Problems]:
    """A ``rows`` field: a list of objects whose keys are the row's columns
    (and an optional ``id``)."""
    problems: Problems = []
    if not isinstance(value, list):
        return None, [(where, "is a list of rows")]
    limit = (spec or {}).get("max") or ROWS_MAX
    if len(value) > min(limit, ROWS_MAX):
        return None, [(where, f"holds at most {min(limit, ROWS_MAX)} rows")]
    out = []
    for i, item in enumerate(value):
        at = f"{where}[{i}]"
        if not isinstance(item, Mapping):
            problems.append((at, "is a row"))
            continue
        clean, found = check_row_fields(row, item, at, scales=scales, allow_id=True)
        problems.extend(found)
        out.append(clean)
    return out, problems


def check_row_fields(
    row: Mapping[str, Any],
    values: Mapping[str, Any],
    where: str,
    *,
    scales: Mapping[str, Any] | None = None,
    allow_id: bool = False,
) -> tuple[dict[str, Any], Problems]:
    """One row's values against its columns. ``None`` clears a column."""
    problems: Problems = []
    out: dict[str, Any] = {}
    for key, raw in values.items():
        at = f"{where}.{key}"
        if key == "id" and allow_id:
            if not isinstance(raw, str) or len(raw) > 64:
                problems.append((at, "is a row id"))
            else:
                out[key] = raw
            continue
        col = row.get(key)
        if not isinstance(col, Mapping):
            problems.append((at, "is not a column of this row"))
            continue
        if raw is None:
            out[key] = None
            continue
        clean, found = check(col, raw, at, scales=scales, in_row=True)
        problems.extend(found)
        out[key] = clean
    return out, problems
