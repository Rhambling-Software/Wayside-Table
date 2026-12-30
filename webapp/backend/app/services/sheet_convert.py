"""Converting a sheet saved for another game system into the campaign's (#958,
IS-424, D5 as amended by lane 9).

A sheet is saved for the system its definition belongs to. When a campaign
changes system (or a page's sheet was made before it did) the page holds a
sheet for the *other* game. Wayside Table offers to convert it: the campaign's
own AI reads the old sheet's values and the new definition's fields and
proposes a sheet for the new system, which is a **draft** the person reviews.

What the model does and does not do:

* It proposes values and entry names, each with a confidence, a note and the
  source fields it used. That is all. It never decides who may convert, never
  saves, and nothing it says reaches the sheet without passing the same checks
  as a hand-typed edit: :func:`app.sheets.importers.fit` holds every value to
  the new definition (type, range, choices), the Pathbuilder importer's way,
  and what does not fit is listed as *not converted*, with the reason, never
  saved quietly.
* Feats, items and spells are matched by name against the loaded rules of the
  new system (:mod:`app.services.sheet_import`'s matching); a name the rules
  do not have is kept as text and said so.
* Locks the GM set hold for everyone but a GM.
* A value stays as private as what it was made from, under whatever field it
  lands (:mod:`app.services.sheet_convert_audiences`).

**The draft is stateless.** A preview asks the model and changes nothing, and
returns the draft; applying posts the (possibly edited) draft back and the
server checks it again from scratch, without asking the model a second time.
There is no draft row to go stale, and nothing the browser sends is trusted.

**Applying converts the page's sheet in place.** A page has one sheet (D202),
so the row is moved to the new definition, its values replaced, its hot half
(hit points, conditions: all of them the old game's) cleared. The sheet as it
was is first written as a ``conversion`` version stamped with the old system,
and the new one follows as another; history is never deleted, and a version of
the old system can't be put back onto the new (``system_id`` on versions).
The old sheet's own provenance is kept in ``source_ref.converted_from``.
"""

from __future__ import annotations

import dataclasses
import json
import uuid
from collections.abc import Mapping
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.services import ai_use
from app.models.campaign import Campaign
from app.models.content_pack import utcnow
from app.models.user import User
from app.services import (
    game_system_service,
    sheet_archive,
    sheet_convert_audiences,
    sheet_service,
    sheet_values,
    usage_service,
    wiki_audience,
)
from app.services import sheet_definitions_service as defs
from app.services import settings_service
from app.services.llm_service import extract_json_object, generate_structured_text
from app.services.sheet_drafts import _type_text
from app.services.sheet_import import (
    _blank_ctx,
    _display,
    _match_names,
    _name_candidates,
    _norm,
)
from app.services.sheet_service import Change, Ctx, SheetChanged, SheetError
from app.sheets import importers
from app.sheets.importers import EntryDraft, ImportResult

log = __import__("logging").getLogger(__name__)

SOURCE = "conversion"
CONFIDENCE = ("high", "medium", "low")

NO_SYSTEM = (
    "This campaign has no game system, so there is nothing to convert into. "
    "Link one in Settings → General."
)
SAME_SYSTEM = "This sheet is already for {system}."
NO_TARGET = "{system} has no {what} to convert into yet."
NOT_ALLOWED = "Only a GM or the character's player can convert this sheet."
NO_AI = (
    "Converting a sheet needs the campaign's AI, and none is set up. "
    "Set one up in the campaign's AI settings, then try again."
)
AI_DOWN = "The AI could not convert this sheet. Nothing has changed. Try again."
AI_UNREADABLE = "The AI's answer could not be read. Nothing has changed. Try again."
REPLACE_FIRST = (
    "Converting replaces this page's {old} sheet with a {new} one. The {old} "
    "sheet stays in its history, but can't be restored onto the new one. "
    "Confirm to go on."
)
LOCKS_LOST = (
    "A GM locked parts of this sheet ({labels}) that a {new} sheet can't keep. "
    "Ask your GM to convert it."
)
NOTHING_FIT = "Nothing from the old sheet fit the {new} sheet."

#: Longest a value is quoted in the prompt.
QUOTE_MAX = 300
#: How many worked-out numbers of the old sheet are offered as context.
WORKED_MAX = 120

_NOT_ASKED = {*sheet_values.NOT_WRITABLE, "rows"}
_NUMBERS = ("int", "number", "quantity", "modifier", "dots", "percentile")

