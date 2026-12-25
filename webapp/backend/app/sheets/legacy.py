"""Today's stat blocks, read into sheets (lane 11 PR 7, #737; D205).

Before lane 11 a page's stat block was a flat envelope in ``lore_entries.stats``
— ``{system, schema_version, values, visibility}`` — whose ``values`` were keyed
by a system's ``game_system_schemas`` fields (``armor_class``, ``hit_points``…)
and whose one ``visibility`` (``public``, ``gm`` or ``player_private``) covered
the whole block. D205: those blocks become creature sheets on upgrade,
**keeping who could see them**.

Everything here is pure (no database, no ORM), so the data migration's frozen
copy, the compatibility shim for the old editor (until PR 13), the importer
and the drafts all read legacy values the same way:

* :func:`convert` maps legacy ``values`` through a creature definition's
  ``legacy_map`` (``armor_class`` → ``ac``), coercing each to its field's type
  (``"25 feet"`` → ``25`` for a quantity). A value that won't fit is kept aside
  (``unmapped``) — never silently dropped: the caller stores it with the old
  envelope.
* :func:`explode` turns a **non-builtin** system's legacy schema (a pack's
  ``system.json``) into a ``generated`` creature definition: one field per
  schema field, one ``property`` line per field on the block (D220 builds the
  builtin ones in as files instead).
* :func:`generic_data` is the fallback when the block's system has no
  definition at all: every value becomes a row of the generic creature's
  ``attributes``.
* :func:`field_visibility` is D205's "who could see it": ``public`` was every
  member of the campaign, so the block is the **table**'s; ``gm`` and
  ``player_private`` are the **GMs'** (conservative: a creature has no player
  of its own to be "private" to).
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from typing import Any

#: The legacy envelope's one visibility, and the audience a converted block's
#: fields get (``field_visibility["*"]``). ``public`` → the table: the old block
#: was readable by every member, as lane 8 read ``public`` facts
#: (``8a1b2c3d4e5f``). One place to change.
AUDIENCE_OF = {"public": "table", "gm": "gm", "player_private": "gm"}
LEGACY_VISIBILITIES = tuple(AUDIENCE_OF)
#: What the old editor's one select shows for a sheet's ``*`` audience.
_PUBLIC_KINDS = ("table", "party")

#: Legacy sections a schema may describe a creature with, in preference order.
SECTIONS = ("creature", "npc")

_KEY = re.compile(r"[^a-z0-9_]+")
_LEADING_NUMBER = re.compile(r"^\s*([+-]?[0-9]+(?:\.[0-9]+)?)")
#: What may follow a number and say nothing more: "feet", "ft.", "%".
_UNIT = re.compile(r"\s*(?:[^\W\d_]+\.?|%|'|′)?\s*")
_WHOLE = re.compile(r"^\s*[+-]?[0-9]+\s*$")
#: Challenge ratings written as decimals or fraction glyphs.
_CR = {
    "0.125": "1/8",
    "0.25": "1/4",
    "0.5": "1/2",
    ".125": "1/8",
    ".25": "1/4",
    ".5": "1/2",
    "⅛": "1/8",
    "¼": "1/4",
    "½": "1/2",
}
_NUMERIC_TYPES = ("int", "modifier", "dots", "number", "quantity", "percentile")


def is_envelope(stats: Any) -> bool:
    """A legacy stat envelope (not a sheet's projection, not nothing)."""
    return (
        isinstance(stats, Mapping)
        and stats.get("kind") != "sheet"
        and "schema_version" in stats
    )


def audience_json(visibility: Any) -> dict[str, str]:
    return {"kind": AUDIENCE_OF.get(str(visibility), "gm")}


def visibility_of(stored: Mapping[str, Any] | None) -> str:
    """The old editor's one select for a sheet's ``field_visibility``."""
    star = (stored or {}).get("*")
    kind = star.get("kind") if isinstance(star, Mapping) else None
    return "public" if kind in _PUBLIC_KINDS else "gm"


# ── Fields ───────────────────────────────────────────────────────────────────


def expand_fields(definition: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    """``{path: spec}`` with repeat groups expanded as the evaluator does
    (``abilities.str.mod``); ``$`` substitution is skipped — only types and
    bounds matter here."""
    out: dict[str, Mapping[str, Any]] = {}
    for group, rg in (definition.get("repeat") or {}).items():
        if not isinstance(rg, Mapping):
            continue
        for key in rg.get("keys") or []:
            for name, spec in (rg.get("fields") or {}).items():
                if isinstance(spec, Mapping):
                    out[f"{group}.{key}.{name}"] = spec
    for path, spec in (definition.get("fields") or {}).items():
        if isinstance(spec, Mapping):
            out[path] = spec
    return out


def spec_for(fields: Mapping[str, Mapping[str, Any]], path: str) -> Mapping | None:
    """A path's spec; ``<resource>.max`` of a resource whose maximum is typed
    by hand (no ``max``/``max_expr``) is a whole number of its own."""
    spec = fields.get(path)
    if spec is not None:
        return spec
    base, _, last = path.rpartition(".")
    res = fields.get(base) if last == "max" else None
    if (
        isinstance(res, Mapping)
        and res.get("type") == "resource"
        and res.get("max_expr") is None
        and not isinstance(res.get("max"), (int, float))
    ):
        return {
            "type": "int",
            "label": f"{res.get('label') or base} (max)",
            "min": 0,
        }
    return None


def _number(value: Any) -> float | int | None:
    if isinstance(value, bool):
        return None
    try:
        if isinstance(value, (int, float)) and math.isfinite(value):
            return value
    except OverflowError:  # a whole number no float can hold (#1707)
        pass
    return None


def _in_range(spec: Mapping[str, Any], value: float) -> bool:
    lo, hi = spec.get("min"), spec.get("max")
    return (lo is None or value >= lo) and (hi is None or value <= hi)


def _whole(value: Any) -> int | None:
    n = _number(value)
    if n is not None:
        return int(n) if float(n).is_integer() else None
    if isinstance(value, str) and _WHOLE.match(value):
        return int(value.strip())
    return None


def _format(value: Any) -> str:
    n = _number(value)
    if n is not None:
        return str(int(n)) if float(n).is_integer() else str(n)
    return str(value)


def coerce(spec: Mapping[str, Any], value: Any) -> tuple[bool, Any]:
    """``(fits, value)``: *value* from a legacy block read as a value of a
    field with *spec*. Nothing is guessed beyond the obvious (a leading number,
    a case-insensitive choice, a decimal challenge rating)."""
    if value is None:
        return False, None
    t = spec.get("type")
    if t in ("int", "modifier", "dots"):
        n = _whole(value)
        if n is None or not _in_range(spec, n):
            return False, None
        return True, n
    if t in ("number", "quantity", "percentile"):
        n = _number(value)
        if n is None and isinstance(value, str):
            m = _LEADING_NUMBER.match(value)
            n = float(m.group(1)) if m else None
        if n is None or not _in_range(spec, n):
            return False, None
        return True, int(n) if float(n).is_integer() else n
    if t in ("str", "text"):
        if isinstance(value, (list, Mapping)):
            return False, None
        text = value if isinstance(value, str) else _format(value)
        limit = spec.get("max_length")
        if limit and len(text) > limit:
            return False, None
        return True, text
    if t == "enum":
        if isinstance(value, (list, Mapping, bool)):
            return False, None
        text = (value if isinstance(value, str) else _format(value)).strip()
        text = _CR.get(text, text)
        choices = [str(c) for c in spec.get("choices") or []]
        if text in choices:
            return True, text
        folded = {c.casefold(): c for c in choices}
        if text.casefold() in folded:
            return True, folded[text.casefold()]
        if (spec.get("free") or not choices) and text:
            return True, text
        return False, None
    if t == "tags":
        if isinstance(value, str):
            items = [p.strip() for p in value.split(",")]
        elif isinstance(value, list):
            items = [p.strip() if isinstance(p, str) else _format(p) for p in value]
        else:
            return False, None
        return True, [p for p in items if p]
    if t == "bool":
        return (True, value) if isinstance(value, bool) else (False, None)
    return False, None


def _more_than_a_number(spec: Mapping[str, Any], value: Any) -> bool:
    """Whether :func:`coerce` read only the start of *value*: there is more
    after the number than its unit."""
    if spec.get("type") not in ("number", "quantity", "percentile"):
        return False
    m = _LEADING_NUMBER.match(value) if isinstance(value, str) else None
    return m is not None and not _UNIT.fullmatch(value[m.end() :])


# ── Converting a block ───────────────────────────────────────────────────────


def convert(
    fields: Mapping[str, Mapping[str, Any]],
    legacy_map: Mapping[str, str],
    values: Mapping[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """``(data, unmapped)``: legacy *values* as a sheet's ``data`` (flat, by
    field path) through *legacy_map*, and what didn't fit, by legacy key."""
    data: dict[str, Any] = {}
    unmapped: dict[str, Any] = {}
    for key, value in (values or {}).items():
        if value is None or value == "" or value == []:
            continue
        path = legacy_map.get(key)
        spec = spec_for(fields, path) if path else None
        if spec is None:
            unmapped[key] = value
            continue
        fits, clean = coerce(spec, value)
        if fits:
            data[path] = clean
            if _more_than_a_number(spec, value):
                # "25 feet, fly 60 feet": the field takes the 25, and the
                # whole of it is kept aside (#1706).
                unmapped[key] = value
        else:
            unmapped[key] = value
    return data, unmapped


def label_of(key: str, labels: Mapping[str, str] | None = None) -> str:
    found = (labels or {}).get(key)
    if found:
        return str(found)
    text = key.replace("_", " ").strip()
    return text[:1].upper() + text[1:] if text else key


def generic_data(
    values: Mapping[str, Any], labels: Mapping[str, str] | None = None
) -> dict[str, Any]:
    """The fallback: every legacy value as a row of the generic creature's
    ``attributes`` (label, text value), in the block's order."""
    rows = []
    for key, value in (values or {}).items():
        if value is None or value == "" or value == []:
            continue
        text = ", ".join(map(_format, value)) if isinstance(value, list) else value
        rows.append(
            {"label": label_of(key, labels)[:100], "value": _format(text)[:200]}
        )
    return {"attributes": rows} if rows else {}


def schema_labels(schema_definition: Mapping[str, Any] | None) -> dict[str, str]:
    """``{legacy key: label}`` from a legacy schema's creature/npc section."""
    section = section_of(schema_definition)
    return {
        str(f["key"]): str(f.get("label") or f["key"])
        for g in (section or {}).get("groups") or []
        for f in g.get("fields") or []
        if isinstance(f, Mapping) and f.get("key")
    }


def legacy_values(legacy_map: Mapping[str, str], value_of) -> dict[str, Any]:
    """The reverse of :func:`convert`, for the old editor (until PR 13):
    ``{legacy key: value}`` read from a sheet through *value_of(path)*."""
    out: dict[str, Any] = {}
    for key, path in legacy_map.items():
        value = value_of(path)
        if value is not None and value != "" and value != []:
            out[key] = value
    return out


# ── Who sees it ──────────────────────────────────────────────────────────────


def _glob(spec: str, path: str) -> bool:
    if spec == path or path.startswith(spec + ".") or path.startswith(spec + "["):
        return True
    if "*" not in spec:
        return False
    a, b = spec.split("."), path.split(".")
    return len(b) >= len(a) and all(x == "*" or x == y for x, y in zip(a, b))


def block_paths(definition: Mapping[str, Any]) -> list[str]:
    out: list[str] = []
    for item in (definition.get("views") or {}).get("block") or []:
        if isinstance(item, Mapping):
            out.extend(
                item.get("fields") or ([item["field"]] if item.get("field") else [])
            )
    return out


def field_visibility(
    visibility: Any,
    definition: Mapping[str, Any],
    fields: Mapping[str, Mapping[str, Any]],
) -> dict[str, dict]:
    """A converted block's ``field_visibility``: ``{"*": audience}`` (D205).
    A public block's ``*`` would outrank a field the definition keeps for the
    GMs (``gm_notes``), so each such field **not on the block** is pinned to
    the GMs: the block was public, the GM's own notes never were."""
    audience = audience_json(visibility)
    out: dict[str, dict] = {"*": audience}
    if audience["kind"] == "gm":
        return out
    on_block = block_paths(definition)
    for path, spec in fields.items():
        if spec.get("audience") == "gm" and not any(_glob(b, path) for b in on_block):
            out[path] = {"kind": "gm"}
    return out


# ── A pack's schema, exploded (non-builtin systems) ──────────────────────────


def section_of(schema_definition: Mapping[str, Any] | None) -> Mapping | None:
    for name in SECTIONS:
        section = (schema_definition or {}).get(name)
        if isinstance(section, Mapping) and section.get("groups"):
            return section
    return None


def field_key(key: str, taken: set[str]) -> str:
    """A legacy key as a definition path segment (``[a-z_][a-z0-9_]*``),
    unique among *taken*."""
    base = _KEY.sub("_", str(key).strip().lower()).strip("_") or "field"
    if base[0].isdigit():
        base = f"f_{base}"
    if base in ("name", "hp", "conditions"):
        base = f"{base}_value"
    out, n = base, 2
    while out in taken:
        out, n = f"{base}_{n}", n + 1
    taken.add(out)
    return out


def _field_spec(field: Mapping[str, Any]) -> dict[str, Any] | None:
    t = field.get("type")
    label = str(field.get("label") or field.get("key"))[:200]
    if t == "int":
        spec: dict[str, Any] = {"type": "int", "label": label}
        for bound in ("min", "max"):
            if isinstance(field.get(bound), (int, float)) and not isinstance(
                field.get(bound), bool
            ):
                spec[bound] = field[bound]
        return spec
    if t == "str":
        return {"type": "str", "label": label, "max_length": 500}
    if t == "text":
        return {"type": "text", "label": label, "max_length": 5000}
    if t == "bool":
        return {"type": "bool", "label": label}
    if t == "enum":
        choices = [str(c) for c in field.get("choices") or [] if str(c)]
        return {"type": "enum", "label": label, "choices": choices} if choices else None
    if t in ("list[str]", "list[text]"):
        return {"type": "tags", "label": label, "free": True}
    return None


def explode(
    *,
    system_key: str,
    system_name: str,
    schema_definition: Mapping[str, Any] | None,
) -> dict[str, Any] | None:
    """A ``generated`` creature definition (version 1) from a legacy schema's
    ``creature`` (else ``npc``) section, or None when it describes no field.
    Groups become the sheet's groups; each field becomes one ``property``
    line of the block; ``legacy_map`` maps each old key to its new path."""
    section = section_of(schema_definition)
    if section is None:
        return None
    taken: set[str] = set()
    fields: dict[str, Any] = {
        "name": {"type": "str", "label": "Name", "max_length": 200, "required": True}
    }
    taken.add("name")
    legacy_map: dict[str, str] = {}
    groups: list[dict[str, Any]] = []
    block: list[dict[str, Any]] = [
        {"type": "heading", "field": "name", "group": "identity"}
    ]
    for g in section.get("groups") or []:
        if not isinstance(g, Mapping):
            continue
        blocks = []
        for f in g.get("fields") or []:
            if not isinstance(f, Mapping) or not f.get("key"):
                continue
            spec = _field_spec(f)
            if spec is None or str(f["key"]) in legacy_map:
                continue
            path = field_key(str(f["key"]), taken)
            fields[path] = spec
            legacy_map[str(f["key"])] = path
            blocks.append({"field": path})
            block.append(
                {
                    "type": "property",
                    "label": spec["label"],
                    "field": path,
                    "conditioned": True,
                    "group": "stats",
                }
            )
        if blocks:
            title = str(g.get("label") or g.get("key") or "Stats")[:200]
            groups.append({"title": title, "blocks": blocks})
    if not legacy_map:
        return None
    key = _KEY.sub("-", str(system_key).lower()).strip("-") or "system"
    return {
        "sheet": {
            "id": f"{key}-creature"[:100],
            "system": str(system_key)[:100],
            "entity_kind": "creature",
            "version": 1,
            "name": f"{system_name} stat block"[:200],
        },
        "fields": fields,
        "views": {
            "sheet": [
                {
                    "page": "Stat block",
                    "id": "block",
                    "groups": [
                        {"title": "Creature", "blocks": [{"field": "name"}]},
                        *groups,
                    ],
                }
            ],
            "block": block,
        },
        "reveal": [
            {"id": "identity", "label": "Name", "fields": ["name"]},
            {
                "id": "stats",
                "label": "Stats",
                "fields": [p for p in fields if p != "name"],
            },
        ],
        "legacy_map": legacy_map,
        "draft_fields": [p for p in fields if p != "name"],
    }


__all__ = [
    "AUDIENCE_OF",
    "LEGACY_VISIBILITIES",
    "audience_json",
    "block_paths",
    "coerce",
    "convert",
    "expand_fields",
    "explode",
    "field_key",
    "field_visibility",
    "generic_data",
    "is_envelope",
    "label_of",
    "legacy_values",
    "schema_labels",
    "section_of",
    "spec_for",
    "visibility_of",
]
