"""Importing a character from another tool, on the server (#958, D82).

The reading is :mod:`app.sheets.importers` (pure). This module is what needs
the database and the campaign:

* who may import (a GM, or the player of the character's page — the same
  people who may make the page's sheet, route #4);
* that the campaign plays the system the importer reads (Pathfinder 2e);
* holding the result to the campaign's active definition, and matching the
  feats, items and spells it names to the campaign's rules records by name
  (the same records the sheet's pickers offer; an unmatched name is kept as
  text and listed in the report);
* a **preview** that changes nothing, and a **commit** that makes the page's
  sheet or updates it. Re-importing updates the same sheet when the
  provenance (``source_ref``) matches (D82); a sheet that is not from this
  tool is replaced only on the person's say-so, and its history keeps it;
* the numbers the other tool worked out (AC, saves…), held against what Wayside
  Table works out from the imported sheet, so a difference is said, not hidden.

Nothing here calls the other tool: its server answers servers with a challenge
page, so the player's browser fetches the JSON and posts it.
"""

from __future__ import annotations

import asyncio
import logging
import re
import threading
from concurrent.futures import ThreadPoolExecutor
import uuid
from collections.abc import Callable, Mapping
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.campaign_character import CampaignCharacter
from app.models.lore_entry import LoreEntry, LoreType
from app.models.content_pack import utcnow
from app.models.reference_entry import ReferenceEntry
from app.models.sheet import CharacterSheet
from app.models.user import User
from app.reference import search_service
from app.services import sheet_definitions_service as defs
from app.services import sheet_creation, sheet_service, sheet_values
from app.services.sheet_service import (
    Change,
    Ctx,
    SheetChanged,
    SheetError,
    load_roster,
)
from app.sheets import importers
from app.sheets.importers import ImportRefused, ImportResult, foundry, pathbuilder

logger = logging.getLogger(__name__)

SOURCE = "pathbuilder"
#: Seconds a PDF may take to read before the request gives up.
READ_TIMEOUT = 30
#: Reads that may be running or waiting at once, on :data:`READ_WORKERS`
#: threads of their own. A read the request gave up on runs to its end on its
#: thread and is still counted until it does, so a file that stalls the
#: parser can fill the gate but never the default thread pool; the next
#: request is told to try again (503) instead of queueing without bound.
READ_WORKERS = 2
MAX_READS = 4
BUSY = "Wayside Table is busy reading other files. Try again in a moment."
HAS_A_PAGE = "That character already has a page. Open its sheet and import from there."
_reads_lock = threading.Lock()
_reads = 0
_read_pool: ThreadPoolExecutor | None = None


def _pool() -> ThreadPoolExecutor:
    global _read_pool
    with _reads_lock:
        if _read_pool is None:
            _read_pool = ThreadPoolExecutor(
                max_workers=READ_WORKERS, thread_name_prefix="qb-import"
            )
        return _read_pool


def _enter_read() -> bool:
    global _reads
    with _reads_lock:
        if _reads >= MAX_READS:
            return False
        _reads += 1
        return True


def _leave_read(_future=None) -> None:
    global _reads
    with _reads_lock:
        _reads -= 1


async def _read_off_loop(read, mapping):
    """*read(mapping)* on the import threads, bounded by the gate and by
    :data:`READ_TIMEOUT` (which stops the wait, not the thread)."""
    if not _enter_read():
        raise SheetError(BUSY, 503)
    try:
        future = _pool().submit(read, mapping)
    except BaseException:
        _leave_read()
        raise
    future.add_done_callback(_leave_read)
    return await asyncio.wait_for(asyncio.wrap_future(future), timeout=READ_TIMEOUT)


