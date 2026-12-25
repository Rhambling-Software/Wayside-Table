"""A page's suggested facts, and the values Wayside Table already knows (#1279).

``suggested_facts.json`` lists, per game system (``pf2e``, ``dnd5e``,
``generic``) and per page type, the facts a page of that type starts with
(D319). An item may name where its value can come from (``known``, D320):

``sessions.first`` / ``sessions.last``
    the earliest / latest session in the page's appearances;
``member.player``
    a character's player, with their pronouns;
``sheet.<key>``
    the page's character sheet (``class``, ``level``, ``ancestry``, ...);
``map.region``
    the name of a map the page has a marker on;
``rules.<field>``
    the rules entry the page was made from.

**Known values are computed per reader and never stored** (they are not in
``sidebar_fields``): a sheet's value only if the reader may read that field
of that sheet (``sheet_service.open_page_sheet``'s own gate, then the sheet's
field audiences), a map's name only if the reader may view the map and the
marker (:mod:`app.services.map_audience`), a rules entry only if the reader
may read it. A source that is missing, or that the reader may not read,
yields no value, and nothing here raises for it.
"""

from __future__ import annotations

import json
import uuid
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.campaign import Campaign
from app.models.game_system import GameSystem
from app.models.lore_entry import (
    LoreEntry,
    LoreEntryOwner,
    LoreEntryOwnerRole,
    LoreSessionAppearance,
)
from app.models.map import Atlas, Map, MapMarker
from app.models.content_pack import ContentPack
from app.models.reference_entry import ReferenceEntry
from app.models.session import Session, SessionStatus
from app.models.user import User
from app.services import files_service, map_audience, sheet_service, wiki_audience
from app.services.audience_service import Roster, Viewer

FACTS_FILE = Path(__file__).with_name("suggested_facts.json")

#: The systems the file has lists for; any other campaign reads ``generic``.
SYSTEMS = ("pf2e", "dnd5e", "generic")
SYSTEM_LABELS = {"pf2e": "Pathfinder 2e", "dnd5e": "D&D 5e", "generic": "Generic"}
GENERIC = "generic"

#: The page type's name as the reader's box prints it (``entryTypes.js``).
TYPE_LABELS = {
    "player_character": "Player Character",
    "npc": "NPC",
    "settlement": "Settlement",
    "country": "Country",
    "geography": "Geography",
    "organization": "Organization",
    "deity": "Deity",
    "business": "Business",
    "historical_event": "Historical Event",
    "artifact": "Artifact",
    "creature": "Creature",
    "concept": "Concept",
    "document": "Document",
    "quest": "Quest",
}

SOURCES = ("sessions", "member", "sheet", "map", "rules")

#: Limits the writers hold (the schema's too).
MAX_CAPTION = 200
MAX_DISMISSED = 60
MAX_LABEL = 80


@lru_cache(maxsize=1)
def load() -> dict[str, dict[str, list[dict[str, str]]]]:
    """The file: ``{system: {page type: [{label, known?}]}}``."""
    return json.loads(FACTS_FILE.read_text(encoding="utf-8"))


def system_key(game_system_key: str | None) -> str:
    """The list a campaign reads: its linked system's, else ``generic``."""
    return game_system_key if game_system_key in SYSTEMS else GENERIC


async def campaign_system(db: AsyncSession, campaign: Campaign) -> str:
    if campaign.game_system_id is None:
        return GENERIC
    key = await db.scalar(
        select(GameSystem.key).where(GameSystem.id == campaign.game_system_id)
    )
    return system_key(key)


def type_value(entry_type: Any) -> str:
    return getattr(entry_type, "value", entry_type)


def list_for(system: str, entry_type: str) -> list[dict[str, str]]:
    """The type's list in file order (``quest`` and unknown types: none)."""
    return list(load().get(system, {}).get(entry_type, []))


def clean_dismissed(labels: list[str] | None) -> list[str]:
    """Trimmed, non-empty, each label once (case-insensitively), in order."""
    seen: set[str] = set()
    out: list[str] = []
    for raw in labels or []:
        label = (raw or "").strip()
        if label and label.casefold() not in seen:
            seen.add(label.casefold())
            out.append(label)
    return out


