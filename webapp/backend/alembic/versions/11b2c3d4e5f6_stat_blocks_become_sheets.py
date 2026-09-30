"""Today's stat blocks become sheets (lane 11 PR 7, #737; D205)

D205: every existing stat block converts on upgrade, **keeping who could see
it**. Three steps, contract §3.1:

1. **Built-in definitions.** The PF2e, 5e and generic character + creature
   definitions (D220) are inserted from ``app/sheets/builtin/**`` — read as
   data, not imported — for every built-in system present, unless a row for
   that (system, kind, version) exists already. The app self-heals them too
   (``sheet_definitions_service.ensure_builtin``); this puts them there before
   step 3 needs them.
2. **Generated definitions.** Each **non-builtin** system's legacy stat schema
   (a pack's ``system.json``) is exploded into one ``generated`` creature
   definition, version 1: its ``creature`` (else ``npc``) section's fields one
   to one (int → int, str → str, enum → enum, lists → tags), one ``property``
   line per field on the block, a ``legacy_map`` from each old key to its path.
3. **The blocks.** Every ``lore_entries`` row — trashed ones too — of type
   ``npc`` or ``creature`` whose ``stats`` is a legacy envelope
   (``schema_version`` present) and which has no sheet yet gets a creature
   sheet under the active creature definition of the system **the block was
   written for** (``stats.system``; the generic creature if that system is
   gone or has none):

   * ``data``: the values through the definition's legacy map — an **inline
     frozen copy** of the two built-in 12-key maps, the generated
     definition's own map, or (the generic creature) one ``attributes`` row
     per value — each coerced to its field's type (``"25 feet"`` → 25 for a
     quantity). Anything that won't fit is kept in
     ``source_ref.legacy_unmapped``, never dropped silently.
   * ``field_visibility``: ``{"*": public → table, gm → gm, player_private →
     gm}`` — ``public`` was every member, so the table (as lane 8 read
     ``public`` facts); ``player_private`` conservatively the GMs (a creature
     has no player to be private to). A public block's ``*`` would outrank a
     field the definition keeps for the GMs, so each such field that is not
     on the block is pinned to ``gm``.
   * ``source_ref``: ``{"legacy": <the old envelope>}``.
   * version 1, and one ``conversion`` version row.

   A page type with no creature sheet (``player_character`` included: the
   legacy schemas never described one) is left alone.

``stats`` itself is **untouched**: its readers keep reading the envelope
until the projection is rebuilt — lazily on the page's first read, by
``python -m app.sheets.rebuild_projections``, and once at worker start.

Idempotent: a page that has a sheet is skipped, a definition that exists is
not written again.

**Downgrade** removes only what this made: the sheets whose ``source_ref``
holds ``legacy`` (their versions cascade) — first putting each page's
envelope back into ``stats`` where the projection had replaced it, with the
built-in blocks' values as the sheet holds them now (edits made since
upgrade survive for the twelve old fields; anything else the sheet grew is
lost with it) — and the ``generated`` definitions no remaining sheet uses.
The built-in definition rows stay: ``11a1b2c3d4e5``'s app self-heals them
anyway.

Revision ID: 11b2c3d4e5f6
Revises: 11a1b2c3d4e5
Create Date: 2026-09-30

"""

from __future__ import annotations

import hashlib
import json
import math
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import text

from alembic import op

# revision identifiers, used by Alembic.
revision = "11b2c3d4e5f6"
down_revision = "11a1b2c3d4e5"
branch_labels = None
depends_on = None

# ── Frozen here: migrations don't import app code ────────────────────────────