NOT_PF2E = "Pathbuilder builds are for Pathfinder 2e, and this campaign plays {system}."
#: The systems whose character definition reads a Foundry build projection.
FOUNDRY_SYSTEMS = frozenset({"pf2e", "dnd5e", "honeyheist"})
NOT_READ = "Wayside Table couldn’t read that character file. Export it again and try once more."
NOT_A_PC = "Only a player character's page takes a Pathbuilder character."
NOT_ALLOWED = "Only a GM or the character's player can import a character."
REPLACE_FIRST = (
    "This page already has a sheet that didn't come from this Pathbuilder "
    "character. Importing replaces what the build covers (its earlier state "
    "stays in the sheet's history). Confirm to go on."
)


def _norm(name: str) -> str:
    out = name.replace("’", "'").replace("‘", "'")
    return " ".join(out.casefold().split())


def _provenance_matches(
    have: Mapping[str, Any], new: Mapping[str, Any], source: str = SOURCE
) -> bool:
    if have.get("kind") != source:
        return False
    if have.get("id") and new.get("id"):
        return str(have["id"]) == str(new["id"])
    return _norm(str(have.get("name") or "")) == _norm(str(new.get("name") or ""))


async def _match_names(
    db: AsyncSession, ctx: Ctx, drafts: list[importers.EntryDraft]
) -> dict[tuple[str, str], dict[str, Any]]:
    """``(kind, normalised name) → search result`` for every name the rules
    have. One query per kind; the search applies the campaign's rules: its
    system, the packs it may use, and what this reader may see."""
    wanted: dict[str, set[str]] = {}
    for d in drafts:
        wanted.setdefault(d.kind, set()).update(_name_candidates(d))
    found: dict[tuple[str, str], dict[str, Any]] = {}
    for kind, names in wanted.items():
        variants: list[str] = []
        for n in sorted(names):
            variants.extend([n, n.replace("'", "\u2019")])
        # Chunked so the search's cap on rows can't cut a long list short.
        for i in range(0, len(variants), 40):
            rows = await search_service.search(
                db,
                system_key=ctx.ref.system_key,
                kind=kind,
                campaign_id=ctx.campaign.id,
                user=ctx.user,
                limit=search_service.MAX_LIMIT,
                extra=[func.lower(ReferenceEntry.name).in_(variants[i : i + 40])],
            )
            for row in rows:
                found.setdefault((kind, _norm(row["name"])), row)
    return found


async def _match_sources(
    db: AsyncSession, ctx: Ctx, drafts: list[importers.EntryDraft]
) -> dict[tuple[str, str], dict[str, Any]]:
    """``(kind, library id) → search result`` for the drafts that carry the id
    their own library gave them (a Foundry compendium document id), found in
    the rules records' ``source_ref``: the most exact match there is."""
    wanted: dict[str, set[str]] = {}
    for d in drafts:
        if d.ref_id:
            wanted.setdefault(d.kind, set()).add(d.ref_id)
    found: dict[tuple[str, str], dict[str, Any]] = {}
    for kind, ids in wanted.items():
        listed = sorted(ids)
        for i in range(0, len(listed), 100):
            rows = await search_service.search(
                db,
                system_key=ctx.ref.system_key,
                kind=kind,
                campaign_id=ctx.campaign.id,
                user=ctx.user,
                limit=search_service.MAX_LIMIT,
                extra=[ReferenceEntry.source_ref["id"].astext.in_(listed[i : i + 100])],
            )
            ids_of = {
                str(i): str(rid)
                for i, rid in await db.execute(
                    select(
                        ReferenceEntry.id, ReferenceEntry.source_ref["id"].astext
                    ).where(ReferenceEntry.id.in_([r["id"] for r in rows]))
                )
                if rid
            }
            for row in rows:
                rid = ids_of.get(str(row["id"]))
                if rid:
                    found.setdefault((kind, rid), row)
    return found


def _name_candidates(draft: importers.EntryDraft) -> list[str]:
    names = [_norm(draft.match_name)]
    # "Bow Staff - Melee": the base item before the variant.
    base = re.split(r"\s+-\s+", draft.match_name)[0]
    if _norm(base) not in names:
        names.append(_norm(base))
    return names


