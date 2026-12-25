"""Character sheets and stat blocks in a campaign's export, and back in on
import (#991; export schema 17).

A sheet belongs to its wiki page (D202). The page has always travelled, with
the block it printed (``stats``, the sheet's projection); the sheet itself had
not, so a character came back as a picture of a sheet: readable, and nothing
anyone could edit, level or rest.

**Where it is in the file.** Under ``sheet`` on the page's own object, in
``lore_entries`` or, for a page in the bin, in ``wiki_bin.pages``. So a sheet
whose page is binned travels with its page into the bin (#1009) and reaches
no player there, a page has one sheet and never two, and no second list of
keys can disagree with the first.

**What goes out**, for every finished sheet on a page the file carries

* **The source half**: ``data``, ``entries``, ``overrides``,
  ``field_visibility`` and ``locked_paths``. **The hot half** too
  (``resources``: hit points, conditions, slots): it is the character as it
  stands. The server's own bookkeeping in it (``_rests``, a session's id) is
  left out.
* **Kept rolls** (``rolls_log``): every die of every roll (D85). They are the
  record of how the character was made and what each level's hit points
  came to, and a level's roll is found again by its id.
* **Where it came from** (``source_ref``), re-keyed: an old stat block's
  envelope and what did not fit, the choices creation and each level-up
  kept, and the page a creature was projected from, by its key. Any other
  key is left out: this is a list of what is known to be safe to carry.
* **Its definition, by what it is**: the system's key, the kind, the
  version, the definition's own key, where it came from and its digest.
* ``created_at``: the ledger's XP counts from the day the sheet was made
  (D204).

**What does not go out**

* **A character still being started** (``status = 'creating'``): it is its
  player's own unfinished work, kept thirty days, and it is tied to an
  account the new server does not have. Like a draft, it stays behind.
* **Its history** (``character_sheet_versions``). No history travels in a
  campaign's export: not a page's, a summary's or a note's. Each version is
  a whole copy of the source half, there is no limit on how many a sheet
  has, and every one would need its audiences narrowed again before "Put
  back" could be trusted with it. The sheet arrives with one version, of
  kind ``import``, and the file says how many stayed behind.
* **Account ids.** Whoever added a row, made a roll or levelled the
  character is written as a member key (and, for a roll, a name).

**Audiences, which an import must never widen**

A sheet's field audiences are JSON on the sheet, and each names its people
by account id. In the file they are named by member key, and on the way in:

* ``table`` comes back as it was, and so does ``party`` when it was the
  main party's;
* ``mine``, ``chosen`` and a party other than the main one come back as
  **the GMs'** (D263). Nobody they name has an account in the new campaign.
  A field with no audience of its own keeps the definition's, as it did;
  a narrowed one is *written* as the GMs', never dropped, because dropping it
  would hand the field back to its default, and a character's default is
  the party's;
* an audience that cannot be read is the GMs', as it is everywhere a sheet
  is read.

That covers what "Show the table" did (D206): a group shown to the table or
the party is stored under its own key as the party's, and comes back shown;
one a GM gave to named people comes back as the GMs'. The live reveal of a
stat block during play travels with the shelf (``prep_shelf_archive``), under
the same rule.

The page's printed block (``stats``) carries each line's audience as well.
The export writes those by member key too, and the import narrows them the
same way: for a page whose sheet does come in the block is then written
again from the sheet, and for one whose sheet cannot (below) it is all the
page has.

**The definition is matched, never substituted**

A sheet's values mean what its definition says they mean, so a sheet is
never pointed at another one. On the way in each sheet's definition is looked
for on this server:

* a **built-in** one by system, kind, version and key. Every Quest Board
  ships them, and a built-in row is refreshed in place when its file
  changes (a non-breaking fix, by the contract), which is what an upgrade of
  the old server would have done to the same sheet;
* **any other** (a pack's, or one generated from a pack's old stat schema)
  by system, kind, version and **digest**: only the same document. A
  generated one is made first if this server has that system's schema, as
  it would be on first use.

**A sheet whose definition is not here does not come in.** Only an
administrator's pack may bring a sheet definition to a server (owner answer
L9), and a campaign's import is not that: any signed-in person may run it.
So the import installs nothing. The page arrives with its printed block,
as every page did before schema 17, and the import's answer lists the page
and the rules it wanted (``sheets_left_out``). Loading those rules and
importing the file again brings the sheet. The file carries the definition's
document for exactly that: so that a copy kept for years still says what its
sheets mean.

**Rows from content** (a feat, a longsword) keep their ``ref`` and their
``snapshot``. A ``ref`` held the pack's id and the record's, which mean
nothing on another server; until schema 20 they were written to the file and
stored by the import as the file gave them (#1095).

Since schema 20 no id of a pack or a record is in a sheet. Wherever one was,
the file has ``rule_ref`` in its place: the pack by its key and the record by
its kind and slug (``rules_archive``, #1070). That is in four places, and all
four are treated alike:

* a row's ``ref`` (``entries[].ref``), which is the one a sheet is worked out
  from: the evaluator reads a row's live record by its ``ref.entry_id``;
* a condition's ``ref`` (``resources.conditions.<slug>.ref``);
* a choice made from content among the values (``data``:
  ``{"name", "entry_id", "pack_id", "slug"}``);
* what creation and each level-up kept (``source_ref.creation.picked``,
  ``source_ref.levels.<n>.choices``).

On the way in each ``rule_ref`` is looked for among what this server holds,
by the one look the shelf's rules have, under the same rule (an instance pack
in use, of the same key and game system; never a disabled pack, one under an
undecided notice, or a campaign's own). Where the record is here the place
gets **this server's** ids; where it is not it gets none. ``rule_ref`` itself
is never stored. A row with no ids keeps its ``ref`` (its name, kind, slug and
pack's name) and its snapshot, and reads from them with "removed" beside it,
which is what a row does when its pack is taken away (D250, IS-411). Only
rows are counted in the import's answer (``rule_links``): the other three
name records a row already does.

**A file older than 20 carries the old server's ids, and they are dropped**:
every ``entry_id`` and ``pack_id`` that is an id, in any of the four places,
and a ``rule_ref`` in one is not read. Its rows come in standing alone. That
is how they have always read on another server. On the server the file came
from they used to find their record again by the id; they no longer do, and
exporting the campaign again (schema 20) brings the links.

**The one version an imported sheet arrives with** is written from the sheet
as it is stored, so it holds what the sheet holds: this server's ids or none.

**Checked before it is written, and read once after.** A sheet's values go
into the database as they arrive, so their shape is checked first
(:func:`plan`), and every sheet that comes in is then read once the way a
GM's page reads it (:func:`import_sheets`). One that cannot be read refuses
the import, rather than arriving as a page that fails every time it is
opened.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audience import (
    AUDIENCE_CHOSEN,
    AUDIENCE_GM,
    AUDIENCE_MINE,
    AUDIENCE_PARTY,
    AUDIENCE_TABLE,
)
from app.models.campaign import Campaign
from app.models.campaign_character import CampaignCharacter
from app.models.game_system import GameSystem
from app.models.lore_entry import LoreEntry
from app.models.sheet import (
    DEFINITION_SOURCES,
    ENTITY_KINDS,
    CharacterSheet,
    CharacterSheetVersion,
    SheetDefinition,
)
from app.models.user import User
from app.services import archive_json as J
from app.services import rules_archive
from app.services import sheet_definitions_service as defs
from app.services import sheet_projection
from app.services import sheet_service as S
from app.services.audience_service import audience_from_json, load_roster
from app.services.sheet_creation import ROLLS_MAX

logger = logging.getLogger(__name__)

#: A field's audiences an import keeps as they are; any other becomes the GMs'.
KEPT_ON_IMPORT = (AUDIENCE_TABLE, AUDIENCE_PARTY)

#: What the one version an imported sheet arrives with says.
IMPORT_SUMMARY = "Imported with the campaign"

#: The keys of a content row's ``ref`` (contract 3.3).
REF_KEYS = ("pack_id", "entry_id", "slug", "name", "kind", "pack_name", "licence_id")

#: The two of them that are ids of this server's rows. Never in a file
#: since schema 20, and never stored from one (#1095).
ID_KEYS = ("pack_id", "entry_id")

#: Where a file names the record instead (``rules_archive``).
RULE_REF = rules_archive.CARD_REF

#: Deeper than anything a sheet holds (``archive_json.MAX_DEPTH``); past it a
#: value is left as it is, and nothing under it is looked at.
_DEPTH = 80

GM_ONLY = {"kind": AUDIENCE_GM}

#: Where an imported sheet keeps the XP awards that were its character's in
#: the old campaign, until the character exists here (:func:`claim_awards`).
#: An award names a character by a row an import does not make; the sheet is
#: on the character's page, which is what the placeholder's claim finds.
#: Never exported: ``_source_ref_out`` carries only the keys it lists.
AWARDS_WAITING = "imported_xp_awards"


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt is not None else None


def _uuid(value: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value)) if value else None
    except ValueError:
        return None


# ── Pack and record ids (#1095) ──────────────────────────────────────────────


def _an_id(value: Any) -> uuid.UUID | None:
    """*value* if it is a row's id as a sheet stores one: text that is one."""
    if not isinstance(value, str):
        return None
    try:
        return uuid.UUID(value)
    except ValueError:
        return None