SYSTEM_PROMPT = (
    "You convert a tabletop RPG character or creature sheet from one game "
    "system into another. You are given the old sheet's values (each with a "
    "key, a label and a value), the numbers the old sheet worked out, and the "
    "new sheet's fields: each with a key, a label and what it takes. You know "
    "the rules of both games.\n"
    "Rules:\n"
    "- Convert by meaning, not by copying: the same idea in the new game's "
    "terms (an ability score becomes the new game's modifier, a proficiency "
    "becomes its nearest rank, a class or ancestry becomes the nearest one the "
    "new game has). Keep names, level and numbers that carry across.\n"
    "- Never invent. If the old sheet says nothing that bears on a new field, "
    "leave that field out. Partial is expected and fine.\n"
    "- Use ONLY the new field keys listed, exactly. Never add keys.\n"
    "- Every 'value' is plain text: a number as digits ('3', '-1'), true or "
    "false, a list as a JSON array of strings, anything else as the text. "
    "A choice must be one of the listed choices, verbatim.\n"
    "- For every value say how sure you are ('high': the old sheet states it "
    "or it carries over directly; 'medium': a sound judgement; 'low': a "
    "guess), a short note on how you got it, and 'from': the keys of the old "
    "values you used.\n"
    "- Feats, spells, items and other lists: add one entry per thing the old "
    "sheet has that the new game has an equivalent for, named as the new game "
    "names it, with 'from' the old name. Leave out what has no equivalent.\n"
    "- Respond with JSON only."
)


# ── Who may, and into what ───────────────────────────────────────────────────


class Refused(SheetError):
    """A conversion that cannot be offered, and the short ``reason`` the page
    keys on (``not_allowed``, ``no_system``, ``same_system``, ``no_target``)."""

    def __init__(self, reason: str, detail: str, status: int = 422):
        super().__init__(detail, status)
        self.reason = reason


def _what(kind: str) -> str:
    return "creature block" if kind == "creature" else "character sheet"


async def _checked(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    user: User,
    *,
    for_update: bool = False,
) -> tuple[Ctx, defs.DefinitionRef]:
    """The page's sheet, and the definition to convert it into; a
    :class:`SheetError` for each reason it cannot be (the router's detail)."""
    ctx = await sheet_service.open_page_sheet(
        db, campaign_id, entry_id, user, for_update=for_update
    )
    if not ctx.access.can_edit:
        raise Refused("not_allowed", NOT_ALLOWED, 403)
    gid = ctx.campaign.game_system_id
    if gid is None:
        raise Refused("no_system", NO_SYSTEM)
    if gid == ctx.ref.system_id:
        raise Refused(
            "same_system", SAME_SYSTEM.format(system=ctx.ref.system_short_name)
        )
    kind = ctx.sheet.entity_kind
    ref = await defs.for_campaign(db, ctx.campaign, kind)
    if ref.system_id != gid:
        # The campaign's game has no definition of this kind: the generic one
        # answered, and a conversion into "generic" is not what was asked.
        system = await _system_name(db, gid)
        raise Refused("no_target", NO_TARGET.format(system=system, what=_what(kind)))
    return ctx, ref


async def _system_name(db: AsyncSession, system_id: uuid.UUID) -> str:
    from app.models.game_system import GameSystem

    row = await db.get(GameSystem, system_id)
    return (row.short_name or row.name) if row else "that game"


def _system(ref: defs.DefinitionRef) -> dict[str, Any]:
    return {
        "id": ref.system_id,
        "key": ref.system_key,
        "short_name": ref.system_short_name,
    }


async def offer(
    db: AsyncSession, campaign_id: uuid.UUID, entry_id: uuid.UUID, user: User
) -> dict[str, Any]:
    """Whether to offer the conversion on this page's sheet, and if not, why."""
    ctx = await sheet_service.open_page_sheet(db, campaign_id, entry_id, user)
    out: dict[str, Any] = {
        "offered": False,
        "reason": None,
        "detail": None,
        "from": _system(ctx.ref),
        "to": None,
        "kind": ctx.sheet.entity_kind,
        "ai_configured": False,
    }
    if await settings_service.ai_is_off(db, campaign_id):
        return out  # AI converts it, so there is nothing to offer (#1857)
    try:
        _, ref = await _checked(db, campaign_id, entry_id, user)
    except Refused as exc:
        out["reason"] = exc.reason
        out["detail"] = exc.detail
        return out
    out["offered"] = True
    out["to"] = _system(ref)
    out["ai_configured"] = (
        await settings_service.get_llm_config(db, campaign_id=campaign_id)
    ) is not None
    if not out["ai_configured"]:
        out["detail"] = NO_AI
    return out


# ── What the model is shown ──────────────────────────────────────────────────


def _quote(value: Any) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text if len(text) <= QUOTE_MAX else text[: QUOTE_MAX - 1] + "…"


@dataclasses.dataclass
class Source:
    """The old sheet, as the prompt and the report read it."""

    lines: list[str]
    worked: list[str]
    entries: list[str]
    #: key → (label, value) for every value the model may cite.
    values: dict[str, tuple[str, Any]]
    #: lower-cased row name → the old row.
    rows: dict[str, dict[str, Any]]
    #: lower-cased row name → every list with a row of that name.
    row_fields: dict[str, list[str]]

    def label(self, key: str) -> str:
        return self.values[key][0] if key in self.values else key