async def _apply(
    db: AsyncSession,
    ctx: Ctx,
    result: ImportResult,
    *,
    mode: str,
    now,
    source: str = SOURCE,
    baseline: Mapping[str, set[tuple[str, str]]] | None = None,
) -> tuple[Change, list[dict[str, Any]], list[dict[str, Any]]]:
    """The import laid over *ctx*'s sheet, in a :class:`Change` (nothing
    saved). Returns ``(change, accepted items, entry report)``."""
    sheet = ctx.sheet

    def locked(path: str) -> bool:
        """Whether this reader may not write *path*: a lock the GM set on the
        sheet, or one the definition itself declares (``locked``). A GM is
        never locked out."""
        return bool(sheet_service._locked_by(ctx, path, list(sheet.locked_paths or [])))

    change = Change(ctx)
    for path in list(result.data):
        if locked(path):
            result.report.skipped(
                result.sources.get(path, path),
                result.data[path],
                "This is locked on the sheet.",
            )
            result.drop(path)
    change.set_data(result.data)
    change.raise_problems()

    imported_fields = {d.field for d in result.entries}
    locked_fields = {f for f in imported_fields if locked(f)}
    # A locked list is left as it is: its rows are neither removed here nor
    # added to below.
    before = len(change.entries)
    before_rows = list(change.entries)
    if source == foundry.SOURCE:
        pass  # merged row by row below (three ways, against the last sync)
    elif mode == "update":
        change.entries = [
            r
            for r in change.entries
            if r.get("source") != SOURCE or locked(str(r.get("field")))
        ]
    elif mode == "replace":
        change.entries = [
            r
            for r in change.entries
            if r.get("field") not in imported_fields or locked(str(r.get("field")))
        ]
    #: What people wrote on the rows an update replaces, for the new ones.
    written = _written_on(before_rows, change.entries) if mode == "update" else {}
    removed = before - len(change.entries)
    if removed:
        change.changed = True

    matches = await _match_names(db, ctx, result.entries)
    by_source = await _match_sources(db, ctx, result.entries)
    taken: set[str] = set()
    items: list[dict[str, Any]] = []
    report: list[dict[str, Any]] = []
    for draft in result.entries:
        label = ctx.label(draft.field)
        if draft.field in locked_fields:
            result.report.skipped(
                draft.source or draft.name,
                draft.name,
                f"{label} is locked on the sheet.",
            )
            continue
        hit = by_source.get((draft.kind, draft.ref_id or ""))
        if hit is None:
            hit = next(
                (
                    matches[(draft.kind, n)]
                    for n in _name_candidates(draft)
                    if (draft.kind, n) in matches
                ),
                None,
            )
        item = {**draft.item(), "source": source}
        if source == foundry.SOURCE:
            mine = _foundry_row(change.entries, draft, taken)
            if mine is not None:
                before_rows = len(change.problems)
                change.update_entry({"id": mine["id"], "fields": draft.fields}, "entry")
                del change.problems[before_rows:]
                continue
        if hit is not None:
            item["ref"] = {"entry_id": str(hit["id"])}
            item.pop("kind", None)
            if _norm(draft.name) == _norm(hit["name"]):
                item.pop("name", None)
        problems_before = len(change.problems)
        rows_before = len(change.entries)
        await change.add_entry(db, item, draft.source or "entry")
        if len(change.problems) > problems_before:
            message = change.problems[problems_before][1]
            del change.problems[problems_before:]
            del change.entries[rows_before:]
            result.report.skipped(
                draft.source or draft.name, draft.name, f"Doesn't fit: {message}."
            )
            continue
        items.append(item)
        row = change.entries[-1]
        kept = written.get(_row_place(row))
        if kept:
            row["fields"] = {**(row.get("fields") or {}), **kept.pop(0)}
        ref = row.get("ref") or {}
        report.append(
            {
                "field": draft.field,
                "label": label,
                "name": row["name"],
                "status": "matched" if hit is not None else "text",
                "match": (
                    {"name": ref.get("name"), "pack_name": ref.get("pack_name")}
                    if hit is not None
                    else None
                ),
            }
        )
    if source == foundry.SOURCE and baseline:
        gone = _foundry_removed(change, result, baseline, taken, locked)
        if gone:
            change.summary.append(f"removed {gone} rows Foundry no longer has")
    if result.entries:
        change.summary.append(f"imported {len(items)} rows")
    change.source_ref.update(
        {
            **{k: v for k, v in result.source_ref.items() if v is not None},
            "imported_at": now.isoformat(),
        }
    )
    change.changed = True
    return change, items, report


