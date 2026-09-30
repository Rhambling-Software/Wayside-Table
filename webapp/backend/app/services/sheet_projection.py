"""Who reads which line of a sheet, and the block every other reader sees
(lane 11 PR 3, #737; contract §3.7).

**One rule for a path's audience.** :class:`Visibility` answers "who may read
this path of this sheet": ``field_visibility[path]`` → the audience of a group
the path is in (a ``reveal`` group of the definition, or a sheet-view group
marked ``audience_group``) → ``field_visibility["*"]`` → the field's own
``audience`` → the kind's default (a character's fields are the **party**'s,
a creature's the **GMs'**). It is read inside the page's audience — a reader
outside the page never gets this far. Two readers see everything: the GMs
(D97), and a character's own player (owner answer L5: a player always reads
their whole sheet; GM secrets about a character go on the page's GM block).

**The projection** is what ``LoreEntry.stats`` holds for a page with a sheet:
the definition's block view rendered to lines, the values those lines read,
and each path's resolved audience. A creature's also carries ``legacy`` — the
block in the old editor's keys (``armor_class``…), for the GMs only, until PR
13 retires that editor. It is written by ``sheet_service`` on every
save and hot write, and **every reader goes through** :func:`for_viewer`, which
drops the lines and values the reader cannot see — so search, a model's
prompt, the bot and the table's card read only what their reader could. A
legacy stat envelope (``{system, schema_version, values, visibility}``) is not
a projection; its readers keep today's rule.

Pure: no database.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from datetime import datetime, timezone
from typing import Any

from app.services.audience_service import (
    AUDIENCE_GM,
    AUDIENCE_PARTY,
    AUDIENCE_TABLE,
    Audience,
    Viewer,
    audience_from_json,
    audience_to_json,
)
from app.sheets import expr as E

PROJECTION_KIND = "sheet"
#: Everything that isn't said otherwise, by kind.
KIND_DEFAULT = {"character": AUDIENCE_PARTY, "creature": AUDIENCE_GM}
_INDEX = re.compile(r"\[[0-9]+\]")
GM_ONLY = Audience(AUDIENCE_GM)


def is_projection(stats: Any) -> bool:
    return isinstance(stats, Mapping) and stats.get("kind") == PROJECTION_KIND


def _spec_matches(spec: str, path: str) -> bool:
    """Whether a group's field *spec* (a path, ``rows[*].col`` or a ``*``
    segment glob) covers *path* or one of its sub-paths."""
    if spec == path or path.startswith(spec + ".") or path.startswith(spec + "["):
        return True
    if "*" not in spec:
        return False
    norm = _INDEX.sub("[*]", path)
    if spec == norm or norm.startswith(spec + "."):
        return True
    a = spec.replace("[*]", ".[*]").split(".")
    b = norm.replace("[*]", ".[*]").split(".")
    if len(b) < len(a):
        return False
    return all(x == "*" or x == y for x, y in zip(a, b, strict=False))


class Visibility:
    """The audience of each path of one sheet (see the module docstring).

    *fields* maps a field path to its definition (``spec`` dicts, repeats
    expanded); *groups* is ``[(group id, [field specs])]`` in precedence
    order; *stored* is the sheet's ``field_visibility``.
    """

    def __init__(
        self,
        entity_kind: str,
        fields: Mapping[str, Mapping[str, Any]],
        groups: list[tuple[str, list[str]]],
        stored: Mapping[str, Any] | None,
    ):
        self.entity_kind = entity_kind
        self.fields = fields
        self.groups = groups
        self.stored = dict(stored or {})
        self._memo: dict[str, dict] = {}

    @classmethod
    def for_definition(
        cls,
        entity_kind: str,
        definition: Mapping[str, Any],
        fields: Mapping[str, Mapping[str, Any]],
        stored: Mapping[str, Any] | None,
    ) -> Visibility:
        return cls(entity_kind, fields, group_specs(definition), stored)

    def field_of(self, key: str) -> tuple[str, str | None]:
        """``(field path, row column or None)`` that output *key* belongs to
        (``hp.max`` → ``hp``; ``strikes[0].attack`` → ``strikes``,
        ``attack``; ``conditions.frightened`` → ``conditions``)."""
        if "[" in key:
            base = key[: key.index("[")]
            _, _, col = key.partition("].")
            return base, (col.split(".")[0] if col else None)
        if key in self.fields:
            return key, None
        if key.startswith("conditions"):
            return "conditions", None
        base, _, _last = key.rpartition(".")
        if base in self.fields:
            return base, None
        return key, None

    def groups_of(self, path: str) -> list[str]:
        return [
            gid
            for gid, specs in self.groups
            if any(_spec_matches(s, path) for s in specs)
        ]

    def audience_json(self, key: str) -> dict:
        """The effective audience of *key*, as stored JSON."""
        found = self._memo.get(key)
        if found is not None:
            return found
        path, col = self.field_of(key)
        candidates = [key]
        if col is not None:
            candidates.append(f"{path}[*].{col}")
        candidates.append(path)
        chosen = None
        for c in candidates:
            if c in self.stored:
                chosen = self.stored[c]
                break
        if chosen is None:
            for gid in self.groups_of(key):
                if gid in self.stored:
                    chosen = self.stored[gid]
                    break
        if chosen is None and "*" in self.stored:
            chosen = self.stored["*"]
        if chosen is None:
            spec = self.fields.get(path) or {}
            kind = spec.get("audience") or KIND_DEFAULT.get(
                self.entity_kind, AUDIENCE_GM
            )
            chosen = {"kind": kind}
        self._memo[key] = chosen
        return chosen

    def audience(self, key: str) -> Audience:
        try:
            return audience_from_json(self.audience_json(key))
        except (ValueError, TypeError):
            return GM_ONLY  # a stored audience that isn't one: fail closed


def group_specs(definition: Mapping[str, Any]) -> list[tuple[str, list[str]]]:
    """The definition's audience groups: its ``reveal`` groups (the ids Show
    the table uses), then each sheet-view group marked ``audience_group``,
    whose id is ``view:<page id>:<group index>``."""
    out: list[tuple[str, list[str]]] = []
    for r in definition.get("reveal") or []:
        if isinstance(r, Mapping) and r.get("id"):
            out.append((str(r["id"]), [str(f) for f in r.get("fields") or []]))
    for p, page in enumerate((definition.get("views") or {}).get("sheet") or []):
        if not isinstance(page, Mapping):
            continue
        page_id = page.get("id") or str(p)
        for g, group in enumerate(page.get("groups") or []):
            if isinstance(group, Mapping) and group.get("audience_group"):
                specs = [
                    str(b["field"])
                    for b in group.get("blocks") or []
                    if isinstance(b, Mapping) and b.get("field")
                ]
                out.append((f"view:{page_id}:{g}", specs))
    return out


class Reader:
    """One reader of one sheet: whether they see everything, else the rule."""

    def __init__(self, viewer: Viewer, visibility: Visibility, *, full: bool):
        self.viewer = viewer
        self.visibility = visibility
        self.full = full
        self._memo: dict[str, bool] = {}

    def sees(self, key: str) -> bool:
        if self.full:
            return True
        found = self._memo.get(key)
        if found is None:
            found = self.viewer.can_see(self.visibility.audience(key))
            self._memo[key] = found
        return found


# ── The block ────────────────────────────────────────────────────────────────

_SIGNED_SUFFIXES = (".mod", ".total", ".bonus")


def _fmt(value: Any, path: str | None, fields: Mapping[str, Mapping]) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if E.is_number(value):
        spec = fields.get(path or "") or {}
        signed = spec.get("type") == "modifier" or (path or "").endswith(
            _SIGNED_SUFFIXES
        )
        text = E.format_number(value)
        return f"+{text}" if signed and value >= 0 else text
    if isinstance(value, Mapping):
        return str(value.get("name") or value.get("label") or "")
    if isinstance(value, list):
        return ", ".join(t for t in (_fmt(v, None, fields) for v in value) if t)
    return str(value)


def _row_text(row: Any) -> str:
    if not isinstance(row, Mapping):
        return str(row)
    head = row.get("name") or row.get("label") or ""
    rest = [
        E.format_number(v) if E.is_number(v) else str(v)
        for k, v in row.items()
        if k not in ("name", "label", "id")
        and v not in (None, "", [])
        and not isinstance(v, (Mapping, list))
    ]
    return " ".join([str(head), *rest]).strip()


def _empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def render_block(
    definition: Mapping[str, Any],
    fields: Mapping[str, Mapping[str, Any]],
    value_of,
) -> list[dict[str, Any]]:
    """The definition's ``views.block`` as lines. *value_of(path)* reads a
    value (None when absent). A definition with no block view (the generic
    one) gets a plain one: its name, then each other field with a value."""
    items = (definition.get("views") or {}).get("block") or []
    if not items:
        items = _plain_block(fields)
    lines: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, Mapping):
            continue
        t = item.get("type")
        paths = list(
            item.get("fields") or ([item["field"]] if item.get("field") else [])
        )
        vals = [value_of(p) for p in paths]
        if item.get("conditioned") and all(_empty(v) for v in vals):
            continue
        line: dict[str, Any] = {"type": t, "fields": paths}
        if item.get("label"):
            line["label"] = item["label"]
        if item.get("group"):
            line["group"] = item["group"]
        if t == "heading":
            line["text"] = _fmt(vals[0], paths[0], fields) if vals else ""
            rest = " ".join(
                _fmt(v, p, fields)
                for v, p in zip(vals[1:], paths[1:], strict=False)
                if not _empty(v)
            )
            level = " ".join(x for x in (item.get("label") or "", rest) if x)
            if level:
                line["level"] = level
        elif t == "traits":
            out: list[str] = []
            for v in vals:
                if isinstance(v, list):
                    out.extend(_fmt(x, None, fields) for x in v)
                elif not _empty(v):
                    out.append(_fmt(v, None, fields))
            line["items"] = [x for x in out if x]
        elif t in ("table", "list"):
            rows: list[str] = []
            for v in vals:
                if isinstance(v, list):
                    rows.extend(_row_text(r) for r in v)
                elif not _empty(v):
                    rows.append(_fmt(v, None, fields))
            line["items"] = [r for r in rows if r]
        elif t == "rule":
            pass
        elif t == "text" and item.get("text"):
            line["text"] = str(item["text"])
        else:
            line["text"] = "; ".join(
                _fmt(v, p, fields)
                for v, p in zip(vals, paths, strict=False)
                if not _empty(v)
            )
        lines.append(line)
    return lines


def _plain_block(fields: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    if "name" in fields:
        items.append({"type": "heading", "field": "name"})
    for path, spec in fields.items():
        if path == "name":
            continue
        t = spec.get("type")
        if t in (
            "richtext",
            "computed",
            "derived_rows",
            "entries",
            "resource",
            "track",
        ):
            continue
        kind = "list" if t in ("rows", "tags") else "property"
        items.append(
            {
                "type": kind,
                "field": path,
                "label": spec.get("label") or path,
                "conditioned": True,
            }
        )
    return items


def summary_of(lines: Iterable[Mapping[str, Any]]) -> str:
    """ "Creature 4 · Unique · Medium · AC 21 · HP 44/58" from the lines a
    reader can see."""
    parts: list[str] = []
    props = 0
    for line in lines:
        t = line.get("type")
        if t == "heading" and line.get("level"):
            parts.append(str(line["level"]))
        elif t == "traits":
            parts.extend(str(x) for x in line.get("items") or [])
        elif t in ("property", "inline", "saves") and props < 4 and line.get("text"):
            label = line.get("label")
            parts.append(f"{label} {line['text']}" if label else str(line["text"]))
            props += 1
    text = " · ".join(p for p in parts if p)
    return text[:200]


def build(
    *,
    sheet_id: str,
    system_key: str,
    entity_kind: str,
    definition_version: int,
    lines: list[dict[str, Any]],
    values: Mapping[str, Any],
    visibility: Visibility,
    now: datetime | None = None,
) -> dict[str, Any]:
    """The projection written into ``LoreEntry.stats``."""
    keys: set[str] = set(values)
    for line in lines:
        keys.update(line.get("fields") or [])
    return {
        "kind": PROJECTION_KIND,
        "system": system_key,
        "entity_kind": entity_kind,
        "definition_version": definition_version,
        "sheet_id": sheet_id,
        "computed_at": (now or datetime.now(timezone.utc)).isoformat(),
        "summary": summary_of(lines),
        "block": lines,
        "values": dict(values),
        "visibility": {k: visibility.audience_json(k) for k in sorted(keys)},
    }


def _projection_audience(stats: Mapping[str, Any], key: str) -> Audience:
    raw = (stats.get("visibility") or {}).get(key)
    if raw is None:
        return GM_ONLY
    try:
        return audience_from_json(raw)
    except (ValueError, TypeError):
        return GM_ONLY


def for_viewer(
    stats: Mapping[str, Any] | None, viewer: Viewer, *, is_owner: bool = False
) -> dict[str, Any] | None:
    """*stats* (a projection) as *viewer* may read it: the lines whose every
    field they can see, the values they can see, and a summary made of those.
    The GMs and a character's own player read it whole. None if nothing is
    left. The caller has already checked the reader may see the page."""
    if not is_projection(stats):
        return None
    if not viewer.is_member:
        return None
    if viewer.is_gm or (is_owner and stats.get("entity_kind") == "character"):
        return dict(stats)

    def sees(key: str) -> bool:
        return viewer.can_see(_projection_audience(stats, key))

    lines = [
        line
        for line in stats.get("block") or []
        if all(sees(p) for p in line.get("fields") or [])
    ]
    values = {k: v for k, v in (stats.get("values") or {}).items() if sees(k)}
    # A rule or a fixed text line reads no field; alone, it would only say
    # that a block the reader can't see exists (D205: a GM-only block stays
    # unseen, as the old envelope was).
    if not any(line.get("fields") for line in lines) and not values:
        return None
    # ``legacy`` is the old editor's copy of the block (GMs only, until PR 13).
    out = {
        k: v
        for k, v in stats.items()
        if k not in ("block", "values", "visibility", "summary", "legacy")
    }
    out.update(block=lines, values=values, summary=summary_of(lines))
    return out


def table_lines(stats: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """The lines everyone at the table reads — for search and a model's
    table-facing prompt: a line whose every field is the ``table``'s or a
    ``party``'s."""
    if not is_projection(stats):
        return []

    def public(key: str) -> bool:
        a = _projection_audience(stats, key)
        return a.kind in (AUDIENCE_TABLE, AUDIENCE_PARTY)

    return [
        line
        for line in stats.get("block") or []
        if all(public(p) for p in line.get("fields") or [])
    ]


__all__ = [
    "KIND_DEFAULT",
    "PROJECTION_KIND",
    "Reader",
    "Visibility",
    "audience_to_json",
    "build",
    "for_viewer",
    "group_specs",
    "is_projection",
    "render_block",
    "summary_of",
    "table_lines",
]