# ── The known values ─────────────────────────────────────────────────────────


def _known(value: str, source: str, href: str | None = None) -> dict[str, str]:
    out = {"value": value, "source": source}
    if href:
        out["href"] = href
    return out


def _session_value(session: Session) -> dict[str, str]:
    title = (session.title or "").strip()
    text = f"Session {session.number}" + (f" · {title}" if title else "")
    return _known(text, "sessions", f"/sessions/{session.id}")


async def _sessions(db: AsyncSession, entry: LoreEntry) -> dict[str, dict]:
    """First met and Last seen: the earliest and latest session (by its date,
    then its number) the page appears in; a cancelled one never happened."""
    when = func.coalesce(Session.started_at, Session.confirmed_time)
    base = (
        select(Session)
        .join(LoreSessionAppearance, LoreSessionAppearance.session_id == Session.id)
        .where(
            LoreSessionAppearance.lore_entry_id == entry.id,
            Session.status != SessionStatus.cancelled,
        )
    )
    first = await db.scalar(
        base.order_by(when.asc().nulls_last(), Session.number.asc()).limit(1)
    )
    last = await db.scalar(
        base.order_by(when.desc().nulls_last(), Session.number.desc()).limit(1)
    )
    out: dict[str, dict] = {}
    if first is not None:
        out["first"] = _session_value(first)
    if last is not None:
        out["last"] = _session_value(last)
    return out