async def _level_gain(
    db: AsyncSession, ctx: Ctx, change: Change, before_data: Mapping[str, Any]
) -> tuple[int, int] | None:
    """A level Foundry is ahead by: what a level-up does to the sheet apart
    from its choices. The definition's ``advancement.on_level`` runs for each
    level crossed (pf2e spends the XP), so the sheet does not claim a level it
    already has. Returns ``(was, now)`` and adds to *change*'s data."""
    was, now = before_data.get("level"), change.data.get("level")
    if not (isinstance(was, int) and isinstance(now, int) and now > was):
        return None
    from app.services import sheet_levelup

    resolved = await sheet_service.resolve_entries(
        db, ctx.campaign.id, ctx.sheet.entries or []
    )
    values = (
        sheet_service.run(ctx, sheet_service._state(ctx.sheet), resolved).get("values")
        or {}
    )
    for op in (ctx.definition.get("advancement") or {}).get("on_level") or []:
        path = str(op.get("path") or "")
        amount = sheet_levelup._expr_value(ctx, op.get("value"), values, change.data)
        if not path or not sheet_values._number(amount) or op.get("op") != "add":
            continue
        have = change.data.get(path, values.get(path))
        have = have if sheet_values._number(have) else 0
        change.data[path] = sheet_values._normal(have + amount * (now - was))
    return (was, now)


def _foundry_summary(changes: list, gained: tuple[int, int] | None) -> str:
    parts = ["From Foundry"]
    if gained is not None:
        parts.append(f"level {gained[0]} to {gained[1]}")
    parts.append(f"{len(changes)} values changed")
    return ": ".join(parts[:1]) + (
        ", " + ", ".join(parts[1:]) if len(parts) > 1 else ""
    )


#: What a build says nothing true about once the character is played: where a
#: thing is, and whether it is invested or prepared.
_PLAYED = ("where", "invested", "prepared")
#: The notes a Pathbuilder import writes on a weapon or on armor, and nothing
#: more. Any other notes are a person's.
_IMPORTED_NOTES = re.compile(
    r"(?:(?:^|; )(?:Pathbuilder: [^;\n]*|attack [+-]\d+|damage bonus [+-]\d+"
    r"|runes: [^;\n]*|material: [^;\n]*))+"
)


def _row_place(row: Mapping[str, Any]) -> tuple[str, str, str]:
    return (str(row.get("field")), *_row_key(row.get("kind"), row.get("name")))


def _written_on(
    before: list[dict], kept: list[dict]
) -> dict[tuple[str, str, str], list[dict[str, Any]]]:
    """The notes, place, invested and prepared of each row that is about to be
    replaced, by its list, kind and name, in order: an import made them again
    from the build, and what people had written was gone (#1706)."""
    ids = {id(r) for r in kept}
    out: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for row in before:
        if id(row) in ids:
            continue
        fields = row.get("fields") or {}
        mine = {k: fields[k] for k in _PLAYED if fields.get(k) is not None}
        notes = fields.get("notes")
        if isinstance(notes, str) and notes and not _IMPORTED_NOTES.fullmatch(notes):
            mine["notes"] = notes
        out.setdefault(_row_place(row), []).append(mine)
    return out


def _row_key(kind: Any, name: Any) -> tuple[str, str]:
    return (str(kind), _norm(str(name or "")))


