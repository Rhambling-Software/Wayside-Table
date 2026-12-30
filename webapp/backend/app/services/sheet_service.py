"""Character sheets and stat blocks (lane 11 PR 3, #737; contract §3.1, §3.3,
§3.7, §3.8).

A sheet belongs to its wiki page (D202). Everything here starts from the page
the reader is asking about, and the page's audience gates everything first: a
sheet on a page you cannot read is a 404, as if it weren't there.

**Who** (:func:`access`). The campaign's GMs edit everything and may lock
paths (IS-407); a character's **owner** — whoever plays a character whose
page this is — edits its source, entries, hot half and field audiences, and
always reads the whole sheet (owner answer L5); any other member reads what
their audiences allow; admins get nothing inside a campaign they are not in.
A creature's sheet is the GMs' to edit.

**What each reader sees** is one filter, :func:`filter_for`, over one rule
(:class:`app.services.sheet_projection.Visibility`). Every read and write
response passes through it; the projection written into ``LoreEntry.stats``
carries each line's resolved audience, and every reader of it goes through
:func:`app.services.sheet_projection.for_viewer`.

**Source and hot.** A PATCH (autosave, D40) carries the version the page
loaded; a stale one is a 409 with the sheet as it is now, as Prep's autosave
does. Every source value is checked against the definition (422 with the
path). A save makes a version — one per author per ten minutes (owner answer
L4) — while the hot half (HP, conditions, slots) is written under a row lock,
makes **no version** (IS-414), and bumps ``resources_rev`` for the table's
poll.

**Rows from content** (§3.3) resolve on read: by record id if its pack is
active and this campaign may use it, else by (pack, kind, slug) — a pack's
re-import replaces ids — else the row is **gone** and reads from the
``snapshot`` it kept (IS-411). A save refreshes the snapshot of every row that
resolved.
"""

from __future__ import annotations

import copy
import json
from collections import Counter
import logging
import uuid
from collections.abc import Awaitable, Mapping
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from typing import Any

from pydantic import ValidationError
from sqlalchemy import (
    Text,
    and_,
    bindparam,
    func,
    or_,
    select,
    text,
    update,
)
from sqlalchemy import cast as sa_cast
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value

from app.models.campaign import Campaign
from app.models.campaign_character import CampaignCharacter
from app.models.content_pack import ContentPack, utcnow
from app.models.game_system import GameSystem
from app.models.lore_entry import LoreEntry
from app.models.reference_entry import ReferenceEntry
from app.models.sheet import CharacterSheet, CharacterSheetVersion
from app.models.user import User
from app.services import foundry_autosend
from app.services import lore_service, sheet_values, wiki_audience, wiki_text
from app.services import sheet_definitions_service as defs
from app.services import sheet_keep, sheet_projection
from app.services.audience_service import (
    AUDIENCE_GM,
    AudienceError,
    AudienceIn,
    Roster,
    Viewer,
    audience_from_json,
    audience_to_json,
    from_wire,
    load_roster,
    to_wire,
)
from app.services.sheet_projection import Reader, Visibility
from app.sheets import legacy
from app.sheets.evaluator import CompiledDefinition, evaluate, glob_match
from app.sheets.validator import row_columns

logger = logging.getLogger(__name__)

#: Owner answer L4: a save by the same author this soon after their last save
#: version joins it.
COALESCE_WINDOW = timedelta(minutes=10)
SUMMARY_MAX = 200
ENTRIES_MAX = 2_000
ENTRY_OVERRIDES_MAX = 50

NO_SHEET = "This page has no sheet."
SHEET_NOT_FOUND = "Wayside Table can't find that sheet."
MOVED_ON = "This sheet changed somewhere else since you opened it. Wayside Table didn't save over it."
NOT_YOURS = "You can't edit this sheet."
NOT_IN_RULES = "That isn't in this campaign's rules."


class SheetError(Exception):
    """A refusal: ``status`` 4xx and a ``detail``; 422s may name ``errors``
    (``[{path, message}]``)."""

    def __init__(
        self, detail: str, status: int = 422, errors: list[dict] | None = None
    ):
        super().__init__(detail)
        self.detail = detail
        self.status = status
        self.errors = errors


class SheetChanged(Exception):
    """A save on a version the sheet has moved on from (409)."""

    detail = MOVED_ON


# ── Who ──────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Access:
    role: str
    can_edit: bool = False
    can_edit_visibility: bool = False
    can_lock: bool = False
    can_level: bool = False
    #: Worked out per sheet (``_access_out``): a milestone campaign's GM, for
    #: a character someone plays, below its last level (D255).
    can_offer_level: bool = False
    can_project: bool = False
    can_reveal: bool = False
    can_rest: bool = False
    #: Update to version n (#958, D83): the GM's, when they are ready.
    can_upgrade: bool = False

    def out(self) -> dict[str, Any]:
        return asdict(self)


def access(entity_kind: str, viewer: Viewer, *, is_owner: bool) -> Access:
    """What *viewer* may do with a sheet of *entity_kind* on a page they can
    read (§3.7)."""
    if not viewer.is_member:
        return Access(role="none")
    if viewer.is_gm:
        return Access(
            role="gm",
            can_edit=True,
            can_edit_visibility=True,
            can_lock=True,
            can_level=entity_kind == "character",
            can_project=entity_kind == "character",
            can_reveal=True,
            can_rest=True,
            can_upgrade=True,
        )
    if is_owner and entity_kind == "character":
        return Access(
            role="owner",
            can_edit=True,
            can_edit_visibility=True,
            can_level=True,
            can_rest=True,
        )
    return Access(role="member")


def fields_of(cd: CompiledDefinition) -> dict[str, Mapping[str, Any]]:
    """Every field's definition, repeats expanded: ``{path: spec}``."""
    found = getattr(cd, "_qb_field_specs", None)
    if found is None:
        found = {path: f.spec for path, f in cd.fields.items()}
        cd._qb_field_specs = found  # type: ignore[attr-defined]
    return found


@dataclass
class Ctx:
    """One reader of one sheet, and everything needed to answer them."""

    sheet: CharacterSheet
    #: The page; ``None`` only for a character still being started from
    #: Members (wave B, D202): the page is made when it is finished.
    entry: LoreEntry | None
    campaign: Campaign
    roster: Roster
    viewer: Viewer
    user: User
    is_owner: bool
    access: Access
    ref: defs.DefinitionRef
    cd: CompiledDefinition
    #: ``@ext.*`` (D204, lane 11 PR 16): the XP the ledger has awarded since
    #: the sheet was made, and whether the campaign levels by milestones.
    ext: dict[str, Any] = field(default_factory=dict)
    #: The sheet's character is linked to a Foundry actor (#1249): then, and
    #: only then, the columns Foundry's pull keeps are hot (D369).
    foundry_linked: bool = False

    @property
    def fields(self) -> dict[str, Mapping[str, Any]]:
        return fields_of(self.cd)

    @property
    def definition(self) -> Mapping[str, Any]:
        return self.cd.definition

    def visibility(self, stored: Mapping[str, Any] | None = None) -> Visibility:
        return Visibility.for_definition(
            self.sheet.entity_kind,
            self.definition,
            self.fields,
            self.sheet.field_visibility if stored is None else stored,
        )

    def reader(self) -> Reader:
        return Reader(
            self.viewer,
            self.visibility(),
            full=self.viewer.is_gm or (self.is_owner and self.access.role == "owner"),
        )

    def label(self, path: str) -> str:
        for gid, _specs in sheet_projection.group_specs(self.definition):
            if gid == path:
                for r in self.definition.get("reveal") or []:
                    if r.get("id") == gid:
                        return str(r.get("label") or gid)
                return gid
        spec = self.fields.get(path) or {}
        return str(spec.get("label") or path)


# ── Loading ──────────────────────────────────────────────────────────────────


async def _sheet(db: AsyncSession, where, *, for_update: bool) -> CharacterSheet | None:
    q = select(CharacterSheet).where(where).execution_options(populate_existing=True)
    if for_update:
        q = q.with_for_update(of=CharacterSheet)
    return await db.scalar(q)


def creation_of(sheet: CharacterSheet) -> dict[str, Any]:
    """A sheet being started keeps who it is for (and its steps' own
    choices) in ``source_ref["creation"]`` (lane 11 PR 15)."""
    found = (sheet.source_ref or {}).get("creation")
    return dict(found) if isinstance(found, Mapping) else {}


def _plays(
    roster: Roster, user_id: uuid.UUID, entry: LoreEntry | None, sheet: CharacterSheet
) -> bool:
    """Whether *user_id* is the sheet's player: they play its page, or it is
    a character being started for them."""
    if sheet.entity_kind != "character":
        return False
    if entry is not None and roster.plays_page(user_id, entry.id):
        return True
    return sheet.status == "creating" and creation_of(sheet).get("for_user_id") == str(
        user_id
    )


async def _ctx(
    db: AsyncSession,
    campaign: Campaign,
    entry: LoreEntry | None,
    sheet: CharacterSheet,
    roster: Roster,
    user: User,
) -> Ctx:
    viewer = roster.viewer(user.id)
    is_owner = _plays(roster, user.id, entry, sheet)
    ref = await defs.get_ref(db, sheet.definition_id)
    cd = await defs.compiled(db, ref)
    ctx = Ctx(
        sheet=sheet,
        entry=entry,
        campaign=campaign,
        roster=roster,
        viewer=viewer,
        user=user,
        is_owner=is_owner,
        access=access(sheet.entity_kind, viewer, is_owner=is_owner),
        ref=ref,
        cd=cd,
    )
    ctx.foundry_linked = entry is not None and (
        await db.scalar(
            select(CampaignCharacter.id)
            .where(
                CampaignCharacter.lore_entry_id == entry.id,
                CampaignCharacter.foundry_document_id.is_not(None),
            )
            .limit(1)
        )
        is not None
    )
    return await with_ext(db, ctx)


async def with_ext(db: AsyncSession, ctx: Ctx) -> Ctx:
    """*ctx* with its ``@ext.*`` loaded (lane 11 PR 16)."""
    from app.services import sheet_levelup

    ctx.ext = await sheet_levelup.load_ext(db, ctx)
    return ctx


async def _readable_page(
    db: AsyncSession, campaign_id: uuid.UUID, entry_id: uuid.UUID, viewer: Viewer
) -> LoreEntry | None:
    entry = await lore_service.get_lore_entry(db, entry_id, campaign_id)
    if entry is None or not wiki_audience.can_see_page(viewer, entry):
        return None
    return entry


async def open_page_sheet(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    user: User,
    *,
    for_update: bool = False,
) -> Ctx:
    roster = await load_roster(db, campaign_id)
    entry = await _readable_page(db, campaign_id, entry_id, roster.viewer(user.id))
    if entry is None:
        raise SheetError(NO_SHEET, 404)
    sheet = await _sheet(
        db, CharacterSheet.lore_entry_id == entry.id, for_update=for_update
    )
    if sheet is None:
        raise SheetError(NO_SHEET, 404)
    campaign = await db.get(Campaign, campaign_id)
    ctx = await _ctx(db, campaign, entry, sheet, roster, user)
    if sheet.status == "creating" and not ctx.access.can_edit:
        raise SheetError(NO_SHEET, 404)
    return ctx


async def open_sheet(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    sheet_id: uuid.UUID,
    user: User,
    *,
    for_update: bool = False,
) -> Ctx:
    sheet = await _sheet(
        db,
        and_(CharacterSheet.id == sheet_id, CharacterSheet.campaign_id == campaign_id),
        for_update=for_update,
    )
    if sheet is None:
        raise SheetError(SHEET_NOT_FOUND, 404)
    roster = await load_roster(db, campaign_id)
    entry = None
    if sheet.lore_entry_id is not None:
        entry = await _readable_page(
            db, campaign_id, sheet.lore_entry_id, roster.viewer(user.id)
        )
        if entry is None:
            raise SheetError(SHEET_NOT_FOUND, 404)
    elif sheet.status != "creating":
        raise SheetError(SHEET_NOT_FOUND, 404)
    campaign = await db.get(Campaign, campaign_id)
    ctx = await _ctx(db, campaign, entry, sheet, roster, user)
    # A character still being started opens for its player and the GMs alone.
    # (``page_sheets`` still tells every reader of the page that it exists.)
    if sheet.status == "creating" and not ctx.access.can_edit:
        raise SheetError(SHEET_NOT_FOUND, 404)
    return ctx


def _editor(ctx: Ctx) -> None:
    if not ctx.access.can_edit:
        raise SheetError(NOT_YOURS, 403)


# ── Rows from content (§3.3) ─────────────────────────────────────────────────


def _usable(pack: ContentPack | None, campaign_id: uuid.UUID) -> bool:
    return (
        pack is not None
        and pack.status == "active"
        and (pack.scope == "instance" or pack.campaign_id == campaign_id)
    )


def _as_uuid(value: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value)) if value else None
    except ValueError:
        return None


def _record(entry: ReferenceEntry, pack: ContentPack) -> dict[str, Any]:
    licence = entry.licence or pack.licence or {}
    return {
        "entry_id": str(entry.id),
        "pack_id": str(pack.id),
        "kind": entry.kind,
        "slug": entry.slug,
        "name": entry.name,
        "level": float(entry.level) if entry.level is not None else None,
        "traits": list(entry.traits or []),
        "summary": entry.summary or "",
        "fields": dict(entry.fields or {}),
        "pack_name": pack.name,
        "licence_id": licence.get("id"),
        "notice": licence.get("notice"),
    }


@dataclass
class Resolved:
    """How a sheet's content rows resolved: ``reference`` is the evaluator's
    map (a row's stored ``ref.entry_id`` → the live record), ``rows`` each
    row's ``{live, gone}``, ``notices`` each licence's notice."""

    reference: dict[str, dict]
    rows: dict[str, dict]
    notices: dict[str, str]