async def _source(db: AsyncSession, ctx: Ctx) -> Source:
    sheet = ctx.sheet
    values: dict[str, tuple[str, Any]] = {}
    lines: list[str] = []
    for path, value in (sheet.data or {}).items():
        if value in (None, "", []):
            continue
        label = ctx.label(path)
        values[path] = (label, value)
        lines.append(f"  - {path} — {label}: {_quote(value)}")
    state = sheet_service._state(sheet)
    resolved = await sheet_service.resolve_entries(
        db, ctx.campaign.id, state["entries"]
    )
    evaluation = sheet_service.run(ctx, state, resolved)
    worked: list[str] = []
    for path, value in (evaluation.get("values") or {}).items():
        spec = ctx.fields.get(path) or {}
        if path in values or spec.get("type") != "computed":
            continue
        if value is None or isinstance(value, (dict, list)) or value == "":
            continue
        if len(worked) >= WORKED_MAX:
            break
        label = ctx.label(path)
        values[path] = (label, value)
        worked.append(f"  - {path} — {label}: {_quote(value)}")
    entries: list[str] = []
    rows: dict[str, dict[str, Any]] = {}
    row_fields: dict[str, list[str]] = {}
    for row in sheet.entries or []:
        name = str(row.get("name") or "").strip()
        if not name:
            continue
        rows.setdefault(_norm(name), row)
        row_fields.setdefault(_norm(name), []).append(str(row.get("field")))
        extra = ", ".join(
            f"{k} {_quote(v)}" for k, v in (row.get("fields") or {}).items()
        )
        entries.append(
            f"  - {ctx.label(str(row.get('field')))} ({row.get('kind')}): {name}"
            + (f" [{extra}]" if extra else "")
        )
    return Source(lines, worked, entries, values, rows, row_fields)


@dataclasses.dataclass
class Target:
    """The new definition's side of the prompt and the schema."""

    ctx: Ctx
    paths: list[str]
    lists: dict[str, list[str]]

    def describe(self) -> str:
        scales = self.ctx.cd.scales
        out = []
        for path in self.paths:
            spec = self.ctx.fields[path]
            out.append(f"  - {path} — {self.ctx.label(path)}: {_takes(spec, scales)}")
        return "\n".join(out)

    def describe_lists(self) -> str:
        return "\n".join(
            f"  - {field} — {self.ctx.label(field)}: " + (", ".join(kinds) or "any")
            for field, kinds in self.lists.items()
        )

    def schema(self) -> dict[str, Any]:
        kinds = sorted({k for ks in self.lists.values() for k in ks}) or ["other"]
        confidence = {"type": "string", "enum": list(CONFIDENCE)}
        values = {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["path", "value", "confidence", "note", "from"],
                "properties": {
                    "path": {"type": "string", "enum": list(self.paths)},
                    "value": {"type": "string"},
                    "confidence": confidence,
                    "note": {"type": "string"},
                    "from": {"type": "array", "items": {"type": "string"}},
                },
            },
        }
        entries = {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["field", "kind", "name", "confidence", "note", "from"],
                "properties": {
                    "field": {"type": "string", "enum": list(self.lists) or ["none"]},
                    "kind": {"type": "string", "enum": kinds},
                    "name": {"type": "string"},
                    "confidence": confidence,
                    "note": {"type": "string"},
                    "from": {"type": "string"},
                },
            },
        }
        return {
            "type": "object",
            "additionalProperties": False,
            "required": ["values", "entries"],
            "properties": {"values": values, "entries": entries},
        }


def _takes(spec: Mapping[str, Any], scales: Mapping[str, Any]) -> str:
    t = spec.get("type")
    if t == "rank":
        names = (scales.get(spec.get("scale")) or {}).get("names") or []
        if names:
            return (
                "a proficiency rank: a whole number 0 to "
                f"{len(names) - 1}, where {', '.join(f'{i} is {n}' for i, n in enumerate(names))}"
            )
        return "a proficiency rank, a whole number"
    if t == "enum" and spec.get("from") and not spec.get("choices"):
        return f"the name of a {spec['from']}, as the rules name it"
    return _type_text(spec)


def _target(ctx: Ctx) -> Target:
    paths = [
        p
        for p, spec in ctx.fields.items()
        if spec.get("type") not in _NOT_ASKED and spec.get("label")
    ]
    lists = {
        p: list(spec.get("kinds") or [])
        for p, spec in ctx.fields.items()
        if spec.get("type") == "entries"
    }
    return Target(ctx, paths, lists)