def _names_a_record(node: dict) -> bool:
    return any(_an_id(node.get(key)) is not None for key in ID_KEYS)


def _ids_in(value: Any, entry_ids: set, pack_ids: set) -> None:
    """Collect the record and pack ids anywhere inside *value*."""
    stack = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            entry_id, pack_id = (
                _an_id(item.get("entry_id")),
                _an_id(item.get("pack_id")),
            )
            if entry_id is not None:
                entry_ids.add(entry_id)
            if pack_id is not None:
                pack_ids.add(pack_id)
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)


def _ids_out(value: Any, by_entry: dict, by_pack: dict, depth: int = 0) -> Any:
    """*value* as the file writes it: wherever it held a record's or a pack's
    id, the ids are gone and ``rule_ref`` says which record it was, if this
    server still knows. A copy; *value* is not changed."""
    if depth > _DEPTH:
        return value
    if isinstance(value, list):
        return [_ids_out(item, by_entry, by_pack, depth + 1) for item in value]
    if not isinstance(value, dict):
        return value
    out = {
        key: _ids_out(inner, by_entry, by_pack, depth + 1)
        for key, inner in value.items()
        if not (key in ID_KEYS and _an_id(inner) is not None) and key != RULE_REF
    }
    if _names_a_record(value):
        named = by_entry.get(_an_id(value.get("entry_id")))
        if named is None:
            # The record's id is stale (its pack was loaded again); the pack,
            # kind and slug kept beside it still say which one it is.
            pack = by_pack.get(_an_id(value.get("pack_id")))
            kind, slug = value.get("kind"), value.get("slug")
            if pack and isinstance(kind, str) and isinstance(slug, str) and slug:
                named = {"pack": pack, "kind": kind, "slug": slug}
        if named is not None:
            out[RULE_REF] = named
    return out