async def resolve_entries(
    db: AsyncSession, campaign_id: uuid.UUID, entries: list
) -> Resolved:
    rows = [
        r
        for r in entries or []
        if isinstance(r, Mapping) and isinstance(r.get("ref"), Mapping)
    ]
    out = Resolved(reference={}, rows={}, notices={})
    if not rows:
        return out
    ids = {i for r in rows if (i := _as_uuid(r["ref"].get("entry_id")))}
    pack_ids = {i for r in rows if (i := _as_uuid(r["ref"].get("pack_id")))}
    records: dict[uuid.UUID, tuple[ReferenceEntry, ContentPack]] = {}
    if ids:
        for entry, pack in await db.execute(
            select(ReferenceEntry, ContentPack)
            .join(ContentPack, ContentPack.id == ReferenceEntry.pack_id)
            .where(ReferenceEntry.id.in_(ids))
        ):
            records[entry.id] = (entry, pack)
    packs = {p.id: p for _e, p in records.values()}
    missing_packs = pack_ids - set(packs)
    if missing_packs:
        for pack in await db.scalars(
            select(ContentPack).where(ContentPack.id.in_(missing_packs))
        ):
            packs[pack.id] = pack

    # Re-imports replace ids: find the rest by (pack, kind, slug).
    wanted = []
    for r in rows:
        found = records.get(_as_uuid(r["ref"].get("entry_id")))
        if found is None or not _usable(found[1], campaign_id):
            pid = _as_uuid(r["ref"].get("pack_id"))
            if pid and _usable(packs.get(pid), campaign_id) and r["ref"].get("slug"):
                wanted.append((pid, str(r["ref"].get("slug"))))
    by_slug: dict[tuple, tuple[ReferenceEntry, ContentPack]] = {}
    if wanted:
        for entry, pack in await db.execute(
            select(ReferenceEntry, ContentPack)
            .join(ContentPack, ContentPack.id == ReferenceEntry.pack_id)
            .where(
                ReferenceEntry.pack_id.in_({p for p, _s in wanted}),
                ReferenceEntry.slug.in_({s for _p, s in wanted}),
            )
        ):
            by_slug[(pack.id, entry.kind, entry.slug)] = (entry, pack)

    for r in rows:
        ref = r["ref"]
        row_id = str(r.get("id"))
        found = records.get(_as_uuid(ref.get("entry_id")))
        if found is None or not _usable(found[1], campaign_id):
            found = by_slug.get(
                (
                    _as_uuid(ref.get("pack_id")),
                    ref.get("kind") or r.get("kind"),
                    ref.get("slug"),
                )
            )
        if found is not None and _usable(found[1], campaign_id):
            live = _record(*found)
            out.rows[row_id] = {"live": live, "gone": None}
            out.reference[str(ref.get("entry_id"))] = {
                "kind": live["kind"],
                "slug": live["slug"],
                "name": live["name"],
                "fields": live["fields"],
            }
            if live["licence_id"] and live["notice"]:
                out.notices.setdefault(live["licence_id"], live["notice"])
            continue
        pack = packs.get(_as_uuid(ref.get("pack_id")))
        if pack is None:
            reason, when = "removed", None
        elif pack.status != "active":
            reason, when = "disabled", pack.updated_at.isoformat()
        elif not _usable(pack, campaign_id):
            reason, when = "removed", None
        else:
            reason, when = "missing", None
        out.rows[row_id] = {
            "live": None,
            "gone": {
                "reason": reason,
                "pack_name": ref.get("pack_name") or (pack.name if pack else None),
                "when": when,
            },
        }
    return out


def _entry_view(row: Mapping, resolved: Resolved) -> dict | None:
    """The row's effective entry: the live record, else its snapshot; the
    row's own overrides merged over its fields. None for a hand-typed row."""
    ref = row.get("ref")
    if not isinstance(ref, Mapping):
        return None
    live = (resolved.rows.get(str(row.get("id"))) or {}).get("live")
    snapshot = row.get("snapshot") if isinstance(row.get("snapshot"), Mapping) else {}
    src = live or {
        "entry_id": ref.get("entry_id"),
        "pack_id": ref.get("pack_id"),
        "kind": ref.get("kind") or row.get("kind"),
        "slug": ref.get("slug"),
        "name": ref.get("name") or row.get("name"),
        "level": snapshot.get("level"),
        "traits": snapshot.get("traits") or [],
        "summary": snapshot.get("summary") or "",
        "fields": snapshot.get("fields") or {},
    }
    fields = dict(src.get("fields") or {})
    if isinstance(row.get("overrides"), Mapping):
        fields.update(row["overrides"])
    return {
        "entry_id": src.get("entry_id"),
        "pack_id": src.get("pack_id"),
        "kind": src.get("kind"),
        "slug": src.get("slug"),
        "name": src.get("name"),
        "level": src.get("level"),
        "traits": src.get("traits") or [],
        "summary": src.get("summary") or "",
        "fields": fields,
    }


def _refresh_snapshots(entries: list, resolved: Resolved, now: datetime) -> list:
    """A save keeps each resolved row's snapshot (and its ref) current."""
    out = []
    for row in entries:
        live = (resolved.rows.get(str(row.get("id"))) or {}).get("live")
        if live is None:
            out.append(row)
            continue
        row = dict(row)
        row["ref"] = {
            **(row.get("ref") or {}),
            "entry_id": live["entry_id"],
            "pack_id": live["pack_id"],
            "slug": live["slug"],
            "kind": live["kind"],
            "name": live["name"],
            "pack_name": live["pack_name"],
            "licence_id": live["licence_id"],
        }
        row["snapshot"] = _snapshot(live, now)
        out.append(row)
    return out


def _snapshot(live: Mapping, now: datetime) -> dict:
    return {
        "fields": live["fields"],
        "level": live["level"],
        "traits": live["traits"],
        "summary": (live["summary"] or "")[:500],
        "at": now.isoformat(),
    }


async def visible_record(
    db: AsyncSession, ctx: Ctx, entry_id: uuid.UUID | None
) -> dict | None:
    """A rules record this reader may add to this campaign's sheet: its pack
    active and this campaign's to use, and a ``gm`` record only for a GM."""
    if entry_id is None:
        return None
    row = (
        await db.execute(
            select(ReferenceEntry, ContentPack)
            .join(ContentPack, ContentPack.id == ReferenceEntry.pack_id)
            .where(ReferenceEntry.id == entry_id)
        )
    ).first()
    if row is None:
        return None
    entry, pack = row
    if not _usable(pack, ctx.campaign.id):
        return None
    if entry.visibility == "gm" and not ctx.viewer.is_gm:
        return None
    return _record(entry, pack)


# ── Evaluating, filtering, reading ───────────────────────────────────────────


def _state(sheet: CharacterSheet) -> dict[str, Any]:
    return {
        "data": dict(sheet.data or {}),
        "entries": list(sheet.entries or []),
        "resources": dict(sheet.resources or {}),
        "overrides": dict(sheet.overrides or {}),
    }


def ext_for(ctx: Ctx) -> dict[str, Any]:
    """The evaluator's server-injected values (``@ext.*``) for this sheet:
    ``xp_awarded`` and ``milestone`` (lane 11 PR 16, D204), loaded with the
    context (:func:`with_ext`). ``level_waiting`` is worked out from the
    evaluated XP, so it is on ``advancement``, not an input."""
    return dict(getattr(ctx, "ext", None) or {})


def run(ctx: Ctx, state: Mapping[str, Any], resolved: Resolved) -> dict[str, Any]:
    return evaluate(
        ctx.cd,
        {
            "data": state["data"],
            "entries": state["entries"],
            "resources": state["resources"],
            "overrides": state["overrides"],
        },
        resolved.reference,
        ext_for(ctx),
    )


def _columns(reader: Reader, path: str, value: Any) -> Any:
    """A list field's rows without the columns *reader* can't see."""
    if reader.full or not isinstance(value, list):
        return value
    out = []
    for row in value:
        if isinstance(row, Mapping):
            out.append({k: v for k, v in row.items() if reader.sees(f"{path}[*].{k}")})
        else:
            out.append(row)
    return out


def _readable(reader: Reader, path: str, value: Any) -> tuple[bool, Any]:
    """Whether *reader* reads *path*, and what of it: a list of rows hidden
    as a whole still shows the columns shown on their own (Show the table's
    "Strikes: names only", D206)."""
    if reader.sees(path):
        return True, _columns(reader, path, value)
    if isinstance(value, list) and value and all(isinstance(r, Mapping) for r in value):
        rows = _columns(reader, path, value)
        if any(rows):
            return True, rows
    return False, None