BUILTIN_DIR = Path(__file__).resolve().parents[2] / "app" / "sheets" / "builtin"
#: ``game_system_service.BUILTIN_SYSTEMS`` ids (``b5c6d7e8f9a0`` seeds them).
BUILTIN_SYSTEMS = {
    "dnd5e": "5e5e5e5e-5e5e-5e5e-5e5e-5e5e5e5e5e5e",
    "pf2e": "2e2e2e2e-2e2e-2e2e-2e2e-2e2e2e2e2e2e",
    "generic": "00000000-0000-0000-0000-000000000001",
}
GENERIC_ID = BUILTIN_SYSTEMS["generic"]
KINDS = ("character", "creature")
#: The built-in creature definitions' ``legacy_map`` (a test holds these equal
#: to the files).
LEGACY_MAPS = {
    "pf2e": {
        "armor_class": "ac",
        "hit_points": "hp.max",
        "creature_level": "level",
        "perception": "perception",
        "speed": "speed",
        "strength": "abilities.str.mod",
        "dexterity": "abilities.dex.mod",
        "constitution": "abilities.con.mod",
        "intelligence": "abilities.int.mod",
        "wisdom": "abilities.wis.mod",
        "charisma": "abilities.cha.mod",
        "size": "size",
    },
    "dnd5e": {
        "armor_class": "ac",
        "hit_points": "hp.max",
        "speed": "speed",
        "challenge_rating": "cr",
        "strength": "abilities.str.score",
        "dexterity": "abilities.dex.score",
        "constitution": "abilities.con.score",
        "intelligence": "abilities.int.score",
        "wisdom": "abilities.wis.score",
        "charisma": "abilities.cha.score",
        "size": "size",
        "creature_type": "creature_type",
    },
}
#: The legacy schema's type of each of those keys (for the way down).
LEGACY_TEXT_KEYS = {
    "pf2e": {"speed", "size"},
    "dnd5e": {"speed", "challenge_rating", "size", "creature_type"},
}
AUDIENCE_OF = {"public": "table", "gm": "gm", "player_private": "gm"}
SECTIONS = ("creature", "npc")
PAGE_TYPES_SQL = "'npc', 'creature'"

_KEY = re.compile(r"[^a-z0-9_]+")
_LEADING_NUMBER = re.compile(r"^\s*([+-]?[0-9]+(?:\.[0-9]+)?)")
_WHOLE = re.compile(r"^\s*[+-]?[0-9]+\s*$")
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


def _digest(document: Any) -> str:
    canonical = json.dumps(
        document, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def expand_fields(definition: dict) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for group, rg in (definition.get("repeat") or {}).items():
        if not isinstance(rg, dict):
            continue
        for key in rg.get("keys") or []:
            for name, spec in (rg.get("fields") or {}).items():
                if isinstance(spec, dict):
                    out[f"{group}.{key}.{name}"] = spec
    for path, spec in (definition.get("fields") or {}).items():
        if isinstance(spec, dict):
            out[path] = spec
    return out


def spec_for(fields: dict, path: str) -> dict | None:
    spec = fields.get(path)
    if spec is not None:
        return spec
    base, _, last = path.rpartition(".")
    res = fields.get(base) if last == "max" else None
    if (
        isinstance(res, dict)
        and res.get("type") == "resource"
        and res.get("max_expr") is None
        and not isinstance(res.get("max"), (int, float))
    ):
        return {"type": "int", "label": f"{res.get('label') or base} (max)", "min": 0}
    return None


def _number(value: Any):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)) and math.isfinite(value):
        return value
    return None


def _in_range(spec: dict, value: float) -> bool:
    lo, hi = spec.get("min"), spec.get("max")
    return (lo is None or value >= lo) and (hi is None or value <= hi)


def _whole(value: Any):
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


def coerce(spec: dict, value: Any) -> tuple[bool, Any]:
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
        if isinstance(value, (list, dict)):
            return False, None
        text_ = value if isinstance(value, str) else _format(value)
        limit = spec.get("max_length")
        if limit and len(text_) > limit:
            return False, None
        return True, text_
    if t == "enum":
        if isinstance(value, (list, dict, bool)):
            return False, None
        text_ = (value if isinstance(value, str) else _format(value)).strip()
        text_ = _CR.get(text_, text_)
        choices = [str(c) for c in spec.get("choices") or []]
        if text_ in choices:
            return True, text_
        folded = {c.casefold(): c for c in choices}
        if text_.casefold() in folded:
            return True, folded[text_.casefold()]
        if (spec.get("free") or not choices) and text_:
            return True, text_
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