def _ids_here(value: Any, links: rules_archive.Links, depth: int = 0) -> Any:
    """*value* as this server stores it: no id the file gave, no
    ``rule_ref``, and this server's ids wherever a ``rule_ref`` names a
    record it holds. Nothing is counted. A copy."""
    if depth > _DEPTH:
        return value
    if isinstance(value, list):
        return [_ids_here(item, links, depth + 1) for item in value]
    if not isinstance(value, dict):
        return value
    out = {
        key: _ids_here(inner, links, depth + 1)
        for key, inner in value.items()
        if not (key in ID_KEYS and _an_id(inner) is not None) and key != RULE_REF
    }
    found = links.find(value.get(RULE_REF))
    if found is not None:
        out["entry_id"] = str(found.entry_id)
        out["pack_id"] = str(found.pack_id)
    return out


def _row_here(row: dict, links: rules_archive.Links) -> dict:
    """A row as this server stores it. Its ``ref`` is the one place that is
    counted: the row is linked to its record again, or stands alone."""
    row = {
        key: _ids_here(inner, links) if key not in ("ref", RULE_REF) else inner
        for key, inner in row.items()
        if key != RULE_REF
    }
    ref = row.get("ref")
    if isinstance(ref, dict):
        found = links.link(ref.get(RULE_REF))
        row["ref"] = {
            **{key: inner for key, inner in ref.items() if key != RULE_REF},
            "pack_id": str(found.pack_id) if found else None,
            "entry_id": str(found.entry_id) if found else None,
        }
    return row


# ── Audiences ────────────────────────────────────────────────────────────────


def audience_out(
    raw: Any,
    *,
    member_key: dict[uuid.UUID, str],
    characters: dict[uuid.UUID, CampaignCharacter],
    main_party: uuid.UUID | None,
) -> dict:
    """A stored field audience as the file writes it: its kind, and the
    people it names by member key. A party other than the main one is the
    GMs' (the import has one party to give it), and so is anything that is
    not an audience."""
    try:
        audience = audience_from_json(raw)
    except (ValueError, TypeError):
        return dict(GM_ONLY)
    kind = audience.kind
    if kind == AUDIENCE_PARTY and audience.party_id not in (None, main_party):
        return dict(GM_ONLY)
    out: dict[str, Any] = {"kind": kind}
    if kind == AUDIENCE_MINE and audience.user_id in member_key:
        out["member_keys"] = [member_key[audience.user_id]]
    if kind == AUDIENCE_CHOSEN:
        out["member_keys"] = sorted(
            member_key[u] for u in audience.user_ids if u in member_key
        )
        out["characters"] = [
            {
                "member_key": member_key.get(characters[c].user_id),
                "name": characters[c].name,
            }
            for c in sorted(audience.character_ids)
            if c in characters
        ]
    return out


def audience_in(value: Any) -> dict:
    """The audience a field comes back with, as the sheet stores one: its
    own if the table or the main party had it, else the GMs'.

    A ``party`` that names a party is not known to be the main one (a file
    from before schema 17 wrote the old server's id), so it is the GMs'.
    """
    kind = value.get("kind") if isinstance(value, dict) else None
    if kind == AUDIENCE_PARTY and value.get("party_id"):
        return dict(GM_ONLY)
    return {"kind": kind} if kind in KEPT_ON_IMPORT else dict(GM_ONLY)


def projection_out(stats: Any, **people) -> Any:
    """A page's ``stats`` as the file writes it. A sheet's projection has its
    lines' audiences written by member key (:func:`audience_out`); an old
    stat envelope, and anything else, goes out as it is."""
    if not sheet_projection.is_projection(stats):
        return stats
    visibility = stats.get("visibility")
    return {
        **stats,
        "visibility": {
            str(key): audience_out(raw, **people) for key, raw in visibility.items()
        }
        if isinstance(visibility, dict)
        else {},
    }


def projection_in(stats: Any) -> Any:
    """A page's ``stats`` as an import stores it: a projection's audiences
    narrowed (:func:`audience_in`), whatever version wrote the file. It is
    rewritten from the sheet when the sheet comes in too; when it does not,
    this is what the page's readers are filtered by."""
    if not sheet_projection.is_projection(stats):
        return stats
    visibility = stats.get("visibility")
    return {
        **stats,
        "visibility": {str(key): audience_in(raw) for key, raw in visibility.items()}
        if isinstance(visibility, dict)
        else {},
    }


# ── Export ───────────────────────────────────────────────────────────────────


#: ``source_ref.kind``, and a row's ``source``, for a Pathbuilder import.
PATHBUILDER = "pathbuilder"
#: What says which build a sheet came from.
_BUILD_KEYS = ("kind", "id", "name")


def _source_ref_out(
    source_ref: Any, member_key: dict[uuid.UUID, str], lore_key: dict[uuid.UUID, str]
) -> dict:
    """``source_ref`` with its account and page ids as the file's keys. Only
    the keys the server writes are carried."""
    if not isinstance(source_ref, dict):
        return {}
    out: dict[str, Any] = {}
    for kept in ("legacy", "legacy_unmapped"):
        if isinstance(source_ref.get(kept), dict):
            out[kept] = source_ref[kept]
    # Which Pathbuilder character it is, so importing that one again updates the
    # sheet there too (#1706). Not a Foundry actor's: the world stays behind.
    if source_ref.get("kind") == PATHBUILDER:
        for name in _BUILD_KEYS:
            if source_ref.get(name) is not None:
                out[name] = str(source_ref[name])
    creation = source_ref.get("creation")
    if isinstance(creation, dict):
        out["creation"] = {
            "for_member_key": member_key.get(_uuid(creation.get("for_user_id"))),
            **{
                name: creation[name]
                for name in ("methods", "boosts", "picked", "finished_at")
                if name in creation
            },
        }
    levels = source_ref.get("levels")
    if isinstance(levels, dict):
        out["levels"] = {
            str(n): {
                "at": level.get("at"),
                "by_member_key": member_key.get(_uuid(level.get("by"))),
                "choices": level.get("choices"),
                "hp": level.get("hp"),
            }
            for n, level in levels.items()
            if isinstance(level, dict)
        }
    projected = source_ref.get("projected_from")
    if isinstance(projected, dict):
        out["projected_from"] = {
            "lore_key": lore_key.get(_uuid(projected.get("lore_entry_id"))),
            "version": projected.get("version"),
            "at": projected.get("at"),
        }
    return out


