"""Character sheets and Foundry (#1249, D367, D369).

Contract: ``docs/design/foundry-sheets.md``. A linked character's actor is a
``foundry_links`` row of source type ``character_sheet`` whose source id is the
**character's** (a character with no page yet can still be linked). The row
keeps what Wayside Table last heard of the actor's build (``foundry_build``), the
build at the last sync (``baseline_build``: "Foundry's build differs" is the
two hashes not agreeing), and the report of the last send. A row with no
baseline is **pending**: the actor is linked on Members, and nobody has made
the first-link choice.

Three flows live here:

* **Send** (button): ``create_character`` / ``update_character``. Never play
  state after the first send.
* **Pull** (automatic, holder only): ``apply_play`` writes a linked
  character's play state to the sheet's hot half, no version.
* **Update from Foundry** (button): the Foundry importer through
  ``sheet_import.run``, a new version of kind ``foundry``.

Nothing here logs a name or a value: counts, ids and kinds only.
"""

from __future__ import annotations

import copy
import logging
import re
import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.enqueue import off_loop
from app.foundry.adapters import dnd5e_character, honeyheist_character, pf2e_character
from app.foundry.adapters import pf2e_character as C
from app.models.campaign import CampaignMember, MemberRole
from app.models.campaign_character import CampaignCharacter
from app.models.content_pack import utcnow
from app.models.foundry import FoundryCommand, FoundryLink
from app.models.lore_entry import LoreEntry
from app.models.reference_entry import ReferenceEntry
from app.models.sheet import CharacterSheet
from app.models.user import User
from app.reference import search_service
from app.services import foundry_push
from app.services.audience_service import Viewer
from app.services import sheet_definitions_service as defs
from app.services import sheet_import
from app.services import sheet_service as S
from app.sheets.importers import foundry as importer

logger = logging.getLogger(__name__)

#: The first Wayside Table module that speaks these frames (D369: a campaign on
#: an older one is told to update the module; there is no shim).
CHARACTER_MIN_MODULE = "5.0.0-rc3"
#: The first that applies a dnd5e character (#1399).
DND5E_MIN_MODULE = "5.1.0-rc1"
#: The first that applies a Honey Heist character (#1528).
HONEYHEIST_MIN_MODULE = "5.3.0-rc1"

#: The character map of each system Foundry sheets support (#1399): the same
#: public names in each, picked by the campaign's system.
MODULES = {
    "pf2e": pf2e_character,
    "dnd5e": dnd5e_character,
    "honeyheist": honeyheist_character,
}
MIN_MODULE = {
    "pf2e": CHARACTER_MIN_MODULE,
    "dnd5e": DND5E_MIN_MODULE,
    "honeyheist": HONEYHEIST_MIN_MODULE,
}

SOURCE_TYPE = "character_sheet"
BUILD_INDEX = 0
PLAY_INDEX = 1
#: A linked character's portrait (#1464): a ``set_play`` of its own, so a
#: picture change never waits behind, or replaces, a hero point reset.
PICTURE_INDEX = 2
#: The first module whose ``set_play`` takes a picture.
PICTURE_MIN_MODULE = "5.1.0-rc1"
#: The report entry that says a change made in Wayside Table is waiting for the
#: GM to look at Foundry's changes first (D374).
HELD = "held"
#: An automatic send waiting for a fresh report of Foundry's build before it
#: goes (rc2 live check: Foundry reports a build change up to 30 s late, and a
#: send made on the older report put back what had been deleted).
VERIFY = "verify"
#: How long a send waits for that report; after it, the send is held.
VERIFY_SECONDS = 90
#: The most actors one ``watch`` names, to bound what the module reports. The
#: module refuses a longer request (``MAX_WATCHED`` in its ``character.js``):
#: change both.
MAX_WATCHED = 20
MAX_PLAY_ACTORS = 20

MSG_NO_WORLD = "Pair a Foundry world in Settings first."
MSG_NOT_PF2E = "Foundry sheets work only for Pathfinder 2e, D&D 5e and Honey Heist."
MSG_OLD_MODULE = "Update the Wayside Table module in Foundry to send characters."
MSG_CHOOSE = "Choose first: which one is right, Wayside Table's sheet or Foundry's?"
MSG_CHOSEN = "Someone has already made that choice."
MSG_ON_ITS_WAY = (
    "The last send is still with Foundry. Try again when Foundry has answered."
)
MSG_NOT_LINKED = "This character isn't linked to a Foundry actor."
MSG_NOT_YOURS = "Only a GM or the character's player can do that."
MSG_NO_SHEET = "This character has no sheet to send yet."
MSG_NOTHING_HEARD = (
    "Foundry hasn't reported this character yet. Open the world and try again."
)
MSG_MOVED = "Foundry's build changed. Look at what's different again."
MSG_TOO_BIG = "That character is too large to send."

ACTIVE = ("queued", "sent")
PAYLOAD_MAX = 256 * 1024


class SheetFoundryError(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


# ── Versions ─────────────────────────────────────────────────────────────────


def _version_key(version: str) -> tuple:
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)(?:-rc(\d+))?", version or "")
    if not m:
        return (0, 0, 0, 0, 0)
    major, minor, patch, rc = m.groups()
    # A release candidate sorts below its release.
    return (int(major), int(minor), int(patch), 0 if rc else 1, int(rc or 0))


def module_ok(version: str | None, system_key: str | None = None) -> bool:
    least = MIN_MODULE.get(system_key or "pf2e", CHARACTER_MIN_MODULE)
    return _version_key(version or "") >= _version_key(least)


def module_for(system_key: str | None):
    """The character map for a system, or None when it has none."""
    return MODULES.get(system_key or "")


def _payload_module(payload: Any):
    """The map a command's payload was built with: a dnd5e payload says so,
    a pf2e one (made before #1399) does not."""
    system = payload.get("system") if isinstance(payload, dict) else None
    return MODULES.get(system or "pf2e", pf2e_character)


def rules_edition(campaign: Any) -> str:
    """The D&D rules a campaign plays (D371): ``"2024"`` unless it says
    ``"2014"``."""
    return dnd5e_character.rules_of(getattr(campaign, "dnd5e_rules", None))


# ── Loading ──────────────────────────────────────────────────────────────────


async def _character(
    db: AsyncSession, campaign_id: uuid.UUID, character_id: uuid.UUID
) -> CampaignCharacter:
    character = await db.get(CampaignCharacter, character_id)
    if character is None or character.campaign_id != campaign_id:
        raise SheetFoundryError(404, "Character not found")
    return character


async def _is_gm(db: AsyncSession, campaign_id: uuid.UUID, user: User) -> bool:
    member = await db.get(CampaignMember, (campaign_id, user.id))
    return member is not None and member.role == MemberRole.gm


async def _may(
    db: AsyncSession, campaign_id: uuid.UUID, character: CampaignCharacter, user: User
) -> bool:
    """A GM of the campaign, or the character's own player."""
    return character.user_id == user.id or await _is_gm(db, campaign_id, user)


async def _ready(db: AsyncSession, campaign_id: uuid.UUID, *, need_module: bool = True):
    ready = await foundry_push.readiness(db, campaign_id)
    if ready.world is None:
        raise SheetFoundryError(409, MSG_NO_WORLD)
    if (
        ready.system_key not in MODULES
        or getattr(ready.adapter, "system_key", None) != ready.system_key
    ):
        raise SheetFoundryError(409, MSG_NOT_PF2E)
    if ready.mismatch:
        raise SheetFoundryError(409, foundry_push._mismatch_message(ready))
    if need_module and not module_ok(ready.world.module_version, ready.system_key):
        raise SheetFoundryError(409, MSG_OLD_MODULE)
    return ready


async def link_for(
    db: AsyncSession, world_id: uuid.UUID, character_id: uuid.UUID
) -> FoundryLink | None:
    return await foundry_push._link_for(
        db, world_id, SOURCE_TYPE, character_id, BUILD_INDEX
    )


#: ``baseline_hash`` after a send Foundry confirmed without reading the actor
#: back (a large character's read-back is left out): both sides agree, and the
#: next build it reports is what they agreed on (#1772).
AWAITS_REPORT = ""


def _differs(link: FoundryLink | None) -> bool:
    """Foundry's build is not the last one both sides agreed on: the hash of
    the build moved, or a consumable was added or removed (D374; their counts
    are play state and never count)."""
    if link is None or link.baseline_hash is None or link.foundry_build_hash is None:
        return False
    if link.baseline_hash == AWAITS_REPORT:
        return False
    if link.foundry_build_hash != link.baseline_hash:
        return True
    return pf2e_character.consumables_differ(link.baseline_build, link.foundry_build)


def _pending(link: FoundryLink | None) -> bool:
    return link is not None and link.baseline_hash is None


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


async def _holder(redis, campaign_id: uuid.UUID) -> bool:
    try:
        return await foundry_push.holder_connected(redis, campaign_id)
    except Exception:  # noqa: BLE001 - redis down reads as "not open"
        return False


async def _open_ctx(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    character: CampaignCharacter,
    user: User,
    *,
    for_update: bool = False,
) -> S.Ctx | None:
    if character.lore_entry_id is None:
        return None
    try:
        return await S.open_page_sheet(
            db, campaign_id, character.lore_entry_id, user, for_update=for_update
        )
    except S.SheetError:
        return None


# ── The state the sheet page reads ───────────────────────────────────────────