def _prompt(
    campaign: Campaign,
    source: Source,
    src: Ctx,
    target: Target,
    system_context: str | None,
    guidance: str = "",
) -> str:
    parts = [
        f"Character: {wiki_audience.table_title(src.entry) if src.entry is not None else ''}",
        f"Old game: {src.ref.system_short_name} ({src.ref.name})",
        f"New game: {target.ctx.ref.system_short_name} ({target.ctx.ref.name})",
        f"New game context: {system_context or 'unspecified'}",
        "Old sheet's values (key — label: value):\n"
        + ("\n".join(source.lines) or "  (none)"),
        "Numbers the old sheet worked out, for reference (you may cite these "
        "keys in 'from'):\n" + ("\n".join(source.worked) or "  (none)"),
        "Old sheet's lists (feats, spells, items…):\n"
        + ("\n".join(source.entries) or "  (none)"),
        "New sheet's fields — fill only from the old sheet (use these keys "
        "exactly):\n" + target.describe(),
        "New sheet's lists (key — label: the kinds it takes):\n"
        + (target.describe_lists() or "  (none)"),
    ]
    if guidance:
        parts.append(
            "Your previous answer was rejected: "
            + guidance
            + "\nAnswer again, in the shape asked for."
        )
    parts.append("Produce the JSON object now.")
    return "\n\n".join(parts)


# ── What the model said ──────────────────────────────────────────────────────


def _coerce(spec: Mapping[str, Any], text: str) -> tuple[Any, str | None]:
    """The model's text as the value the field takes; ``(value, problem)``."""
    t = spec.get("type")
    s = text.strip()
    if t in _NUMBERS:
        try:
            n = float(s.lstrip("+"))
        except ValueError:
            return None, "The answer wasn't a number."
        return (int(n) if n.is_integer() else n), None
    if t == "bool":
        low = s.lower()
        if low in ("true", "yes"):
            return True, None
        if low in ("false", "no"):
            return False, None
        return None, "The answer wasn't yes or no."
    if t == "tags":
        try:
            found = json.loads(s)
        except ValueError:
            found = [p.strip() for p in s.split(",") if p.strip()]
        if not isinstance(found, list):
            return None, "The answer wasn't a list."
        return [str(i) for i in found], None
    if t in ("rank", "action_cost") and s.lstrip("-").isdigit():
        return int(s), None
    return s, None


@dataclasses.dataclass
class Proposal:
    result: ImportResult
    #: path → {confidence, note, from}
    notes: dict[str, dict[str, Any]]
    #: lower-cased entry name → {confidence, note, from}
    entry_notes: dict[str, dict[str, Any]]
    used: set[str]
    used_rows: set[str]


def _keys(*found: list[str]) -> list[str]:
    return list(dict.fromkeys(k for keys in found for k in keys))


#: What is said of a value or entry the model gave no word on.
_NO_NOTE = {"confidence": None, "note": None, "from": [], "from_keys": []}


def _confidence(value: Any) -> str | None:
    return value if value in CONFIDENCE else None


def _read(answer: Mapping[str, Any], source: Source, target: Target) -> Proposal:
    """The model's answer as an :class:`ImportResult`, before it is held to the
    definition. An item of the wrong shape is dropped without a report; a
    value that doesn't fit its field is reported."""
    result = ImportResult(format="convert", source_ref={"kind": SOURCE})
    notes: dict[str, dict[str, Any]] = {}
    entry_notes: dict[str, dict[str, Any]] = {}
    used: set[str] = set()
    used_rows: set[str] = set()
    values = answer.get("values")
    if not isinstance(values, list):
        raise ValueError("'values' must be a list")
    for item in values:
        if not isinstance(item, Mapping):
            continue
        path, raw = item.get("path"), item.get("value")
        if not isinstance(path, str) or path not in target.paths:
            continue
        if path in result.data or not isinstance(raw, str) or not raw.strip():
            continue
        named = item.get("from")
        named = (
            [k for k in named if isinstance(k, str)] if isinstance(named, list) else []
        )
        cited = [k for k in named if k in source.values]
        came_from = [
            [k] if k in source.values else source.row_fields.get(_norm(k), [])
            for k in named
        ]
        used.update(cited)
        said = ", ".join(source.label(k) for k in cited) or "the old sheet"
        coerced, problem = _coerce(target.ctx.fields[path], raw)
        if problem:
            result.report.skipped(said, raw, problem)
            continue
        result.put(path, coerced, said)
        note = item.get("note")
        notes[path] = {
            "confidence": _confidence(item.get("confidence")),
            "note": note.strip() if isinstance(note, str) and note.strip() else None,
            "from": [source.label(k) for k in cited],
            # One source that isn't on the old sheet leaves them all in doubt.
            "from_keys": _keys(*came_from) if all(came_from) else [],
        }
    for item in answer.get("entries") or []:
        if not isinstance(item, Mapping):
            continue
        field, kind, name = item.get("field"), item.get("kind"), item.get("name")
        if not (isinstance(field, str) and isinstance(kind, str)):
            continue
        if not isinstance(name, str) or not name.strip():
            continue
        name = name.strip()
        origin = item.get("from")
        row = source.rows.get(_norm(origin)) if isinstance(origin, str) else None
        if row is not None:
            used_rows.add(_norm(str(origin)))
        draft = EntryDraft(
            field=field,
            kind=kind,
            match_name=name,
            name=name,
            fields=_carry(target.ctx, field, kind, row),
            source=str(origin) if isinstance(origin, str) and origin else name,
        )
        result.entries.append(draft)
        note = item.get("note")
        made_from = (
            source.row_fields.get(_norm(origin), []) if isinstance(origin, str) else []
        )
        # Two entries of one name share the note, so they share the sources:
        # known only when both are.
        same = entry_notes.get(_norm(name))
        if same is not None:
            made_from = (
                made_from and same["from_keys"] and [*same["from_keys"], *made_from]
            )
        entry_notes[_norm(name)] = {
            "confidence": _confidence(item.get("confidence")),
            "note": note.strip() if isinstance(note, str) and note.strip() else None,
            "from": [str(origin)] if isinstance(origin, str) and origin else [],
            "from_keys": _keys(made_from),
        }
    return Proposal(result, notes, entry_notes, used, used_rows)