def _carried(campaign_id: uuid.UUID) -> tuple:
    """The sheets the file carries, joined to their page (``lore_key``: the
    campaign's pages, live or in the bin, but not a proposal). A join and not a
    list of ids, which would carry an argument a sheet (#1113)."""
    return (
        CharacterSheet.campaign_id == campaign_id,
        LoreEntry.campaign_id == campaign_id,
        LoreEntry.proposed_by_bot == False,  # noqa: E712
        # A character still being started stays behind.
        CharacterSheet.status == "active",
    )


async def export_sheets(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    *,
    lore_key: dict[uuid.UUID, str],
    member_key: dict[uuid.UUID, str],
    main_party: uuid.UUID | None,
) -> tuple[dict[uuid.UUID, dict], list[dict], dict]:
    """``({page id: its "sheet" object}, the definitions they use, people)``.

    *lore_key* names the live pages and the ones in the bin (#1009). The
    third value is what :func:`projection_out` needs, so a page's printed
    block is written with the same people as its sheet.
    """
    characters = {
        c.id: c
        for c in (
            await db.scalars(
                select(CampaignCharacter).where(
                    CampaignCharacter.campaign_id == campaign_id
                )
            )
        ).all()
    }
    people = {
        "member_key": member_key,
        "characters": characters,
        "main_party": main_party,
    }
    if not lore_key:
        return {}, [], people
    sheets = (
        await db.scalars(
            select(CharacterSheet)
            .join(LoreEntry, LoreEntry.id == CharacterSheet.lore_entry_id)
            .where(*_carried(campaign_id))
            .order_by(CharacterSheet.created_at, CharacterSheet.id)
        )
    ).all()
    if not sheets:
        return {}, [], people

    definitions = {
        row.SheetDefinition.id: row
        for row in await db.execute(
            select(SheetDefinition, GameSystem.key, GameSystem.name)
            .join(GameSystem, GameSystem.id == SheetDefinition.system_id)
            .where(
                SheetDefinition.id.in_(
                    select(CharacterSheet.definition_id)
                    .join(LoreEntry, LoreEntry.id == CharacterSheet.lore_entry_id)
                    .where(*_carried(campaign_id))
                )
            )
        )
    }
    history = dict(
        (
            await db.execute(
                select(CharacterSheetVersion.sheet_id, func.count())
                .join(
                    CharacterSheet, CharacterSheet.id == CharacterSheetVersion.sheet_id
                )
                .join(LoreEntry, LoreEntry.id == CharacterSheet.lore_entry_id)
                .where(*_carried(campaign_id))
                .group_by(CharacterSheetVersion.sheet_id)
            )
        ).all()
    )

    def identity(row) -> dict:
        definition = row.SheetDefinition
        return {
            "system": row.key,
            "system_name": row.name,
            "entity_kind": definition.entity_kind,
            "version": definition.version,
            "key": definition.key,
            "name": definition.name,
            "source": definition.source,
            "digest": definition.digest,
        }

    # The records and packs the sheets name by id (#1095), each as the file
    # names one: looked up once for all of them.
    entry_ids: set[uuid.UUID] = set()
    pack_ids: set[uuid.UUID] = set()
    for sheet in sheets:
        for part in (sheet.data, sheet.entries, sheet.resources, sheet.source_ref):
            _ids_in(part, entry_ids, pack_ids)
    by_entry = await rules_archive.refs_out(db, entry_ids, campaign_id=campaign_id)
    by_pack = await rules_archive.packs_out(db, pack_ids, campaign_id=campaign_id)

    def named(value: Any) -> Any:
        return _ids_out(value, by_entry, by_pack)

    out: dict[uuid.UUID, dict] = {}
    for sheet in sheets:
        row = definitions.get(sheet.definition_id)
        if row is None:  # pragma: no cover - the FK is RESTRICT
            continue
        out[sheet.lore_entry_id] = {
            "definition": identity(row),
            "data": named(sheet.data or {}),
            "entries": [
                {
                    **{k: named(v) for k, v in entry.items() if k != "added_by"},
                    "added_by_member_key": member_key.get(_uuid(entry.get("added_by"))),
                }
                for entry in sheet.entries or []
                if isinstance(entry, dict)
            ],
            # The hot half, without the server's own bookkeeping.
            "resources": named(
                {
                    k: v
                    for k, v in (sheet.resources or {}).items()
                    if not str(k).startswith("_")
                }
            ),
            "overrides": sheet.overrides or {},
            "field_visibility": {
                str(key): audience_out(raw, **people)
                for key, raw in (sheet.field_visibility or {}).items()
            },
            "locked_paths": list(sheet.locked_paths or []),
            "rolls_log": [
                {
                    **{k: v for k, v in roll.items() if k != "by"},
                    "by": {
                        "member_key": member_key.get(_uuid(roll["by"].get("id"))),
                        "name": roll["by"].get("name"),
                    }
                    if isinstance(roll.get("by"), dict)
                    else None,
                }
                for roll in sheet.rolls_log or []
                if isinstance(roll, dict)
            ],
            "source_ref": named(
                _source_ref_out(sheet.source_ref, member_key, lore_key)
            ),
            "version": sheet.version,
            "resources_rev": sheet.resources_rev,
            "created_at": _iso(sheet.created_at),
            "updated_at": _iso(sheet.updated_at),
            # Said, not carried: see the module docstring.
            "history": {"versions_left_behind": int(history.get(sheet.id, 0))},
        }

    carried = []
    for row in sorted(
        definitions.values(),
        key=lambda r: (r.key, r.SheetDefinition.entity_kind, r.SheetDefinition.version),
    ):
        definition = row.SheetDefinition
        item = identity(row)
        item["licence"] = definition.licence
        # Every Quest Board ships the built-in ones. Any other may be on no
        # server but the one the file came from, so its document is here.
        item["document"] = (
            None if definition.source == "builtin" else definition.definition
        )
        carried.append(item)
    return out, carried, people