def _foundry_row(
    entries: list[dict], draft: importers.EntryDraft, taken: set[str]
) -> dict | None:
    """The sheet's own row for what Foundry reports: same list, same kind and
    name, not already matched to another of Foundry's (two daggers are two)."""
    want = _row_key(draft.kind, draft.name)
    for row in entries:
        if (
            row.get("field") == draft.field
            and str(row.get("id")) not in taken
            and _row_key(row.get("kind"), row.get("name")) == want
        ):
            taken.add(str(row["id"]))
            return row
    return None


def _foundry_removed(
    change: Change,
    result: ImportResult,
    baseline: Mapping[str, set[tuple[str, str]]],
    taken: set[str],
    locked: Callable[[str], bool],
) -> int:
    """Rows that were in Foundry at the last sync and are not now go from the
    sheet; a row only Wayside Table has (not yet sent) stays."""
    fields = {d.field for d in result.entries} | set(baseline)
    keep: list[dict] = []
    gone = 0
    for row in change.entries:
        field = str(row.get("field"))
        if (
            field in fields
            and str(row.get("id")) not in taken
            and not locked(field)
            and _row_key(row.get("kind"), row.get("name")) in baseline.get(field, set())
        ):
            gone += 1
            continue
        keep.append(row)
    if gone:
        change.entries = keep
        change.changed = True
    return gone


def _shown(value: Any) -> str:
    """What the preview's Changes list prints for a value: `5` and `"5"`,
    or `None` and `""`, read the same."""
    shown = _display(value, limit=None)  # a cut list could hide a change
    return "" if shown is None else str(shown).strip()


def _display(value: Any, limit: int | None = 120) -> Any:
    """A value as the preview prints it: a list or a map reads as words."""
    if isinstance(value, dict):
        text = ", ".join(
            f"{k}: {_display(v, limit)}"
            for k, v in value.items()
            if k != "id" and v not in (None, "")
        )
    elif isinstance(value, list):
        sep = "; " if any(isinstance(v, dict) for v in value) else ", "
        text = sep.join(str(_display(v, limit)) for v in value)
    else:
        return value
    return text if not limit or len(text) <= limit else text[: limit - 3] + "…"


async def _blank_ctx(
    db: AsyncSession,
    campaign: Campaign,
    entry,
    roster,
    viewer,
    user: User,
    ref,
    entity_kind: str = "character",
) -> Ctx:
    now = utcnow()
    sheet = CharacterSheet(
        id=uuid.uuid4(),
        campaign_id=campaign.id,
        lore_entry_id=entry.id,
        definition_id=ref.id,
        system_id=ref.system_id,
        entity_kind=entity_kind,
        definition_version=ref.version,
        status="active",
        data={},
        entries=[],
        resources={},
        overrides={},
        field_visibility={},
        locked_paths=[],
        rolls_log=[],
        source_ref={},
        version=1,
        resources_rev=0,
        created_by=user.id,
        updated_by=user.id,
        created_at=now,
        updated_at=now,
    )
    ctx = Ctx(
        sheet=sheet,
        entry=entry,
        campaign=campaign,
        roster=roster,
        viewer=viewer,
        user=user,
        is_owner=entity_kind == "character" and roster.plays_page(user.id, entry.id),
        access=sheet_service.Access(role="none"),
        ref=ref,
        cd=await defs.compiled(db, ref),
    )
    ctx.access = sheet_service.access(entity_kind, viewer, is_owner=ctx.is_owner)
    return ctx