def _carry(
    ctx: Ctx, field: str, kind: str, row: Mapping[str, Any] | None
) -> dict[str, Any]:
    """The old row's own columns (a quantity, a note) that the new row has too
    and takes; the rest are left behind."""
    if row is None:
        return {}
    columns = dict(
        ((ctx.definition.get("entries") or {}).get(kind) or {}).get("row") or {}
    )
    columns.update((ctx.fields.get(field) or {}).get("row") or {})
    out: dict[str, Any] = {}
    for key, value in (row.get("fields") or {}).items():
        col = columns.get(key)
        if not isinstance(col, Mapping):
            continue
        clean, found = sheet_values.check(
            col, value, key, scales=ctx.cd.scales, in_row=True
        )
        if not found and clean is not None:
            out[key] = clean
    return out


# ── Holding it to the definition ─────────────────────────────────────────────


@dataclasses.dataclass
class Landed:
    change: Change
    items: list[dict[str, Any]]
    entries: list[dict[str, Any]]
    kept: list[dict[str, Any]]


async def _land(
    db: AsyncSession,
    target: Ctx,
    old: Ctx,
    result: ImportResult,
) -> Landed:
    """*result* checked against the new definition and laid on a blank sheet
    (nothing saved): values fitted (:func:`importers.fit`), locks held,
    entries matched to the rules by name. Whatever does not land is in the
    result's report."""
    importers.fit(result, target.fields, target.cd.scales)
    sheet = target.sheet

    def locked(path: str) -> bool:
        return bool(
            sheet_service._locked_by(target, path, list(sheet.locked_paths or []))
        )

    kept: list[dict[str, Any]] = []
    for path in list(result.data):
        if locked(path):
            result.report.skipped(
                result.sources.get(path, path),
                result.data[path],
                "This is locked on the sheet.",
            )
            result.drop(path)
    # A value a GM locked stays as it was, if the new field takes it: a lock
    # is the GM's word that this is not the player's to change.
    if not target.viewer.is_gm:
        for path, value in (old.sheet.data or {}).items():
            spec = target.fields.get(path)
            if spec is None or not locked(path):
                continue
            clean, found = sheet_values.check(
                spec, value, path, scales=target.cd.scales
            )
            if not found:
                kept.append({"path": path, "label": target.label(path), "value": clean})
    change = Change(target)
    change.set_data(result.data)
    change.raise_problems()
    for k in kept:
        change.data[k["path"]] = k["value"]

    matches = await _match_names(db, target, result.entries)
    items: list[dict[str, Any]] = []
    report: list[dict[str, Any]] = []
    for draft in result.entries:
        label = target.label(draft.field)
        if draft.field in target.fields and locked(draft.field):
            result.report.skipped(
                draft.source or draft.name,
                draft.name,
                f"{label} is locked on the sheet.",
            )
            continue
        hit = next(
            (
                matches[(draft.kind, n)]
                for n in _name_candidates(draft)
                if (draft.kind, n) in matches
            ),
            None,
        )
        item = {**draft.item(), "source": SOURCE}
        if hit is not None:
            item["ref"] = {"entry_id": str(hit["id"])}
            item.pop("kind", None)
            if _norm(draft.name) == _norm(hit["name"]):
                item.pop("name", None)
        before_problems = len(change.problems)
        before_rows = len(change.entries)
        spec = target.fields.get(draft.field)
        if spec is None or spec.get("type") != "entries":
            result.report.skipped(
                draft.source or draft.name, draft.name, "This sheet has no such list."
            )
            continue
        kinds = spec.get("kinds") or []
        if kinds and draft.kind not in kinds:
            result.report.skipped(
                draft.source or draft.name,
                draft.name,
                f"The {label} list takes {', '.join(kinds)}.",
            )
            continue
        await change.add_entry(db, item, draft.source or "entry")
        if len(change.problems) > before_problems:
            message = change.problems[before_problems][1]
            del change.problems[before_problems:]
            del change.entries[before_rows:]
            result.report.skipped(
                draft.source or draft.name, draft.name, f"Doesn't fit: {message}."
            )
            continue
        items.append(item)
        row = change.entries[-1]
        ref = row.get("ref") or {}
        report.append(
            {
                "field": draft.field,
                "label": label,
                "kind": draft.kind,
                "name": row["name"],
                "fields": dict(draft.fields),
                "status": "matched" if hit is not None else "text",
                "match": (
                    {"name": ref.get("name"), "pack_name": ref.get("pack_name")}
                    if hit is not None
                    else None
                ),
            }
        )
    return Landed(change, items, report, kept)