def convert(fields: dict, legacy_map: dict, values: dict) -> tuple[dict, dict]:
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
        else:
            unmapped[key] = value
    return data, unmapped


def label_of(key: str, labels: dict | None = None) -> str:
    found = (labels or {}).get(key)
    if found:
        return str(found)
    text_ = key.replace("_", " ").strip()
    return text_[:1].upper() + text_[1:] if text_ else key


def generic_data(values: dict, labels: dict | None = None) -> dict:
    rows = []
    for key, value in (values or {}).items():
        if value is None or value == "" or value == []:
            continue
        shown = ", ".join(map(_format, value)) if isinstance(value, list) else value
        rows.append(
            {"label": label_of(key, labels)[:100], "value": _format(shown)[:200]}
        )
    return {"attributes": rows} if rows else {}


def section_of(schema_definition: dict | None) -> dict | None:
    for name in SECTIONS:
        section = (schema_definition or {}).get(name)
        if isinstance(section, dict) and section.get("groups"):
            return section
    return None


def schema_labels(schema_definition: dict | None) -> dict[str, str]:
    section = section_of(schema_definition)
    return {
        str(f["key"]): str(f.get("label") or f["key"])
        for g in (section or {}).get("groups") or []
        for f in g.get("fields") or []
        if isinstance(f, dict) and f.get("key")
    }


def _glob(spec: str, path: str) -> bool:
    if spec == path or path.startswith(spec + ".") or path.startswith(spec + "["):
        return True
    if "*" not in spec:
        return False
    a, b = spec.split("."), path.split(".")
    return len(b) >= len(a) and all(x == "*" or x == y for x, y in zip(a, b))


def block_paths(definition: dict) -> list[str]:
    out: list[str] = []
    for item in (definition.get("views") or {}).get("block") or []:
        if isinstance(item, dict):
            out.extend(
                item.get("fields") or ([item["field"]] if item.get("field") else [])
            )
    return out


def field_visibility(visibility: Any, definition: dict, fields: dict) -> dict:
    audience = {"kind": AUDIENCE_OF.get(str(visibility), "gm")}
    out: dict[str, dict] = {"*": audience}
    if audience["kind"] == "gm":
        return out
    on_block = block_paths(definition)
    for path, spec in fields.items():
        if spec.get("audience") == "gm" and not any(_glob(b, path) for b in on_block):
            out[path] = {"kind": "gm"}
    return out


def field_key(key: str, taken: set[str]) -> str:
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


def _field_spec(field: dict) -> dict | None:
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
    *, system_key: str, system_name: str, schema_definition: dict | None
) -> dict | None:
    section = section_of(schema_definition)
    if section is None:
        return None
    taken: set[str] = {"name"}
    fields: dict[str, Any] = {
        "name": {"type": "str", "label": "Name", "max_length": 200, "required": True}
    }
    legacy_map: dict[str, str] = {}
    groups: list[dict[str, Any]] = []
    block: list[dict[str, Any]] = [
        {"type": "heading", "field": "name", "group": "identity"}
    ]
    for g in section.get("groups") or []:
        if not isinstance(g, dict):
            continue
        blocks = []
        for f in g.get("fields") or []:
            if not isinstance(f, dict) or not f.get("key"):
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


def is_envelope(stats: Any) -> bool:
    return (
        isinstance(stats, dict)
        and stats.get("kind") != "sheet"
        and "schema_version" in stats
    )