async def _member(db: AsyncSession, entry: LoreEntry, roster: Roster) -> dict:
    """A character's player: the page's primary owner, with their pronouns."""
    row = (
        await db.execute(
            select(User)
            .join(LoreEntryOwner, LoreEntryOwner.user_id == User.id)
            .where(
                LoreEntryOwner.lore_entry_id == entry.id,
                LoreEntryOwner.owner_role == LoreEntryOwnerRole.primary,
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    if row is None:
        return {}
    name = roster.name(row.id) or row.display_name_override or row.display_name
    if not name:
        return {}
    pronouns = (row.pronouns or "").strip()
    text = f"{name} ({pronouns})" if pronouns else name
    return {"player": _known(text, "member")}


def _named(value: Any) -> str:
    """A sheet value as the page says it: a record's name, a plain string."""
    if isinstance(value, dict):
        value = value.get("name") or value.get("label")
    if value is None or isinstance(value, (list, bool)):
        return ""
    if isinstance(value, (float, Decimal)) and value == int(value):
        value = int(value)
    return str(value).strip()


#: Where each sheet key lives: the source field's path, then the entries
#: field's name (a 5e class is a rules record on the sheet, a PF2e one a
#: chosen name).
SHEET_KEYS: dict[str, tuple[str, ...]] = {
    "class": ("class",),
    "subclass": ("class.subclass", "subclass"),
    "level": ("level",),
    "ancestry": ("ancestry", "species"),
    "species": ("species", "ancestry"),
    "heritage": ("heritage",),
    "background": ("background",),
    "deity": ("deity",),
    "alignment": ("alignment",),
}


async def _sheet(
    db: AsyncSession, entry: LoreEntry, user: User | None
) -> dict[str, dict]:
    """The sheet's identity values this reader may read.

    ``sheet_service.open_page_sheet`` is the sheet's own gate (the page must
    be the reader's to see; a sheet still being started is its editors');
    each field is then read through the sheet's own visibility filter.
    """
    if user is None:
        return {}
    try:
        ctx = await sheet_service.open_page_sheet(db, entry.campaign_id, entry.id, user)
    except sheet_service.SheetError:
        return {}
    state = sheet_service._state(ctx.sheet)
    part = sheet_service.filter_for(
        ctx.reader(), data=state["data"], entries=state["entries"]
    )
    out: dict[str, dict] = {}
    for key, paths in SHEET_KEYS.items():
        text = ""
        for path in paths:
            text = _named(part["data"].get(path))
            if not text:
                for row in part["entries"]:
                    if row.get("field") == path:
                        text = _named(
                            (row.get("ref") or {}).get("name") or row.get("name")
                        )
                        if text:
                            break
            if text:
                break
        if text:
            out[key] = _known(text, "sheet")
    return out


async def _map(db: AsyncSession, entry: LoreEntry, viewer: Viewer) -> dict[str, dict]:
    """A place's Region: the first map (atlas order, then map order) it has a
    marker on, among the maps and markers this reader may view."""
    rows = (
        await db.execute(
            select(MapMarker, Map, Atlas)
            .join(Map, Map.id == MapMarker.map_id)
            .join(Atlas, Atlas.id == Map.atlas_id)
            .options(
                selectinload(MapMarker.audience_people),
                selectinload(Map.audience_people),
                selectinload(Atlas.audience_people),
            )
            .where(
                MapMarker.lore_entry_id == entry.id,
                Map.deleted_at.is_(None),
                Atlas.deleted_at.is_(None),
            )
            .order_by(Atlas.created_at, Map.created_at, MapMarker.id)
        )
    ).all()
    for marker, map_, atlas in rows:
        if map_audience.may_view_marker(viewer, marker, map_, atlas):
            return {"region": _known(map_.name, "map")}
    return {}


def _price(entry: ReferenceEntry) -> str:
    fields = entry.fields or {}
    if isinstance(fields.get("price"), str) and fields["price"].strip():
        return fields["price"].strip()
    cp = fields.get("price_cp")
    if isinstance(cp, (int, float)) and not isinstance(cp, bool) and cp > 0:
        gp, rest = divmod(int(cp), 100)
        sp, cp_ = divmod(rest, 10)
        parts = [
            f"{n} {unit}" for n, unit in ((gp, "gp"), (sp, "sp"), (cp_, "cp")) if n
        ]
        return ", ".join(parts)
    return ""


#: A rules field read under another name too.
RULES_ALIASES = {
    "challenge": ("challenge", "challenge_rating", "cr"),
    "kind": ("kind", "category", "type"),
    "attunement": ("attunement", "requires_attunement"),
}


def _rules_text(entry: ReferenceEntry, field: str) -> str:
    if field == "level":
        return _named(entry.level)
    if field == "traits":
        return ", ".join(str(t) for t in entry.traits or [] if t)
    if field == "price":
        return _price(entry)
    fields = entry.fields or {}
    for name in RULES_ALIASES.get(field, (field,)):
        value = fields.get(name)
        if isinstance(value, list):
            value = ", ".join(_named(v) for v in value if _named(v))
        if isinstance(value, bool):
            value = "Required" if value and field == "attunement" else ""
        text = _named(value)
        if text:
            return text
    return ""


async def _rules(
    db: AsyncSession, entry: LoreEntry, viewer: Viewer, wanted: set[str]
) -> dict[str, dict]:
    if entry.source_reference_entry_id is None:
        return {}
    if wiki_audience.is_unidentified(entry) and not viewer.is_gm:
        return {}  # its level and price would say what it is (#1645)
    record = await db.get(ReferenceEntry, entry.source_reference_entry_id)
    if record is None or (record.visibility == "gm" and not viewer.is_gm):
        return {}
    pack = await db.get(ContentPack, record.pack_id)
    if pack is None or pack.status != "active":
        return {}  # turned off, or never finished loading (#1737)
    if pack.scope == "campaign" and pack.campaign_id != entry.campaign_id:
        return {}
    out: dict[str, dict] = {}
    for field in wanted:
        text = _rules_text(record, field)
        if text:
            out[field] = _known(text, "rules")
    return out


async def known_values(
    db: AsyncSession,
    entry: LoreEntry,
    items: list[dict[str, str]],
    *,
    viewer: Viewer,
    roster: Roster,
    user: User | None,
) -> dict[str, dict]:
    """``{known name: {value, source, href?}}`` for the names *items* use,
    for this reader. Only the sources a list names are read."""
    names = [i["known"] for i in items if i.get("known")]
    wanted: dict[str, set[str]] = {}
    for name in names:
        source, _, key = name.partition(".")
        if source in SOURCES:
            wanted.setdefault(source, set()).add(key)
    found: dict[str, dict] = {}
    if "sessions" in wanted:
        found.update(
            {f"sessions.{k}": v for k, v in (await _sessions(db, entry)).items()}
        )
    if "member" in wanted:
        found.update(
            {f"member.{k}": v for k, v in (await _member(db, entry, roster)).items()}
        )
    if "sheet" in wanted:
        found.update(
            {f"sheet.{k}": v for k, v in (await _sheet(db, entry, user)).items()}
        )
    if "map" in wanted:
        found.update(
            {f"map.{k}": v for k, v in (await _map(db, entry, viewer)).items()}
        )
    if "rules" in wanted:
        found.update(
            {
                f"rules.{k}": v
                for k, v in (await _rules(db, entry, viewer, wanted["rules"])).items()
            }
        )
    return found


async def facts_out(
    db: AsyncSession,
    *,
    campaign: Campaign,
    entry_type: str,
    entry: LoreEntry | None,
    dismissed: list[str] | None,
    viewer: Viewer,
    roster: Roster,
    user: User | None,
) -> dict:
    """``facts`` of the article read, and of the editor's suggestions read
    (without a page there is nothing to know, and ``dismissed`` is empty)."""
    system = await campaign_system(db, campaign)
    gone = {d.casefold() for d in dismissed or []}
    items = [
        i for i in list_for(system, entry_type) if i["label"].casefold() not in gone
    ]
    known: dict[str, dict] = {}
    written: set[str] = set()
    if entry is not None:
        # A stored, filled row with this label, whoever may read it, means the
        # GM has written the value: a live value must never stand in for one a
        # reader is not shown (a secret "Last seen" over the known one).
        written = {
            str(f.get("label") or "").strip().casefold()
            for f in entry.sidebar_fields or []
            if isinstance(f, dict) and str(f.get("value") or "").strip()
        }
        items_to_know = [i for i in items if i["label"].casefold() not in written]
        known = await known_values(
            db, entry, items_to_know, viewer=viewer, roster=roster, user=user
        )
    suggested = []
    for item in items:
        row: dict[str, Any] = {"label": item["label"]}
        if (
            item.get("known")
            and item["known"] in known
            and item["label"].casefold() not in written
        ):
            row["known"] = known[item["known"]]
        suggested.append(row)
    return {
        "system": system,
        "system_label": SYSTEM_LABELS[system],
        "type_label": TYPE_LABELS.get(
            entry_type, " ".join(w.capitalize() for w in entry_type.split("_"))
        ),
        "suggested": suggested,
        "dismissed": list(dismissed or []),
    }


# ── The picture as a map ─────────────────────────────────────────────────────


async def map_out(
    db: AsyncSession, entry: LoreEntry, viewer: Viewer
) -> dict[str, Any] | None:
    """``image_map``: the page's map, or ``None`` when none is set or this
    reader may not view it (D321)."""
    if entry.image_map_id is None:
        return None
    row = (
        await db.execute(
            select(Map, Atlas)
            .join(Atlas, Atlas.id == Map.atlas_id)
            .options(
                selectinload(Map.audience_people),
                selectinload(Atlas.audience_people),
            )
            .where(
                Map.id == entry.image_map_id,
                Map.campaign_id == entry.campaign_id,
                Map.deleted_at.is_(None),
                Atlas.deleted_at.is_(None),
            )
        )
    ).first()
    if row is None:
        return None
    map_, atlas = row
    if not map_audience.may_view_map(viewer, map_, atlas):
        return None
    return {
        "id": map_.id,
        "atlas_id": map_.atlas_id,
        "name": map_.name,
        "image_version": files_service.map_image_version(map_.image_path),
    }


async def check_map(
    db: AsyncSession, campaign_id: uuid.UUID, map_id: uuid.UUID
) -> bool:
    """Whether *map_id* is a live map of this campaign."""
    found = await db.scalar(
        select(Map.id)
        .join(Atlas, Atlas.id == Map.atlas_id)
        .where(
            Map.id == map_id,
            Map.campaign_id == campaign_id,
            Map.deleted_at.is_(None),
            Atlas.deleted_at.is_(None),
        )
    )
    return found is not None


__all__ = [
    "SYSTEM_LABELS",
    "TYPE_LABELS",
    "campaign_system",
    "check_map",
    "clean_dismissed",
    "facts_out",
    "known_values",
    "list_for",
    "load",
    "map_out",
]