async def state(
    db: AsyncSession,
    redis,
    campaign_id: uuid.UUID,
    character_id: uuid.UUID,
    user: User,
) -> dict[str, Any]:
    """``GET .../foundry/sheet``. ``state`` is ``none`` (nothing to show or
    not linked), ``pending`` (linked on Members, no choice yet), ``linked`` or
    ``differs``. ``controls_locked`` is true while a holder is connected and
    the character is linked, chosen, watched and in the world (the sheet's hot
    controls are Foundry's, D369)."""
    character = await _character(db, campaign_id, character_id)
    if not await _may(db, campaign_id, character, user):
        raise SheetFoundryError(403, MSG_NOT_YOURS)
    try:
        ready = await _ready(db, campaign_id, need_module=False)
    except SheetFoundryError:
        return {"available": False}
    old_module = not module_ok(ready.world.module_version, ready.system_key)
    C = MODULES[ready.system_key]
    link = await link_for(db, ready.world.id, character.id)
    connected = await _holder(redis, campaign_id)
    waiting = (
        await foundry_push._active_command(
            db, campaign_id, SOURCE_TYPE, character.id, BUILD_INDEX
        )
        is not None
    )
    # Whether a sheet exists, not only a page (the rc1 live check: a page with
    # no sheet read as having one, so the choice offered "Use Wayside Table's").
    has_sheet = character.lore_entry_id is not None and (
        await db.scalar(
            select(CharacterSheet.id).where(
                CharacterSheet.lore_entry_id == character.lore_entry_id
            )
        )
        is not None
    )
    out: dict[str, Any] = {
        "available": True,
        "character_id": str(character.id),
        "old_module": old_module,
        "connected": connected,
        "waiting": waiting,
        "has_sheet": has_sheet,
        "linked_actor": character.foundry_document_id is not None,
    }
    if character.foundry_document_id is None:
        out["state"] = "none"
        out["can_send"] = has_sheet
        return out
    if _pending(link) or link is None:
        out["state"] = "pending"
        out["observed_at"] = _iso(link.foundry_build_at) if link else None
        out["can_send"] = False
        return out
    out["state"] = "differs" if _differs(link) else "linked"
    out["can_send"] = has_sheet
    out["observed_at"] = _iso(link.foundry_build_at)
    out["play_at"] = _iso(link.play_at)
    out["last_pushed_at"] = _iso(link.last_pushed_at)
    out["report"] = list(link.report or [])[:40]
    out["held"] = (out["state"] == "differs" and _is_held(link)) or _verify_expired(
        link, utcnow()
    )
    from app.services import foundry_members

    out["watched"] = character.foundry_document_id in await watched_ids(db, campaign_id)
    out["in_world"] = await foundry_members.in_world(
        db, campaign_id, character.foundry_document_id, since=link.last_pushed_at
    )
    # Foundry's only while it keeps them: a character it doesn't report on is
    # kept here (#1776).
    out["controls_locked"] = bool(connected) and out["watched"] and out["in_world"]
    if out["state"] == "differs":
        lines = C.diff_lines(link.baseline_build or {}, link.foundry_build or {})
        out["differs"] = {"count": len(lines), "summary": summarise(lines)}
    return out


async def state_for_page(
    db: AsyncSession,
    redis,
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    user: User,
) -> dict[str, Any]:
    """The same state, found from the character's page (the sheet page knows
    its page, not its character). A page nobody plays has none."""
    character = await db.scalar(
        select(CampaignCharacter).where(
            CampaignCharacter.campaign_id == campaign_id,
            CampaignCharacter.lore_entry_id == entry_id,
        )
    )
    if character is None or not await _may(db, campaign_id, character, user):
        return {"available": False}
    return await state(db, redis, campaign_id, character.id, user)


def summarise(lines: list[dict[str, Any]]) -> list[str]:
    """A few short lines for the banner."""
    out: list[str] = []
    for line in lines:
        if line["kind"] == "value" and line["path"] == "level":
            out.insert(0, f"Level {line['from']} → {line['to']}")
    feats = sum(1 for x in lines if x["kind"] == "added" and x.get("field") == "feats")
    if feats:
        out.append(f"{feats} feat added" if feats == 1 else f"{feats} feats added")
    gear = sum(
        1 for x in lines if x["kind"] == "added" and x.get("field") == "inventory"
    )
    if gear:
        out.append(f"{gear} item added" if gear == 1 else f"{gear} items added")
    ranks = sum(
        1
        for x in lines
        if x["kind"] == "value"
        and (".rank" in x["path"] or str(x["path"]).endswith(".prof"))
    )
    if ranks:
        out.append(
            f"{ranks} proficiency changed"
            if ranks == 1
            else f"{ranks} proficiencies changed"
        )
    if not out and lines:
        n = len(lines)
        out.append(f"{n} thing changed" if n == 1 else f"{n} things changed")
    return out[:6]


# ── Send ─────────────────────────────────────────────────────────────────────


async def _compendium_refs(
    db: AsyncSession, ctx: S.Ctx, entries: list[dict], C=pf2e_character
) -> dict[str, dict[str, Any]]:
    """Each row's rules record → ``{compendium, foundry_type}``."""
    ids = {
        i
        for r in entries
        if isinstance(r.get("ref"), dict)
        and (i := S._as_uuid(r["ref"].get("entry_id")))
    }
    out: dict[str, dict[str, Any]] = {}
    if not ids:
        return out
    for rid, rname, source_ref, extra in await db.execute(
        select(
            ReferenceEntry.id,
            ReferenceEntry.name,
            ReferenceEntry.source_ref,
            ReferenceEntry.extra,
        ).where(ReferenceEntry.id.in_(ids))
    ):
        comp = C.compendium_for_item(source_ref)
        ftype = (extra or {}).get("foundry_type")
        out[str(rid)] = {"compendium": comp, "foundry_type": ftype, "name": rname}
    return out


async def _single_refs(
    db: AsyncSession, ctx: S.Ctx, data: dict[str, Any], C=pf2e_character
) -> dict[str, dict[str, str] | None]:
    """The compendium reference of the sheet's class, ancestry, heritage,
    background and deity, found by name among the campaign's rules."""
    out: dict[str, dict[str, str] | None] = {}
    for field in ("ancestry", "heritage", "background", "class", "deity"):
        name = data.get(field)
        out[field] = None
        if not isinstance(name, str) or not name.strip():
            continue
        rows = await search_service.search(
            db,
            system_key=ctx.ref.system_key,
            kind=field,
            campaign_id=ctx.campaign.id,
            user=ctx.user,
            limit=5,
            extra=[func.lower(ReferenceEntry.name) == name.strip().lower()],
        )
        if not rows:
            continue
        source_ref = await db.scalar(
            select(ReferenceEntry.source_ref).where(ReferenceEntry.id == rows[0]["id"])
        )
        out[field] = C.compendium_for_item(source_ref)
    return out


def _check_size(payload: dict[str, Any]) -> None:
    """Every way a build is queued, a waiting one written over included."""
    if len(str(payload).encode("utf-8")) > PAYLOAD_MAX:
        raise SheetFoundryError(422, MSG_TOO_BIG)


async def _payload(
    db: AsyncSession,
    ctx: S.Ctx,
    link_uuid: uuid.UUID,
    *,
    create: bool,
    manual: bool,
    C=pf2e_character,
) -> dict[str, Any]:
    sheet = ctx.sheet
    entries = [dict(r) for r in (sheet.entries or []) if isinstance(r, dict)]
    refs = await _compendium_refs(db, ctx, entries, C)
    rows = []
    for r in entries:
        ref = refs.get(str((r.get("ref") or {}).get("entry_id")), {})
        rows.append(
            {
                "id": r.get("id"),
                "field": r.get("field"),
                # A row linked to a rules record keeps no name of its own
                # when it is the record's: the record's is the row's.
                "name": r.get("name") or ref.get("name"),
                "fields": r.get("fields") or {},
                "runes": ((r.get("overrides") or {}).get("runes") or None),
                "compendium": ref.get("compendium"),
                "foundry_type": ref.get("foundry_type"),
            }
        )
    data = dict(sheet.data or {})
    if C is pf2e_character:
        payload = C.character_payload(
            link=str(link_uuid),
            data=data,
            rows=rows,
            singles=await _single_refs(db, ctx, data, C),
            create=create,
            manual=manual,
        )
    else:
        payload = C.character_payload(
            link=str(link_uuid),
            data=data,
            rows=rows,
            create=create,
            rules=rules_edition(ctx.campaign),
        )
    # What the module reads back for the result: the server's own paths.
    payload["read"] = C.build_request()
    return payload


#: Keys a send adds after the build is settled (the target, the one-time
#: adoption): not part of whether the build changed.
PER_SEND_KEYS = ("document_id", "adopt")


def push_hash(payload: dict[str, Any]) -> str:
    """The build a payload carries, for the unchanged short circuit. The same
    for the payload checked before a send and the one stored on its command
    (#1447: the stored one carried ``document_id`` and never matched)."""
    return pf2e_character.payload_hash(
        {k: v for k, v in payload.items() if k not in PER_SEND_KEYS}
    )


def _aim(payload: dict[str, Any], character: CampaignCharacter) -> None:
    """Point a payload at the character's actor. One the GM or the name match
    linked was made in Foundry and may carry no Wayside Table flag yet, whatever
    was chosen for it, so the module is told it may take it on (#1765)."""
    payload["document_id"] = character.foundry_document_id
    if character.foundry_link_source != "sent":
        payload["adopt"] = True