async def run(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID | None,
    user: User,
    read: Callable[[Mapping[str, Any]], ImportResult],
    *,
    commit: bool = False,
    expected_version: int | None = None,
    replace: bool = False,
    for_user_id: uuid.UUID | None = None,
    character_id: uuid.UUID | None = None,
    source: str = SOURCE,
    baseline: Mapping[str, set[tuple[str, str]]] | None = None,
    request_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    """Preview (or, with *commit*, make or update) the page's sheet from
    *read*, which takes the pack's ``imports.pathbuilder`` map and answers an
    :class:`ImportResult` (blocking: it runs off the event loop).

    With no *entry_id* the build is a new character (#1388): committing
    makes its page, links it to *for_user_id* (or the caller) or to the
    named *character_id* that has no page yet, and makes the sheet, all in
    the caller's one transaction. The rules for who may are Start a
    character's (``sheet_creation.who_for``). The same *request_id* again
    answers with the character the first made (#1753).

    Refusals are :class:`SheetError` (the router answers ``{"detail"}``)."""
    roster = await load_roster(db, campaign_id)
    viewer = roster.viewer(user.id)
    new_for: tuple[uuid.UUID, uuid.UUID | None] | None = None
    made: CharacterSheet | None = None
    if entry_id is None:
        if not viewer.is_member:
            raise SheetError("You aren't a member of this campaign.", 403)
        for_user, character = await sheet_creation.who_for(
            db, campaign_id, roster, viewer, user, for_user_id, character_id
        )
        if commit:
            made = await sheet_creation.made_by_request(
                db, campaign_id, user, request_id, "active"
            )
        if made is None and character is not None and character.lore_entry_id:
            raise SheetError(HAS_A_PAGE, 409)
        new_for = (for_user, character.id if character is not None else None)
        # Not added to the session: it stands in for the page until the
        # import is committed, when ``sheet_creation.make_page`` makes it.
        entry = LoreEntry(
            id=uuid.uuid4(),
            campaign_id=campaign_id,
            created_by=user.id,
            entry_type=LoreType.player_character,
            title="",
        )
    else:
        entry = await sheet_service._readable_page(db, campaign_id, entry_id, viewer)
        if entry is None:
            raise SheetError("Wayside Table can't find that page.", 404)
        entry_type = getattr(entry.entry_type, "value", entry.entry_type)
        if defs.PAGE_KINDS.get(str(entry_type)) != "character":
            raise SheetError(NOT_A_PC, 422)
        if not (viewer.is_gm or roster.plays_page(user.id, entry.id)):
            raise SheetError(NOT_ALLOWED, 403)
    campaign = await db.get(Campaign, campaign_id)
    ref = await defs.for_campaign(db, campaign, "character")
    # Pathbuilder builds are pf2e's; a Foundry read-in takes any system whose
    # character definition maps a Foundry projection (``imports.foundry``):
    # pf2e and dnd5e (#1399; rc1 live check: 5e's choice and Update were 422).
    if source == foundry.SOURCE:
        if ref.system_key not in FOUNDRY_SYSTEMS:
            raise SheetError(NOT_PF2E.format(system=ref.system_short_name), 422)
    elif ref.system_key != "pf2e":
        raise SheetError(NOT_PF2E.format(system=ref.system_short_name), 422)
    cd = await defs.compiled(db, ref)
    default = (
        foundry.default_mapping()
        if source == foundry.SOURCE
        else pathbuilder.default_mapping()
    )
    mapping = (cd.definition.get("imports") or {}).get(source) or default

    try:
        result = await _read_off_loop(read, mapping)
    except ImportRefused as exc:
        raise SheetError(exc.detail, exc.status) from None
    except TimeoutError:
        raise SheetError("That took too long to read.", 422) from None
    except SheetError:  # the import threads are busy
        raise
    except Exception as exc:  # noqa: BLE001 - the file is whatever was uploaded
        # The kind of error only: its text can quote the file.
        logger.warning("A character file could not be read: %s", type(exc).__name__)
        raise SheetError(NOT_READ, 422) from None
    importers.fit(result, sheet_service.fields_of(cd), cd.scales)

    existing_id = (
        None
        if new_for is not None
        else await db.scalar(
            select(CharacterSheet.id).where(CharacterSheet.lore_entry_id == entry.id)
        )
    )
    now = utcnow()
    if existing_id is None:
        mode = "create"
        ctx = await _blank_ctx(db, campaign, entry, roster, viewer, user, ref)
        if new_for is not None and new_for[0] == user.id:
            # The page will be theirs: read the sheet as its player will.
            ctx.is_owner = True
            ctx.access = sheet_service.access("character", viewer, is_owner=True)
    else:
        ctx = await sheet_service.open_page_sheet(
            db, campaign_id, entry_id, user, for_update=commit
        )
        sheet_service._editor(ctx)
        mode = (
            "update"
            if source == foundry.SOURCE
            or _provenance_matches(ctx.sheet.source_ref or {}, result.source_ref)
            else "replace"
        )
    if commit and mode != "create":
        if expected_version is None:
            raise SheetError(
                "Say which version of the sheet you looked at (expected_version).",
                422,
                [{"path": "expected_version", "message": "is required"}],
            )
        if expected_version != ctx.sheet.version:
            raise SheetChanged()
        if mode == "replace" and not replace:
            raise SheetError(REPLACE_FIRST, 409)

    before_data = dict(ctx.sheet.data or {})
    change, items, entry_report = await _apply(
        db, ctx, result, mode=mode, now=now, source=source, baseline=baseline
    )
    gained = (
        await _level_gain(db, ctx, change, before_data)
        if mode == "update" and source == foundry.SOURCE
        else None
    )

    resolved = await sheet_service.resolve_entries(db, campaign_id, change.entries)
    state = {
        "data": change.data,
        "entries": sheet_service._refresh_snapshots(change.entries, resolved, now),
        "resources": dict(ctx.sheet.resources or {}),
        "overrides": change.overrides,
    }
    evaluation = sheet_service.run(ctx, state, resolved)
    values = evaluation.get("values") or {}

    checks = []
    for c in result.checks:
        base = c.path.removesuffix(".max")
        if c.path not in ctx.fields and base not in ctx.fields:
            continue
        ours = values.get(c.path)
        checks.append(
            {
                "path": c.path,
                "label": (
                    ctx.label(c.path)
                    if c.path in ctx.fields
                    else f"{ctx.label(base)} maximum"
                ),
                "theirs": c.theirs,
                "ours": ours,
                "ok": ours == c.theirs,
            }
        )
    off = [c for c in checks if not c["ok"]]
    if off:
        result.report.warn(
            f"{len(off)} of {len(checks)} numbers Pathbuilder worked out differ "
            "from what Wayside Table works out from this sheet: "
            + ", ".join(
                f"{c['label']} ({c['theirs']} against {c['ours']})" for c in off[:8]
            )
            + ". Items and feats Wayside Table has no rules for, or bonuses it "
            "doesn't model, are the usual cause."
        )

    changes = []
    if mode != "create":
        for path, value in change.data.items():
            # A value whose stored form changed but which reads the same (a
            # name that became a rules link, say) is not shown as "Rogue →
            # Rogue": the list is what a person would see change.
            if before_data.get(path) != value and _shown(
                before_data.get(path)
            ) != _shown(value):
                changes.append(
                    {
                        "path": path,
                        "label": ctx.label(path),
                        "from": _display(before_data.get(path)),
                        "to": _display(value),
                    }
                )

    out: dict[str, Any] = {
        "mode": mode,
        "committed": False,
        "format": result.format,
        "name": result.source_ref.get("name"),
        "source_ref": {k: v for k, v in result.source_ref.items()},
        "sheet_id": None if mode == "create" else str(ctx.sheet.id),
        "version": None if mode == "create" else ctx.sheet.version,
        "needs_confirmation": mode == "replace",
        "new_page": new_for is not None,
        "data": result.data,
        "values": {c["path"]: values.get(c["path"]) for c in checks},
        "changes": changes,
        "report": {
            "read": [
                {
                    "path": path,
                    "label": ctx.label(path),
                    "value": _display(value),
                    "source": result.sources.get(path, path),
                }
                for path, value in result.data.items()
            ],
            "not_read": result.report.not_read,
            "warnings": result.report.warnings,
            "entries": entry_report,
            "checks": checks,
            "counts": {
                "read": len(result.data),
                "not_read": len(result.report.not_read),
                "warnings": len(result.report.warnings),
                "entries": len(entry_report),
                "matched": sum(1 for e in entry_report if e["status"] == "matched"),
                "text": sum(1 for e in entry_report if e["status"] == "text"),
            },
        },
    }
    if not commit:
        return out

    summary = (
        _foundry_summary(changes, gained)
        if source == foundry.SOURCE
        else f"Imported from Pathbuilder ({result.format})"
    )
    kind = "foundry" if source == foundry.SOURCE else "import"
    body = {"data": dict(change.data), "entries": items}
    if made is not None:
        ctx = await sheet_service.open_sheet(db, campaign_id, made.id, user)
        out["character_id"] = await db.scalar(
            select(CampaignCharacter.id).where(
                CampaignCharacter.campaign_id == campaign_id,
                CampaignCharacter.lore_entry_id == made.lore_entry_id,
            )
        )
        out["lore_entry_id"] = made.lore_entry_id
        out["sheet"] = await sheet_service.sheet_out(db, ctx)
        out["sheet_id"] = str(made.id)
    elif new_for is not None:
        name = (
            str(result.source_ref.get("name") or change.data.get("name") or "").strip()
            or "New character"
        )
        # One savepoint: a refusal part-way (a name the player already has,
        # say) takes the page back with it rather than leaving it empty and
        # unlinked, since the router answers a refusal without raising.
        async with db.begin_nested():
            page = await sheet_creation.make_page(db, ctx, name)
            out["character_id"] = await sheet_creation.link_character(
                db, ctx, page, new_for[0], new_for[1], name
            )
            out["lore_entry_id"] = page.id
            await db.flush()
            sheet = await sheet_service.create_sheet(
                db,
                campaign_id,
                page.id,
                user,
                body,
                source_ref={
                    **change.source_ref,
                    **({"request_id": str(request_id)} if request_id else {}),
                },
                version_kind=kind,
                version_summary=summary,
            )
        out["sheet"] = sheet
        out["sheet_id"] = str(sheet["id"])
    elif mode == "create":
        sheet = await sheet_service.create_sheet(
            db,
            campaign_id,
            entry_id,
            user,
            body,
            source_ref=change.source_ref,
            version_kind=kind,
            version_summary=summary,
        )
        out["sheet"] = sheet
        out["sheet_id"] = str(sheet["id"])
    else:
        if gained is not None:
            # The sheet as it was, first, as a level-up keeps it.
            await sheet_service.record_version(
                db,
                ctx.sheet,
                "level_before",
                user.id,
                f"Level {gained[0]}, before reaching level {gained[1]}",
            )
            await db.flush()
        resolved2, evaluation2 = await sheet_service._save(
            db, ctx, change, kind=kind, summary=summary
        )
        if gained is not None:
            from app.services import sheet_levelup

            out["milestone"] = await sheet_levelup._milestone(
                db, ctx, gained[1], utcnow()
            )
        out["sheet"] = await sheet_service.sheet_out(
            db, ctx, resolved=resolved2, evaluation=evaluation2
        )
        out["sheet_id"] = str(ctx.sheet.id)
    out["committed"] = True
    out["version"] = out["sheet"]["version"]
    out["needs_confirmation"] = False
    return out


# ── The two inputs ───────────────────────────────────────────────────────────


def reader_for_json(doc: Any, code: Any = None) -> Callable[[Mapping], ImportResult]:
    return lambda mapping: pathbuilder.from_json(doc, mapping, code=code)


def reader_for_pdf(data: bytes, code: Any = None) -> Callable[[Mapping], ImportResult]:
    def read(mapping: Mapping) -> ImportResult:
        fields = pathbuilder.read_sheet_fields(data)
        return pathbuilder.from_sheet_pdf(fields, mapping, code=code)

    return read
