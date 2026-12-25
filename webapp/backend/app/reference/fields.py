"""A reference entry's structured ``fields``, checked per kind (lane 11, #737).

Contract §3.3: every rules record may carry a ``fields`` object — an item's
bulk and weapon damage, a class's hit die, a condition's modifiers — which the
sheet definitions read as ``entry.<path>``. The adapters build it from their
source (``foundry_maps/pf2e.py``, ``open5e.py``); a native ``.qbpack`` record
may carry it directly (``questboard.py``). Either way it passes through
:func:`check` in the import pipeline before it is stored.

What this checks is **the shape the definitions read**, not the rules: a
number where a number is compared, a die written the way the expression
builds a damage string, an action cost the Actions list can print. The
authoritative list of what each definition reads is in
``app/sheets/builtin/dnd5e/README.md`` and the PF2e definition's fixtures;
the table below is the subset that can be checked without knowing which
system the pack is for. Keys it does not know pass through untouched — a
pack for a system Wayside Table has never heard of may carry anything.

A failure is never a rejection. :func:`check` returns the problem and the
pipeline keeps the record, with its fields demoted to
``extra["unvalidated_fields"]`` and a warning, exactly as it does for stats.
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable

#: A stored ``fields`` object is at most this many bytes of JSON. A class with
#: twenty levels of grants is a few kilobytes; anything near this is a
#: document someone pasted in by mistake.
MAX_FIELDS_BYTES = 32 * 1024

#: An action cost as the definitions' Actions lists print it.
ACTION_COSTS = ("one", "two", "three", "free", "reaction")

_DIE = re.compile(r"^d\d{1,3}$")
_DICE = re.compile(r"^\d{1,3}d\d{1,3}$")

Check = Callable[[Any], str | None]


def _number(value: Any) -> str | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "is a number"
    return None


def _int(value: Any) -> str | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return "is a whole number"
    return None


def _non_negative(value: Any) -> str | None:
    return _number(value) or ("is 0 or more" if value < 0 else None)


def _non_positive(value: Any) -> str | None:
    return _number(value) or ("is 0 or less (a penalty)" if value > 0 else None)


def _nullable(check: Check) -> Check:
    return lambda value: None if value is None else check(value)


def _text(value: Any) -> str | None:
    return None if isinstance(value, str) else "is text"


def _bool(value: Any) -> str | None:
    return None if isinstance(value, bool) else "is true or false"


def _text_list(value: Any) -> str | None:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        return "is a list of text"
    return None


def _lower_list(value: Any) -> str | None:
    problem = _text_list(value)
    if problem:
        return problem
    if any(v != v.lower() for v in value):
        return "is lower-case (the definitions match it exactly)"
    return None


def _object(value: Any) -> str | None:
    return None if isinstance(value, dict) else "is an object"


def _list(value: Any) -> str | None:
    return None if isinstance(value, list) else "is a list"


def _actions(value: Any) -> str | None:
    if value is None:
        return None
    if value in ACTION_COSTS:
        return None
    return "is one of: " + ", ".join(ACTION_COSTS)


def _die(value: Any) -> str | None:
    if isinstance(value, str) and _DIE.match(value):
        return None
    return 'is a die written "d6"'


def _dice_count_or_formula(value: Any) -> str | None:
    """PF2e stores a count (``1``) beside ``die``; 5e a formula (``"1d8"``)."""
    if isinstance(value, bool):
        return 'is a number of dice, or dice written "1d8"'
    if isinstance(value, int) and value >= 0:
        return None
    if isinstance(value, str) and _DICE.match(value):
        return None
    return 'is a number of dice, or dice written "1d8"'


def _hit_die(value: Any) -> str | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 2:
        return 'is the die\'s sides as a number (10, not "d10")'
    return None


def _range(value: Any) -> str | None:
    """PF2e: feet as a number (``null`` for melee); 5e: ``"80/320"``."""
    if value is None or isinstance(value, str):
        return None
    return _non_negative(value)


def _modifiers(value: Any) -> str | None:
    if not isinstance(value, list):
        return "is a list"
    for item in value:
        if not isinstance(item, dict):
            return "is a list of objects"
        if not isinstance(item.get("target"), str):
            return "names each modifier's target"
        if "value" not in item:
            return "gives each modifier a value"
    return None


#: ``path -> check`` for each kind. A path is dotted; a check runs only when
#: the path is present. Paths not listed are not checked.
SHAPES: dict[str, dict[str, Check]] = {
    "item": {
        "category": _text,
        "level": _number,
        "bulk": _non_negative,
        "bulk_per": _nullable(_non_negative),
        "price_cp": _non_negative,
        "cost_cp": _non_negative,
        "weight_lb": _non_negative,
        "actions": _actions,
        "traits": _text_list,
        "description": _text,
        "modifiers": _modifiers,
        "weapon": _object,
        "weapon.category": _text,
        "weapon.group": _nullable(_text),
        "weapon.damage": _object,
        "weapon.damage.dice": _dice_count_or_formula,
        "weapon.damage.die": _die,
        "weapon.damage.type": _text,
        "weapon.traits": _lower_list,
        "weapon.properties": _lower_list,
        "weapon.range": _range,
        "weapon.bonus": _int,
        "armor": _object,
        "armor.category": _text,
        "armor.ac_bonus": _int,
        "armor.base_ac": _int,
        "armor.dex_cap": _nullable(_int),
        "armor.check_penalty": _non_positive,
        "armor.speed_penalty": _non_positive,
        "armor.strength": _nullable(_int),
        "armor.str_min": _nullable(_int),
        "armor.stealth_disadvantage": _bool,
        "runes": _object,
        "runes.potency": _int,
        "runes.striking": _int,
        "runes.resilient": _int,
        "runes.property": _text_list,
    },
    "spell": {
        "rank": _int,
        "level": _int,
        "traditions": _lower_list,
        "actions": _nullable(_text),
        "cantrip": _bool,
        "focus": _bool,
        "concentration": _bool,
        "ritual": _bool,
        "components": _text_list,
        "classes": _text_list,
        "traits": _text_list,
        "description": _text,
    },
    "feat": {
        "level": _number,
        "category": _text,
        "prerequisites": _text_list,
        "actions": _actions,
        "traits": _text_list,
        "description": _text,
        "modifiers": _modifiers,
        "grants": _list,
    },
    "action": {
        "actions": _actions,
        "traits": _text_list,
        "description": _text,
    },
    "class": {
        "hp": _int,
        "hit_die": _hit_die,
        "key_attribute": _lower_list,
        "primary_ability": _lower_list,
        "saves": lambda v: _object(v) if isinstance(v, dict) else _lower_list(v),
        "skill_choices": _object,
        "skill_choices.choose": _int,
        "skill_choices.from": _lower_list,
        "levels": _object,
        "subclass_level": _int,
    },
    "ancestry": {
        "hp": _int,
        "size": _text,
        "speed": _int,
        "boosts": _list,
        "flaws": _list,
        "traits": _text_list,
    },
    "heritage": {
        "ancestry": _nullable(_text),
        "traits": _text_list,
        "modifiers": _modifiers,
    },
    "background": {
        "boosts": _list,
        "ability_scores": _lower_list,
        "skills": _lower_list,
        "feat": _nullable(_text),
    },
    "condition": {
        "value": _bool,
        "modifiers": _modifiers,
    },
}


def _walk(fields: dict, path: str) -> tuple[bool, Any]:
    current: Any = fields
    for key in path.split("."):
        if not isinstance(current, dict) or key not in current:
            return False, None
        current = current[key]
    return True, current


def check(kind: str, fields: Any) -> tuple[dict, str | None]:
    """Return ``(fields, None)`` when they fit, else ``({}, problem)``.

    *problem* names the first path that does not fit, in words the importer
    is shown (``"weapon.damage.die is a die written "d6""``).
    """
    if fields is None:
        return {}, None
    if not isinstance(fields, dict):
        return {}, "its fields are not an object"
    if not fields:
        return {}, None
    try:
        size = len(json.dumps(fields, allow_nan=False).encode("utf-8"))
    except (TypeError, ValueError):
        return {}, "its fields are not plain JSON"
    if size > MAX_FIELDS_BYTES:
        return {}, f"its fields are larger than {MAX_FIELDS_BYTES // 1024} KiB"
    for path, rule in SHAPES.get(kind, {}).items():
        present, value = _walk(fields, path)
        if not present:
            continue
        problem = rule(value)
        if problem:
            return {}, f"fields.{path} {problem}"
    return fields, None


# ── Shared by the adapters ────────────────────────────────────────────────────

#: A PF2e price block's denominations in copper.
_COPPER = {"pp": 1000, "gp": 100, "sp": 10, "cp": 1}


def price_in_copper(value: Any) -> int | None:
    """``{"gp": 1, "sp": 5}`` → 150. None when there is no price."""
    if not isinstance(value, dict):
        return None
    total = 0
    seen = False
    for coin, rate in _COPPER.items():
        amount = value.get(coin)
        if isinstance(amount, bool) or not isinstance(amount, (int, float)):
            continue
        total += amount * rate
        seen = True
    if not seen:
        return None
    return int(round(total))


def whole(value: float) -> int | float:
    """3.0 → 3; 0.5 stays 0.5. Keeps stored numbers the way a person writes them."""
    return int(value) if float(value).is_integer() else value