def readable(stats: Any) -> list[str]:
    """A page's printed block as Markdown lines for its file under ``wiki/``:
    the lines the GMs read, each one the table does not read marked. The
    words are ``sheet_projection.lines_text``'s, which is what the table is
    shown; nothing is rendered here."""
    if not sheet_projection.is_projection(stats):
        return []
    whole = sheet_projection.lines_for(stats, lambda _key: True)
    said = sheet_projection.lines_text(whole)
    if not said:
        return []
    shown = set(
        sheet_projection.lines_text(sheet_projection.table_lines(stats)).split("\n")
    )
    lines = ["", "## Stat block", ""]
    for line in said.split("\n"):
        lines.append(f"- {line}")
        if line not in shown:
            lines.append("  - Visibility: gm")
    return lines


# ── Import: reading the file ─────────────────────────────────────────────────


@dataclass
class SheetPlan:
    """One page's ``sheet`` object, read and checked, before anything is
    written."""

    definition: dict
    data: dict
    entries: list[dict]
    resources: dict
    overrides: dict
    field_visibility: dict
    locked_paths: list[str]
    rolls_log: list[dict]
    source_ref: dict
    projected_from_key: str | None
    version: int
    resources_rev: int
    created_at: datetime | None
    updated_at: datetime | None

    @property
    def rules(self) -> str:
        """The definition in words, for the import's answer."""
        d = self.definition
        return f"{d.get('name') or d.get('key') or d['system']}, version {d['version']}"