def filter_for(
    reader: Reader,
    *,
    data: Mapping[str, Any] | None = None,
    entries: list | None = None,
    resources: Mapping[str, Any] | None = None,
    overrides: Mapping[str, Any] | None = None,
    evaluation: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """The one visibility filter (§3.7): every hidden path gone from each
    part given — source values, entries (by their field), the hot half,
    overrides, derived values, derivations, derived rows' columns."""
    out: dict[str, Any] = {}
    if data is not None:
        out["data"] = {}
        for k, v in data.items():
            ok, shown = _readable(reader, k, v)
            if ok:
                out["data"][k] = shown
    if entries is not None:
        out["entries"] = [
            r
            for r in entries
            if isinstance(r, Mapping) and reader.sees(str(r.get("field") or "entries"))
        ]
    if resources is not None:
        # ``_``-keys are the server's own bookkeeping (``sheet_rest``).
        out["resources"] = {
            k: v
            for k, v in resources.items()
            if not str(k).startswith("_") and reader.sees(k)
        }
    if overrides is not None:
        out["overrides"] = {k: v for k, v in overrides.items() if reader.sees(k)}
    if evaluation is not None:
        out["values"] = {}
        for k, v in (evaluation.get("values") or {}).items():
            ok, shown = _readable(reader, k, v)
            if ok:
                out["values"][k] = shown
        out["derivations"] = {
            k: v
            for k, v in (evaluation.get("derivations") or {}).items()
            if reader.sees(k)
        }
        out["absent"] = [p for p in evaluation.get("absent") or [] if reader.sees(p)]
    return out


def _prose(ctx: Ctx, reader: Reader) -> dict[str, str]:
    """D81: a ``richtext`` field is its page's section, read as the page is."""
    wanted = {
        str(spec["wiki_section"]).casefold(): (path, str(spec["wiki_section"]))
        for path, spec in ctx.fields.items()
        if spec.get("type") == "richtext" and spec.get("wiki_section")
    }
    if not wanted or ctx.entry is None:
        return {}
    text = wiki_audience.render(ctx.entry, ctx.viewer, ctx.roster)
    lines = wiki_text.normalise(text).split("\n")
    out: dict[str, str] = {}
    for section in wiki_text.sections(text):
        found = wanted.get(section.title.casefold())
        if section.index == 0 or found is None or found[1] in out:
            continue
        if reader.sees(found[0]):
            out[found[1]] = "\n".join(lines[section.start + 1 : section.end]).strip()
    return out


async def _name(
    db: AsyncSession, roster: Roster, user_id: uuid.UUID | None
) -> dict | None:
    if user_id is None:
        return None
    name = roster.name(user_id)
    if name is None:
        user = await db.get(User, user_id)
        name = (
            (user.display_name_override or user.display_name)
            if user
            else "Deleted user"
        )
    return {"id": user_id, "name": name}


def _visibility_out(ctx: Ctx) -> dict[str, Any]:
    out = {}
    for key, raw in (ctx.sheet.field_visibility or {}).items():
        try:
            out[key] = to_wire(audience_from_json(raw), ctx.roster)
        except (ValueError, TypeError):
            continue
    return out


async def _other_system(db: AsyncSession, ctx: Ctx) -> dict[str, Any] | None:
    """The campaign's system, when the sheet was saved for another (#958,
    IS-424); None when they are the same, or the campaign has none or the
    sheet is still being started. Only a reader who may edit is told: it is
    for them to act on."""
    gid = ctx.campaign.game_system_id
    if (
        gid is None
        or gid == ctx.ref.system_id
        or ctx.sheet.status == "creating"
        or not ctx.access.can_edit
    ):
        return None
    row = (
        await db.execute(
            select(GameSystem.id, GameSystem.key, GameSystem.short_name).where(
                GameSystem.id == gid
            )
        )
    ).first()
    if row is None:
        return None
    return {"campaign_system": {"id": row[0], "key": row[1], "short_name": row[2]}}


async def sheet_out(
    db: AsyncSession,
    ctx: Ctx,
    *,
    resolved: Resolved | None = None,
    evaluation: dict | None = None,
) -> dict[str, Any]:
    """``SheetOut`` (§3.8), filtered for the reader."""
    sheet = ctx.sheet
    state = _state(sheet)
    if resolved is None:
        resolved = await resolve_entries(db, ctx.campaign.id, state["entries"])
    if evaluation is None:
        evaluation = run(ctx, state, resolved)
    reader = ctx.reader()
    part = filter_for(
        reader,
        data=state["data"],
        entries=state["entries"],
        resources=state["resources"],
        overrides=state["overrides"],
        evaluation=evaluation,
    )
    entries_out = []
    for row in part["entries"]:
        status = resolved.rows.get(str(row.get("id"))) or {}
        entries_out.append(
            {**row, "entry": _entry_view(row, resolved), "gone": status.get("gone")}
        )
    editor = ctx.access.can_edit
    notices = []
    licence = ctx.ref.licence or {}
    if licence.get("notice"):
        notices.append({"licence_id": licence.get("id"), "text": licence["notice"]})
    seen = {n["licence_id"] for n in notices}
    for row in part["entries"]:
        lid = (row.get("ref") or {}).get("licence_id")
        if lid and lid not in seen and lid in resolved.notices:
            notices.append({"licence_id": lid, "text": resolved.notices[lid]})
            seen.add(lid)
    latest = await defs.latest_version(db, ctx.ref.system_id, sheet.entity_kind)
    other_system = await _other_system(db, ctx)
    shown_fields = {
        *part["data"],
        *part["values"],
        *part["resources"],
        *(str(r.get("field") or "entries") for r in part["entries"]),
    }
    # The fields this reader is not sent (their audience leaves them out), so
    # the page can tell "withheld" from "empty": a key that is simply missing
    # means either. A full reader (the GM, the character's player) has none.
    withheld = (
        []
        if reader.full
        else sorted(
            p for p in ctx.fields if not reader.sees(p) and p not in shown_fields
        )
    )
    return {
        "id": sheet.id,
        "lore_entry_id": sheet.lore_entry_id,
        "campaign_id": sheet.campaign_id,
        "status": sheet.status,
        "system": {
            "id": ctx.ref.system_id,
            "key": ctx.ref.system_key,
            "short_name": ctx.ref.system_short_name,
        },
        "entity_kind": sheet.entity_kind,
        "definition": {
            "id": ctx.ref.id,
            "version": ctx.ref.version,
            "status": ctx.ref.status,
            "latest_version": latest if latest is not None else ctx.ref.version,
            "name": ctx.ref.name,
            "licence": ctx.ref.licence,
            "digest": ctx.ref.digest,
        },
        "data": part["data"],
        "entries": entries_out,
        "resources": part["resources"],
        "overrides": part["overrides"],
        "values": part["values"],
        "derivations": part["derivations"],
        "absent": part["absent"],
        "withheld": withheld,
        "visibility": _visibility_out(ctx) if ctx.access.can_edit_visibility else None,
        "locked_paths": list(sheet.locked_paths or []) if editor else None,
        # The level's path, when this editor can't type it (D415).
        "level_held": level_held(ctx) if editor else None,
        "rolls_log": list(sheet.rolls_log or []) if editor else None,
        "prose": _prose(ctx, reader),
        "advancement": _advancement(ctx, evaluation.get("values") or {}, reader),
        "access": _access_out(ctx, evaluation.get("values") or {}),
        "version": sheet.version,
        "resources_rev": sheet.resources_rev,
        "updated_at": sheet.updated_at,
        "updated_by": await _name(db, ctx.roster, sheet.updated_by),
        "notices": notices,
        "other_system": other_system,
        **(_creation_out(ctx, part["values"]) if sheet.status == "creating" else {}),
    }


def _creation_out(ctx: Ctx, values: Mapping[str, Any]) -> dict[str, Any]:
    """``creation`` on a sheet still being started (lane 11 PR 15): its
    steps as they stand, and the choices the steps keep."""
    from app.services import sheet_creation

    return {"creation": sheet_creation.creation_out(ctx, values)}


def _advancement(ctx: Ctx, values: Mapping[str, Any], reader: Reader) -> dict | None:
    """``advancement`` (§3.8): where the character stands, and whether Level
    n is waiting (D204, lane 11 PR 16) — by the ledger's XP, or in a
    milestone campaign because its GM said so (D255). *values* are
    unfiltered; XP shows only to a reader who reads it."""
    from app.services import sheet_levelup

    adv = ctx.definition.get("advancement")
    level_at = str((adv or {}).get("level") or "level")
    if not isinstance(adv, Mapping) or not reader.sees(level_at):
        return None
    current, nxt = adv.get("current"), adv.get("next")
    mode = getattr(ctx.campaign, "advancement", "xp")
    level = values.get(level_at)
    top = sheet_levelup.max_level(ctx)
    return {
        "mode": mode,
        "xp_current": values.get(current) if current and reader.sees(current) else None,
        "xp_next": values.get(nxt) if nxt and reader.sees(nxt) else None,
        "level": level,
        "next_level": level + 1
        if isinstance(level, int) and not isinstance(level, bool) and level < top
        else None,
        "max_level": top,
        "level_waiting": sheet_levelup.waiting(ctx, values),
        # Why this reader can't level it now, in a sentence; None when they can.
        "level_why": sheet_levelup.why_not(ctx, values),
    }


def _access_out(ctx: Ctx, values: Mapping[str, Any]) -> dict[str, Any]:
    """``access``, with ``can_level`` for now: a GM always (a character), the
    player when Level n is waiting and the GM hasn't locked the level. And
    ``can_offer_level``: whether this reader may say a milestone campaign's
    next level is waiting (routes #29 and #30)."""
    from app.services import sheet_levelup

    out = ctx.access.out()
    if out.get("can_level"):
        out["can_level"] = sheet_levelup.can_level(ctx, values)
    # A milestone campaign's GM may hand the next level to the player (D255).
    out["can_offer_level"] = sheet_levelup.can_offer(ctx, values)
    return out


def rests_of(definition: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    rests = definition.get("rests")
    return dict(rests) if isinstance(rests, Mapping) else {}


def hot_columns(
    definition: Mapping[str, Any], *, linked: bool = False
) -> dict[str, set[str]]:
    """``{list path: {column}}``: the columns of a list a rest resets (a
    spell's ``expended``, a feature's ``spent``). They are at-the-table
    state: route #7 changes them row by row, with no version."""
    out: dict[str, set[str]] = {}
    for rest in rests_of(definition).values():
        for op in (rest or {}).get("ops") or []:
            if op.get("op") == "rows" and op.get("path") and op.get("column"):
                out.setdefault(str(op["path"]), set()).add(str(op["column"]))
    # Columns the definition names as changed at the table (#1513).
    for path, columns in (definition.get("hot_rows") or {}).items():
        if isinstance(columns, list):
            out.setdefault(str(path), set()).update(str(c) for c in columns)
    # A column Foundry's pull keeps (a consumable's count): at-the-table state
    # for a linked character, written with no version (D369).
    foundry = (definition.get("imports") or {}).get("foundry")
    if linked and isinstance(foundry, Mapping):
        for path, columns in (foundry.get("hot_rows") or {}).items():
            if isinstance(columns, list):
                out.setdefault(str(path), set()).update(str(c) for c in columns)
    return out


def _hot_rows(ctx: Ctx, reader: Reader) -> dict[str, dict[str, dict[str, Any]]]:
    """The hot columns as they are now: ``{list: {row id or index: {column:
    value}}}`` (an ``entries`` row by its id, a ``rows`` row by its index)."""
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for path, columns in hot_columns(ctx.definition, linked=ctx.foundry_linked).items():
        spec = ctx.fields.get(path) or {}
        if not reader.sees(path):
            continue
        found: dict[str, dict[str, Any]] = {}
        cols = row_columns(ctx.definition, spec)
        default = {c: (cols.get(c) or {}).get("default") for c in columns}
        if spec.get("type") == "entries":
            for row in ctx.sheet.entries or []:
                if isinstance(row, Mapping) and row.get("field") == path:
                    fields = row.get("fields") or {}
                    found[str(row.get("id"))] = {
                        c: fields.get(c, default[c]) for c in columns
                    }
        elif spec.get("type") == "rows":
            for i, row in enumerate((ctx.sheet.data or {}).get(path) or []):
                if isinstance(row, Mapping):
                    found[str(i)] = {c: row.get(c, default[c]) for c in columns}
        out[path] = found
    return out


def hot_out(ctx: Ctx, evaluation: Mapping[str, Any]) -> dict[str, Any]:
    """Routes #7/#8/#14: the hot half and what it changes, filtered. ``rows``
    carries the lists' hot columns (:func:`hot_columns`)."""
    reader = ctx.reader()
    part = filter_for(
        reader, resources=dict(ctx.sheet.resources or {}), evaluation=evaluation
    )
    return {
        "resources": part["resources"],
        "resources_rev": ctx.sheet.resources_rev,
        "values": part["values"],
        "derivations": part["derivations"],
        "absent": part["absent"],
        "rows": _hot_rows(ctx, reader),
    }


# ── The projection (LoreEntry.stats) ─────────────────────────────────────────


def _value_reader(ctx: Ctx, state: Mapping[str, Any], evaluation: Mapping[str, Any]):
    values = evaluation.get("values") or {}
    absent = set(evaluation.get("absent") or [])
    fields = ctx.fields

    def value_of(path: str) -> Any:
        if path in absent:
            return None
        if path in values:
            return values[path]
        base, _, last = path.rpartition(".")
        spec = fields.get(base) or {}
        if spec.get("type") == "resource" and last in ("current", "temp"):
            if base in absent:
                return None
            raw = state["resources"].get(base)
            raw = raw if isinstance(raw, Mapping) else {"current": raw}
            if last == "temp":
                return raw.get("temp") or 0
            current = raw.get("current")
            return current if current is not None else values.get(f"{base}.max")
        spec = fields.get(path) or {}
        if spec.get("type") == "track":
            raw = state["resources"].get(path)
            return (raw.get("value") if isinstance(raw, Mapping) else raw) or 0
        return state["data"].get(path)

    return value_of


def _condition_labels(definition: Mapping[str, Any]) -> list[str]:
    """The labels of the definition's modifiers that a condition switches on
    (``when`` reads ``@conditions.…``), lower-cased."""
    return [
        str(m["label"]).strip().lower()
        for m in definition.get("modifiers") or []
        if isinstance(m, Mapping)
        and m.get("label")
        and "@conditions." in str(m.get("when") or "")
    ]


def _adjusted(
    definition: Mapping[str, Any],
    lines: list[dict[str, Any]],
    evaluation: Mapping[str, Any],
) -> None:
    """Say on each line which of its figures a condition has moved (lane 11
    PR 12): ``line["adjusted"] = [{"field", "by", "because"}]`` — "AC 19
    (frightened −2)" — from the evaluator's own derivation of the figure.
    Only what a condition did; the condition itself is on the card."""
    labels = _condition_labels(definition)
    if not labels:
        return
    derivations = evaluation.get("derivations") or {}
    for line in lines:
        found: list[dict[str, Any]] = []
        for path in line.get("fields") or []:
            for mod in (derivations.get(path) or {}).get("modifiers") or []:
                name = str(mod.get("label") or "").strip().lower()
                by = mod.get("value")
                if (
                    not mod.get("applied")
                    or not sheet_values._number(by)
                    or not by
                    or not any(name.startswith(label) for label in labels)
                ):
                    continue
                # "frightened 2" is "frightened": the number is the condition's
                # level, and the change is the `by`.
                because = name.rstrip("0123456789 ").strip() or name
                found.append({"field": path, "by": by, "because": because})
        if found:
            line["adjusted"] = found


def projection(
    ctx: Ctx, state: Mapping[str, Any], evaluation: Mapping[str, Any]
) -> dict[str, Any]:
    value_of = _value_reader(ctx, state, evaluation)
    lines = sheet_projection.render_block(ctx.definition, ctx.fields, value_of)
    _adjusted(ctx.definition, lines, evaluation)
    values: dict[str, Any] = {}
    for line in lines:
        for path in line.get("fields") or []:
            value = value_of(path)
            if value is not None and not isinstance(value, (list, Mapping)):
                values[path] = value
            if path.endswith(".max"):
                current = value_of(path[: -len(".max")] + ".current")
                if current is not None:
                    values[path[: -len(".max")] + ".current"] = current
    out = sheet_projection.build(
        sheet_id=str(ctx.sheet.id),
        system_key=ctx.ref.system_key,
        entity_kind=ctx.sheet.entity_kind,
        definition_version=ctx.sheet.definition_version,
        lines=lines,
        values=values,
        visibility=ctx.visibility(),
    )
    out["definition_id"] = str(ctx.ref.id)
    out["definition_name"] = ctx.ref.name
    hot = _hot_member(ctx, state, value_of)
    if hot:
        out["hot"] = hot
    found = _legacy_member(ctx, state)
    if found is not None:
        out["legacy"] = found
    return out


def condition_name(definition: Mapping[str, Any], slug: str, kept: Any) -> str:
    """A condition as a sheet names it: its content's name, the definition's
    ``tables.conditions`` name, else the slug made a word ("off_guard" →
    "Off-guard")."""
    if isinstance(kept, Mapping) and isinstance(kept.get("ref"), Mapping):
        if kept["ref"].get("name"):
            return str(kept["ref"]["name"])
    table = ((definition.get("tables") or {}).get("conditions")) or {}
    for key in (slug, slug.replace("_", "-")):
        found = table.get(key)
        if isinstance(found, Mapping) and found.get("name"):
            return str(found["name"])
    word = slug.replace("_", "-")
    return word[:1].upper() + word[1:]


def _hot_member(ctx: Ctx, state: Mapping[str, Any], value_of) -> dict[str, Any]:
    """The table card's hit points and conditions (lane 11 PR 12, IS-414,
    IS-422): ``{hp: {path, current, max, temp}, conditions: [{slug, name,
    value, until}]}``. The GMs' only — ``for_viewer`` drops it for anyone
    else, as the card is the GM's side of the table."""
    out: dict[str, Any] = {}
    spec = ctx.fields.get("hp") or {}
    if spec.get("type") == "resource" and value_of("hp.max") is not None:
        out["hp"] = {
            "path": "hp",
            "label": spec.get("label") or "HP",
            "current": value_of("hp.current"),
            "max": value_of("hp.max"),
            "temp": value_of("hp.temp") or 0,
        }
    conditions = []
    for slug, kept in sorted((state["resources"].get("conditions") or {}).items()):
        cond = kept if isinstance(kept, Mapping) else {"value": kept}
        item: dict[str, Any] = {
            "slug": slug,
            "name": condition_name(ctx.definition, slug, cond),
            "value": cond.get("value")
            if sheet_values._number(cond.get("value"))
            else None,
        }
        if isinstance(cond.get("until"), str):
            item["until"] = cond["until"]
        conditions.append(item)
    if conditions or out:
        out["conditions"] = conditions
    return out


def _legacy_member(ctx: Ctx, state: Mapping[str, Any]) -> dict[str, Any] | None:
    """The block in the old stat-block keys, which the projection carries for
    the Foundry push (GMs only: ``sheet_projection.for_viewer`` drops it for
    every other reader). A block that fell back to the generic creature shows its old
    envelope, read-only (it is not the campaign's system). The values are
    what was typed (``data``), not defaults the evaluator fills in."""
    if ctx.sheet.entity_kind != "creature":
        return None
    kept = (ctx.sheet.source_ref or {}).get("legacy")
    kept = kept if isinstance(kept, Mapping) else {}
    legacy_map = ctx.definition.get("legacy_map") or {}
    if legacy_map:
        values = legacy.legacy_values(legacy_map, state["data"].get)
        system = ctx.ref.system_key
    elif kept:
        values = dict(kept.get("values") or {})
        system = kept.get("system")
    else:
        return None
    return {
        "system": system,
        "schema_version": kept.get("schema_version") or 1,
        "values": values,
        "visibility": legacy.visibility_of(ctx.sheet.field_visibility),
    }


async def write_projection(
    db: AsyncSession,
    ctx: Ctx,
    state: Mapping[str, Any],
    evaluation: Mapping[str, Any],
) -> dict[str, Any]:
    """Write the page's ``stats`` without touching its ``updated_at`` (a hit
    point is not an edit of the page). A sheet still being started has no
    page yet, or not one it speaks for: nothing is written until it is
    finished."""
    if ctx.entry is None or ctx.sheet.status == "creating":
        return dict(ctx.entry.stats or {}) if ctx.entry is not None else {}
    stats = projection(ctx, state, evaluation)
    await db.execute(
        update(LoreEntry)
        .where(LoreEntry.id == ctx.entry.id)
        .values(stats=stats, updated_at=LoreEntry.updated_at)
        .execution_options(synchronize_session=False)
    )
    set_committed_value(ctx.entry, "stats", stats)
    return stats


# ── Versions ─────────────────────────────────────────────────────────────────


def _clip(text: str) -> str:
    return text if len(text) <= SUMMARY_MAX else text[: SUMMARY_MAX - 1] + "…"


async def record_version(
    db: AsyncSession,
    sheet: CharacterSheet,
    kind: str,
    author_id: uuid.UUID | None,
    summary: str = "",
    *,
    now: datetime | None = None,
) -> CharacterSheetVersion:
    """Snapshot the source half after a save. A ``save`` joins the sheet's
    latest version when that is the same author's ``save`` begun less than
    ten minutes ago (L4); everything else is a row of its own.

    Coalescing only into the *latest* row keeps the history in order: a
    version never holds a state newer than the one after it.
    """
    now = now or utcnow()
    # #1464: a build change made here goes to Foundry after the commit.
    await foundry_autosend.note_version(
        db, sheet.id, sheet.lore_entry_id, kind, author_id
    )
    last = await db.scalar(
        select(CharacterSheetVersion)
        .where(CharacterSheetVersion.sheet_id == sheet.id)
        .order_by(CharacterSheetVersion.number.desc())
        .limit(1)
    )
    snapshot = {
        "definition_version": sheet.definition_version,
        "system_id": sheet.system_id,
        "data": copy.deepcopy(sheet.data or {}),
        "entries": copy.deepcopy(sheet.entries or []),
        "overrides": copy.deepcopy(sheet.overrides or {}),
        "field_visibility": copy.deepcopy(sheet.field_visibility or {}),
        "locked_paths": copy.deepcopy(sheet.locked_paths or []),
    }
    if (
        kind == "save"
        and last is not None
        and last.kind == "save"
        and last.author_id == author_id
        and last.system_id in (None, sheet.system_id)
        and now - last.created_at < COALESCE_WINDOW
    ):
        for key, value in snapshot.items():
            setattr(last, key, value)
        if summary and summary not in last.summary:
            last.summary = _clip(
                f"{last.summary}; {summary}" if last.summary else summary
            )
        last.updated_at = now
        return last
    version = CharacterSheetVersion(
        sheet_id=sheet.id,
        number=(last.number if last else 0) + 1,
        kind=kind,
        summary=_clip(summary),
        author_id=author_id,
        created_at=now,
        updated_at=now,
        **snapshot,
    )
    db.add(version)
    return version


async def list_versions(db: AsyncSession, ctx: Ctx) -> list[dict[str, Any]]:
    _editor(ctx)
    rows = (
        await db.scalars(
            select(CharacterSheetVersion)
            .where(CharacterSheetVersion.sheet_id == ctx.sheet.id)
            .order_by(CharacterSheetVersion.number.desc())
        )
    ).all()
    other = {
        v.system_id
        for v in rows
        if v.system_id is not None and v.system_id != ctx.sheet.system_id
    }
    names: dict[uuid.UUID, str] = {}
    if other:
        names = {
            sid: short
            for sid, short in (
                await db.execute(
                    select(GameSystem.id, GameSystem.short_name).where(
                        GameSystem.id.in_(other)
                    )
                )
            ).all()
        }
    return [
        {
            "id": v.id,
            "number": v.number,
            "kind": v.kind,
            "summary": v.summary,
            "created_at": v.created_at,
            "updated_at": v.updated_at,
            "author": await _name(db, ctx.roster, v.author_id),
            # A version written for another system (#958): listed, kept, and
            # not to be put back onto this sheet.
            "system": (
                {"id": v.system_id, "short_name": names.get(v.system_id, "")}
                if v.system_id in other
                else None
            ),
            "restorable": v.system_id not in other,
        }
        for v in rows
    ]


# ── Writing the source half ──────────────────────────────────────────────────


def _locked_by(ctx: Ctx, path: str, locked_paths: list) -> str | None:
    """The label of the lock that stops a non-GM writing *path*, if any."""
    if ctx.viewer.is_gm:
        return None
    field_path, _col = ctx.visibility().field_of(path)
    spec = ctx.fields.get(field_path) or {}
    if spec.get("locked"):
        return ctx.label(field_path)
    groups = set(ctx.visibility().groups_of(path))
    for lock in locked_paths or []:
        if (
            lock == path
            or lock == field_path
            or path.startswith(f"{lock}.")
            or path.startswith(f"{lock}[")
            or lock in groups
        ):
            return ctx.label(lock)
    return None


def _refuse_lock(label: str) -> SheetError:
    verb = "are" if (" & " in label or " and " in label) else "is"
    return SheetError(f"{label} {verb} locked by the GM.", 403)


#: The largest one override on an entry row may be, as JSON.
ENTRY_OVERRIDE_BYTES = 20_000


def _entry_overrides(
    current: Mapping[str, Any],
    incoming: Any,
    where: str,
    problems: list[tuple[str, str]],
) -> dict[str, Any] | None:
    """An entry row's overrides merged: any JSON value an entry's fields may
    hold (objects too — a weapon's runes), each within a size cap; ``None``
    removes one. None (and a problem) when it doesn't fit."""
    if not isinstance(incoming, Mapping):
        problems.append((where, "is an object"))
        return None
    merged = dict(current)
    for key, value in incoming.items():
        if value is None:
            merged.pop(key, None)
            continue
        try:
            size = len(json.dumps(value))
        except (TypeError, ValueError):
            problems.append((f"{where}.{key}", "is not a value a sheet can keep"))
            continue
        if size > ENTRY_OVERRIDE_BYTES:
            problems.append((f"{where}.{key}", "is too large"))
            continue
        merged[key] = value
    if len(merged) > ENTRY_OVERRIDES_MAX:
        problems.append((where, f"holds at most {ENTRY_OVERRIDES_MAX}"))
        return None
    return merged


def _problems(found: list[tuple[str, str]]) -> list[dict[str, str]]:
    return [{"path": path, "message": message} for path, message in found]


class Change:
    """A PATCH, applied to copies of the sheet's source half."""

    def __init__(self, ctx: Ctx):
        self.ctx = ctx
        sheet = ctx.sheet
        self.data = copy.deepcopy(sheet.data or {})
        self.entries = copy.deepcopy(sheet.entries or [])
        self.overrides = copy.deepcopy(sheet.overrides or {})
        self.visibility = copy.deepcopy(sheet.field_visibility or {})
        self.locked = list(sheet.locked_paths or [])
        self.source_ref = copy.deepcopy(sheet.source_ref or {})
        self.problems: list[tuple[str, str]] = []
        self.summary: list[str] = []
        self.changed = False
        #: The lists in this change are from before something happened at the
        #: table (#1708): their hot columns are the sheet's, not the change's.
        self.hot_is_stale = False

    # data ---------------------------------------------------------------

    def set_data(self, values: Mapping[str, Any]) -> None:
        ctx = self.ctx
        labels: list[str] = []
        hot = (
            hot_columns(ctx.definition, linked=ctx.foundry_linked)
            if self.hot_is_stale
            else {}
        )
        for path, value in values.items():
            # ``hp.max`` of a creature is typed by hand (its resource has no
            # formula), and a legacy block's hit points land there (D205).
            spec = legacy.spec_for(ctx.fields, path)
            if spec is None:
                self.problems.append((path, "is not a field of this sheet"))
                continue
            lock = _locked_by(ctx, path, self.locked)
            if lock:
                raise _refuse_lock(lock)
            if value is None:
                if path in self.data:
                    del self.data[path]
                    labels.append(ctx.label(path))
                continue
            clean, found = sheet_values.check(spec, value, path, scales=ctx.cd.scales)
            if found:
                self.problems.extend(found)
                continue
            if path in hot and isinstance(clean, list):
                clean = sheet_keep.keep_hot_rows(clean, self.data.get(path), hot[path])
            if self.data.get(path) != clean:
                self.data[path] = clean
                labels.append(ctx.label(path))
        if labels:
            self.changed = True
            self.summary.append(
                ", ".join(labels[:6]) + (" …" if len(labels) > 6 else "")
            )

    # overrides ------------------------------------------------------------

    def set_overrides(self, values: Mapping[str, Any]) -> None:
        ctx = self.ctx
        for path, value in values.items():
            spec = ctx.fields.get(path)
            where = f"overrides.{path}"
            if (
                spec is None
                or spec.get("type") != "computed"
                or not spec.get("overridable")
            ):
                self.problems.append((where, "can't be overridden"))
                continue
            lock = _locked_by(ctx, path, self.locked)
            if lock:
                raise _refuse_lock(lock)
            if value is None:
                if self.overrides.pop(path, None) is not None:
                    self.changed = True
                    self.summary.append(f"{ctx.label(path)}: back to worked out")
                continue
            number = value.get("value") if isinstance(value, Mapping) else None
            reason = value.get("reason") if isinstance(value, Mapping) else None
            if not sheet_values._number(number):
                self.problems.append((f"{where}.value", "is a number"))
                continue
            if not isinstance(reason, str) or not reason.strip() or len(reason) > 200:
                self.problems.append(
                    (f"{where}.reason", "says why, in at most 200 characters")
                )
                continue
            clean = {"value": sheet_values._normal(number), "reason": reason.strip()}
            if self.overrides.get(path) != clean:
                self.overrides[path] = clean
                self.changed = True
                self.summary.append(f"{ctx.label(path)}: set by hand")

    # visibility and locks ---------------------------------------------------

    def _audience_key(self, key: str) -> bool:
        ctx = self.ctx
        if key == "*" or key in ctx.fields or key == "conditions":
            return True
        if any(gid == key for gid, _ in sheet_projection.group_specs(ctx.definition)):
            return True
        base, _, col = key.partition("[*].")
        spec = ctx.fields.get(base) or {}
        return bool(col) and spec.get("type") in ("rows", "derived_rows")

    def set_visibility(self, values: Mapping[str, AudienceIn | None]) -> None:
        ctx = self.ctx
        if not ctx.access.can_edit_visibility:
            raise SheetError(
                "Only a GM or the character's player can choose who sees it.", 403
            )
        touched = False
        for key, wire in values.items():
            where = f"visibility.{key}"
            if not self._audience_key(key):
                self.problems.append((where, "is not a field or group of this sheet"))
                continue
            if wire is None:
                if self.visibility.pop(key, None) is not None:
                    touched = True
                continue
            if isinstance(wire, Mapping):
                try:
                    wire = AudienceIn.model_validate(wire)
                except ValidationError:
                    self.problems.append((where, "is not an audience"))
                    continue
            if ctx.sheet.entity_kind == "character" and wire.kind == AUDIENCE_GM:
                # L5: a character's player always reads their whole sheet.
                self.problems.append(
                    (
                        where,
                        "can't be hidden from the character's player; "
                        "write GM secrets on the page's GM block",
                    )
                )
                continue
            try:
                audience = from_wire(wire, ctx.roster, writer_id=ctx.user.id)
            except AudienceError as exc:
                self.problems.append((where, exc.detail))
                continue
            stored = audience_to_json(audience)
            if self.visibility.get(key) != stored:
                self.visibility[key] = stored
                touched = True
        if touched:
            self.changed = True
            self.summary.append("who sees it")

    def set_locks(self, values: Mapping[str, bool]) -> None:
        ctx = self.ctx
        if not ctx.access.can_lock:
            raise SheetError("Only a GM can lock part of a sheet.", 403)
        for key, on in values.items():
            if not self._audience_key(key) or key == "*":
                self.problems.append(
                    (f"locks.{key}", "is not a field or group of this sheet")
                )
                continue
            if on and key not in self.locked:
                self.locked.append(key)
                self.changed = True
                self.summary.append(f"locked {ctx.label(key)}")
            elif not on and key in self.locked:
                self.locked.remove(key)
                self.changed = True
                self.summary.append(f"unlocked {ctx.label(key)}")

    # entries ------------------------------------------------------------------

    def _row_spec(self, field: str, kind: str | None) -> dict[str, Any]:
        ctx = self.ctx
        spec = dict(
            ((ctx.definition.get("entries") or {}).get(kind) or {}).get("row") or {}
        )
        spec.update((ctx.fields.get(field) or {}).get("row") or {})
        return spec

    async def add_entry(
        self, db: AsyncSession, item: Mapping[str, Any], where: str
    ) -> None:
        ctx = self.ctx
        field = item.get("field")
        spec = ctx.fields.get(field) if isinstance(field, str) else None
        if spec is None or spec.get("type") != "entries":
            self.problems.append(
                (f"{where}.field", "is not a list of entries on this sheet")
            )
            return
        lock = _locked_by(ctx, field, self.locked)
        if lock:
            raise _refuse_lock(lock)
        if len(self.entries) >= ENTRIES_MAX:
            self.problems.append((where, f"a sheet holds at most {ENTRIES_MAX} rows"))
            return
        kinds = spec.get("kinds") or []
        ref = item.get("ref")
        name = item.get("name")
        now = utcnow()
        live = None
        if ref is not None:
            live = await visible_record(
                db,
                ctx,
                _as_uuid(ref.get("entry_id") if isinstance(ref, Mapping) else None),
            )
            if live is None:
                self.problems.append((f"{where}.ref", NOT_IN_RULES))
                return
            if kinds and live["kind"] not in kinds:
                self.problems.append(
                    (f"{where}.ref", f"{ctx.label(field)} takes {', '.join(kinds)}")
                )
                return
            kind = live["kind"]
            name = name or live["name"]
        else:
            if not isinstance(name, str) or not name.strip():
                self.problems.append((f"{where}.name", "names what it is"))
                return
            kind = item.get("kind") or (kinds[0] if kinds else "other")
            if kinds and kind not in kinds:
                self.problems.append(
                    (f"{where}.kind", f"is one of: {', '.join(kinds)}")
                )
                return
        if not isinstance(name, str) or len(name) > 200:
            self.problems.append((f"{where}.name", "is at most 200 characters"))
            return
        values = item.get("fields") or {}
        if not isinstance(values, Mapping):
            self.problems.append((f"{where}.fields", "is an object"))
            return
        clean, found = sheet_values.check_row_fields(
            self._row_spec(field, kind), values, f"{where}.fields", scales=ctx.cd.scales
        )
        if found:
            self.problems.extend(found)
            return
        if live is not None and kind == "feat":
            # A feat a step of Start a character asks for (D291): it takes the
            # slot and level the step is for, and a step that has its feats
            # takes no more.
            from app.services import sheet_creation

            category = (live.get("fields") or {}).get("category")
            chosen = sheet_creation.feat_choice(ctx, category, self.entries)
            if chosen is not None:
                choose, have = chosen
                if have >= int(choose.get("choose") or 1):
                    self.problems.append(
                        (where, f"{category} feat: already chosen; remove it first")
                    )
                    return
                clean = {**clean, "slot": category, "level": 1}
        overrides = _entry_overrides(
            {}, item.get("overrides") or {}, f"{where}.overrides", self.problems
        )
        if overrides is None:
            return
        row = {
            "id": str(uuid.uuid4()),
            "field": field,
            "kind": kind,
            "ref": None,
            "name": name.strip(),
            "snapshot": None,
            "fields": {k: v for k, v in clean.items() if v is not None},
            "overrides": overrides,
            "added_at": now.isoformat(),
            "added_by": str(ctx.user.id),
        }
        if isinstance(item.get("source"), str) and item["source"]:
            # Where the row came from (``pathbuilder``): a re-import replaces
            # the rows it made and leaves the ones a person added.
            row["source"] = item["source"][:40]
        if live is not None:
            row["ref"] = {
                "pack_id": live["pack_id"],
                "entry_id": live["entry_id"],
                "slug": live["slug"],
                "name": live["name"],
                "kind": live["kind"],
                "pack_name": live["pack_name"],
                "licence_id": live["licence_id"],
            }
            row["snapshot"] = _snapshot(live, now)
        self.entries.append(row)
        self.changed = True
        self.summary.append(f"{ctx.label(field).lower()}: added {row['name']}")

    def _find(self, row_id: Any) -> dict | None:
        return next((r for r in self.entries if str(r.get("id")) == str(row_id)), None)

    def update_entry(self, item: Mapping[str, Any], where: str) -> None:
        ctx = self.ctx
        row = self._find(item.get("id"))
        if row is None:
            self.problems.append((f"{where}.id", "is not a row of this sheet"))
            return
        lock = _locked_by(ctx, str(row.get("field")), self.locked)
        if lock:
            raise _refuse_lock(lock)
        if item.get("fields") is not None:
            if not isinstance(item["fields"], Mapping):
                self.problems.append((f"{where}.fields", "is an object"))
                return
            clean, found = sheet_values.check_row_fields(
                self._row_spec(str(row.get("field")), row.get("kind")),
                item["fields"],
                f"{where}.fields",
                scales=ctx.cd.scales,
            )
            if found:
                self.problems.extend(found)
                return
            merged = dict(row.get("fields") or {})
            for k, v in clean.items():
                if v is None:
                    merged.pop(k, None)
                else:
                    merged[k] = v
            row["fields"] = merged
        if item.get("overrides") is not None:
            ov = item["overrides"]
            if not isinstance(ov, Mapping):
                self.problems.append((f"{where}.overrides", "is an object"))
                return
            merged = _entry_overrides(
                row.get("overrides") or {}, ov, f"{where}.overrides", self.problems
            )
            if merged is None:
                return
            row["overrides"] = merged
        self.changed = True
        self.summary.append(
            f"{ctx.label(str(row.get('field'))).lower()}: changed {row.get('name')}"
        )

    def remove_entry(self, row_id: Any, where: str) -> None:
        ctx = self.ctx
        row = self._find(row_id)
        if row is None:
            self.problems.append((where, "is not a row of this sheet"))
            return
        lock = _locked_by(ctx, str(row.get("field")), self.locked)
        if lock:
            raise _refuse_lock(lock)
        self.entries.remove(row)
        self.changed = True
        self.summary.append(
            f"{ctx.label(str(row.get('field'))).lower()}: removed {row.get('name')}"
        )

    async def entries_patch(self, db: AsyncSession, patch: Mapping[str, Any]) -> None:
        for i, item in enumerate(patch.get("add") or []):
            await self.add_entry(db, item, f"entries.add[{i}]")
        for i, item in enumerate(patch.get("update") or []):
            self.update_entry(item, f"entries.update[{i}]")
        for i, row_id in enumerate(patch.get("remove") or []):
            self.remove_entry(row_id, f"entries.remove[{i}]")

    def raise_problems(self) -> None:
        if self.problems:
            raise SheetError(
                "Some of that doesn't fit the sheet.", 422, _problems(self.problems)
            )


async def _save(
    db: AsyncSession,
    ctx: Ctx,
    change: Change,
    *,
    kind: str,
    summary: str,
) -> tuple[Resolved, dict]:
    """Store a change: snapshots refreshed, version bumped, a version row,
    the projection rewritten."""
    sheet = ctx.sheet
    now = utcnow()
    resolved = await resolve_entries(db, ctx.campaign.id, change.entries)
    sheet.data = change.data
    sheet.entries = _refresh_snapshots(change.entries, resolved, now)
    sheet.overrides = change.overrides
    sheet.field_visibility = change.visibility
    sheet.locked_paths = change.locked
    sheet.source_ref = change.source_ref
    sheet.version = (sheet.version or 0) + 1
    sheet.updated_by = ctx.user.id
    sheet.updated_at = now
    # A character still being started keeps no history: its first version
    # is the one Finish makes (``creation``).
    if sheet.status != "creating":
        await record_version(db, sheet, kind, ctx.user.id, summary, now=now)
    await db.flush()
    state = _state(sheet)
    evaluation = run(ctx, state, resolved)
    await write_projection(db, ctx, state, evaluation)
    return resolved, evaluation


async def hp_follows_max(
    db: AsyncSession, ctx: Ctx, before: Any, resolved: Resolved, evaluation: dict
) -> dict:
    """The current hit points move by as much as a level, or a version put
    back, moved the maximum from *before*: gained with it, and given up with
    it, so that going up, back and up again heals nobody (#1708). Giving some
    up leaves at least 1. Hit points the GM locked stay as the GM left them.
    Returns the evaluation, new when they moved."""
    sheet = ctx.sheet
    if _locked_by(ctx, "hp.current", sheet.locked_paths or []):
        return evaluation
    after = (evaluation.get("values") or {}).get("hp.max")
    hp = (sheet.resources or {}).get("hp")
    if not (
        sheet_values._number(before)
        and sheet_values._number(after)
        and after != before
        and isinstance(hp, Mapping)
        and sheet_values._number(hp.get("current"))
    ):
        return evaluation
    was = hp["current"]
    now = min(was + after - before, after)
    if after < before:
        now = max(now, min(was, 1))
    if now == was:
        return evaluation
    sheet.resources = {**copy.deepcopy(sheet.resources), "hp": {**hp, "current": now}}
    sheet.resources_rev = (sheet.resources_rev or 0) + 1
    await db.flush()
    state = _state(sheet)
    evaluation = run(ctx, state, resolved)
    await write_projection(db, ctx, state, evaluation)
    return evaluation


#: A player's typed level, on a sheet that was not filled in by hand (D415).
LEVEL_HELD = (
    "Only a GM can type a new level on this sheet. When a level is waiting, "
    "use Level up."
)


def level_held(ctx: Ctx) -> str | None:
    """The level's path, when this reader can't type it: a player types their
    own level only on a sheet filled in by hand (D415). On one that was
    imported, converted or made step by step, a new level is the GM's, or
    comes by Level up or by importing the character again."""
    from app.services import sheet_levelup

    if ctx.viewer.is_gm or ctx.sheet.entity_kind != "character":
        return None
    made = ctx.sheet.source_ref or {}
    if ctx.sheet.status != "active" or not any(
        made.get(k) for k in ("kind", "creation", "converted_from")
    ):
        return None
    path = sheet_levelup.level_path(ctx)
    return path if path in ctx.fields else None


def _typed_modifiers_of(ctx: Ctx, held: str, entries: Any) -> Counter[str]:
    """The modifiers typed on a sheet's own rows that reach *held*, counted:
    the same one twice on a row counts twice."""
    selectors = (ctx.fields.get(held) or {}).get("selectors") or []
    reached = [held, *(s for s in selectors if isinstance(s, str))]
    found: Counter[str] = Counter()
    for row in entries or []:
        for spec in (row.get("overrides") or {}).get("modifiers") or []:
            target = spec.get("target") if isinstance(spec, Mapping) else None
            if isinstance(target, str) and any(
                glob_match(tuple(target.split(".")), path) for path in reached
            ):
                found[json.dumps([row.get("id"), spec], sort_keys=True)] += 1
    return found


async def _hold_level(db: AsyncSession, change: Change) -> None:
    """Refuse a change that raises a level this reader can't type, whichever
    way it does: a row may carry a modifier of the level, and an old version
    may be from a higher one (D415). Down is allowed: a level taken early is
    put back that way. A modifier of the level is refused whatever it does
    now, as its ``when`` may come true later, at the table."""
    ctx, sheet = change.ctx, change.ctx.sheet
    held = level_held(ctx)
    if held is None:
        return

    async def level(state: Mapping[str, Any]) -> Any:
        resolved = await resolve_entries(db, ctx.campaign.id, state["entries"])
        return (run(ctx, state, resolved).get("values") or {}).get(held)

    now = _state(sheet)
    then = {
        **now,
        "data": change.data,
        "entries": change.entries,
        "overrides": change.overrides,
    }
    if _typed_modifiers_of(ctx, held, then["entries"]) - _typed_modifiers_of(
        ctx, held, now["entries"]
    ):
        raise SheetError(LEVEL_HELD, 403)
    before, after = await level(now), await level(then)
    if after != before and not (
        sheet_values._number(after) and sheet_values._number(before) and after < before
    ):
        raise SheetError(LEVEL_HELD, 403)


async def patch_sheet(db: AsyncSession, ctx: Ctx, body: Mapping[str, Any]) -> dict:
    """Route #5: autosave. Raises :class:`SheetChanged` for a stale
    ``expected_version`` (the router answers 409 with ``current``)."""
    _editor(ctx)
    if body.get("expected_version") != ctx.sheet.version:
        raise SheetChanged()
    change = Change(ctx)
    change.hot_is_stale = body.get("resources_rev") != ctx.sheet.resources_rev
    if body.get("creation"):
        from app.services import sheet_creation

        sheet_creation.apply_choices(change, body["creation"])
    if body.get("locks"):
        change.set_locks(body["locks"])
    held = level_held(ctx)
    if held is not None:
        for part, now in (("data", change.data), ("overrides", change.overrides)):
            said = body.get(part) or {}
            if held in said and said[held] != now.get(held):
                raise SheetError(LEVEL_HELD, 403)
    if body.get("data"):
        change.set_data(body["data"])
    if body.get("overrides"):
        change.set_overrides(body["overrides"])
    if body.get("visibility"):
        change.set_visibility(body["visibility"])
    if body.get("entries"):
        await change.entries_patch(db, body["entries"])
    change.raise_problems()
    await _hold_level(db, change)
    if not change.changed:
        return await sheet_out(db, ctx)
    summary = body.get("summary_hint") or "; ".join(change.summary)
    resolved, evaluation = await _save(db, ctx, change, kind="save", summary=summary)
    return await sheet_out(db, ctx, resolved=resolved, evaluation=evaluation)


async def add_entry(db: AsyncSession, ctx: Ctx, body: Mapping[str, Any]) -> dict:
    """Route #6: add one row from content (the picker, "Add to a sheet").
    No ``expected_version``: an append can't overwrite anyone's edit."""
    _editor(ctx)
    change = Change(ctx)
    field = body.get("field")
    if field is None:
        live = await visible_record(
            db, ctx, _as_uuid((body.get("ref") or {}).get("entry_id"))
        )
        if live is None:
            raise SheetError(
                NOT_IN_RULES, 422, [{"path": "ref", "message": NOT_IN_RULES}]
            )
        field = next(
            (
                path
                for path, spec in ctx.fields.items()
                if spec.get("type") == "entries"
                and (not spec.get("kinds") or live["kind"] in spec["kinds"])
            ),
            None,
        )
        if field is None:
            raise SheetError(
                "This sheet has nowhere to put that.",
                422,
                [{"path": "field", "message": "no list on this sheet takes it"}],
            )
    await change.add_entry(db, {**body, "field": field}, "entry")
    change.raise_problems()
    await _hold_level(db, change)
    resolved, evaluation = await _save(
        db, ctx, change, kind="save", summary="; ".join(change.summary)
    )
    return await sheet_out(db, ctx, resolved=resolved, evaluation=evaluation)


async def restore(
    db: AsyncSession, ctx: Ctx, version_id: uuid.UUID, expected_version: int
) -> dict:
    """Route #10, "Put back": the source half as that version left it, as a
    new ``restore`` version. A player's Put back keeps the GM's locks, and
    the locked values as they are now.

    What happened at the table since is not undone (#1708): uses spent and
    spells cast stay so, damage stays taken, and each field stays as private
    as it has since become (D408)."""
    _editor(ctx)
    if expected_version != ctx.sheet.version:
        raise SheetChanged()
    version = await db.scalar(
        select(CharacterSheetVersion).where(
            CharacterSheetVersion.id == version_id,
            CharacterSheetVersion.sheet_id == ctx.sheet.id,
        )
    )
    if version is None:
        raise SheetError("That version isn't this sheet's.", 404)
    if version.system_id is not None and version.system_id != ctx.sheet.system_id:
        raise SheetError(
            "That version is from before this sheet was converted to another "
            "game's. It is kept, but can't be restored onto this sheet.",
            409,
        )
    before = await resolve_entries(db, ctx.campaign.id, ctx.sheet.entries or [])
    hp_max = (run(ctx, _state(ctx.sheet), before).get("values") or {}).get("hp.max")
    # Read under the definition it was said under, which may be about to change.
    visible_now = ctx.visibility()
    if version.definition_version != ctx.sheet.definition_version:
        # From before (or after) an Update to version n (#958): the sheet goes
        # back onto the definition it had then, which only a GM may decide.
        if not ctx.access.can_upgrade:
            raise SheetError(
                "Only a GM can restore a version from a different version of the rules.",
                403,
            )
        then = await defs.ref_for_version(
            db, ctx.ref.system_id, ctx.sheet.entity_kind, version.definition_version
        )
        if then is None:  # pragma: no cover - definitions are never deleted (D83)
            raise SheetError("That version's rules are no longer stored.", 422)
        ctx.ref = then
        ctx.cd = await defs.compiled(db, then)
        ctx.sheet.definition_id = then.id
        ctx.sheet.definition_version = then.version
    change = Change(ctx)
    change.data = copy.deepcopy(version.data or {})
    change.entries = copy.deepcopy(version.entries or [])
    change.overrides = copy.deepcopy(version.overrides or {})
    change.visibility = copy.deepcopy(version.field_visibility or {})
    if ctx.viewer.is_gm:
        change.locked = list(version.locked_paths or [])
    else:
        current = ctx.sheet
        for path in set(current.data or {}) | set(change.data):
            if _locked_by(ctx, path, change.locked):
                if path in (current.data or {}):
                    change.data[path] = copy.deepcopy(current.data[path])
                else:
                    change.data.pop(path, None)
        for path in set(current.overrides or {}) | set(change.overrides):
            if _locked_by(ctx, path, change.locked):
                if path in (current.overrides or {}):
                    change.overrides[path] = copy.deepcopy(current.overrides[path])
                else:
                    change.overrides.pop(path, None)
        kept = [
            r
            for r in current.entries or []
            if _locked_by(ctx, str(r.get("field")), change.locked)
        ]
        change.entries = [
            r
            for r in change.entries
            if not _locked_by(ctx, str(r.get("field")), change.locked)
        ] + copy.deepcopy(kept)
    hot = hot_columns(ctx.definition, linked=ctx.foundry_linked)
    sheet_keep.keep_hot_entries(change.entries, ctx.sheet.entries or [], hot)
    for path, columns in hot.items():
        if isinstance(change.data.get(path), list):
            change.data[path] = sheet_keep.keep_hot_rows(
                change.data[path], (ctx.sheet.data or {}).get(path), columns
            )
    change.visibility = sheet_keep.narrower_visibility(
        ctx.visibility(change.visibility),
        visible_now,
        sheet_keep.audience_columns(ctx.definition, ctx.fields),
        ctx.roster,
        [
            user_id
            for user_id in ctx.roster.people
            if _plays(ctx.roster, user_id, ctx.entry, ctx.sheet)
        ],
    )
    await _hold_level(db, change)
    resolved, evaluation = await _save(
        db, ctx, change, kind="restore", summary=f"Restored version {version.number}"
    )
    from app.services import sheet_levelup

    await sheet_levelup.drop_milestones_above(db, ctx, evaluation.get("values") or {})
    evaluation = await hp_follows_max(db, ctx, hp_max, resolved, evaluation)
    return await sheet_out(db, ctx, resolved=resolved, evaluation=evaluation)


# ── Making a sheet ───────────────────────────────────────────────────────────


def _no_sheet_for(entry_type: str) -> str:
    label = entry_type.replace("_", " ")
    article = "An" if label[:1].lower() in "aeiou" else "A"
    return f"{article} {label} has no sheet: a person or a creature does."


async def create_sheet(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    user: User,
    body: Mapping[str, Any],
    *,
    source_ref: Mapping[str, Any] | None = None,
    version_kind: str = "creation",
    version_summary: str = "Made the sheet",
) -> dict:
    """Route #4: make the page's sheet — a character's for a player
    character's page, a creature's for an NPC's or a creature's (IS-426).
    An import makes it with its provenance (*source_ref*) and its own kind of
    first version."""
    roster = await load_roster(db, campaign_id)
    viewer = roster.viewer(user.id)
    entry = await _readable_page(db, campaign_id, entry_id, viewer)
    if entry is None:
        raise SheetError("Wayside Table can't find that page.", 404)
    entry_type = getattr(entry.entry_type, "value", entry.entry_type)
    kind = defs.PAGE_KINDS.get(str(entry_type))
    if kind is None:
        raise SheetError(_no_sheet_for(str(entry_type)), 422)
    if not (
        viewer.is_gm or (kind == "character" and roster.plays_page(user.id, entry.id))
    ):
        raise SheetError("Only a GM or the character's player can make its sheet.", 403)
    if await db.scalar(
        select(CharacterSheet.id).where(CharacterSheet.lore_entry_id == entry.id)
    ):
        raise SheetError("This page already has a sheet.", 409)
    campaign = await db.get(Campaign, campaign_id)
    ref = await defs.for_campaign(db, campaign, kind)
    now = utcnow()
    sheet = CharacterSheet(
        id=uuid.uuid4(),
        campaign_id=campaign_id,
        lore_entry_id=entry.id,
        definition_id=ref.id,
        system_id=ref.system_id,
        entity_kind=kind,
        definition_version=ref.version,
        status="active",
        data={},
        entries=[],
        resources={},
        overrides={},
        field_visibility={},
        locked_paths=[],
        rolls_log=[],
        source_ref=dict(source_ref or {}),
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
        is_owner=kind == "character" and roster.plays_page(user.id, entry.id),
        access=Access(role="none"),
        ref=ref,
        cd=await defs.compiled(db, ref),
    )
    ctx.access = access(kind, viewer, is_owner=ctx.is_owner)
    change = Change(ctx)
    if body.get("data"):
        change.set_data(body["data"])
    for i, item in enumerate(body.get("entries") or []):
        await change.add_entry(db, item, f"entries[{i}]")
    change.raise_problems()
    name_spec = ctx.fields.get("name")
    if (
        name_spec is not None
        and name_spec.get("type") == "str"
        and not change.data.get("name")
    ):
        limit = name_spec.get("max_length") or sheet_values.STR_MAX
        change.data["name"] = wiki_audience.table_title(entry)[:limit]
    resolved = await resolve_entries(db, campaign_id, change.entries)
    sheet.data = change.data
    sheet.entries = _refresh_snapshots(change.entries, resolved, now)
    try:
        async with db.begin_nested():
            db.add(sheet)
            await db.flush()
    except IntegrityError:
        raise SheetError("This page already has a sheet.", 409) from None
    await record_version(db, sheet, version_kind, user.id, version_summary, now=now)
    await db.flush()
    state = _state(sheet)
    evaluation = run(ctx, state, resolved)
    await write_projection(db, ctx, state, evaluation)
    return await sheet_out(db, ctx, resolved=resolved, evaluation=evaluation)


# ── The hot half (IS-414) ────────────────────────────────────────────────────


def _clamp(value: float, lo: float | None, hi: float | None) -> float:
    if lo is not None and value < lo:
        value = lo
    if hi is not None and value > hi:
        value = hi
    return sheet_values._normal(value)


async def apply_resources(
    db: AsyncSession, ctx: Ctx, ops: list[Mapping[str, Any]]
) -> dict:
    """Route #7: HP, conditions, slots, tracks — under the row lock the
    caller took (``open_sheet(for_update=True)``); no version, no
    ``expected_version``; ``resources_rev`` bumps; the projection follows."""
    if not ctx.access.can_rest:
        raise SheetError(NOT_YOURS, 403)
    sheet = ctx.sheet
    resolved = await resolve_entries(db, ctx.campaign.id, sheet.entries or [])
    evaluation = run(ctx, _state(sheet), resolved)
    values = evaluation.get("values") or {}
    res = copy.deepcopy(sheet.resources or {})
    lists = {"data": copy.deepcopy(sheet.data or {}), "entries": None}
    problems: list[tuple[str, str]] = []
    for i, op in enumerate(ops):
        where = f"ops[{i}]"
        path = str(op.get("path") or "")
        kind = op.get("op")
        value = op.get("value")
        # A path the GM locked is the GM's at the table too.
        lock = _locked_by(ctx, path, sheet.locked_paths or [])
        if lock:
            raise _refuse_lock(lock)
        if op.get("row") is not None or op.get("column") is not None:
            _row_op(ctx, lists, op, where, problems)
            continue
        if path.startswith("conditions."):
            await _condition(
                db, ctx, res, path[len("conditions.") :], kind, value, where, problems
            )
            continue
        spec = ctx.fields.get(path) or {}
        t = spec.get("type")
        if t not in ("resource", "track"):
            problems.append((f"{where}.path", "is not changed at the table"))
            continue
        if kind == "reset":
            res.pop(path, None)
            continue
        if kind not in ("set", "add") or not sheet_values._number(value):
            problems.append((f"{where}.value", "is a number"))
            continue
        if t == "track":
            size = spec.get("size") or len(spec.get("labels") or []) or None
            raw = res.get(path)
            current = (raw.get("value") if isinstance(raw, Mapping) else raw) or 0
            new = value if kind == "set" else current + value
            res[path] = _clamp(new, 0, size)
            continue
        part = op.get("part") or "current"
        raw = res.get(path)
        raw = (
            dict(raw)
            if isinstance(raw, Mapping)
            else ({"current": raw} if raw is not None else {})
        )
        if part == "temp":
            current = raw.get("temp") or 0
            raw["temp"] = _clamp(value if kind == "set" else current + value, 0, None)
        elif part == "current":
            mx = values.get(f"{path}.max")
            current = raw.get("current")
            if current is None:
                current = mx if mx is not None else 0
            lo = spec.get("min", 0)
            raw["current"] = _clamp(value if kind == "set" else current + value, lo, mx)
        else:
            problems.append((f"{where}.part", "is current or temp"))
            continue
        res[path] = raw
    if problems:
        raise SheetError(
            "Some of that doesn't fit the sheet.", 422, _problems(problems)
        )
    sheet.resources = res
    if lists.get("changed"):
        sheet.data = lists["data"]
        if lists["entries"] is not None:
            sheet.entries = lists["entries"]
    sheet.resources_rev = (sheet.resources_rev or 0) + 1
    await db.flush()
    state = _state(sheet)
    evaluation = run(ctx, state, resolved)
    await write_projection(db, ctx, state, evaluation)
    return hot_out(ctx, evaluation)


def _row_op(ctx: Ctx, lists: dict, op: Mapping[str, Any], where: str, problems) -> None:
    """``{path, row, column, op, value}``: one hot column of one row (Cast,
    the expended toggle, a feature's use). Only a column a rest resets."""
    path = str(op.get("path") or "")
    column = str(op.get("column") or "")
    kind = op.get("op")
    value = op.get("value")
    if column not in hot_columns(ctx.definition, linked=ctx.foundry_linked).get(
        path, set()
    ):
        problems.append((f"{where}.column", "is not changed at the table"))
        return
    spec = ctx.fields.get(path) or {}
    col = row_columns(ctx.definition, spec).get(column) or {}
    key = str(op.get("row"))
    if spec.get("type") == "entries":
        if lists["entries"] is None:
            lists["entries"] = copy.deepcopy(ctx.sheet.entries or [])
        target = next(
            (
                r
                for r in lists["entries"]
                if isinstance(r, dict)
                and r.get("field") == path
                and str(r.get("id")) == key
            ),
            None,
        )
        holder = None if target is None else target.setdefault("fields", {})
    else:
        rows = lists["data"].get(path)
        index = int(key) if key.isdigit() else -1
        if op.get("name") and isinstance(rows, list):
            index = _row_named(rows, str(op["name"]), index)
        holder = (
            rows[index]
            if isinstance(rows, list)
            and 0 <= index < len(rows)
            and isinstance(rows[index], dict)
            else None
        )
    if holder is None:
        problems.append((f"{where}.row", "is not a row of that list"))
        return
    now = holder.get(column, col.get("default"))
    if kind == "reset":
        new = col.get("default")
    elif col.get("type") == "bool":
        if kind != "set" or not isinstance(value, bool):
            problems.append((f"{where}.value", "is true or false"))
            return
        new = value
    elif sheet_values._number(value) and kind in ("set", "add"):
        base = now if sheet_values._number(now) else 0
        new = _clamp(
            value if kind == "set" else base + value, col.get("min"), col.get("max")
        )
    else:
        problems.append((f"{where}.value", "is a number"))
        return
    if new is None:
        holder.pop(column, None)
    else:
        holder[column] = new
    lists["changed"] = True


def _row_named(rows: list, name: str, index: int) -> int:
    """Where the row called *name* is: at *index*, unless the list has moved
    since it was read (#1708)."""
    name = name.strip().casefold()
    called = [i for i, row in enumerate(rows) if sheet_keep.row_name(row) == name]
    if index in called:
        return index
    if len(called) != 1:
        raise SheetError("That list has changed. Reload the page and try again.", 409)
    return called[0]


async def _condition(db, ctx, res, slug, kind, value, where, problems) -> None:
    if not slug or len(slug) > 60 or not all(c.isalnum() or c in "-_" for c in slug):
        problems.append((f"{where}.path", "names a condition"))
        return
    conditions = dict(res.get("conditions") or {})
    if kind == "reset" or (kind == "set" and value is None):
        conditions.pop(slug, None)
    elif kind == "set":
        if not isinstance(value, Mapping):
            problems.append((f"{where}.value", "is {value, ref?}"))
            return
        amount = value.get("value")
        if (
            amount is not None
            and not isinstance(amount, bool)
            and not (sheet_values._number(amount) and 0 <= amount <= 99)
        ):
            problems.append((f"{where}.value.value", "is a number from 0 to 99"))
            return
        cond: dict[str, Any] = {
            "value": sheet_values._normal(amount)
            if sheet_values._number(amount)
            else amount
        }
        ref = value.get("ref")
        if ref is not None:
            live = await visible_record(
                db,
                ctx,
                _as_uuid(ref.get("entry_id") if isinstance(ref, Mapping) else None),
            )
            if live is None:
                problems.append((f"{where}.value.ref", NOT_IN_RULES))
                return
            cond["ref"] = {
                "entry_id": live["entry_id"],
                "pack_id": live["pack_id"],
                "slug": live["slug"],
                "name": live["name"],
            }
        elif isinstance(conditions.get(slug), Mapping) and conditions[slug].get("ref"):
            cond["ref"] = conditions[slug]["ref"]
        if isinstance(value.get("until"), str):
            cond["until"] = value["until"][:100]
        conditions[slug] = cond
    elif kind == "add" and sheet_values._number(value):
        current = conditions.get(slug) or {}
        amount = current.get("value") if isinstance(current, Mapping) else None
        new = (amount if sheet_values._number(amount) else 0) + value
        if new <= 0:
            conditions.pop(slug, None)
        else:
            conditions[slug] = {
                **(current if isinstance(current, Mapping) else {}),
                "value": _clamp(new, 0, 99),
            }
    else:
        problems.append((f"{where}.op", "is set, add or reset"))
        return
    if conditions:
        res["conditions"] = conditions
    else:
        res.pop("conditions", None)


async def resources_rev(
    db: AsyncSession, campaign_id: uuid.UUID, sheet_id: uuid.UUID
) -> int | None:
    """The sheet's ``resources_rev``, and nothing else of it."""
    return await db.scalar(
        select(CharacterSheet.resources_rev).where(
            CharacterSheet.id == sheet_id, CharacterSheet.campaign_id == campaign_id
        )
    )


async def read_resources(db: AsyncSession, ctx: Ctx) -> dict:
    resolved = await resolve_entries(db, ctx.campaign.id, ctx.sheet.entries or [])
    return hot_out(ctx, run(ctx, _state(ctx.sheet), resolved))


# ── Export and the picker ────────────────────────────────────────────────────


async def export(db: AsyncSession, ctx: Ctx) -> dict[str, Any]:
    """Route #11: Wayside Table JSON, as this reader may read the sheet."""
    state = _state(ctx.sheet)
    part = filter_for(
        ctx.reader(),
        data=state["data"],
        entries=state["entries"],
        resources=state["resources"],
        overrides=state["overrides"],
    )
    out = {
        "format": "questboard-sheet",
        "format_version": 1,
        "system": ctx.ref.system_key,
        "entity_kind": ctx.sheet.entity_kind,
        "definition_version": ctx.sheet.definition_version,
        "name": (
            wiki_audience.title_for(ctx.entry, ctx.viewer)
            if ctx.entry is not None
            else str((ctx.sheet.data or {}).get("name") or "")
        ),
        "data": part["data"],
        "entries": part["entries"],
        "resources": part["resources"],
        "overrides": part["overrides"],
        "exported_at": utcnow().isoformat(),
    }
    if ctx.access.can_edit:
        out["rolls_log"] = list(ctx.sheet.rolls_log or [])
    return out


def _trait_in(keys: set[str], *, absent: bool = False):
    """SQL: the entry has a trait whose trimmed, lower-cased text is in *keys*
    (the same match :func:`sheet_levelup._other_class_why` makes)."""
    # A name of its own: two of these in one query must not share a parameter.
    name = f"keys_{uuid.uuid4().hex[:8]}"
    return text(
        ("NOT " if absent else "") + "EXISTS (SELECT 1 FROM jsonb_array_elements_text("
        "reference_entries.traits) AS t(v) WHERE lower(btrim(t.v)) IN :" + name + ")"
    ).bindparams(bindparam(name, sorted(keys), expanding=True))


def _picker_narrowing(categories, ancestry, ancestry_rule, class_rule) -> list:
    """The picker's narrowing as SQL conditions (D291), so it is part of the
    search and never a filter on one capped page of it: a thousand feats of
    other ancestries cannot crowd this character's out."""
    cat = ReferenceEntry.fields["category"].astext
    feat = []
    if categories:
        feat.append(or_(cat.is_(None), cat.in_(list(categories))))
    for owned, rule in (("ancestry", ancestry_rule), ("class", class_rule)):
        if rule and rule.get("own") and rule.get("all"):
            feat.append(
                or_(
                    cat.is_distinct_from(owned),
                    _trait_in(set(rule["own"])),
                    _trait_in(set(rule["all"]), absent=True),
                )
            )
    out = []
    if feat:
        out.append(or_(ReferenceEntry.kind != "feat", and_(*feat)))
    if ancestry:
        mine = {
            k
            for k in (
                str(ancestry.get("slug") or "").strip().lower(),
                str(ancestry.get("name") or "").strip().lower(),
            )
            if k
        }
        owner = func.lower(func.btrim(ReferenceEntry.fields["ancestry"].astext))
        out.append(
            or_(
                ReferenceEntry.kind != "heritage",
                owner.is_(None),
                owner == "",
                owner.in_(mine),
            )
        )
    return out


async def picker(
    db: AsyncSession,
    ctx: Ctx,
    *,
    q: str | None,
    kind: str | None,
    field: str | None,
    level_max: float | None,
    limit: int,
    category: str | None = None,
    ancestry_id: Any = None,
    class_id: Any = None,
    categories: list[str] | None = None,
    owner_rules: dict | None = None,
    offset: int = 0,
    extra: list | None = None,
    selection: Any = None,
    widen: bool = False,
    level_min: float | None = None,
    browse: bool = False,
    f_params: Mapping[str, str] | None = None,
    sort: str | None = None,
    show_all: bool = False,
    step_category: Any = None,
    step_level: int | None = None,
    sheet_state: dict | None = None,
) -> dict[str, Any]:
    """Route #12: rules records this sheet can take, from the campaign's
    system and the packs this campaign may use.

    *category*, *ancestry_id* and *class_id* narrow it to what belongs to this
    character (D291): feats on their category and the ancestry or class they
    are a trait of, heritages on their ancestry. An id that names no record
    (a class typed by hand, D250) narrows nothing.

    With *widen* (an ``f_*`` or ``all=1``, #1243) that narrowing is skipped and
    the request's *selection* applies instead. With *browse* the answer also
    carries ``fits``, ``fits_label``, ``filters`` and ``total`` (D314)."""
    from app.reference import search_service
    from app.services import sheet_levelup

    _editor(ctx)
    lists = {p: s for p, s in ctx.fields.items() if s.get("type") == "entries"}
    # A choice that names content (PF2e's ancestry, class, background: an
    # ``enum`` with ``from``) takes that one kind (lane 11 PR 15).
    named = {
        p: {"kinds": [s["from"]]}
        for p, s in ctx.fields.items()
        if s.get("type") in ("enum", "tags") and isinstance(s.get("from"), str)
    }
    if field is not None:
        spec = lists.get(field) or named.get(field)
        if spec is None:
            raise SheetError(
                "This sheet has no such list.",
                422,
                [
                    {
                        "path": "field",
                        "message": "is not a list of entries on this sheet",
                    }
                ],
            )
        accepts = sorted(spec.get("kinds") or [])
    else:
        accepts = sorted({k for s in lists.values() for k in s.get("kinds") or []})
    if kind == "condition" and field is None:
        # A condition goes on the hot half (route #7's conditions.<slug>),
        # not into a list: any sheet takes one.
        accepts = ["condition"]
    elif (
        kind is not None
        and accepts
        and kind not in accepts
        and not (field is None and any(kind in n["kinds"] for n in named.values()))
    ):
        raise SheetError(
            "This sheet doesn't take that.",
            422,
            [{"path": "kind", "message": f"is one of: {', '.join(accepts)}"}],
        )
    system_key = await system_key_of(db, ctx)
    one_kind = kind or (accepts[0] if len(accepts) == 1 else None)
    if f_params is not None:
        # The browse request (#1243): the route's f_* and all=1.
        browse = True
        widen = bool(f_params) or show_all
        selection, level_min, hi = parse_browse(system_key, one_kind, f_params, sort)
        if hi is not None:
            level_max = hi
    ancestry = (
        await visible_record(db, ctx, _as_uuid(ancestry_id)) if ancestry_id else None
    )
    cls = await visible_record(db, ctx, _as_uuid(class_id)) if class_id else None
    ancestry_rule = (
        await sheet_levelup.class_rule(db, ctx, ancestry, "ancestry")
        if ancestry
        else None
    )
    class_rule = await sheet_levelup.class_rule(db, ctx, cls) if cls else None
    if owner_rules is not None:
        ancestry_rule = owner_rules.get("ancestry")
        class_rule = owner_rules.get("class")
    if widen:
        narrow, extra = [], []
    else:
        narrow = _picker_narrowing(
            categories or ([category] if category else None),
            ancestry,
            ancestry_rule,
            class_rule,
        )
    found = await search_service.search(
        db,
        system_key=system_key,
        q=q,
        kind=one_kind,
        level_min=level_min,
        level_max=level_max,
        campaign_id=ctx.campaign.id,
        user=ctx.user,
        limit=limit if one_kind or not accepts else search_service.MAX_LIMIT,
        extra=[*narrow, *(extra or [])],
        offset=offset,
        selection=selection,
        uncapped_offset=browse,
    )
    if accepts and kind is not None and kind not in accepts:
        accepts = [kind]
    if accepts:
        found = [r for r in found if r["kind"] in accepts]
    found = found[:limit]
    fields = {}
    if found:
        fields = dict(
            (
                await db.execute(
                    select(ReferenceEntry.id, ReferenceEntry.fields).where(
                        ReferenceEntry.id.in_([r["id"] for r in found])
                    )
                )
            ).all()
        )
    extras: dict[str, Any] = {}
    if browse:
        extras = await _browse_extras(
            db,
            ctx,
            system_key=system_key,
            kind=one_kind,
            q=q,
            selection=selection,
            level_min=level_min,
            level_max=level_max,
            extra=[*narrow, *(extra or [])],
            category=step_category if step_category is not None else category,
            field_spec=(lists.get(field) or named.get(field)) if field else None,
            level=step_level,
            cls=cls,
            ancestry=ancestry,
        )
    return {
        **extras,
        "accepts": accepts,
        "results": [
            {
                "entry_id": r["id"],
                "pack_id": r["source"]["pack_id"],
                "name": r["name"],
                "kind": r["kind"],
                "level": r["level"],
                "traits": r["traits"],
                "summary": r["summary"],
                "fields": fields.get(r["id"]) or {},
                "source": {
                    "pack_name": r["source"]["pack_name"],
                    "licence": r["source"]["licence"],
                },
            }
            for r in found
        ],
    }


async def system_key_of(db: AsyncSession, ctx: Ctx) -> str:
    """The key of the campaign's game system (else the sheet definition's)."""
    system_key = ctx.ref.system_key
    if ctx.campaign.game_system_id is not None:
        system_key = (
            await db.scalar(
                select(GameSystem.key).where(
                    GameSystem.id == ctx.campaign.game_system_id
                )
            )
        ) or system_key
    return system_key


def parse_browse(
    system_key: str, kind: str | None, f_params: Mapping[str, str], sort: str | None
) -> tuple[Any, float | None, float | None]:
    """``(selection, level_min, level_max)`` from a request's ``f_*`` (without
    the prefix) and ``sort``; ``f_level`` is the generic level range. A bad
    one is a 400 with the sentence stage 3 uses."""
    from app.reference import browse_defs

    rest, level_text = browse_defs.split_level(f_params)
    try:
        selection = browse_defs.parse_selection(system_key, kind, rest, sort)
        lo, hi = browse_defs.parse_level(level_text)
    except browse_defs.BrowseError as exc:
        raise SheetError(str(exc), 400) from None
    return selection, lo, hi


async def _browse_extras(
    db: AsyncSession,
    ctx: Ctx,
    *,
    system_key: str,
    kind: str | None,
    q: str | None,
    selection: Any,
    level_min: float | None,
    level_max: float | None,
    extra: list,
    category: Any,
    field_spec: Mapping[str, Any] | None,
    level: int | None,
    cls: Any = None,
    ancestry: Any = None,
) -> dict[str, Any]:
    """``fits``, ``fits_label``, ``filters`` and ``total`` of the sheet's
    pickers (#1243, D314)."""
    from app.reference import browse_defs, facet_service, search_service

    facts = await fit_facts(
        db,
        ctx,
        category=category,
        field_spec=field_spec,
        level=level,
        cls=cls,
        ancestry=ancestry,
    )
    fits = browse_defs.fits_for(system_key, kind, facts)
    label = str((ctx.sheet.data or {}).get("name") or "").strip() or None
    out: dict[str, Any] = {
        "fits": fits,
        "fits_label": label,
        "filters": [],
        "sorts": [],
        "total": 0,
    }
    if not kind:
        return out
    # The counts follow the same scope as the list: the narrowing in force
    # (none when widened) is applied to the total, the selection to both.
    out["total"] = await search_service.count(
        db,
        system_key=system_key,
        q=q,
        kind=kind,
        level_min=level_min,
        level_max=level_max,
        campaign_id=ctx.campaign.id,
        user=ctx.user,
        extra=extra,
        selection=selection,
    )
    body = await facet_service.filters_response(
        db,
        system_key=system_key,
        kind=kind,
        selection=selection or browse_defs.Selection(kind=kind),
        q=q,
        level_min=level_min,
        level_max=level_max,
        campaign_id=ctx.campaign.id,
        user=ctx.user,
    )
    out["filters"], out["sorts"] = body["filters"], body["sorts"]
    return out


async def fit_facts(
    db: AsyncSession,
    ctx: Ctx,
    *,
    category: Any = None,
    field_spec: Mapping[str, Any] | None = None,
    level: int | None = None,
    cls: Any = None,
    ancestry: Any = None,
) -> dict[str, Any]:
    """The facts a browse definition's ``fits`` rules read
    (``browse_defs.FACTS``). A fact the sheet cannot give is absent."""
    import re

    from app.services import sheet_levelup

    resolved = await resolve_entries(db, ctx.campaign.id, ctx.sheet.entries or [])
    values = run(ctx, _state(ctx.sheet), resolved).get("values") or {}
    data = ctx.sheet.data or {}

    def have(path: str) -> Any:
        return values.get(path, data.get(path))

    facts: dict[str, Any] = {}
    character_level = sheet_levelup.current_level(ctx, values)
    facts["character.level"] = character_level
    facts["step.level"] = level if level is not None else character_level
    cats = category if isinstance(category, (list, tuple)) else [category]
    cats = [c for c in cats if isinstance(c, str) and c.strip()]
    if not cats and field_spec and isinstance(field_spec.get("category"), str):
        cats = [field_spec["category"]]
    if cats:
        facts["step.category"] = cats
    if cls is None:
        cls = await sheet_levelup.class_record(db, ctx, resolved)
    if ancestry is None:
        ancestry = await sheet_levelup.class_record(db, ctx, resolved, "ancestry")
    cls_name = str((cls or {}).get("name") or "").strip().lower()
    ancestry_name = str((ancestry or {}).get("name") or "").strip().lower()
    if cls_name:
        facts["character.class"] = cls_name
    if ancestry_name:
        facts["character.ancestry"] = ancestry_name
    owner = {"class": cls_name, "ancestry": ancestry_name}.get(cats[0] if cats else "")
    if owner:
        facts["step.owner"] = owner
    tradition = have("spellcasting.tradition")
    if isinstance(tradition, str) and tradition.strip():
        facts["character.tradition"] = tradition.strip().lower()
        ranks = [
            int(m.group(1))
            for path, v in values.items()
            if (m := re.fullmatch(r"slots\.(\d+)\.count", path))
            and isinstance(v, (int, float))
            and v > 0
        ]
        if ranks:
            facts["character.highest_rank"] = max(ranks)
        elif isinstance(values.get("spellcasting.cantrip_rank"), (int, float)):
            facts["character.highest_rank"] = int(values["spellcasting.cantrip_rank"])
    slots = [
        int(m.group(1))
        for path, v in values.items()
        if (m := re.fullmatch(r"spell_slots\.(\d+)\.max", path))
        and isinstance(v, (int, float))
        and v > 0
    ]
    if isinstance(values.get("pact_slot_level"), (int, float)):
        slots.append(int(values["pact_slot_level"]))
    if slots:
        facts["character.highest_slot"] = max(slots)
    coin = {"pp": 10, "gp": 1, "sp": 0.1, "cp": 0.01}
    if any(f"wealth.{k}" in ctx.fields for k in coin):
        total = 0.0
        for k, rate in coin.items():
            n = have(f"wealth.{k}")
            if isinstance(n, (int, float)) and not isinstance(n, bool):
                total += n * rate
        # No gold recorded is not "can afford nothing": a new character's
        # wealth starts at 0 until someone fills it in, and capping the list at
        # 0 gp offered only free items (#1243 render check). Leave it out.
        if total > 0:
            facts["character.gold"] = round(total, 2)
    return facts


# ── Today's stat blocks (D205, lane 11 PR 7) ─────────────────────────────────
#
# A page's old stat envelope becomes a creature sheet (the data migration
# ``11b2c3d4e5f6`` does it once; :func:`rebuild_projections` does it for any
# envelope that arrives later, from a campaign import). Its projection is
# rebuilt lazily (:func:`refresh_projections`, on read), by the CLI
# (``python -m app.sheets.rebuild_projections``) and once at worker start.
# A converted envelope reaches a draft approval through :func:`write_legacy_stats`
# (an approved stat-block draft), which writes it into the sheet.


async def _system_ctx(
    db: AsyncSession,
    entry: LoreEntry,
    sheet: CharacterSheet,
    *,
    campaign: Campaign | None = None,
    ref: defs.DefinitionRef | None = None,
) -> Ctx:
    """A context with no reader, for the projection alone (nobody reads
    through it: every reader of the projection is filtered later)."""
    ref = ref or await defs.get_ref(db, sheet.definition_id)
    ctx = Ctx(
        sheet=sheet,
        entry=entry,
        campaign=campaign or await db.get(Campaign, sheet.campaign_id),
        roster=None,  # type: ignore[arg-type]
        viewer=None,  # type: ignore[arg-type]
        user=None,  # type: ignore[arg-type]
        is_owner=False,
        access=Access(role="none"),
        ref=ref,
        cd=await defs.compiled(db, ref),
    )
    return await with_ext(db, ctx)


async def rebuild_projection(
    db: AsyncSession, entry: LoreEntry, sheet: CharacterSheet
) -> dict[str, Any]:
    """Evaluate *sheet* and write its page's projection."""
    ctx = await _system_ctx(db, entry, sheet)
    resolved = await resolve_entries(db, sheet.campaign_id, sheet.entries or [])
    state = _state(sheet)
    return await write_projection(db, ctx, state, run(ctx, state, resolved))


def _page_kind(entry: LoreEntry) -> str | None:
    entry_type = getattr(entry.entry_type, "value", entry.entry_type)
    return defs.PAGE_KINDS.get(str(entry_type))


def _stale(stats: Any, sheet_id: uuid.UUID) -> bool:
    return not sheet_projection.is_projection(stats) or stats.get("sheet_id") != str(
        sheet_id
    )


async def _one_page(db: AsyncSession, entry: LoreEntry, work: Awaitable[Any]) -> bool:
    """*work* on one page, in a savepoint: a page that can't be worked out is
    logged and left as it is stored, and the others go on (#1710)."""
    page_id = entry.id
    try:
        async with db.begin_nested():
            return await work is not None
    except Exception:  # noqa: BLE001 - one page's data, whatever is in it
        logger.exception("Stat block of page %s could not be rebuilt", page_id)
        # What the savepoint took back is read again now: ``stats`` is written
        # past the session, and an expired one can't be read lazily later.
        undone = {"stats", *sa_inspect(entry).expired_attributes}
        await db.refresh(entry, sorted(undone))
        return False


async def refresh_projections(db: AsyncSession, entries: list) -> int:
    """Lazy rebuild on read: a page with a sheet whose ``stats`` is not that
    sheet's projection (a converted block still holding its old envelope)
    gets it rebuilt now, before anyone reads it — and a creature page still
    holding an old envelope with no sheet at all (one a campaign import
    brought after the upgrade) is converted first (D205). One query when
    there is nothing to do. Returns how many pages it changed."""
    candidates = {
        e.id: e
        for e in entries
        if _page_kind(e) is not None
        and not sheet_projection.is_projection(getattr(e, "stats", None))
    }
    if not candidates:
        return 0
    sheets = (
        await db.scalars(
            select(CharacterSheet).where(
                CharacterSheet.lore_entry_id.in_(list(candidates))
            )
        )
    ).all()
    changed = 0
    for sheet in sheets:
        if sheet.status == "active":
            entry = candidates[sheet.lore_entry_id]
            changed += await _one_page(db, entry, rebuild_projection(db, entry, sheet))
    have = {s.lore_entry_id for s in sheets}
    for page_id, entry in candidates.items():
        if page_id not in have and legacy.is_envelope(entry.stats):
            changed += await _one_page(db, entry, convert_legacy_page(db, entry))
    return changed


def legacy_data(
    cd: CompiledDefinition,
    values: Mapping[str, Any],
    labels: Mapping[str, str] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """``(data, unmapped)``: legacy *values* for a sheet under *cd* —
    through its ``legacy_map``, else (the generic creature) as rows of its
    ``attributes``, else nothing mapped at all."""
    fields = fields_of(cd)
    legacy_map = cd.definition.get("legacy_map") or {}
    if legacy_map:
        return legacy.convert(fields, legacy_map, values)
    if (fields.get("attributes") or {}).get("type") == "rows":
        return legacy.generic_data(values, labels), {}
    return {}, dict(values or {})


def _named(ctx: Ctx, data: dict[str, Any]) -> dict[str, Any]:
    spec = ctx.fields.get("name")
    if spec is not None and spec.get("type") == "str" and not data.get("name"):
        limit = spec.get("max_length") or sheet_values.STR_MAX
        data = {"name": wiki_audience.table_title(ctx.entry)[:limit], **data}
    return data


async def make_sheet(
    db: AsyncSession,
    entry: LoreEntry,
    ref: defs.DefinitionRef,
    *,
    data: Mapping[str, Any],
    field_visibility: Mapping[str, Any],
    source_ref: Mapping[str, Any] | None = None,
    author_id: uuid.UUID | None = None,
    kind: str = "creation",
    summary: str = "Made the sheet",
) -> CharacterSheet:
    """A creature sheet for *entry* made by the server (a conversion, the old
    editor, an approved draft): stored, versioned, projected."""
    now = utcnow()
    sheet = CharacterSheet(
        id=uuid.uuid4(),
        campaign_id=entry.campaign_id,
        lore_entry_id=entry.id,
        definition_id=ref.id,
        system_id=ref.system_id,
        entity_kind="creature",
        definition_version=ref.version,
        status="active",
        data={},
        entries=[],
        resources={},
        overrides={},
        field_visibility=dict(field_visibility),
        locked_paths=[],
        rolls_log=[],
        source_ref=dict(source_ref or {}),
        version=1,
        resources_rev=0,
        created_by=author_id,
        updated_by=author_id,
        created_at=now,
        updated_at=now,
    )
    ctx = await _system_ctx(db, entry, sheet, ref=ref)
    sheet.data = _named(ctx, dict(data))
    try:
        async with db.begin_nested():
            db.add(sheet)
            await db.flush()
    except IntegrityError:
        raise SheetError("This page already has a sheet.", 409) from None
    await record_version(db, sheet, kind, author_id, summary, now=now)
    await db.flush()
    state = _state(sheet)
    await write_projection(db, ctx, state, run(ctx, state, Resolved({}, {}, {})))
    return sheet


async def convert_legacy_page(
    db: AsyncSession, entry: LoreEntry
) -> CharacterSheet | None:
    """D205 at run time, as ``11b2c3d4e5f6`` does it: *entry*'s old envelope
    becomes a creature sheet under the definition of the system the block
    was written for (else the generic creature), keeping who could see it;
    the envelope is kept in ``source_ref.legacy``, and anything that did not
    fit in ``source_ref.legacy_unmapped``. None if it isn't one to convert."""
    from app.models.game_system_schema import GameSystemSchema

    stats = entry.stats
    if _page_kind(entry) != "creature" or not legacy.is_envelope(stats):
        return None
    if await db.scalar(
        select(CharacterSheet.id).where(CharacterSheet.lore_entry_id == entry.id)
    ):
        return None
    system_id = None
    if stats.get("system"):
        system_id = await db.scalar(
            select(GameSystem.id).where(GameSystem.key == str(stats["system"]))
        )
    ref = await defs.active_definition(db, system_id, "creature")
    cd = await defs.compiled(db, ref)
    labels = {}
    if system_id is not None:
        labels = legacy.schema_labels(
            await db.scalar(
                select(GameSystemSchema.definition)
                .where(GameSystemSchema.system_id == system_id)
                .order_by(GameSystemSchema.version.desc())
                .limit(1)
            )
        )
    data, unmapped = legacy_data(cd, stats.get("values") or {}, labels)
    source_ref: dict[str, Any] = {"legacy": dict(stats)}
    if unmapped:
        source_ref["legacy_unmapped"] = unmapped
    return await make_sheet(
        db,
        entry,
        ref,
        data=data,
        field_visibility=legacy.field_visibility(
            stats.get("visibility"), cd.definition, fields_of(cd)
        ),
        source_ref=source_ref,
        kind="conversion",
        summary="Made from the page's stat block",
    )


async def rebuild_projections(
    db: AsyncSession,
    *,
    campaign_id: uuid.UUID | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """The CLI's and the worker's pass (idempotent; two queries when there is
    nothing to do): every creature page still holding an old envelope and no
    sheet is converted (an envelope that arrived after the migration — a
    campaign import), then every page whose ``stats`` is not its sheet's
    projection has it rebuilt. ``dry_run`` only counts. Flushes; the caller
    commits."""
    from sqlalchemy import or_

    kinds = [t for t, k in defs.PAGE_KINDS.items() if k == "creature"]
    has_sheet = select(CharacterSheet.id).where(
        CharacterSheet.lore_entry_id == LoreEntry.id
    )
    q = select(LoreEntry).where(
        LoreEntry.stats.is_not(None),
        LoreEntry.entry_type.in_(kinds),
        LoreEntry.stats.has_key("schema_version"),
        ~has_sheet.exists(),
    )
    if campaign_id is not None:
        q = q.where(LoreEntry.campaign_id == campaign_id)
    to_convert = [e for e in (await db.scalars(q)).all() if legacy.is_envelope(e.stats)]

    stale = (
        select(LoreEntry, CharacterSheet)
        .join(CharacterSheet, CharacterSheet.lore_entry_id == LoreEntry.id)
        .where(
            CharacterSheet.status == "active",
            or_(
                LoreEntry.stats.is_(None),
                LoreEntry.stats["kind"].astext.is_distinct_from("sheet"),
                LoreEntry.stats["sheet_id"].astext.is_distinct_from(
                    sa_cast(CharacterSheet.id, Text)
                ),
            ),
        )
    )
    if campaign_id is not None:
        stale = stale.where(LoreEntry.campaign_id == campaign_id)
    to_rebuild = (await db.execute(stale)).all()

    converted = rebuilt = 0
    if not dry_run:
        for entry in to_convert:
            converted += await _one_page(db, entry, convert_legacy_page(db, entry))
        for entry, sheet in to_rebuild:
            rebuilt += await _one_page(db, entry, rebuild_projection(db, entry, sheet))
    return {
        "to_convert": len(to_convert),
        "to_rebuild": len(to_rebuild),
        "converted": converted,
        "rebuilt": rebuilt,
        "pages": sorted(
            {str(e.id) for e in to_convert} | {str(e.id) for e, _s in to_rebuild}
        ),
    }


async def write_legacy_stats(
    db: AsyncSession,
    campaign: Campaign,
    entry: LoreEntry,
    user: User,
    envelope: Mapping[str, Any],
) -> None:
    """The compat shim for a draft staged in the old keys: its ``stats`` —
    ``{values, visibility}`` in the legacy keys, already checked by
    ``game_system_service.validate_entry_stats`` — written into the page's
    creature sheet (made if there is none), not the raw envelope. The
    envelope is the whole block, so a legacy key it leaves out is
    cleared; the sheet's other fields are left alone. Its one visibility
    covers the whole block only when it changes."""
    sheet = await _sheet(db, CharacterSheet.lore_entry_id == entry.id, for_update=True)
    values = dict(envelope.get("values") or {})
    visibility = envelope.get("visibility") or "gm"
    if sheet is None:
        ref = await defs.for_campaign(db, campaign, "creature")
        cd = await defs.compiled(db, ref)
        data, unmapped = legacy_data(cd, values)
        if unmapped:
            raise SheetError(
                "Some of that doesn't fit the stat block.",
                422,
                [{"path": k, "message": "doesn't fit"} for k in unmapped],
            )
        await make_sheet(
            db,
            entry,
            ref,
            data=data,
            field_visibility=legacy.field_visibility(
                visibility, cd.definition, fields_of(cd)
            ),
            author_id=user.id,
            summary="Made from the stat block",
        )
        return
    roster = await load_roster(db, campaign.id)
    ctx = await _ctx(db, campaign, entry, sheet, roster, user)
    _editor(ctx)
    legacy_map = ctx.definition.get("legacy_map") or {}
    if not legacy_map:
        raise SheetError("This stat block is edited on its sheet.", 409)
    wanted: dict[str, Any] = {}
    problems: list[tuple[str, str]] = []
    for key in values:
        if key not in legacy_map:
            problems.append((key, "is not a field of this stat block"))
    for key, path in legacy_map.items():
        raw = values.get(key)
        if raw is None or raw == "" or raw == []:
            if path in (sheet.data or {}):
                wanted[path] = None
            continue
        spec = legacy.spec_for(ctx.fields, path)
        fits, clean = legacy.coerce(spec, raw) if spec else (False, None)
        if not fits:
            problems.append((key, "doesn't fit"))
            continue
        wanted[path] = clean
    if problems:
        raise SheetError(
            "Some of that doesn't fit the stat block.", 422, _problems(problems)
        )
    change = Change(ctx)
    change.set_data(wanted)
    if visibility != legacy.visibility_of(sheet.field_visibility):
        change.visibility = legacy.field_visibility(
            visibility, ctx.definition, ctx.fields
        )
        change.changed = True
        change.summary.append("who sees it")
    change.raise_problems()
    if change.changed:
        await _save(
            db,
            ctx,
            change,
            kind="save",
            summary="; ".join(change.summary) or "Stat block",
        )


def _whole_paths(problems: list, values: Mapping[str, Any]) -> list[str]:
    """The *values* that have a problem: one may be about a part of a value."""
    bad = [str(path) for path, _message in problems]
    return [
        v
        for v in values
        if any(p == v or p.startswith((f"{v}.", f"{v}[")) for p in bad)
    ]


async def write_draft_values(
    db: AsyncSession,
    campaign: Campaign,
    entry: LoreEntry,
    user: User,
    values: Mapping[str, Any],
    *,
    visibility: str = "gm",
    left_out: list[str] | None = None,
) -> CharacterSheet | None:
    """An approved stat-block draft (route #20, ``generate_statblock``,
    ``convert_stats``): its values, by definition path, written into the
    page's creature sheet — made under the campaign's creature definition,
    with the draft's visibility, if there is none; else saved over the
    fields the draft fills (the sheet's audiences stay as they are). Raises
    :class:`SheetError` (422 with ``errors``) if they no longer fit; or, given
    a *left_out* list, writes the ones that do and adds the other paths to
    it (None when no sheet was there and nothing fits)."""
    sheet = await _sheet(db, CharacterSheet.lore_entry_id == entry.id, for_update=True)
    if sheet is None:
        ref = await defs.for_campaign(db, campaign, "creature")
        cd = await defs.compiled(db, ref)
        fields = fields_of(cd)
        data: dict[str, Any] = {}
        problems: list[tuple[str, str]] = []
        for path, value in (values or {}).items():
            spec = legacy.spec_for(fields, path)
            if spec is None:
                problems.append((path, "is not a field of this sheet"))
                continue
            if value is None:
                continue
            clean, found = sheet_values.check(spec, value, path, scales=cd.scales)
            problems.extend(found)
            if not found:
                data[path] = clean
        if problems and left_out is None:
            raise SheetError(
                "Some of that doesn't fit the sheet.", 422, _problems(problems)
            )
        if problems:
            left_out.extend(_whole_paths(problems, values))
            if not data:
                return None
        return await make_sheet(
            db,
            entry,
            ref,
            data=data,
            field_visibility=legacy.field_visibility(visibility, cd.definition, fields),
            author_id=user.id,
            summary="Made from a drafted stat block",
        )
    roster = await load_roster(db, campaign.id)
    ctx = await _ctx(db, campaign, entry, sheet, roster, user)
    _editor(ctx)
    change = Change(ctx)
    change.set_data({k: v for k, v in (values or {}).items() if v is not None})
    if left_out is not None:
        left_out.extend(_whole_paths(change.problems, values))
        change.problems.clear()
    change.raise_problems()
    if change.changed:
        await _save(db, ctx, change, kind="save", summary="Drafted stat block")
    return sheet


# ── Sheets a reader may add to (route #13, IS-433) ───────────────────────────


def lists_taking(cd: CompiledDefinition, kind: str | None) -> list[dict[str, str]]:
    """The ``entries`` lists of a definition that take a record of *kind*
    (any list, when *kind* is None), in the definition's order — the same
    rule :func:`add_entry` uses to choose one when none is named."""
    return [
        {"path": path, "label": str(spec.get("label") or path)}
        for path, spec in fields_of(cd).items()
        if spec.get("type") == "entries"
        and (kind is None or not spec.get("kinds") or kind in spec["kinds"])
    ]


async def editable_sheets(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    user: User,
    *,
    kind: str | None = None,
) -> list[dict[str, Any]]:
    """Route #13: the finished sheets in this campaign that *user* may edit
    and that have a list taking a record of *kind* — the "Add to a sheet ▾"
    menu on a rules result (IS-433). Characters first, then blocks, each by
    the page's title. A page the reader can't see is never listed, and a
    member with nothing to edit gets ``[]`` (the row's "no menu" state)."""
    roster = await load_roster(db, campaign_id)
    viewer = roster.viewer(user.id)
    if not viewer.is_member:
        return []
    rows = (
        await db.execute(
            select(
                CharacterSheet.id,
                CharacterSheet.lore_entry_id,
                CharacterSheet.entity_kind,
                CharacterSheet.definition_id,
                # What ``wiki_audience.title_for`` reads (#877).
                LoreEntry.title,
                LoreEntry.player_title,
                LoreEntry.identified_at,
            )
            .join(LoreEntry, LoreEntry.id == CharacterSheet.lore_entry_id)
            .where(
                CharacterSheet.campaign_id == campaign_id,
                CharacterSheet.status == "active",
                LoreEntry.deleted_at.is_(None),
                wiki_audience.sql_page_visible(viewer),
            )
        )
    ).all()
    compiled: dict[uuid.UUID, CompiledDefinition | None] = {}
    out: list[dict[str, Any]] = []
    for row in rows:
        is_owner = row.entity_kind == "character" and roster.plays_page(
            user.id, row.lore_entry_id
        )
        if not access(row.entity_kind, viewer, is_owner=is_owner).can_edit:
            continue
        if row.definition_id not in compiled:
            ref = await defs.get_ref(db, row.definition_id)
            compiled[row.definition_id] = (
                await defs.compiled(db, ref) if ref is not None else None
            )
        cd = compiled[row.definition_id]
        lists = lists_taking(cd, kind) if cd is not None else []
        if not lists:
            continue
        out.append(
            {
                "sheet_id": row.id,
                "lore_entry_id": row.lore_entry_id,
                "title": wiki_audience.title_for(row, viewer),
                "entity_kind": row.entity_kind,
                "mine": is_owner,
                "fields": lists,
            }
        )
    out.sort(
        key=lambda s: (
            s["entity_kind"] != "character",
            not s["mine"],
            s["title"].casefold(),
        )
    )
    return out


async def sheet_ids_for_pages(
    db: AsyncSession, entry_ids: list[uuid.UUID]
) -> dict[uuid.UUID, uuid.UUID]:
    """``{page id: sheet id}`` for the pages among *entry_ids* that have a
    finished sheet — the ``sheet_id`` on Members & characters (CAMP-8)."""
    ids = [i for i in entry_ids if i is not None]
    if not ids:
        return {}
    rows = await db.execute(
        select(CharacterSheet.lore_entry_id, CharacterSheet.id).where(
            CharacterSheet.lore_entry_id.in_(ids),
            CharacterSheet.status == "active",
        )
    )
    return {row.lore_entry_id: row.id for row in rows}


# ── The page's summary of its sheet (LoreEntryResponse.sheet) ────────────────


async def page_sheets(
    db: AsyncSession, entry_ids: list[uuid.UUID]
) -> dict[uuid.UUID, dict[str, Any]]:
    """``{page id: {id, entity_kind, system_key, system_short_name, status}}``
    for the pages that have a sheet, in one query. Decide by ``system_key``;
    the short name is for showing (it is "PF2e", not "Pathfinder 2e")."""
    if not entry_ids:
        return {}
    rows = await db.execute(
        select(
            CharacterSheet.lore_entry_id,
            CharacterSheet.id,
            CharacterSheet.entity_kind,
            CharacterSheet.status,
            GameSystem.key,
            GameSystem.short_name,
        )
        .join(GameSystem, GameSystem.id == CharacterSheet.system_id)
        .where(CharacterSheet.lore_entry_id.in_(entry_ids))
    )
    return {
        row.lore_entry_id: {
            "id": row.id,
            "entity_kind": row.entity_kind,
            "system_key": row.key,
            "system_short_name": row.short_name,
            "status": row.status,
        }
        for row in rows
    }


def page_sheet_out(
    found: Mapping[str, Any] | None, entry_id: uuid.UUID, viewer: Viewer, roster: Roster
) -> dict[str, Any] | None:
    """``LoreEntryResponse.sheet`` for one reader (the page is theirs to see)."""
    if found is None:
        return None
    is_owner = found["entity_kind"] == "character" and roster.plays_page(
        viewer.user_id, entry_id
    )
    return {
        **found,
        "can_edit": access(found["entity_kind"], viewer, is_owner=is_owner).can_edit,
    }


__all__ = [
    "Access",
    "Ctx",
    "SheetChanged",
    "SheetError",
    "access",
    "add_entry",
    "convert_legacy_page",
    "legacy_data",
    "make_sheet",
    "apply_resources",
    "create_sheet",
    "editable_sheets",
    "export",
    "filter_for",
    "list_versions",
    "lists_taking",
    "open_page_sheet",
    "open_sheet",
    "page_sheet_out",
    "page_sheets",
    "patch_sheet",
    "picker",
    "projection",
    "read_resources",
    "rebuild_projection",
    "rebuild_projections",
    "record_version",
    "refresh_projections",
    "resolve_entries",
    "restore",
    "sheet_ids_for_pages",
    "sheet_out",
    "write_draft_values",
    "write_legacy_stats",
    "write_projection",
]