def _load(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else value


def _j(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


# ── Upgrade ──────────────────────────────────────────────────────────────────


_INSERT_DEFINITION = text(
    """
    INSERT INTO sheet_definitions
        (id, system_id, entity_kind, version, status, source, pack_id, key,
         name, licence, definition, digest, fixtures_report, created_at,
         updated_at)
    SELECT CAST(:id AS uuid), CAST(:system_id AS uuid), :entity_kind,
           :version, 'active', :source, NULL, :key, :name,
           CAST(:licence AS jsonb), CAST(:definition AS jsonb), :digest,
           '{}'::jsonb, :now, :now
    WHERE EXISTS (SELECT 1 FROM game_systems WHERE id = CAST(:system_id AS uuid))
    ON CONFLICT ON CONSTRAINT uq_sheet_definitions_version DO NOTHING
    """
)


def _builtin_definitions(bind) -> int:
    written = 0
    for system_key, system_id in BUILTIN_SYSTEMS.items():
        for kind in KINDS:
            path = BUILTIN_DIR / system_key / f"{kind}.json"
            if not path.is_file():
                continue
            with path.open(encoding="utf-8") as fh:
                document = json.load(fh)
            sheet = document.get("sheet") or {}
            result = bind.execute(
                _INSERT_DEFINITION,
                {
                    "id": str(uuid.uuid4()),
                    "system_id": system_id,
                    "entity_kind": sheet.get("entity_kind", kind),
                    "version": int(sheet.get("version", 1)),
                    "source": "builtin",
                    "key": str(sheet.get("id") or f"{system_key}-{kind}"),
                    "name": str(sheet.get("name") or f"{system_key} {kind}"),
                    "licence": _j(sheet.get("licence")),
                    "definition": _j(document),
                    "digest": _digest(document),
                    "now": _now(),
                },
            )
            written += result.rowcount or 0
    return written


def _generated_definitions(bind) -> int:
    rows = bind.execute(
        text(
            """
            SELECT DISTINCT ON (s.system_id) s.system_id, s.definition, g.key, g.name
            FROM game_system_schemas s
            JOIN game_systems g ON g.id = s.system_id
            WHERE s.status = 'active'
              AND s.system_id NOT IN (CAST(:a AS uuid), CAST(:b AS uuid), CAST(:c AS uuid))
              AND NOT EXISTS (
                  SELECT 1 FROM sheet_definitions d
                  WHERE d.system_id = s.system_id AND d.entity_kind = 'creature'
              )
            ORDER BY s.system_id, s.version DESC
            """
        ),
        {
            "a": BUILTIN_SYSTEMS["dnd5e"],
            "b": BUILTIN_SYSTEMS["pf2e"],
            "c": GENERIC_ID,
        },
    ).all()
    written = 0
    for system_id, schema, key, name in rows:
        document = explode(
            system_key=key, system_name=name, schema_definition=_load(schema)
        )
        if document is None:
            continue
        result = bind.execute(
            _INSERT_DEFINITION,
            {
                "id": str(uuid.uuid4()),
                "system_id": str(system_id),
                "entity_kind": "creature",
                "version": 1,
                "source": "generated",
                "key": document["sheet"]["id"],
                "name": document["sheet"]["name"],
                "licence": "null",
                "definition": _j(document),
                "digest": _digest(document),
                "now": _now(),
            },
        )
        written += result.rowcount or 0
    return written


def _creature_definitions(bind) -> dict[str, dict]:
    """``{system key: {id, system_id, version, definition, fields}}`` — each
    system's active creature definition (the highest active version)."""
    rows = bind.execute(
        text(
            """
            SELECT DISTINCT ON (d.system_id) d.id, d.system_id, d.version,
                   d.definition, g.key
            FROM sheet_definitions d
            JOIN game_systems g ON g.id = d.system_id
            WHERE d.entity_kind = 'creature' AND d.status = 'active'
            ORDER BY d.system_id, d.version DESC
            """
        )
    ).all()
    out = {}
    for def_id, system_id, version, definition, key in rows:
        definition = _load(definition)
        out[key] = {
            "id": str(def_id),
            "system_id": str(system_id),
            "system_key": key,
            "version": version,
            "definition": definition,
            "fields": expand_fields(definition),
        }
    return out


def _schema_labels(bind) -> dict[str, dict[str, str]]:
    rows = bind.execute(
        text(
            """
            SELECT DISTINCT ON (s.system_id) g.key, s.definition
            FROM game_system_schemas s JOIN game_systems g ON g.id = s.system_id
            ORDER BY s.system_id, s.version DESC
            """
        )
    ).all()
    return {key: schema_labels(_load(definition)) for key, definition in rows}


def _legacy_data(target: dict, stats: dict, labels: dict) -> tuple[dict, dict]:
    values = stats.get("values") if isinstance(stats.get("values"), dict) else {}
    frozen = LEGACY_MAPS.get(target["system_key"])
    legacy_map = frozen or target["definition"].get("legacy_map") or {}
    if legacy_map:
        return convert(target["fields"], legacy_map, values)
    if (target["fields"].get("attributes") or {}).get("type") == "rows":
        return generic_data(values, labels), {}
    return {}, dict(values)


def convert_blocks(bind) -> dict[str, int]:
    """Step 3; returns counts by what happened (for the tests and the log)."""
    targets = _creature_definitions(bind)
    generic = targets.get("generic")
    labels_by_system = _schema_labels(bind)
    pages = bind.execute(
        text(
            f"""
            SELECT le.id, le.campaign_id, le.title, le.stats
            FROM lore_entries le
            WHERE le.stats IS NOT NULL
              AND le.entry_type::text IN ({PAGE_TYPES_SQL})
              AND le.stats ? 'schema_version'
              AND COALESCE(le.stats->>'kind', '') <> 'sheet'
              AND NOT EXISTS (
                  SELECT 1 FROM character_sheets cs WHERE cs.lore_entry_id = le.id
              )
            ORDER BY le.created_at, le.id
            """
        )
    ).all()
    counts = {"converted": 0, "generic": 0, "unmapped": 0, "skipped": 0}
    for page_id, campaign_id, title, stats in pages:
        stats = _load(stats)
        if not is_envelope(stats):
            counts["skipped"] += 1
            continue
        target = targets.get(str(stats.get("system") or "")) or generic
        if target is None:
            counts["skipped"] += 1
            continue
        if target is generic:
            counts["generic"] += 1
        data, unmapped = _legacy_data(
            target, stats, labels_by_system.get(str(stats.get("system") or ""), {})
        )
        name_spec = target["fields"].get("name") or {}
        if name_spec.get("type") == "str" and not data.get("name"):
            data = {"name": (title or "")[: name_spec.get("max_length") or 200], **data}
        source_ref: dict[str, Any] = {"legacy": stats}
        if unmapped:
            source_ref["legacy_unmapped"] = unmapped
            counts["unmapped"] += 1
        visibility = field_visibility(
            stats.get("visibility"), target["definition"], target["fields"]
        )
        sheet_id = str(uuid.uuid4())
        now = _now()
        bind.execute(
            text(
                """
                INSERT INTO character_sheets
                    (id, campaign_id, lore_entry_id, definition_id, system_id,
                     entity_kind, definition_version, status, data, entries,
                     resources, overrides, field_visibility, locked_paths,
                     rolls_log, source_ref, version, resources_rev, created_by,
                     updated_by, created_at, updated_at)
                VALUES
                    (CAST(:id AS uuid), CAST(:campaign_id AS uuid),
                     CAST(:page_id AS uuid), CAST(:definition_id AS uuid),
                     CAST(:system_id AS uuid), 'creature', :definition_version,
                     'active', CAST(:data AS jsonb), '[]'::jsonb, '{}'::jsonb,
                     '{}'::jsonb, CAST(:visibility AS jsonb), '[]'::jsonb,
                     '[]'::jsonb, CAST(:source_ref AS jsonb), 1, 0, NULL, NULL,
                     :now, :now)
                ON CONFLICT DO NOTHING
                """
            ),
            {
                "id": sheet_id,
                "campaign_id": str(campaign_id),
                "page_id": str(page_id),
                "definition_id": target["id"],
                "system_id": target["system_id"],
                "definition_version": target["version"],
                "data": _j(data),
                "visibility": _j(visibility),
                "source_ref": _j(source_ref),
                "now": now,
            },
        )
        bind.execute(
            text(
                """
                INSERT INTO character_sheet_versions
                    (id, sheet_id, number, kind, summary, definition_version,
                     data, entries, overrides, field_visibility, locked_paths,
                     author_id, created_at, updated_at)
                SELECT CAST(:id AS uuid), cs.id, 1, 'conversion',
                       'Made from the page''s stat block', cs.definition_version,
                       cs.data, cs.entries, cs.overrides, cs.field_visibility,
                       cs.locked_paths, NULL, :now, :now
                FROM character_sheets cs
                WHERE cs.id = CAST(:sheet_id AS uuid)
                """
            ),
            {"id": str(uuid.uuid4()), "sheet_id": sheet_id, "now": now},
        )
        counts["converted"] += 1
    return counts


def run_upgrade(bind) -> dict[str, int]:
    """The whole upgrade on *bind* (the tests call it on their own)."""
    counts = {
        "builtin": _builtin_definitions(bind),
        "generated": _generated_definitions(bind),
    }
    counts.update(convert_blocks(bind))
    return counts


def upgrade() -> None:
    run_upgrade(op.get_bind())


# ── Downgrade ────────────────────────────────────────────────────────────────


def _back(stats: dict, data: dict, stored_visibility: dict, system_id: str) -> dict:
    """The envelope as the sheet holds it now: the kept one, with a built-in
    block's twelve values read back from the sheet."""
    out = dict(stats)
    key = str(stats.get("system") or "")
    legacy_map = LEGACY_MAPS.get(key)
    if legacy_map and BUILTIN_SYSTEMS.get(key) == system_id:
        before = dict(stats.get("values") or {})
        values: dict[str, Any] = {}
        for legacy_key, path in legacy_map.items():
            value = data.get(path)
            if value is None or value == "" or value == []:
                continue
            if legacy_key in LEGACY_TEXT_KEYS[key]:
                if isinstance(value, str):
                    values[legacy_key] = value
                elif _number(value) is not None:
                    old = before.get(legacy_key)
                    m = _LEADING_NUMBER.match(old) if isinstance(old, str) else None
                    same = m is not None and float(m.group(1)) == float(value)
                    values[legacy_key] = old if same else f"{_format(value)} feet"
            elif _whole(value) is not None and not isinstance(value, str):
                values[legacy_key] = _whole(value)
        out["values"] = values
    star = (stored_visibility or {}).get("*") or {}
    now_public = star.get("kind") in ("table", "party")
    was = stats.get("visibility") or "gm"
    if now_public != (AUDIENCE_OF.get(was) in ("table", "party")):
        out["visibility"] = "public" if now_public else "gm"
    return out


def run_downgrade(bind) -> None:
    """The whole downgrade on *bind* (the tests call it on their own)."""
    rows = bind.execute(
        text(
            """
            SELECT cs.lore_entry_id, cs.source_ref->'legacy', cs.data,
                   cs.field_visibility, cs.system_id, le.stats->>'kind'
            FROM character_sheets cs
            JOIN lore_entries le ON le.id = cs.lore_entry_id
            WHERE cs.source_ref ? 'legacy'
            """
        )
    ).all()
    for page_id, kept, data, stored, system_id, kind in rows:
        kept = _load(kept)
        if kind != "sheet" or not isinstance(kept, dict):
            continue  # never rebuilt: the page still holds its envelope
        bind.execute(
            text(
                "UPDATE lore_entries SET stats = CAST(:stats AS jsonb) "
                "WHERE id = CAST(:id AS uuid)"
            ),
            {
                "stats": _j(
                    _back(kept, _load(data) or {}, _load(stored) or {}, str(system_id))
                ),
                "id": str(page_id),
            },
        )
    bind.execute(text("DELETE FROM character_sheets WHERE source_ref ? 'legacy'"))
    bind.execute(
        text(
            """
            DELETE FROM sheet_definitions d
            WHERE d.source = 'generated'
              AND NOT EXISTS (
                  SELECT 1 FROM character_sheets cs WHERE cs.definition_id = d.id
              )
            """
        )
    )


def downgrade() -> None:
    run_downgrade(op.get_bind())