def _parse(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        at = datetime.fromisoformat(value.rstrip("Z"))
        if at.tzinfo is None:
            at = at.replace(tzinfo=timezone.utc)
        return at.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _counter(value: Any) -> bool:
    """A whole number an ``INTEGER`` column can hold."""
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value < 2**31


def _definition_in(raw: Any, what: str) -> dict:
    d = J.obj(raw, f"{what}: definition")
    system = J.text(d.get("system"), f"{what}: the definition's system")
    kind = d.get("entity_kind")
    source = d.get("source")
    version = J.whole(d.get("version"), f"{what}: the definition's version")
    if not system or kind not in ENTITY_KINDS or source not in DEFINITION_SOURCES:
        raise J.Refused(f"{what} names a definition that is not one.")
    if not _counter(version) or version < 1:
        raise J.Refused(f"{what}: the definition's version must be 1 or more.")
    return {
        "system": system,
        "entity_kind": kind,
        "version": version,
        "source": source,
        "key": J.opt_text(d.get("key"), f"{what}: the definition's key"),
        "name": J.opt_text(d.get("name"), f"{what}: the definition's name"),
        "digest": J.opt_text(d.get("digest"), f"{what}: the definition's digest"),
    }


def _entry_in(row: dict, what: str, seen: set[str]) -> dict:
    row_id = J.text(row.get("id"), f"{what}: a row's id")
    if not row_id or len(row_id) > 64:
        raise J.Refused(f"{what}: a row's id must be 1 to 64 characters.")
    if row_id in seen:
        raise J.Refused(f"{what}: two rows share the id '{row_id}'.")
    seen.add(row_id)
    ref = J.opt_obj(row.get("ref"), f"{what}: a row's ref")
    snapshot = J.opt_obj(row.get("snapshot"), f"{what}: a row's snapshot")
    if ref is not None:
        named = ref.get(RULE_REF)
        ref = {
            name: J.opt_text(ref.get(name), f"{what}: a row's ref.{name}")
            for name in REF_KEYS
        }
        # Read when the row is written, and never stored (``_row_here``).
        ref[RULE_REF] = named
    if snapshot is not None:
        level = snapshot.get("level")
        traits = snapshot.get("traits")
        if level is not None and not _number(level):
            raise J.Refused(f"{what}: a row's snapshot.level must be a number.")
        if traits is not None and not isinstance(traits, list):
            raise J.Refused(f"{what}: a row's snapshot.traits must be a list.")
        snapshot = {
            "fields": J.obj(
                snapshot.get("fields") or {}, f"{what}: a row's snapshot.fields"
            ),
            "level": level,
            "traits": traits or [],
            "summary": J.text(
                snapshot.get("summary") or "", f"{what}: a row's snapshot.summary"
            ),
            "at": J.opt_text(snapshot.get("at"), f"{what}: a row's snapshot.at"),
        }
    return {
        "id": row_id,
        "field": J.text(row.get("field"), f"{what}: a row's field"),
        "kind": J.opt_text(row.get("kind"), f"{what}: a row's kind"),
        "ref": ref,
        "name": J.text(row.get("name") or "", f"{what}: a row's name"),
        "snapshot": snapshot,
        "fields": J.obj(row.get("fields") or {}, f"{what}: a row's fields"),
        "overrides": J.obj(row.get("overrides") or {}, f"{what}: a row's overrides"),
        "added_at": J.opt_text(row.get("added_at"), f"{what}: a row's added_at"),
        # An account's id: nobody the file names has one here.
        "added_by": None,
        **({"source": PATHBUILDER} if row.get("source") == PATHBUILDER else {}),
    }


def _roll_in(roll: dict, what: str) -> dict:
    where = f"{what}: a kept roll"
    out: dict[str, Any] = {
        "id": J.text(roll.get("id"), f"{where}'s id"),
        "generator": J.text(roll.get("generator"), f"{where}'s generator"),
        "method": J.text(roll.get("method"), f"{where}'s method"),
        "kind": J.opt_text(roll.get("kind"), f"{where}'s kind"),
        "expr": J.opt_text(roll.get("expr"), f"{where}'s expr"),
        "resolved": J.opt_text(roll.get("resolved"), f"{where}'s resolved"),
        "results": [],
        "at": J.opt_text(roll.get("at"), f"{where}'s at"),
    }
    for result in J.rows(roll.get("results"), f"{where}'s results"):
        total = result.get("total")
        if total is not None and not _number(total):
            raise J.Refused(f"{where}'s total must be a number.")
        dice = []
        for die in J.rows(result.get("dice"), f"{where}'s dice"):
            if not _number(die.get("sides")) or not _number(die.get("value")):
                raise J.Refused(f"{where}'s dice must have sides and a value.")
            dice.append(
                {
                    "sides": die["sides"],
                    "value": die["value"],
                    "dropped": bool(die.get("dropped")),
                }
            )
        out["results"].append({"dice": dice, "total": total})
    by = roll.get("by")
    name = by.get("name") if isinstance(by, dict) else None
    out["by"] = {"id": None, "name": name if isinstance(name, str) else None}
    if roll.get("step") is not None:
        out["step"] = J.text(roll["step"], f"{where}'s step")
    if roll.get("level") is not None:
        out["level"] = J.whole(roll["level"], f"{where}'s level")
    return out


def _source_ref_in(raw: Any, what: str) -> tuple[dict, str | None]:
    """``(source_ref as the sheet stores it, the key of the page it was
    projected from)``. Account ids are nobody's here."""
    source_ref = J.opt_obj(raw, f"{what}: source_ref") or {}
    out: dict[str, Any] = {}
    for kept in ("legacy", "legacy_unmapped"):
        if source_ref.get(kept) is not None:
            out[kept] = J.obj(source_ref[kept], f"{what}: source_ref.{kept}")
    if source_ref.get("kind") == PATHBUILDER:
        for name in _BUILD_KEYS:
            text = J.opt_text(source_ref.get(name), f"{what}: source_ref.{name}")
            if text and len(text) <= 200:
                out[name] = text
    creation = J.opt_obj(source_ref.get("creation"), f"{what}: source_ref.creation")
    if creation is not None:
        made: dict[str, Any] = {"for_user_id": None, "character_id": None}
        for name in ("methods", "boosts", "picked"):
            if creation.get(name) is not None:
                made[name] = J.obj(
                    creation[name], f"{what}: source_ref.creation.{name}"
                )
        for path, picked in (made.get("picked") or {}).items():
            J.obj(picked, f"{what}: source_ref.creation.picked.{path}")
        for generator, method in (made.get("methods") or {}).items():
            J.text(method, f"{what}: source_ref.creation.methods.{generator}")
        if creation.get("finished_at") is not None:
            made["finished_at"] = J.text(
                creation["finished_at"], f"{what}: source_ref.creation.finished_at"
            )
        out["creation"] = made
    levels = J.opt_obj(source_ref.get("levels"), f"{what}: source_ref.levels")
    if levels is not None:
        out["levels"] = {}
        for n, level in levels.items():
            level = J.obj(level, f"{what}: source_ref.levels.{n}")
            out["levels"][str(n)] = {
                "at": J.opt_text(level.get("at"), f"{what}: source_ref.levels.{n}.at"),
                "by": None,
                "choices": J.obj(
                    level.get("choices") or {},
                    f"{what}: source_ref.levels.{n}.choices",
                ),
                "hp": J.opt_obj(level.get("hp"), f"{what}: source_ref.levels.{n}.hp"),
            }
    projected = J.opt_obj(
        source_ref.get("projected_from"), f"{what}: source_ref.projected_from"
    )
    projected_key = None
    if projected is not None:
        projected_key = J.key(projected.get("lore_key"))
        version = projected.get("version")
        out["projected_from"] = {
            "version": version if _number(version) else None,
            "at": J.opt_text(
                projected.get("at"), f"{what}: source_ref.projected_from.at"
            ),
        }
    return out, projected_key


def plan(raw: Any, page: str) -> SheetPlan | None:
    """The page's ``sheet`` as a plan, or None if the page has none. Raises
    :class:`~app.services.archive_json.Refused` for one that is not a sheet:
    see :mod:`app.services.archive_json` for what is checked and why."""
    if raw is None:
        return None
    what = f"The sheet of page '{page}'"
    sheet = J.obj(raw, what)
    J.check(sheet, what)

    rows = J.rows(sheet.get("entries"), f"{what}: entries")
    if len(rows) > S.ENTRIES_MAX:
        raise J.Refused(f"{what} holds more than {S.ENTRIES_MAX} rows.")
    seen: set[str] = set()
    entries = [_entry_in(row, what, seen) for row in rows]

    resources = {
        k: v
        for k, v in J.obj(sheet.get("resources") or {}, f"{what}: resources").items()
        if not str(k).startswith("_")
    }
    if "conditions" in resources:
        conditions = J.obj(resources["conditions"], f"{what}: conditions")
        for slug, condition in conditions.items():
            condition = J.obj(condition, f"{what}: the condition '{slug}'")
            J.opt_obj(condition.get("ref"), f"{what}: the condition '{slug}' ref")

    overrides = J.obj(sheet.get("overrides") or {}, f"{what}: overrides")
    for path, override in overrides.items():
        override = J.obj(override, f"{what}: the override of '{path}'")
        if not _number(override.get("value")):
            raise J.Refused(f"{what}: the override of '{path}' must be a number.")
        J.text(override.get("reason") or "", f"{what}: why '{path}' is overridden")

    visibility = J.obj(sheet.get("field_visibility") or {}, f"{what}: field_visibility")
    locked = sheet.get("locked_paths") or []
    if not isinstance(locked, list) or not all(isinstance(p, str) for p in locked):
        raise J.Refused(f"{what}: locked_paths must be a list of field names.")

    rolls = J.rows(sheet.get("rolls_log"), f"{what}: rolls_log")
    if len(rolls) > ROLLS_MAX:
        raise J.Refused(f"{what} keeps more than {ROLLS_MAX} rolls.")

    source_ref, projected_key = _source_ref_in(sheet.get("source_ref"), what)
    version = sheet.get("version")
    rev = sheet.get("resources_rev")
    return SheetPlan(
        definition=_definition_in(sheet.get("definition"), what),
        data=J.obj(sheet.get("data") or {}, f"{what}: data"),
        entries=entries,
        resources=resources,
        overrides=overrides,
        # Each one for the object it is, then narrowed.
        field_visibility={
            str(key): audience_in(J.obj(raw_audience, f"{what}: who sees '{key}'"))
            for key, raw_audience in visibility.items()
        },
        locked_paths=list(locked),
        rolls_log=[_roll_in(roll, what) for roll in rolls],
        source_ref=source_ref,
        projected_from_key=projected_key,
        # Autosave's token and the table's poll: counters the database keeps
        # as integers. One that is not a counter starts again.
        version=version if _counter(version) and version >= 1 else 1,
        resources_rev=rev if _counter(rev) else 0,
        created_at=_parse(sheet.get("created_at")),
        updated_at=_parse(sheet.get("updated_at")),
    )


# ── Import: writing ──────────────────────────────────────────────────────────


async def _match_definition(db: AsyncSession, wanted: dict) -> SheetDefinition | None:
    """This server's row for the definition a sheet was made under, or None.
    Never another definition: see the module docstring."""
    system_id = await db.scalar(
        select(GameSystem.id).where(GameSystem.key == wanted["system"])
    )
    if system_id is None:
        return None

    async def stored() -> SheetDefinition | None:
        return await db.scalar(
            select(SheetDefinition).where(
                SheetDefinition.system_id == system_id,
                SheetDefinition.entity_kind == wanted["entity_kind"],
                SheetDefinition.version == wanted["version"],
            )
        )

    row = await stored()
    if row is None and wanted["source"] == "generated":
        # As first use would: made from the system's own schema, if this
        # server has it. The digest below says whether it is the same one.
        if await defs.ensure_generated(db, system_id):
            row = await stored()
    if row is None:
        return None
    if (
        row.source == "builtin"
        and wanted["source"] == "builtin"
        and row.key == wanted["key"]
    ):
        return row
    if wanted["digest"] and row.digest == wanted["digest"]:
        return row
    return None


async def import_sheets(
    db: AsyncSession,
    campaign: Campaign,
    user: User,
    pages: list[tuple[LoreEntry, SheetPlan]],
    *,
    page_id_by_key: dict[str, uuid.UUID],
    awards_waiting: dict[uuid.UUID, list[uuid.UUID]] | None = None,
    rules: rules_archive.Links | None = None,
) -> list[dict]:
    """Add the archive's sheets to the new campaign, inside the caller's
    transaction. *pages* are the pages already written (a binned one with its
    stamp) and each one's plan; *awards_waiting* the XP awards that were each
    page's character's, kept on its sheet until the character is claimed
    (:data:`AWARDS_WAITING`). Returns the sheets left out, as
    ``[{"page", "rules"}]``: those whose definition this server does not
    have. Raises :class:`~app.services.archive_json.Refused` for a sheet that
    cannot be read once it is written.

    *rules* is what this server holds of the records the file names (schema
    20, #1095). Each place a sheet named a record gets this server's ids or
    none through it, and a row is counted. Without it (a file older than 20)
    every id the file gave is dropped and every row stands alone."""
    if not pages:
        return []
    rules = rules if rules is not None else rules_archive.Links()
    await defs.ensure_builtin(db)
    now = datetime.now(timezone.utc)

    matched: dict[tuple, SheetDefinition | None] = {}
    made: list[tuple[LoreEntry, SheetPlan, CharacterSheet]] = []
    left_out: list[dict] = []
    for entry, wanted in pages:
        d = wanted.definition
        identity = (
            d["system"],
            d["entity_kind"],
            d["version"],
            d["source"],
            d["key"],
            d["digest"],
        )
        if identity not in matched:
            matched[identity] = await _match_definition(db, d)
        definition = matched[identity]
        if definition is None:
            # The GM's own import, and its answer: the page by its title.
            left_out.append({"page": entry.title, "rules": wanted.rules})
            continue
        created = min(wanted.created_at or now, now)
        sheet = CharacterSheet(
            id=uuid.uuid4(),
            campaign_id=campaign.id,
            lore_entry_id=entry.id,
            definition_id=definition.id,
            system_id=definition.system_id,
            entity_kind=definition.entity_kind,
            definition_version=definition.version,
            status="active",
            # No id of a pack or a record that the file gave is stored: each
            # is this server's, or gone (#1095).
            data=_ids_here(wanted.data, rules),
            entries=[_row_here(row, rules) for row in wanted.entries],
            resources=_ids_here(wanted.resources, rules),
            overrides=wanted.overrides,
            field_visibility=wanted.field_visibility,
            locked_paths=wanted.locked_paths,
            rolls_log=wanted.rolls_log,
            source_ref=_ids_here(wanted.source_ref, rules),
            version=wanted.version,
            resources_rev=wanted.resources_rev,
            created_by=user.id,
            updated_by=user.id,
            # The ledger's XP counts from here (D204).
            created_at=created,
            updated_at=max(min(wanted.updated_at or now, now), created),
        )
        made.append((entry, wanted, sheet))

    # A creature made from a character's sheet says which (IS-421): the page
    # by its key, and that page's sheet if it came in too.
    sheet_of_page = {entry.id: sheet for entry, _wanted, sheet in made}
    for _entry, wanted, sheet in made:
        if "projected_from" not in sheet.source_ref:
            continue
        page_id = page_id_by_key.get(wanted.projected_from_key or "")
        if page_id is None:
            sheet.source_ref = {
                k: v for k, v in sheet.source_ref.items() if k != "projected_from"
            }
            continue
        source = sheet_of_page.get(page_id)
        sheet.source_ref = {
            **sheet.source_ref,
            "projected_from": {
                "sheet_id": str(source.id) if source is not None else None,
                "lore_entry_id": str(page_id),
                **sheet.source_ref["projected_from"],
            },
        }

    for entry, _wanted, sheet in made:
        waiting = (awards_waiting or {}).get(entry.id)
        if waiting and sheet.entity_kind == "character":
            sheet.source_ref = {
                **sheet.source_ref,
                AWARDS_WAITING: [str(award_id) for award_id in waiting],
            }

    db.add_all([sheet for _entry, _wanted, sheet in made])
    await db.flush()
    for _entry, _wanted, sheet in made:
        # History starts again here, as a page's and a summary's do.
        await S.record_version(db, sheet, "import", user.id, IMPORT_SUMMARY, now=now)
    await db.flush()

    # Each one read once, the way the importer's own page will read it: the
    # block written from the sheet (so the page's ``stats`` is this sheet's,
    # with the audiences as narrowed), then the whole sheet for a GM.
    roster = await load_roster(db, campaign.id)
    for entry, _wanted, sheet in made:
        try:
            ctx = await S._ctx(db, campaign, entry, sheet, roster, user)
            resolved = await S.resolve_entries(db, campaign.id, sheet.entries or [])
            state = S._state(sheet)
            evaluation = S.run(ctx, state, resolved)
            await S.write_projection(db, ctx, state, evaluation)
            await S.sheet_out(db, ctx, resolved=resolved, evaluation=evaluation)
        except Exception as exc:  # noqa: BLE001 - whatever a reader trips on
            logger.warning(
                "An imported sheet could not be read back (%s)",
                type(exc).__name__,
                exc_info=True,
            )
            raise J.Refused(
                f"The sheet of page '{entry.title}' could not be read once it "
                "was imported, so nothing was imported. If the file was edited "
                "by hand, that sheet is where to look."
            ) from exc
    return left_out


# ── When a placeholder is claimed ────────────────────────────────────────────


async def claim_awards(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    page_id: uuid.UUID,
    character_id: uuid.UUID,
    user_id: uuid.UUID,
) -> int:
    """A character has just been made for a page whose sheet came in with a
    campaign: the XP awards that were that character's in the old campaign
    (kept on the sheet as ``source_ref.imported_xp_awards``, since an award
    can only name a character that exists) are the character's again.
    Returns how many. Until this runs they count for nobody's sheet."""
    from sqlalchemy import update

    from app.models.loot import XpAward, XpAwardScope

    sheet = await db.scalar(
        select(CharacterSheet).where(
            CharacterSheet.campaign_id == campaign_id,
            CharacterSheet.lore_entry_id == page_id,
        )
    )
    waiting = (sheet.source_ref or {}).get(AWARDS_WAITING) if sheet else None
    if not isinstance(waiting, list):
        return 0
    ids = [found for found in (_uuid(value) for value in waiting) if found]
    moved = 0
    if ids:
        result = await db.execute(
            update(XpAward)
            .where(
                XpAward.id.in_(ids),
                XpAward.campaign_id == campaign_id,
                XpAward.scope == XpAwardScope.member,
                XpAward.character_id.is_(None),
            )
            .values(character_id=character_id, member_user_id=user_id)
            .execution_options(synchronize_session=False)
        )
        moved = result.rowcount or 0
    sheet.source_ref = {
        k: v for k, v in (sheet.source_ref or {}).items() if k != AWARDS_WAITING
    }
    await db.flush()
    return moved


# ── A page's ``stats``, checked ──────────────────────────────────────────────


def check_stats(stats: Any, page: str) -> None:
    """Refuse a page's ``stats`` that its readers could not read. It is
    stored as it arrives, in a file of any schema version: a sheet's printed
    block (lane 11) or an old stat envelope (#139). A block whose lines are
    not objects, or values that are not a map, used to come in and then fail
    every time the page was opened."""
    if stats is None:
        return
    what = f"The stat block of page '{page}'"
    block = J.obj(stats, what)
    J.check(block, what)
    for name in ("values", "legacy", "hot"):
        J.opt_obj(block.get(name), f"{what}: {name}")
    if not sheet_projection.is_projection(block):
        visibility = block.get("visibility")
        if visibility is not None and not isinstance(visibility, (str, dict)):
            raise J.Refused(f"{what}: visibility must be text or an object.")
        return
    J.obj(block.get("values") or {}, f"{what}: values")
    if block.get("summary") is not None:
        J.text(block["summary"], f"{what}: summary")
    for line in J.rows(block.get("block"), f"{what}: block"):
        for name in ("fields", "columns"):
            listed = line.get(name)
            if listed is not None and (
                not isinstance(listed, list)
                or not all(isinstance(item, str) for item in listed)
            ):
                raise J.Refused(f"{what}: a line's {name} must be a list of names.")
        if line.get("rows") is not None:
            J.rows(line["rows"], f"{what}: a line's rows")
        for name in ("items", "adjusted"):
            if line.get(name) is not None and not isinstance(line[name], list):
                raise J.Refused(f"{what}: a line's {name} must be a list.")