async def send(
    db: AsyncSession,
    redis,
    campaign_id: uuid.UUID,
    character_id: uuid.UUID,
    user: User,
    *,
    force: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    """``POST .../foundry/send``: queue ``create_character`` (no actor yet) or
    ``update_character`` (a chosen link). Returns ``{command, delivery}``."""
    now = now or utcnow()
    character = await _character(db, campaign_id, character_id)
    if not await _may(db, campaign_id, character, user):
        raise SheetFoundryError(403, MSG_NOT_YOURS)
    ready = await _ready(db, campaign_id)
    ctx = await _open_ctx(db, campaign_id, character, user)
    if ctx is None or not ctx.access.can_edit:
        raise SheetFoundryError(409, MSG_NO_SHEET)
    link = await link_for(db, ready.world.id, character.id)
    return await _queue_build(
        db, redis, ready, character, ctx, link, user, force=force, now=now
    )


async def _queue_build(
    db: AsyncSession,
    redis,
    ready,
    character: CampaignCharacter,
    ctx: S.Ctx,
    link: FoundryLink | None,
    user: User,
    *,
    force: bool,
    now: datetime,
    auto: bool = False,
) -> dict[str, Any]:
    """What Send to Foundry and the automatic send share (#1464). An automatic
    send folds into a command still waiting for the world (``coalesced``), and
    says ``busy`` while one is with Foundry, so the caller can try later."""
    campaign_id = character.campaign_id
    delivery = "now" if await _holder(redis, campaign_id) else "waiting"
    existing = await foundry_push._active_command(
        db, campaign_id, SOURCE_TYPE, character.id, BUILD_INDEX, lock=True
    )
    if existing is not None and (
        existing.status != "queued"
        # A character Foundry may have made already: it answers by the
        # command's id, so that one goes again as it was.
        or (existing.kind == "create_character" and existing.attempts)
    ):
        shown = "busy" if auto else delivery
        return {"command": existing, "delivery": shown, "created": False}
    create = character.foundry_document_id is None
    if not create and (link is None or _pending(link)):
        raise SheetFoundryError(409, MSG_CHOOSE)
    link_uuid = link.id if link is not None else uuid.uuid4()
    manual = bool(((link.foundry_build or {}) if link else {}).get("manual"))
    payload = await _payload(
        db, ctx, link_uuid, create=create, manual=manual, C=MODULES[ready.system_key]
    )
    _check_size(payload)
    digest = push_hash(payload)
    if existing is not None:
        # Still waiting for the world: the newer build replaces it.
        if push_hash(existing.payload or {}) != digest:
            if existing.kind == "update_character":
                _aim(payload, character)
            existing.payload = payload
            existing.label = str(
                ctx.sheet.data.get("name") or character.name or "Unnamed"
            )[:200]
            await _commit_one(db)
            # A claim made while this held the command passed it over.
            await foundry_push.publish_nudge(redis, campaign_id)
        shown = "coalesced" if auto else delivery
        return {"command": existing, "delivery": shown, "created": False}
    if link is not None and not force and not create and link.last_push_hash == digest:
        return {"command": None, "delivery": "unchanged", "created": False}
    if create:
        kind = "create_character"
    else:
        kind = "update_character"
        _aim(payload, character)
    command = FoundryCommand(
        campaign_id=campaign_id,
        kind=kind,
        payload=payload,
        source_type=SOURCE_TYPE,
        source_id=character.id,
        source_index=BUILD_INDEX,
        link_id=link.id if link is not None else None,
        label=str(ctx.sheet.data.get("name") or character.name or "Unnamed")[:200],
        status="queued",
        created_by_user_id=user.id,
        created_at=now,
        expires_at=now + foundry_push.COMMAND_LIFETIME,
    )
    db.add(command)
    if link is not None:
        # The last send's report is about that send: a new one starts clean, so
        # the strip never names as missing what this one may bring (#1443).
        # That also ends a wait (D374): Send again is the GM's answer.
        link.report = []
    await _commit_one(db)
    await foundry_push.publish_nudge(redis, campaign_id)
    return {"command": command, "delivery": delivery, "created": True}


# ── What goes by itself (#1464, D374) ────────────────────────────────────────


def _is_held(link: FoundryLink | None) -> bool:
    return link is not None and any(
        isinstance(r, dict) and r.get("kind") == HELD for r in (link.report or [])
    )


def _hold(link: FoundryLink, sheet_id=None, author_id=None) -> None:
    """Hold an automatic send for the GM (D374). The marker remembers which
    sheet waits and whose change it is, so that when Foundry's difference goes
    away by itself (rc5 live check: the items picked up were removed again) the
    waiting send is released instead of silently dropped."""
    rest = [
        r
        for r in (link.report or [])
        if not (isinstance(r, dict) and r.get("kind") == HELD)
    ]
    prior = _held_marker(link) or {}
    marker = {"kind": HELD}
    sheet = str(sheet_id) if sheet_id else prior.get("sheet")
    author = str(author_id) if author_id else prior.get("author")
    if sheet:
        marker["sheet"] = sheet
    if author:
        marker["author"] = author
    link.report = [*rest, marker]


def _held_marker(link: FoundryLink | None) -> dict | None:
    for r in (link.report if link is not None else None) or []:
        if isinstance(r, dict) and r.get("kind") == HELD:
            return r
    return None


def _unhold(link: FoundryLink) -> None:
    if _is_held(link):
        link.report = [
            r
            for r in (link.report or [])
            if not (isinstance(r, dict) and r.get("kind") == HELD)
        ]


def _verifying(link: FoundryLink | None) -> dict | None:
    for r in (link.report if link is not None else None) or []:
        if isinstance(r, dict) and r.get("kind") == VERIFY:
            return r
    return None


def _verify_expired_at(marker: dict, now: datetime) -> bool:
    try:
        at = datetime.fromisoformat(str(marker.get("at")))
    except ValueError:
        return True
    return now - at > timedelta(seconds=VERIFY_SECONDS)


def _verify_expired(link: FoundryLink | None, now: datetime) -> bool:
    """A send asked for a fresh report and none came in time: it is held."""
    marker = _verifying(link)
    return marker is not None and _verify_expired_at(marker, now)


def _set_verifying(link: FoundryLink, sheet_id, author_id, now: datetime) -> None:
    rest = [
        r
        for r in (link.report or [])
        if not (isinstance(r, dict) and r.get("kind") == VERIFY)
    ]
    link.report = [
        *rest,
        {
            "kind": VERIFY,
            "sheet": str(sheet_id),
            "author": str(author_id) if author_id else None,
            "at": now.isoformat(),
        },
    ]


def _clear_verifying(link: FoundryLink) -> dict | None:
    marker = _verifying(link)
    if marker is not None:
        link.report = [r for r in (link.report or []) if r is not marker]
    return marker


async def _ask_for_build(redis, campaign_id: uuid.UUID) -> bool:
    """Ask the holder for a fresh report of every watched character (the same
    note a Refresh leaves: the module sends each build at once, without its
    30 s quiet time). False if the note could not be left."""
    from app.services import foundry_members

    try:
        await foundry_members.ask_for_actors(redis, campaign_id)
    except Exception:  # noqa: BLE001 - then the send is held, never sent stale
        logger.warning("Foundry sheets: a fresh build could not be asked for")
        return False
    return True


async def _linked_character(
    db: AsyncSession, lore_entry_id: uuid.UUID | None
) -> CampaignCharacter | None:
    if lore_entry_id is None:
        return None
    return await db.scalar(
        select(CampaignCharacter).where(
            CampaignCharacter.lore_entry_id == lore_entry_id
        )
    )


async def auto_send(
    db: AsyncSession,
    redis,
    sheet_id: uuid.UUID,
    author_id: uuid.UUID | None,
    *,
    now: datetime | None = None,
    verified: bool = False,
) -> str:
    """A new sheet version, after its commit: send the build as Send to Foundry
    would, for a character that is linked and chosen. Returns what happened
    (for the log and the tests): ``queued``, ``coalesced``, ``unchanged``,
    ``held`` (Foundry has changes nobody has looked at, D374), ``verifying``
    (a fresh report of Foundry's build was asked for; it decides, in
    :func:`store_build`), ``busy`` (a send is with Foundry now), or why
    nothing applies.

    With a GM's world open, a send never goes on a report that may be stale:
    Foundry reports a build change only after 30 s of quiet, so the world is
    asked for a fresh one first (*verified* is the second call, made when it
    has come and still matches)."""
    now = now or utcnow()
    sheet = await db.get(CharacterSheet, sheet_id)
    if sheet is None:
        return "no_sheet"
    character = await _linked_character(db, sheet.lore_entry_id)
    if character is None or character.foundry_document_id is None:
        # Never a first send by itself: making an actor is the GM's call.
        return "not_linked"
    try:
        ready = await _ready(db, character.campaign_id)
    except SheetFoundryError:
        return "not_ready"
    link = await link_for(db, ready.world.id, character.id)
    if link is None or _pending(link):
        return "pending"
    if _differs(link):
        _clear_verifying(link)
        _hold(link, sheet_id, author_id)
        await db.commit()
        return "held"
    user = await db.get(User, author_id) if author_id is not None else None
    if user is None:
        return "no_author"
    ctx = await _open_ctx(db, character.campaign_id, character, user)
    if ctx is None or not ctx.access.can_edit:
        return "no_access"
    if await _already_pushed(db, ready, character, ctx, link):
        # Nothing newer than what Foundry was last sent: no fresh report needed
        # (the convergence check after every result lands here, rc3 check).
        if _clear_verifying(link) is not None:
            await db.commit()
        return "unchanged"
    if verified:
        _clear_verifying(link)
    elif await _holder(redis, character.campaign_id):
        _set_verifying(link, sheet_id, author_id, now)
        await db.commit()
        if not await _ask_for_build(redis, character.campaign_id):
            _clear_verifying(link)
            _hold(link, sheet_id, author_id)
            await db.commit()
            return "held"
        return "verifying"
    try:
        out = await _queue_build(
            db,
            redis,
            ready,
            character,
            ctx,
            link,
            user,
            force=False,
            now=now,
            auto=True,
        )
    except SheetFoundryError as err:
        logger.info("Foundry automatic send not made: %s", err.detail)
        return "refused"
    if out["delivery"] in ("busy", "coalesced", "unchanged"):
        return out["delivery"]
    return "queued"


async def _already_pushed(
    db: AsyncSession,
    ready,
    character: CampaignCharacter,
    ctx: S.Ctx,
    link: FoundryLink,
) -> bool:
    """The sheet as it is now is what Foundry was last sent, and no send of it
    is waiting or with Foundry. The same digest :func:`_queue_build` compares."""
    if link.last_push_hash is None or character.foundry_document_id is None:
        return False
    if await foundry_push._active_command(
        db, character.campaign_id, SOURCE_TYPE, character.id, BUILD_INDEX
    ):
        return False
    manual = bool((link.foundry_build or {}).get("manual"))
    payload = await _payload(
        db, ctx, link.id, create=False, manual=manual, C=MODULES[ready.system_key]
    )
    return push_hash(payload) == link.last_push_hash


def _from_foundry(entry: LoreEntry, world: Any) -> bool:
    """The page's picture was brought in from this world (#1428): its source
    address is on the world's own origin."""
    from urllib.parse import urlsplit

    source = getattr(entry, "image_source_url", None)
    origin = getattr(world, "origin", None)
    if not source or not origin:
        return False
    a, b = urlsplit(source), urlsplit(origin)
    return bool(a.netloc) and (a.scheme, a.netloc.lower()) == (
        b.scheme,
        b.netloc.lower(),
    )


def _is_hero_reset(row: Any) -> bool:
    """The session-start hero point reset (D209): the one ``set_play`` tied to a
    session, queued at ``PLAY_INDEX`` with a ``session_id``. Only it may go
    stale."""
    payload = row.payload if isinstance(row.payload, dict) else {}
    return (
        row.kind == "set_play"
        and getattr(row, "source_index", None) == PLAY_INDEX
        and "session_id" in payload
        and "picture" not in payload
        and "ledger" not in payload
    )


async def auto_picture(
    db: AsyncSession,
    redis,
    entry_id: uuid.UUID,
    author_id: uuid.UUID | None = None,
    *,
    now: datetime | None = None,
) -> str:
    """A character page's picture changed: its linked actor's portrait and
    token follow. A removed picture sends nothing (Foundry keeps its own), and
    a picture that came from Foundry is never sent back.

    Only a picture set by someone who may edit the character (its player, a
    GM) goes: the same gate as the automatic send, checked against whoever
    set the picture as it is now (``image_added_by_id``). A wiki editor who
    isn't one changes the page, not Foundry; a change nobody is known to
    have made sends nothing; a change already replaced by another is
    ``superseded``."""
    from app.foundry.adapters.pf2e import safe_img

    now = now or utcnow()
    entry = await db.get(LoreEntry, entry_id)
    if entry is None or getattr(entry, "deleted_at", None) is not None:
        return "no_page"
    if not entry.image_url:
        return "removed"
    character = await _linked_character(db, entry.id)
    if character is None or character.foundry_document_id is None:
        return "not_linked"
    try:
        ready = await _ready(db, character.campaign_id, need_module=False)
    except SheetFoundryError:
        return "not_ready"
    if _version_key(ready.world.module_version or "") < _version_key(
        PICTURE_MIN_MODULE
    ):
        return "old_module"
    link = await link_for(db, ready.world.id, character.id)
    if link is None or _pending(link):
        return "pending"
    if _from_foundry(entry, ready.world):
        return "from_foundry"
    # The decision is about the picture as it is now, and whoever set *it*:
    # if someone else has replaced it since this change, that change's own
    # run decides, and this one sends nothing.
    setter = getattr(entry, "image_added_by_id", None)
    if author_id is not None and setter != author_id:
        return "superseded"
    user = await db.get(User, setter) if setter is not None else None
    if user is None:
        return "no_author"
    ctx = await _open_ctx(db, character.campaign_id, character, user)
    if ctx is None or not ctx.access.can_edit:
        return "no_access"
    img, own = foundry_push._page_picture(entry, ready.world)
    if not own:
        img = safe_img(img)
    if not img:
        return "no_picture"
    payload = {"values": [], "picture": {"img": img}, "link": str(link.id)}
    _aim(payload, character)
    existing = await foundry_push._active_command(
        db, character.campaign_id, SOURCE_TYPE, character.id, PICTURE_INDEX
    )
    if existing is not None:
        if existing.status != "queued":
            return "busy"
        existing.payload = payload
        await _commit_one(db)
        return "coalesced"
    db.add(
        FoundryCommand(
            campaign_id=character.campaign_id,
            kind="set_play",
            payload=payload,
            source_type=SOURCE_TYPE,
            source_id=character.id,
            source_index=PICTURE_INDEX,
            link_id=link.id,
            label=character.name[:200],
            status="queued",
            created_at=now,
            expires_at=now + foundry_push.COMMAND_LIFETIME,
        )
    )
    await _commit_one(db)
    await foundry_push.publish_nudge(redis, character.campaign_id)
    return "queued"


async def _commit_one(db: AsyncSession) -> None:
    from sqlalchemy.exc import IntegrityError

    try:
        await db.commit()
    except IntegrityError:
        # A second click got there first (the partial unique index): fine.
        await db.rollback()


# ── The result of a send ─────────────────────────────────────────────────────


MISSING_MAX = 50


def _report(
    payload: dict[str, Any],
    sent_data: dict[str, Any],
    seen: dict[str, Any],
    *,
    not_found: Any = None,
    other_edition: Any = None,
    hp_kept: Any = None,
    multiclass: Any = None,
) -> list[dict]:
    """What the page says after a send. ``skipped``: rows that never left
    (nothing to look them up by) and rows Foundry's compendium did not have
    (the module's ``missing``, names only, bounded)."""
    lines: list[dict] = []
    names = [str(n) for n in (payload.get("skipped") or [])[:30]]
    if isinstance(not_found, list):
        names += [
            clean_name
            for n in not_found[:MISSING_MAX]
            if isinstance(n, str) and (clean_name := " ".join(n.split())[:100])
        ]
    seen_names: set[str] = set()
    for name in names:
        if name.casefold() in seen_names:
            continue
        seen_names.add(name.casefold())
        lines.append({"kind": "skipped", "name": name[:100]})
    scalars = (seen or {}).get("scalars") or {}
    for path, theirs in scalars.items():
        ours = sent_data.get(path)
        if (
            ours is not None
            and isinstance(theirs, (int, float))
            and isinstance(ours, (int, float))
            and not isinstance(ours, bool)
            and ours != theirs
        ):
            lines.append(
                {"kind": "differs", "path": path, "ours": ours, "theirs": theirs}
            )
    for note in ((seen or {}).get("notes") or [])[:10]:
        if isinstance(note, str) and "second or an item" in note:
            lines.append({"kind": "note", "text": note[:160]})
    # dnd5e (#1399): what the module found only in the other rules edition
    # (D371), and the levels whose hit points were the class's average (D372).
    if isinstance(other_edition, list) and other_edition:
        names = [
            clean
            for n in other_edition[:MISSING_MAX]
            if isinstance(n, str) and (clean := " ".join(n.split())[:100])
        ]
        if names:
            lines.append(
                {
                    "kind": "other_edition",
                    "rules": "2014" if payload.get("rules") == "2024" else "2024",
                    "names": list(dict.fromkeys(names)),
                }
            )
    # What Foundry kept because the sheet cannot say it (#1770): a level's own
    # roll, and how a character with two classes shares its levels.
    multiclass = multiclass is True
    if multiclass:
        lines.append({"kind": "multiclass"})
    kept = hp_kept if isinstance(hp_kept, list) else []
    for note in payload.get("report_notes") or []:
        if isinstance(note, dict) and note.get("kind") == "hp_average":
            levels = [
                lv
                for lv in note.get("levels") or []
                if isinstance(lv, int) and lv not in kept and not multiclass
            ]
            if levels:
                lines.append({"kind": "hp_average", "levels": levels[:20]})
        # Honey Heist (#1528): a hat Foundry has no key for stays in Wayside Table.
        if isinstance(note, dict) and note.get("kind") == "hat_not_sent":
            hat = " ".join(str(note.get("text") or "").split())[:100]
            if hat:
                lines.append({"kind": "hat_not_sent", "text": hat})
    return lines[:40]


async def on_result(
    db: AsyncSession,
    cmd: FoundryCommand,
    link: FoundryLink | None,
    result: dict[str, Any],
    now: datetime,
) -> None:
    """A finished ``create_character`` / ``update_character``: the character's
    actor, the read-back as both baseline and observed build, the report. The
    caller's transaction."""
    if link is None or cmd.kind not in ("create_character", "update_character"):
        return
    character = await db.get(CampaignCharacter, cmd.source_id)
    if character is not None and result.get("document_id"):
        if character.foundry_document_id != result["document_id"]:
            character.foundry_document_id = result["document_id"]
            character.foundry_link_source = "sent"
    link.last_push_hash = push_hash(cmd.payload)
    C = _payload_module(cmd.payload)
    build = result.get("build")
    projection = None
    if isinstance(build, dict):
        projection = C.validate_projection(C.project_build(build.get("actor") or {}))
    if projection is not None:
        digest = C.build_hash(projection)
        link.foundry_build = projection
        link.foundry_build_hash = digest
        link.foundry_build_at = now
        link.baseline_build = projection
        link.baseline_hash = digest
    else:
        # No read-back: what was kept is from before this send, so the next
        # report sets the baseline (``store_build``), after every such send.
        link.baseline_hash = AWAITS_REPORT
    sheet = None
    if character is not None and character.lore_entry_id is not None:
        sheet = await db.scalar(
            select(CharacterSheet).where(
                CharacterSheet.lore_entry_id == character.lore_entry_id
            )
        )
    # A send finishing must not end another one's wait: an automatic send
    # saved while this one was with Foundry left its marker here, and the
    # fresh report it asked for releases it (rc3 live check: a level-up saved
    # during another send was lost when this report replaced the marker).
    waiting = _verifying(link)
    link.report = _report(
        cmd.payload,
        dict(sheet.data or {}) if sheet else {},
        projection or {},
        not_found=result.get("missing"),
        other_edition=result.get("other_edition"),
        hp_kept=result.get("hp_kept"),
        multiclass=result.get("multiclass"),
    )
    if waiting is not None:
        link.report = [*link.report, waiting]
    # Convergence: if the sheet has moved on since this command was built, one
    # more automatic send follows. It ends at "unchanged" when it hasn't, so it
    # never loops; a failed command never gets here.
    if (
        sheet is not None
        and cmd.created_by_user_id is not None
        and not _pending(link)
        and not _is_held(link)
    ):
        from app.services import foundry_autosend

        foundry_autosend.note_followup(db, sheet.id, cmd.created_by_user_id)


# ── What the module reports ──────────────────────────────────────────────────


def watch_frame(
    adapter_ready: bool, actor_ids: list[str], system_key: str = "pf2e"
) -> dict[str, Any] | None:
    """The ``watch`` request: the linked actors and the paths to read."""
    C = module_for(system_key)
    if not adapter_ready or not actor_ids or C is None:
        return None
    return {
        "type": "request",
        "name": "watch",
        "actors": [{"id": i} for i in actor_ids[:MAX_WATCHED]],
        "play": C.watch_request(),
        "build": C.build_request(),
    }


async def watched_ids(db: AsyncSession, campaign_id: uuid.UUID) -> list[str]:
    """The actors the module reports on, 20 at most: the characters being
    played now before the ones put aside."""
    rows = await db.scalars(
        select(CampaignCharacter.foundry_document_id)
        .where(
            CampaignCharacter.campaign_id == campaign_id,
            CampaignCharacter.foundry_document_id.is_not(None),
        )
        .order_by(
            CampaignCharacter.is_active.desc(), CampaignCharacter.foundry_document_id
        )
    )
    return [r for r in rows if r][:MAX_WATCHED]


async def _character_by_actor(
    db: AsyncSession, campaign_id: uuid.UUID, actor_id: Any
) -> CampaignCharacter | None:
    if not isinstance(actor_id, str) or not 0 < len(actor_id) <= 64:
        return None
    return await db.scalar(
        select(CampaignCharacter).where(
            CampaignCharacter.campaign_id == campaign_id,
            CampaignCharacter.foundry_document_id == actor_id,
        )
    )


async def store_build(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    world_id: uuid.UUID,
    data: Any,
    now: datetime,
    system_key: str = "pf2e",
) -> bool:
    """A ``character_build`` event: keep the observed build of a linked
    character. True when stored. Never changes the sheet."""
    C = module_for(system_key)
    if C is None:
        return False
    if not isinstance(data, dict) or not isinstance(data.get("actor"), dict):
        return False
    character = await _character_by_actor(db, campaign_id, data.get("id"))
    if character is None:
        return False
    projection = C.validate_projection(C.project_build(data["actor"]))
    if projection is None:
        return False
    link = await link_for(db, world_id, character.id)
    digest = C.build_hash(projection)
    if link is None:
        link = FoundryLink(
            id=uuid.uuid4(),
            campaign_id=campaign_id,
            world_id=world_id,
            source_type=SOURCE_TYPE,
            source_id=character.id,
            source_index=BUILD_INDEX,
            document_type="Actor",
            document_id=character.foundry_document_id,
        )
        db.add(link)
    link.document_id = character.foundry_document_id
    link.foundry_build = projection
    link.foundry_build_hash = digest
    link.foundry_build_at = now
    if link.baseline_hash == AWAITS_REPORT:
        link.baseline_build = projection
        link.baseline_hash = digest
    marker = _clear_verifying(link) if not _pending(link) else None
    release = None
    if marker is not None:
        # The fresh report a waiting automatic send asked for: it goes only if
        # Foundry's build still matches the one both sides agreed on, and in
        # time; otherwise the send is held for the GM (D374).
        if _differs(link) or _verify_expired_at(marker, now):
            _hold(link, marker.get("sheet"), marker.get("author"))
        else:
            release = (marker.get("sheet"), marker.get("author"))
    elif not _pending(link) and _is_held(link) and not _differs(link):
        # Foundry's difference went away by itself (what was picked up was
        # removed again): nothing is left for the GM to look at, so the send
        # that waited goes, through the same checked path as any release.
        held = _held_marker(link) or {}
        _unhold(link)
        if held.get("sheet") and held.get("author"):
            release = (held["sheet"], held["author"])
    await db.flush()
    if not _pending(link):
        # The party ledger follows what Foundry reports (#1464, D374): coins it
        # changed become ledger entries, items it shows become suggestions.
        from app.services import foundry_ledger

        try:
            async with db.begin_nested():
                await foundry_ledger.observe(
                    db, character, link, data["actor"], system_key, now
                )
        except Exception:  # noqa: BLE001 - the build is stored all the same
            logger.warning("Foundry ledger: a report could not be compared")
    if release is not None:
        # Noted last: the ledger's savepoint above ends with session events
        # that would forget anything noted before it.
        from app.services import foundry_autosend

        foundry_autosend.note_verified(db, *release)
    return True


# ── The pull: play state ─────────────────────────────────────────────────────


def _cur(res: dict, path: str) -> Any:
    raw = res.get(path)
    return raw.get("current") if isinstance(raw, dict) else raw


def play_ops(
    ctx: S.Ctx,
    sheet: CharacterSheet,
    play: dict[str, Any],
    values: dict[str, Any],
    tracks: dict[str, int] | None = None,
    *,
    in_step: bool = False,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """The ops that bring the sheet's hot half to *play*, only where it
    differs, and the new ``hp`` resource when it differs (written directly: its
    bound is Foundry's maximum as well as the sheet's).

    *in_step*: Foundry's build is the one both sides last agreed on, so its
    maximum is the character's (D367: Foundry owns hit points) and bounds the
    current; the sheet's own can be wrong, as when a campaign has no rules
    pack to give the class a hit die (rc1 live check: 20 / 37 read as 16).
    Out of step, the sheet's maximum bounds it instead (#1443)."""
    res = sheet.resources or {}
    fields = ctx.fields
    ops: list[dict[str, Any]] = []

    def resource(path: str, value: Any) -> None:
        spec = fields.get(path) or {}
        if (
            spec.get("type") == "resource"
            and value is not None
            and _cur(res, path) != value
        ):
            ops.append({"op": "set", "path": path, "value": value})

    hero = play.get("hero")
    resource("hero", hero)
    resource("focus", play.get("focus"))
    for slot, left in (play.get("slots") or {}).items():
        resource(f"slots.{slot}.left", left)
    # dnd5e (#1399): spell and pact slots by sheet path, only where the sheet
    # has slots of that level (a hidden resource is never written).
    for path, left in (play.get("resources") or {}).items():
        if isinstance(path, str) and (values.get(f"{path}.max") or 0) > 0:
            resource(path, left)
    for track in tracks if tracks is not None else C.TRACKS:
        spec = fields.get(track) or {}
        if spec.get("type") != "track":
            continue
        want = (play.get("tracks") or {}).get(track, 0)
        if (_cur(res, track) or 0) != want:
            ops.append({"op": "set", "path": track, "value": want})
    have = res.get("conditions") if isinstance(res.get("conditions"), dict) else {}
    want_c = play.get("conditions") or {}
    for slug, value in want_c.items():
        cur = have.get(slug)
        if not isinstance(cur, dict) or cur.get("value") != value:
            ops.append(
                {"op": "set", "path": f"conditions.{slug}", "value": {"value": value}}
            )
    for slug in have:
        if slug not in want_c:
            ops.append({"op": "reset", "path": f"conditions.{slug}"})
    hp_new = None
    hp = play.get("hp") or {}
    if "current" in hp:
        old = res.get("hp") if isinstance(res.get("hp"), dict) else {}
        # The sheet's own maximum bounds it: Foundry's can be another level's
        # (a level-up not brought in yet), and 71 / 68 reads as broken (#1443).
        sheet_max = values.get("hp.max")
        foundry_max = hp.get("max")
        if in_step and isinstance(foundry_max, (int, float)) and foundry_max > 0:
            mx = foundry_max
        elif isinstance(sheet_max, (int, float)) and sheet_max > 0:
            mx = sheet_max
        else:
            mx = max(
                [v for v in (hp.get("max"),) if isinstance(v, (int, float))]
                or [hp["current"]]
            )
        current = max(0, min(hp["current"], mx))
        temp = hp.get("temp", old.get("temp") or 0)
        if old.get("current") != current or (old.get("temp") or 0) != temp:
            hp_new = {**old, "current": current, "temp": temp}
            if not temp:
                hp_new.pop("temp", None)
    return ops, hp_new


def _spent_rows(
    rows: list[dict[str, Any]], ranks: dict[int, list[int]]
) -> dict[str, bool]:
    """Which rows of one prepared spell are spent: ``{row id: spent}``. *ranks*
    is what Foundry has, ``{rank: [spent, prepared]}``. A row that stands for
    several prepared copies is spent when none is left, and of several alike
    the ones already marked stay the marked ones."""

    def rank_of(row: dict[str, Any]) -> Any:
        return (row.get("fields") or {}).get("rank")

    if all(rank_of(r) in ranks for r in rows):
        groups = [
            ([r for r in rows if rank_of(r) == rank], counts)
            for rank, counts in ranks.items()
        ]
    else:  # ranks the two sides don't share: the name's own total
        total = [sum(c[i] for c in ranks.values()) for i in (0, 1)]
        groups = [(rows, total)]
    out: dict[str, bool] = {}
    for group, (spent, prepared) in groups:
        n = min(spent, max(0, len(group) - (prepared - spent)))
        marked_first = sorted(
            group, key=lambda r: not (r.get("fields") or {}).get("expended")
        )
        out.update({r["id"]: i < n for i, r in enumerate(marked_first)})
    return out


def _stack_rows(rows: list[dict[str, Any]], stacks: list[int]) -> dict[str, int]:
    """Foundry's stacks of one consumable handed out to the sheet's rows of that
    name: ``{row id: quantity}``. The rows always add up to what Foundry has. A
    row whose count hasn't moved keeps its stack; a stack too many goes on the
    last row, and a row too many is empty."""
    left = list(stacks)
    out: dict[str, int] = {}
    if len(rows) > 1:
        for row in rows:
            n = (row.get("fields") or {}).get("qty")
            if n in left:
                left.remove(n)
                out[row["id"]] = n
    for row in rows:
        if row["id"] not in out:
            out[row["id"]] = left.pop(0) if left else 0
    if left:
        out[rows[-1]["id"]] += sum(left)
    return out


def row_ops(
    ctx: S.Ctx, sheet: CharacterSheet, play: dict[str, Any]
) -> list[dict[str, Any]]:
    """Hot columns of rows: a prepared spell's ``expended`` and a consumable's
    ``qty``, matched to the sheet's rows by kind and name, and shared out where
    several rows have the same name (#1771). A row whose name the report
    doesn't hold is left alone."""
    hot = S.hot_columns(ctx.definition, linked=True)
    spent = play.get("expended") or {}
    qty = play.get("qty") or {}
    spells: dict[str, list[dict[str, Any]]] = {}
    stacks: dict[str, list[dict[str, Any]]] = {}
    for row in sheet.entries or []:
        if not isinstance(row, dict):
            continue
        field, key = row.get("field"), C.norm_name(str(row.get("name") or ""))
        if field == "spells" and key in spent:
            if (row.get("fields") or {}).get("prepared"):
                spells.setdefault(key, []).append(row)
        elif field == "inventory" and key in qty:
            stacks.setdefault(key, []).append(row)
    ops: list[dict[str, Any]] = []

    def put(row: dict[str, Any], column: str, value: Any) -> None:
        ops.append(
            {
                "path": row["field"],
                "row": row["id"],
                "column": column,
                "op": "set",
                "value": value,
            }
        )

    if "expended" in hot.get("spells", set()):
        for key, rows in spells.items():
            want = _spent_rows(rows, spent[key])
            for row in rows:
                if bool((row.get("fields") or {}).get("expended")) != want[row["id"]]:
                    put(row, "expended", want[row["id"]])
    if "qty" in hot.get("inventory", set()):
        for key, rows in stacks.items():
            counts = _stack_rows(rows, qty[key])
            for row in rows:
                if (row.get("fields") or {}).get("qty") != counts[row["id"]]:
                    put(row, "qty", counts[row["id"]])
    return ops


def _system_ctx(ctx: S.Ctx) -> S.Ctx:
    ctx.access = S.Access(role="system", can_rest=True)
    return ctx


async def apply_play(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    world_id: uuid.UUID,
    data: Any,
    now: datetime,
    system_key: str = "pf2e",
) -> tuple[int, int]:
    """A ``character_play`` event: each linked, chosen character's hot half
    brought to what Foundry says. Returns ``(received, written)``. No
    version; ``resources_rev`` bumps only when something changed."""
    C = module_for(system_key)
    if C is None:
        return 0, 0
    if not isinstance(data, dict) or not isinstance(data.get("actors"), list):
        return 0, 0
    received = written = 0
    for item in data["actors"][:MAX_PLAY_ACTORS]:
        if not isinstance(item, dict) or not isinstance(item.get("actor"), dict):
            continue
        received += 1
        character = await _character_by_actor(db, campaign_id, item.get("id"))
        if character is None or character.lore_entry_id is None:
            continue
        link = await link_for(db, world_id, character.id)
        if link is None or _pending(link):
            continue  # the choice is not made: nothing is pulled (D367)
        sheet = await db.scalar(
            select(CharacterSheet)
            .where(
                CharacterSheet.lore_entry_id == character.lore_entry_id,
                CharacterSheet.entity_kind == "character",
                CharacterSheet.status == "active",
            )
            .with_for_update(of=CharacterSheet)
            .execution_options(populate_existing=True)
        )
        if sheet is None:
            continue
        try:
            async with db.begin_nested():
                if await _write_play(
                    db, campaign_id, sheet, character, item["actor"], link, now, C
                ):
                    written += 1
        except Exception as exc:  # noqa: BLE001 - one bad actor never costs the batch
            # The kind of failure, and which sheet paths a refusal named: never a
            # value, never a name.
            paths = [e.get("path") for e in (getattr(exc, "errors", None) or [])]
            logger.warning(
                "Foundry play state could not be written for one actor: %s %s",
                type(exc).__name__,
                paths[:6],
            )
    return received, written


def has_hit_points(play: dict[str, Any]) -> bool:
    """False for the play state of an actor with no maximum hit points: one
    not built yet in Foundry (no class or ancestry). Its zeros say nothing
    about the character, and would empty the sheet (#1440)."""
    mx = (play.get("hp") or {}).get("max")
    return isinstance(mx, (int, float)) and mx > 0


async def _write_play(
    db, campaign_id, sheet, character, actor, link, now, C=pf2e_character
) -> bool:
    from app.models.campaign import Campaign

    campaign = await db.get(Campaign, campaign_id)
    entry = await db.get(LoreEntry, sheet.lore_entry_id)
    if campaign is None or entry is None:
        return False
    ref = await defs.get_ref(db, sheet.definition_id)
    if ref is None:
        return False
    cd = await defs.compiled(db, ref)
    ctx = S.Ctx(
        sheet=sheet,
        entry=entry,
        campaign=campaign,
        roster=None,  # type: ignore[arg-type]
        # Nobody reads what this writes; apply_resources builds a reader for its
        # answer all the same, and a GM's sees everything.
        viewer=Viewer(user_id=uuid.UUID(int=0), is_member=True, is_gm=True),
        user=None,  # type: ignore[arg-type]
        is_owner=False,
        access=S.Access(role="system", can_rest=True),
        ref=ref,
        cd=cd,
        foundry_linked=True,
    )
    ctx = await S.with_ext(db, ctx)
    play = C.play_state(actor)
    if not has_hit_points(play):
        return False
    resolved = await S.resolve_entries(db, campaign_id, sheet.entries or [])
    values = S.run(ctx, S._state(sheet), resolved).get("values") or {}
    ops, hp_new = play_ops(
        ctx, sheet, play, values, tracks=C.TRACKS, in_step=not _differs(link)
    )
    ops += row_ops(ctx, sheet, play)
    link.play_at = now
    if hp_new is not None:
        res = copy.deepcopy(sheet.resources or {})
        res["hp"] = hp_new
        sheet.resources = res
        await db.flush()
    if ops:
        await S.apply_resources(db, ctx, ops)
    elif hp_new is not None:
        sheet.resources_rev = (sheet.resources_rev or 0) + 1
        await db.flush()
        state = S._state(sheet)
        await S.write_projection(db, ctx, state, S.run(ctx, state, resolved))
    res = copy.deepcopy(sheet.resources or {})
    res["_foundry"] = {"at": now.isoformat()}
    sheet.resources = res
    await db.flush()
    return bool(ops) or hp_new is not None


# ── The first-link choice and Update from Foundry ────────────────────────────


def _mapping(ctx: S.Ctx | None) -> dict[str, Any]:
    m = ((ctx.definition.get("imports") or {}).get("foundry") if ctx else None) or {}
    return {**importer.DEFAULT_MAPPING, **m}


def baseline_names(
    projection: dict[str, Any] | None, mapping: dict[str, Any]
) -> dict[str, set[tuple[str, str]]]:
    """``{sheet list: {(kind, normalised name)}}`` of what Foundry had at the
    last sync, for the three-way merge (a row there and not now is removed)."""
    out: dict[str, set[tuple[str, str]]] = {}
    if not projection:
        return out
    lists = mapping.get("lists", {})
    kinds = mapping.get("kinds", {})
    for bucket, rows in (projection.get("lists") or {}).items():
        field = lists.get(bucket)
        if not field:
            continue
        out.setdefault(field, set()).update(
            (kinds.get(bucket, "item"), C.norm_name(r["name"])) for r in rows
        )
    return out


def _row_sig(row: dict[str, Any]) -> tuple:
    return (C.norm_name(str(row.get("name") or "")), repr(row.get("fields") or {}))


def changed_since(
    projection: dict[str, Any], baseline: dict[str, Any] | None
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """``(what to read in, what was removed)`` for Update from Foundry (#1440).

    Only what changed in Foundry since *baseline* (the last sync) is read in:
    a value or row Foundry still has as it was is left out, so the sheet keeps
    its own, and lores go only when they changed. The second half is the
    baseline cut down to the rows Foundry no longer has, for the import's
    three-way removal. No baseline (the first-link choice "Keep Foundry's"):
    the whole projection, and nothing removed."""
    if not baseline:
        return projection, None
    out = dict(projection)
    before = baseline.get("scalars") or {}
    out["scalars"] = {
        k: v
        for k, v in (projection.get("scalars") or {}).items()
        if k == "name" or before.get(k) != v
    }
    if (projection.get("lores") or []) == (baseline.get("lores") or []):
        out.pop("lores", None)
    now_lists = projection.get("lists") or {}
    was_lists = baseline.get("lists") or {}
    out["lists"] = {}
    gone: dict[str, list] = {}
    for bucket in set(now_lists) | set(was_lists):
        now = [r for r in now_lists.get(bucket) or [] if isinstance(r, dict)]
        was = [r for r in was_lists.get(bucket) or [] if isinstance(r, dict)]
        was_sigs = {_row_sig(r) for r in was}
        now_names = {C.norm_name(str(r.get("name") or "")) for r in now}
        fresh = [r for r in now if _row_sig(r) not in was_sigs]
        if fresh:
            out["lists"][bucket] = fresh
        left = [
            r for r in was if C.norm_name(str(r.get("name") or "")) not in now_names
        ]
        if left:
            gone[bucket] = left
    # Consumables are play state once sent: only one new since the last sync.
    extras = dict(projection.get("extras") or {})
    if "consumables" in extras:
        had = {
            C.norm_name(str(r.get("name") or ""))
            for r in ((baseline.get("extras") or {}).get("consumables") or [])
            if isinstance(r, dict)
        }
        extras["consumables"] = [
            r
            for r in extras["consumables"]
            if isinstance(r, dict) and C.norm_name(str(r.get("name") or "")) not in had
        ]
        out["extras"] = extras
    # A consumable Foundry no longer carries is removed from the sheet too
    # (D374): presence is build, only the count is play state.
    still = {
        C.norm_name(str(r.get("name") or ""))
        for r in ((projection.get("extras") or {}).get("consumables") or [])
        if isinstance(r, dict)
    }
    dropped = [
        r
        for r in ((baseline.get("extras") or {}).get("consumables") or [])
        if isinstance(r, dict) and C.norm_name(str(r.get("name") or "")) not in still
    ]
    if dropped:
        gone["inventory"] = list(gone.get("inventory") or []) + dropped
    return out, {"lists": gone}


async def _link_checked(
    db: AsyncSession, campaign_id: uuid.UUID, character: CampaignCharacter
) -> tuple[Any, FoundryLink]:
    ready = await _ready(db, campaign_id, need_module=False)
    if character.foundry_document_id is None:
        raise SheetFoundryError(409, MSG_NOT_LINKED)
    link = await link_for(db, ready.world.id, character.id)
    if link is None or link.foundry_build is None:
        raise SheetFoundryError(409, MSG_NOTHING_HEARD)
    return ready, link


SINGLE_FIELDS = ("ancestry", "heritage", "background", "class", "deity")


def what_a_send_changes(
    lines: list[dict[str, Any]], foundry_build: dict[str, Any]
) -> tuple[list[dict[str, Any]], list[str]]:
    """The first-link preview held to what "Keep Wayside Table's" will really
    write to an actor Wayside Table did not make (#1440), and why the rest is
    left out, as note keys the page words:

    - ``abilities``: its ability scores stay Foundry's (D369: an actor built
      from boosts is never switched to typed scores);
    - ``kept:<field>``: it keeps its own class, ancestry, heritage, background
      or deity (one is never stacked beside another);
    - ``kept_items``: rows only Foundry has stay (only what Wayside Table made is
      ever removed).
    """
    have = foundry_build.get("scalars") or {}
    kept = [f for f in SINGLE_FIELDS if have.get(f)]
    out: list[dict[str, Any]] = []
    notes: list[str] = []

    def note(key: str) -> None:
        if key not in notes:
            notes.append(key)

    for line in lines:
        path = str(line.get("path") or "")
        if line["kind"] == "value" and path.startswith("abilities."):
            note("abilities")
            continue
        single = next((f for f in kept if path == f or path.startswith(f + ".")), None)
        if single is None and path == "speed.base" and "ancestry" in kept:
            single = "ancestry"
        if line["kind"] == "value" and single:
            note(f"kept:{single}")
            continue
        if line["kind"] == "removed":
            note("kept_items")
            continue
        out.append(line)
    return out, notes


async def choose(
    db: AsyncSession,
    redis,
    campaign_id: uuid.UUID,
    character_id: uuid.UUID,
    user: User,
    *,
    choice: str,
    confirm: bool,
    expected_version: int | None,
) -> dict[str, Any]:
    """``POST .../foundry/choose``: the one-time choice, the preview first."""
    character = await _character(db, campaign_id, character_id)
    if not await _may(db, campaign_id, character, user):
        raise SheetFoundryError(403, MSG_NOT_YOURS)
    ready, link = await _link_checked(db, campaign_id, character)
    if not _pending(link):
        raise SheetFoundryError(409, MSG_CHOSEN)
    if choice == "foundry":
        return await _read_in(
            db,
            campaign_id,
            character,
            link,
            user,
            commit=confirm,
            expected_version=expected_version,
            baseline=None,
        )
    ctx = await _open_ctx(db, campaign_id, character, user)
    if ctx is None or not ctx.access.can_edit:
        raise SheetFoundryError(409, MSG_NO_SHEET)
    C = MODULES[ready.system_key]
    preview = what_a_send_changes if C is pf2e_character else C.what_a_send_changes
    sheet_p = C.sheet_projection(ctx.sheet.data or {}, ctx.sheet.entries or [])
    lines, notes = preview(
        C.diff_lines(link.foundry_build or {}, sheet_p), link.foundry_build or {}
    )
    if not confirm:
        return {
            "choice": "quest_board",
            "committed": False,
            "lines": lines[:200],
            "summary": summarise(lines),
            "notes": notes,
        }
    # Queue the update with adopt: the module may update an actor that carries
    # no Wayside Table flag, only when told to and only a character.
    await _ready(db, campaign_id)
    payload = await _payload(db, ctx, link.id, create=False, manual=False, C=C)
    _check_size(payload)
    payload["document_id"] = character.foundry_document_id
    payload["adopt"] = True
    existing = await foundry_push._active_command(
        db, campaign_id, SOURCE_TYPE, character.id, BUILD_INDEX, lock=True
    )
    if existing is not None and existing.status != "queued":
        # Saying "sent" here would leave the choice unmade and nobody told.
        raise SheetFoundryError(409, MSG_ON_ITS_WAY)
    now = utcnow()
    command = existing or FoundryCommand(
        campaign_id=campaign_id,
        source_type=SOURCE_TYPE,
        source_id=character.id,
        source_index=BUILD_INDEX,
        status="queued",
        created_by_user_id=user.id,
        created_at=now,
    )
    # One still waiting carries this choice instead of what it had.
    command.kind = "update_character"
    command.payload = payload
    command.link_id = link.id
    command.label = str(ctx.sheet.data.get("name") or character.name)[:200]
    command.expires_at = now + foundry_push.COMMAND_LIFETIME
    db.add(command)
    # Chosen: the baseline is what Foundry has now, so nothing "differs".
    link.baseline_build = link.foundry_build
    link.baseline_hash = link.foundry_build_hash
    link.report = []
    await _commit_one(db)
    await foundry_push.publish_nudge(redis, campaign_id)
    return {
        "choice": "quest_board",
        "committed": True,
        "lines": lines[:200],
        "summary": summarise(lines),
        "notes": notes,
    }


async def _read_in(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    character: CampaignCharacter,
    link: FoundryLink,
    user: User,
    *,
    commit: bool,
    expected_version: int | None,
    baseline: dict[str, Any] | None,
) -> dict[str, Any]:
    projection, removed = changed_since(link.foundry_build or {}, baseline)
    mapping_ctx = await _open_ctx(db, campaign_id, character, user)
    mapping = _mapping(mapping_ctx)
    document_id = character.foundry_document_id

    def read(m):
        return importer.from_projection(projection, m, document_id=document_id)

    try:
        out = await sheet_import.run(
            db,
            campaign_id,
            character.lore_entry_id,
            user,
            read,
            commit=commit,
            expected_version=expected_version,
            character_id=character.id if character.lore_entry_id is None else None,
            for_user_id=character.user_id if character.lore_entry_id is None else None,
            source=importer.SOURCE,
            baseline=baseline_names(removed, mapping) if removed else None,
        )
    except S.SheetError as err:
        raise SheetFoundryError(err.status, err.detail) from err
    if commit:
        link.baseline_build = link.foundry_build
        link.baseline_hash = link.foundry_build_hash
        link.foundry_build_at = link.foundry_build_at or utcnow()
        was_held = _is_held(link)
        _unhold(link)
        sheet_id = mapping_ctx.sheet.id if mapping_ctx is not None else None
        await db.commit()
        if was_held and sheet_id is not None:
            # D374: Foundry's changes are on the sheet now, so the change made
            # here that waited for them goes (the unchanged check still holds).
            await off_loop(_queue_auto_send, sheet_id, user.id)
    return out


def _queue_auto_send(sheet_id: uuid.UUID, author_id: uuid.UUID) -> None:
    """Publishes: call it through ``off_loop`` (#841)."""
    try:
        from app.tasks import foundry_tasks

        foundry_tasks.auto_send_sheet.delay(str(sheet_id), str(author_id))
    except Exception:  # noqa: BLE001 - Send again still works
        logger.warning("Foundry automatic send could not be queued")


async def diff(
    db: AsyncSession, campaign_id: uuid.UUID, character_id: uuid.UUID, user: User
) -> dict[str, Any]:
    character = await _character(db, campaign_id, character_id)
    if not await _may(db, campaign_id, character, user):
        raise SheetFoundryError(403, MSG_NOT_YOURS)
    _ready_, link = await _link_checked(db, campaign_id, character)
    C = module_for(getattr(_ready_, "system_key", None)) or pf2e_character
    lines = C.diff_lines(link.baseline_build or {}, link.foundry_build or {})
    return {
        "hash": link.foundry_build_hash,
        "observed_at": _iso(link.foundry_build_at),
        "lines": lines[:200],
        "summary": summarise(lines),
    }


async def update_from_foundry(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    character_id: uuid.UUID,
    user: User,
    *,
    expected_version: int | None,
    expected_hash: str | None,
    confirm: bool,
) -> dict[str, Any]:
    """``POST .../foundry/update``: Foundry's build as a new version."""
    character = await _character(db, campaign_id, character_id)
    if not await _may(db, campaign_id, character, user):
        raise SheetFoundryError(403, MSG_NOT_YOURS)
    _ready_, link = await _link_checked(db, campaign_id, character)
    if _pending(link):
        raise SheetFoundryError(409, MSG_CHOOSE)
    if expected_hash is not None and expected_hash != link.foundry_build_hash:
        raise SheetFoundryError(409, MSG_MOVED)
    return await _read_in(
        db,
        campaign_id,
        character,
        link,
        user,
        commit=confirm,
        expected_version=expected_version,
        baseline=link.baseline_build,
    )


# ── Session start: hero points (D209, [S6]) ──────────────────────────────────


async def linked_actor_for_reset(
    db: AsyncSession, sheet: CharacterSheet
) -> tuple[CampaignCharacter, FoundryLink] | None:
    """The character and link when this sheet is a *chosen* link to an actor
    (its hot half is Foundry's), else None."""
    character = await db.scalar(
        select(CampaignCharacter).where(
            CampaignCharacter.lore_entry_id == sheet.lore_entry_id,
            CampaignCharacter.foundry_document_id.is_not(None),
        )
    )
    if character is None:
        return None
    link = await db.scalar(
        select(FoundryLink).where(
            FoundryLink.source_type == SOURCE_TYPE,
            FoundryLink.source_id == character.id,
            FoundryLink.source_index == BUILD_INDEX,
        )
    )
    if link is None or _pending(link):
        return None
    return character, link


async def queue_hero_reset(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    character: CampaignCharacter,
    link: FoundryLink,
    session_id: uuid.UUID,
    value: int,
    now: datetime | None = None,
) -> bool:
    """Queue the ``set_play`` for one session's hero point reset. One per
    character at a time (the queue's unique index); the caller's transaction."""
    now = now or utcnow()
    payload = C.hero_reset_command(
        character.foundry_document_id, value, str(session_id)
    )
    waiting = await foundry_push._active_command(
        db, campaign_id, SOURCE_TYPE, character.id, PLAY_INDEX
    )
    if waiting is not None:
        # A reset still waiting for a closed world is the older session's: the
        # newer one replaces it (one waiting reset per character).
        if waiting.status == "queued" and waiting.payload != payload:
            waiting.payload = payload
            await db.flush()
        return False
    db.add(
        FoundryCommand(
            campaign_id=campaign_id,
            kind="set_play",
            payload=payload,
            source_type=SOURCE_TYPE,
            source_id=character.id,
            source_index=PLAY_INDEX,
            link_id=link.id,
            label=character.name[:200],
            status="queued",
            expires_at=now + timedelta(days=foundry_push.COMMAND_LIFETIME.days),
            created_at=now,
        )
    )
    await db.flush()
    return True


async def drop_stale_resets(
    db: AsyncSession, campaign_id: uuid.UUID, claimed: list, now: datetime
) -> list:
    """Before a claimed batch goes to the holder: a ``set_play`` whose session is
    no longer in progress is dropped, never applied (a reset left waiting for a
    closed world must not fire at the next session's opening). Returns the rest."""
    from app.models.session import Session, SessionStatus

    keep = []
    for row in claimed:
        if not _is_hero_reset(row):
            # Only the session-start hero point reset belongs to a session. A
            # portrait, a ledger change (#1464) or anything else is never stale.
            keep.append(row)
            continue
        raw = (
            (row.payload or {}).get("session_id")
            if isinstance(row.payload, dict)
            else None
        )
        live = False
        try:
            sid = uuid.UUID(str(raw))
            session = await db.get(Session, sid)
            live = (
                session is not None
                and session.campaign_id == campaign_id
                and session.status == SessionStatus.in_progress
            )
        except ValueError:
            live = False
        if live:
            keep.append(row)
            continue
        await db.execute(
            update(FoundryCommand)
            .where(FoundryCommand.id == row.id)
            .values(
                status="cancelled",
                done_at=now,
                error_code="stale",
                error="That session is over, so the reset was not sent.",
            )
        )
    return keep


async def erase_character_links(
    db: AsyncSession, character_ids: list[uuid.UUID]
) -> None:
    """Erasure of a member: their characters' links and waiting commands go
    (the actor in Foundry is the table's and stays)."""
    from sqlalchemy import delete, update

    if not character_ids:
        return
    await db.execute(
        update(FoundryCommand)
        .where(
            FoundryCommand.source_type == SOURCE_TYPE,
            FoundryCommand.source_id.in_(character_ids),
            FoundryCommand.status.in_(ACTIVE),
        )
        .values(status="cancelled")
    )
    await db.execute(
        delete(FoundryLink).where(
            FoundryLink.source_type == SOURCE_TYPE,
            FoundryLink.source_id.in_(character_ids),
        )
    )


async def erase_member_character_links(
    db: AsyncSession, user_id: uuid.UUID, campaign_id: uuid.UUID | None = None
) -> None:
    """The same for every character a person has, in one campaign or in all of
    them. Called before their membership goes: the characters go with it, and
    nothing in the database ties a link to its character (#1583)."""
    from sqlalchemy import select

    from app.models.campaign_character import CampaignCharacter

    query = select(CampaignCharacter.id).where(CampaignCharacter.user_id == user_id)
    if campaign_id is not None:
        query = query.where(CampaignCharacter.campaign_id == campaign_id)
    await erase_character_links(db, list(await db.scalars(query)))


async def reset_link(db: AsyncSession, character_id: uuid.UUID) -> None:
    """Members relinked or unlinked the character: the sheet link and its
    choice go with the old actor (the new one is asked about afresh), and so
    does what was still on its way to it, or a late answer would bring the old
    actor back (#1769). Its coins need no other home: the first report after
    the next link opens the ledger afresh."""
    from sqlalchemy import and_, delete, or_

    await db.execute(
        update(FoundryCommand)
        .where(
            FoundryCommand.source_type == SOURCE_TYPE,
            FoundryCommand.source_id == character_id,
            or_(
                FoundryCommand.status.in_(ACTIVE),
                # Given up on, but its answer would still be taken.
                and_(
                    FoundryCommand.status == "failed",
                    FoundryCommand.error_code == "no_answer",
                ),
            ),
        )
        .values(
            status="cancelled",
            done_at=utcnow(),
            error_code="stale",
            error="The character was linked to another actor.",
        )
    )
    await db.execute(
        delete(FoundryLink).where(
            FoundryLink.source_type == SOURCE_TYPE,
            FoundryLink.source_id == character_id,
        )
    )