def locks_lost(old: Ctx, target: Ctx) -> list[str]:
    """The labels of the locks on the old sheet that the new one would not keep
    as they are: a lock the GM set on a path or group the new definition does
    not have, a whole-sheet lock, and a lock the old definition declares on a
    field the new one does not declare the same way. A GM may convert anyway;
    anyone else may not, or converting would be how a player sheds a lock."""
    probe = Change(target)
    lost: list[str] = []
    for key in old.sheet.locked_paths or []:
        if key == "*" or not probe._audience_key(key):
            lost.append("the whole sheet" if key == "*" else old.label(key))
    for path, spec in old.fields.items():
        if spec.get("locked") and not (target.fields.get(path) or {}).get("locked"):
            lost.append(old.label(path))
    return list(dict.fromkeys(lost))


def _audiences(
    old: Ctx,
    target: Ctx,
    landed: Landed,
    sources: Mapping[str, Any],
    entries: list[Mapping[str, Any]],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The audiences of the new sheet: the old ones it has the field or group
    for, and what else keeps a value as private as what it was made from.
    *sources* and each entry's ``from_keys`` name the old keys (the draft's,
    posted back: whoever may convert the sheet may choose its audiences too)."""
    kept = {
        k: v
        for k, v in (old.sheet.field_visibility or {}).items()
        if landed.change._audience_key(k)
    }
    made_from: dict[str, list[Any]] = {
        path: [sources.get(path)] for path in landed.change.data
    }
    for row in landed.kept:  # a locked value, still under its own key
        made_from[row["path"]] = [[row["path"]]]
    for item in entries:
        made_from.setdefault(item["field"], []).append(item.get("from_keys"))
    return kept, sheet_convert_audiences.carry(old, target, kept, made_from)


async def _target_ctx(db: AsyncSession, old: Ctx, ref: defs.DefinitionRef) -> Ctx:
    ctx = await _blank_ctx(
        db,
        old.campaign,
        old.entry,
        old.roster,
        old.viewer,
        old.user,
        ref,
        entity_kind=old.sheet.entity_kind,
    )
    ctx.sheet.locked_paths = list(old.sheet.locked_paths or [])
    return ctx


# ── The draft ────────────────────────────────────────────────────────────────


async def _ask(
    db: AsyncSession,
    old: Ctx,
    target: Target,
    source: Source,
) -> tuple[Proposal, dict[str, Any]]:
    llm = await settings_service.get_llm_config(db, campaign_id=old.campaign.id)
    if llm is None:
        raise SheetError(NO_AI, 422)
    context = await game_system_service.resolve_system_prompt_context(db, old.campaign)
    guidance = ""
    proposal: Proposal | None = None
    async with usage_service.recorded(old.campaign.id, "sheet.convert", llm) as meter:
        for _attempt in range(2):
            prompt = _prompt(old.campaign, source, old, target, context, guidance)
            try:
                raw = await generate_structured_text(
                    prompt,
                    llm,
                    system_prompt=SYSTEM_PROMPT,
                    json_mode=True,
                    json_schema=target.schema(),
                    max_tokens=None,
                )
            except Exception as exc:  # noqa: BLE001 — any transport failure is a 503
                log.warning(
                    "Sheet conversion: the AI call failed (%s)", type(exc).__name__
                )
                raise SheetError(AI_DOWN, 503) from exc
            try:
                proposal = _read(extract_json_object(raw), source, target)
                break
            except ValueError as exc:
                guidance = str(exc)
    if proposal is None:
        raise SheetError(AI_UNREADABLE, 503)
    usage = {
        "calls": meter.calls,
        "prompt_tokens": meter.prompt_tokens,
        "completion_tokens": meter.completion_tokens,
        "model": meter.model or llm.model,
        "seconds": round(meter.seconds, 2),
    }
    log.info(
        "Sheet conversion for campaign %s: %s calls, %s prompt and %s completion tokens",
        old.campaign.id,
        usage["calls"],
        usage["prompt_tokens"],
        usage["completion_tokens"],
    )
    return proposal, usage


def _spec_out(spec: Mapping[str, Any]) -> dict[str, Any]:
    return {
        k: spec.get(k)
        for k in ("type", "choices", "min", "max", "free", "from", "max_length")
        if spec.get(k) is not None
    }


def _out(
    old: Ctx,
    target: Ctx,
    landed: Landed,
    result: ImportResult,
    proposal: Proposal | None,
    source: Source | None,
    usage: dict[str, Any] | None,
) -> dict[str, Any]:
    notes = proposal.notes if proposal else {}
    converted = []
    for path, value in result.data.items():
        spec = target.fields.get(path) or {}
        converted.append(
            {
                "path": path,
                "label": target.label(path),
                "value": value,
                "display": _display(value),
                "spec": _spec_out(spec),
                **notes.get(path, _NO_NOTE),
            }
        )
    entries = []
    for row in landed.entries:
        extra = (proposal.entry_notes if proposal else {}).get(_norm(row["name"]))
        entries.append({**row, **(extra or _NO_NOTE)})
    not_converted = list(result.report.not_read)
    if source is not None and proposal is not None:
        said = {
            k
            for k in proposal.used
            if k in (old.sheet.data or {})  # worked-out numbers are not "left behind"
        }
        for path, (label, value) in source.values.items():
            if path in (old.sheet.data or {}) and path not in said:
                not_converted.append(
                    {
                        "source": label,
                        "value": _display(value),
                        "reason": f"Nothing on the {target.ref.system_short_name} sheet took this.",
                    }
                )
        for key, row in source.rows.items():
            if key not in proposal.used_rows:
                not_converted.append(
                    {
                        "source": old.label(str(row.get("field"))),
                        "value": row.get("name"),
                        "reason": f"The {target.ref.system_short_name} rules have no equivalent that was named.",
                    }
                )
    return {
        "from": {"system": _system(old.ref), "definition": _definition(old.ref)},
        "to": {"system": _system(target.ref), "definition": _definition(target.ref)},
        "sheet_id": str(old.sheet.id),
        "version": old.sheet.version,
        "needs_confirmation": True,
        "committed": False,
        "report": {
            "converted": converted,
            "kept": landed.kept,
            "not_converted": not_converted,
            "entries": entries,
            "warnings": list(result.report.warnings),
            "counts": {
                "converted": len(converted),
                "not_converted": len(not_converted),
                "entries": len(entries),
                "matched": sum(1 for e in entries if e["status"] == "matched"),
                "text": sum(1 for e in entries if e["status"] == "text"),
            },
        },
        "usage": usage,
    }


def _definition(ref: defs.DefinitionRef) -> dict[str, Any]:
    return {"id": ref.id, "version": ref.version, "name": ref.name}


async def draft(
    db: AsyncSession, campaign_id: uuid.UUID, entry_id: uuid.UUID, user: User
) -> dict[str, Any]:
    """Ask the campaign's AI to convert the page's sheet, and answer the draft.
    Changes nothing."""
    old, ref = await _checked(db, campaign_id, entry_id, user)
    llm = await settings_service.get_llm_config(db, campaign_id=campaign_id)
    await ai_use.ask(db, campaign_id, "sheet.convert", llm, actor_id=user.id)
    if llm is None:
        raise SheetError(NO_AI, 422)
    target_ctx = await _target_ctx(db, old, ref)
    target = _target(target_ctx)
    source = await _source(db, old)
    proposal, usage = await _ask(db, old, target, source)
    landed = await _land(db, target_ctx, old, proposal.result)
    out = _out(old, target_ctx, landed, proposal.result, proposal, source, usage)
    lost = locks_lost(old, target_ctx)
    blocked = bool(lost) and not old.viewer.is_gm
    out["report"]["locks"] = {
        "lost": lost,
        "blocked": blocked,
        "detail": LOCKS_LOST.format(labels=", ".join(lost), new=ref.system_short_name)
        if blocked
        else None,
    }
    report = out["report"]
    _, narrowed = _audiences(
        old,
        target_ctx,
        landed,
        {c["path"]: c["from_keys"] for c in report["converted"]},
        report["entries"],
    )
    report["hidden"] = list(dict.fromkeys(map(target_ctx.label, narrowed)))
    return out


# ── Applying it ──────────────────────────────────────────────────────────────


def _drafts(entries: list[Mapping[str, Any]]) -> list[EntryDraft]:
    out = []
    for i, item in enumerate(entries):
        name = item.get("name")
        field, kind = item.get("field"), item.get("kind")
        if not (
            isinstance(name, str) and isinstance(field, str) and isinstance(kind, str)
        ):
            raise SheetError(
                "Some of that doesn't fit the sheet.",
                422,
                [
                    {
                        "path": f"entries[{i}]",
                        "message": "needs a field, a kind and a name",
                    }
                ],
            )
        fields = item.get("fields")
        out.append(
            EntryDraft(
                field=field,
                kind=kind,
                match_name=name,
                name=name,
                fields=dict(fields) if isinstance(fields, Mapping) else {},
                source=name,
            )
        )
    return out


async def apply(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    user: User,
    *,
    data: Mapping[str, Any],
    entries: list[Mapping[str, Any]],
    sources: Mapping[str, Any],
    expected_version: int,
    replace: bool,
) -> dict[str, Any]:
    """Convert the page's sheet to the draft the person accepted (possibly
    edited). The draft is checked again as if it were new; the model is not
    asked again."""
    old, ref = await _checked(db, campaign_id, entry_id, user, for_update=True)
    if expected_version != old.sheet.version:
        raise SheetChanged()
    if not replace:
        raise SheetError(
            REPLACE_FIRST.format(
                old=old.ref.system_short_name, new=ref.system_short_name
            ),
            409,
        )
    target_ctx = await _target_ctx(db, old, ref)
    lost = locks_lost(old, target_ctx)
    if lost and not old.viewer.is_gm:
        raise SheetError(
            LOCKS_LOST.format(labels=", ".join(lost), new=ref.system_short_name), 409
        )
    result = ImportResult(format="convert", source_ref={"kind": SOURCE})
    for path, value in (data or {}).items():
        result.put(str(path), value, str(path))
    result.entries = _drafts(entries or [])
    landed = await _land(db, target_ctx, old, result)
    if result.report.not_read:
        raise SheetError(
            "Some of that doesn't fit the sheet.",
            422,
            [
                {"path": str(r["source"]), "message": str(r["reason"])}
                for r in result.report.not_read
            ],
        )
    if not landed.change.data and not landed.entries:
        raise SheetError(NOTHING_FIT.format(new=ref.system_short_name), 422)

    sheet = old.sheet
    now = utcnow()
    from_ref = old.ref
    await sheet_service.record_version(
        db,
        sheet,
        "conversion",
        user.id,
        f"Before converting to {ref.system_short_name}",
        now=now,
    )
    await db.flush()
    change = landed.change
    kept, narrowed = _audiences(old, target_ctx, landed, sources, entries or [])
    carried_locks = [
        k for k in (sheet.locked_paths or []) if k != "*" and change._audience_key(k)
    ]
    was = {
        "system": from_ref.system_key,
        "system_name": from_ref.system_short_name,
        "definition_id": str(from_ref.id),
        "definition_version": sheet.definition_version,
        "definition_name": from_ref.name,
        "sheet_version": sheet.version,
        "at": now.isoformat(),
        "by": str(user.id),
        "source_ref": dict(sheet.source_ref or {}),
        # What the GM had locked, as it was, for a GM to review (#958).
        "locked_paths": list(sheet.locked_paths or []),
        "locks_not_kept": lost,
    }
    resolved = await sheet_service.resolve_entries(db, campaign_id, change.entries)
    sheet.definition_id = ref.id
    sheet.system_id = ref.system_id
    sheet.definition_version = ref.version
    sheet.data = change.data
    sheet.entries = sheet_service._refresh_snapshots(change.entries, resolved, now)
    sheet.overrides = {}
    sheet.field_visibility = {**kept, **narrowed}
    sheet.locked_paths = carried_locks
    sheet.resources = {}
    sheet.resources_rev = (sheet.resources_rev or 0) + 1
    sheet.rolls_log = []
    sheet.level_waiting_to = None
    sheet.level_waiting_at = None
    sheet.level_waiting_by = None
    # XP from an import that waits for its player stays theirs to claim.
    waiting = (sheet.source_ref or {}).get(sheet_archive.AWARDS_WAITING)
    sheet.source_ref = {
        "converted_from": was,
        **({sheet_archive.AWARDS_WAITING: waiting} if waiting else {}),
    }
    sheet.version = (sheet.version or 0) + 1
    sheet.updated_by = user.id
    sheet.updated_at = now
    await sheet_service.record_version(
        db,
        sheet,
        "conversion",
        user.id,
        f"Converted from {from_ref.system_short_name}",
        now=now,
    )
    await db.flush()
    new_ctx = await sheet_service.with_ext(
        db, dataclasses.replace(old, ref=ref, cd=target_ctx.cd, ext={})
    )
    state = sheet_service._state(sheet)
    evaluation = sheet_service.run(new_ctx, state, resolved)
    await sheet_service.write_projection(db, new_ctx, state, evaluation)
    out = await sheet_service.sheet_out(
        db, new_ctx, resolved=resolved, evaluation=evaluation
    )
    return {
        "committed": True,
        "sheet": out,
        "sheet_id": str(sheet.id),
        "version": sheet.version,
        "counts": {"converted": len(change.data), "entries": len(landed.entries)},
    }
