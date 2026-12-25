"""Who sees a wiki page, and each thing on it (lane 8, #734, D166, D167).

A page has an audience of its own (lane 7's model: ``table``, ``party``,
``chosen`` or ``gm``; a GM is inside every one). Everything on the page is
read inside it: its text's blocks (:mod:`app.services.wiki_text`), its facts
(``sidebar_fields``) and its timeline rows. A reader outside the page gets
"This page isn't shared with you" and nothing else (D167).

Facts and timeline rows are JSON items. An item's audience is its
``audience`` object (the wire shape, ``{kind, people: [{user_id} |
{character_id}]}``) when it has one, else its old ``visibility``:

==================  ==========================================
``public``          ``table``
``gm``              ``gm``
``player_private``  the page's primary owners (who read it before)
==================  ==========================================

so old items keep reading exactly as they did.

The one list query is :func:`sql_page_visible`, lane 7's :func:`sql_can_see`
over the page's columns.
"""

from __future__ import annotations

import uuid
from typing import Iterable

from sqlalchemy import ColumnElement, and_, case, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audience import (
    AUDIENCE_CHOSEN,
    AUDIENCE_GM,
    AUDIENCE_KINDS,
    AUDIENCE_MINE,
    AUDIENCE_PARTY,
    AUDIENCE_TABLE,
)
from app.models.lore_entry import (
    FORMER_KIND,
    LoreEntry,
    LoreEntryAudiencePerson,
    LoreEntryOwnerRole,
)
from app.services import wiki_text
from app.services.audience_service import (
    Audience,
    AudienceError,
    AudienceIn,
    PeopleTable,
    Roster,
    Viewer,
    audience_of,
    from_wire,
    sql_can_see,
    to_wire,
)

#: The page's people table, for :func:`sql_can_see`.
PEOPLE = PeopleTable(model=LoreEntryAudiencePerson, owner="lore_entry_id")

#: D167: what a reader outside a page is told, and all they are told.
NOT_SHARED = "This page isn't shared with you."

TABLE = Audience(AUDIENCE_TABLE)


# ── The page ─────────────────────────────────────────────────────────────────


def page_audience(entry: LoreEntry, people: Iterable | None = None) -> Audience:
    """The page's audience. *people* defaults to ``entry.audience_people``,
    which must then be loaded (``get_lore_entry`` and ``list_lore_entries``
    load it)."""
    kind = getattr(entry, "audience_kind", None) or AUDIENCE_TABLE
    if kind == AUDIENCE_TABLE:
        return TABLE
    if people is None:
        people = entry.__dict__.get("audience_people")
        if people is None and kind == AUDIENCE_CHOSEN:
            # Not loaded: fail closed rather than lazy-load in async code.
            return Audience(AUDIENCE_GM)
    return audience_of(
        kind,
        entry.audience_user_id,
        people or (),
        party_id=getattr(entry, "audience_party_id", None),
    )


def is_unidentified(entry) -> bool:
    """An item the party hasn't named yet (IS-122): it has a name the
    players know it by, and no GM has identified it."""
    return bool(getattr(entry, "player_title", None)) and (
        getattr(entry, "identified_at", None) is None
    )


def title_for(entry, viewer: Viewer) -> str:
    """The page's title as *viewer* reads it: an unidentified item's
    ``player_title`` for anyone but a GM (lane 8 PR 3, IS-122). Every
    player-facing title of a page goes through here, or through
    :func:`table_title` when the words are written once for everyone;
    ``tests/wiki/test_title_readers.py`` lists every read that doesn't
    (#877). *entry* may be a row with the three columns."""
    if not viewer.is_gm and is_unidentified(entry):
        return entry.player_title
    return entry.title


def table_title(entry) -> str:
    """The title everyone at the table reads: for a model's prompt, the
    transcriber's vocabulary, a summary."""
    return entry.player_title if is_unidentified(entry) else entry.title


def sql_table_title() -> ColumnElement[str]:
    """:func:`table_title` as a column, for a query that selects a page's
    name without loading the page, or sorts by it: the party's name for an
    unidentified item, else the title (#877)."""
    return case(
        (
            and_(
                LoreEntry.identified_at.is_(None),
                func.coalesce(LoreEntry.player_title, "") != "",
            ),
            LoreEntry.player_title,
        ),
        else_=LoreEntry.title,
    )


def sql_title_for(viewer: Viewer) -> ColumnElement[str]:
    """:func:`title_for` as a column. A list sorted by the true title would
    tell a player where an unidentified item's real name falls in the
    alphabet, so the ORDER BY goes through here too (#877)."""
    return LoreEntry.title if viewer.is_gm else sql_table_title()


def can_see_page(viewer: Viewer, entry: LoreEntry) -> bool:
    """Whether *viewer* may know this page exists. A bot's proposal is a
    GM's only, whoever asks and however they got its id."""
    if not viewer.is_member:
        return False
    if entry.proposed_by_bot and not viewer.is_gm:
        return False
    return viewer.can_see(page_audience(entry))


def sql_page_visible(viewer: Viewer) -> ColumnElement[bool]:
    """The WHERE clause for "pages *viewer* may see" (one query, not a
    filter in Python)."""
    return sql_can_see(
        viewer,
        kind=LoreEntry.audience_kind,
        user_id=LoreEntry.audience_user_id,
        party_id=LoreEntry.audience_party_id,
        owner_id=LoreEntry.id,
        people=PEOPLE,
    )


def sql_table_pages() -> ColumnElement[bool]:
    """Pages everyone at the table reads: what AI prompts, ``/ask`` and
    Whisper's vocabulary may use."""
    return LoreEntry.audience_kind == AUDIENCE_TABLE


async def visible_page_ids(
    db: AsyncSession, viewer: Viewer, entry_ids: Iterable[uuid.UUID]
) -> set[uuid.UUID]:
    """Which of these pages *viewer* may know of: live, not a proposal
    (unless a GM), and inside the page's audience. One query."""
    ids = list(set(entry_ids))
    if not ids or not viewer.is_member:
        return set()
    query = select(LoreEntry.id).where(
        LoreEntry.id.in_(ids),
        LoreEntry.deleted_at.is_(None),
        sql_page_visible(viewer),
    )
    if not viewer.is_gm:
        query = query.where(LoreEntry.proposed_by_bot.is_(False))
    return set((await db.execute(query)).scalars().all())


async def page_audiences(
    db: AsyncSession, entry_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, Audience]:
    """Many pages' audiences in two queries, without loading the pages."""
    ids = list(set(entry_ids))
    if not ids:
        return {}
    rows = (
        await db.execute(
            select(
                LoreEntry.id,
                LoreEntry.audience_kind,
                LoreEntry.audience_user_id,
                LoreEntry.audience_party_id,
            ).where(LoreEntry.id.in_(ids))
        )
    ).all()
    chosen = [r.id for r in rows if r.audience_kind == AUDIENCE_CHOSEN]
    people: dict[uuid.UUID, list] = {}
    if chosen:
        for person in (
            await db.execute(
                select(LoreEntryAudiencePerson).where(
                    LoreEntryAudiencePerson.lore_entry_id.in_(chosen)
                )
            )
        ).scalars():
            people.setdefault(person.lore_entry_id, []).append(person)
    return {
        r.id: audience_of(
            r.audience_kind or AUDIENCE_TABLE,
            r.audience_user_id,
            people.get(r.id, ()),
            party_id=r.audience_party_id,
        )
        for r in rows
    }


def audience_from_request(
    wire: AudienceIn | dict | None, roster: Roster, writer_id: uuid.UUID
) -> Audience:
    """The page audience a GM chose (AudienceError if they can't)."""
    if wire is None:
        return TABLE
    if isinstance(wire, dict):
        wire = AudienceIn.model_validate(wire)
    return from_wire(wire, roster, writer_id=writer_id, add_writer=False)


async def set_page_audience(
    db: AsyncSession, entry: LoreEntry, audience: Audience
) -> None:
    """Store *audience* on the page (columns and people rows). The caller
    commits."""
    entry.audience_kind = audience.kind
    entry.audience_user_id = audience.user_id
    entry.audience_party_id = audience.party_id
    await db.execute(
        delete(LoreEntryAudiencePerson).where(
            LoreEntryAudiencePerson.lore_entry_id == entry.id
        )
    )
    for user_id in sorted(audience.user_ids):
        db.add(LoreEntryAudiencePerson(lore_entry_id=entry.id, user_id=user_id))
    for character_id in sorted(audience.character_ids):
        db.add(
            LoreEntryAudiencePerson(lore_entry_id=entry.id, character_id=character_id)
        )


async def audience_to_keep(db: AsyncSession, entry: LoreEntry) -> dict:
    """The page's audience now, for the version about to be saved (#1644).
    Read from the database: the page's people may not be loaded, or be old."""
    if entry.proposed_by_bot:
        return {"kind": AUDIENCE_GM}
    if entry.audience_kind != AUDIENCE_CHOSEN:
        return stored_audience(page_audience(entry, ()))
    return stored_audience((await page_audiences(db, [entry.id]))[entry.id])


def audience_out(entry: LoreEntry, roster: Roster) -> dict:
    """The page's audience as a page reads it (lane 7's :func:`to_wire`)."""
    return to_wire(page_audience(entry), roster)


# ── Facts and timeline rows ──────────────────────────────────────────────────


def primary_owner_ids(entry: LoreEntry) -> frozenset[uuid.UUID]:
    owners = entry.__dict__.get("owners") or []
    return frozenset(
        o.user_id for o in owners if o.owner_role == LoreEntryOwnerRole.primary
    )


def item_audience(item: dict, entry: LoreEntry) -> Audience:
    """One fact's or timeline row's audience (see the module docstring).

    ``entry.owners`` must be loaded for an old ``player_private`` item.
    Anything unreadable is the GMs' only.
    """
    wire = item.get("audience")
    if isinstance(wire, dict):
        kind = wire.get("kind")
        if kind not in AUDIENCE_KINDS:
            return Audience(AUDIENCE_GM)
        try:
            user_ids = set()
            character_ids = set()
            for person in wire.get("people") or []:
                if person.get("user_id"):
                    user_ids.add(uuid.UUID(str(person["user_id"])))
                elif person.get("character_id"):
                    character_ids.add(uuid.UUID(str(person["character_id"])))
            user_id = wire.get("user_id")
            party_id = wire.get("party_id")
            return Audience(
                kind,
                user_id=uuid.UUID(str(user_id))
                if kind == AUDIENCE_MINE and user_id
                else None,
                party_id=uuid.UUID(str(party_id))
                if kind == AUDIENCE_PARTY and party_id
                else None,
                user_ids=frozenset(user_ids),
                character_ids=frozenset(character_ids),
            )
        except (TypeError, ValueError, AttributeError):
            return Audience(AUDIENCE_GM)
    visibility = item.get("visibility") or "public"
    if visibility == "gm":
        return Audience(AUDIENCE_GM)
    if visibility == "player_private":
        return Audience(AUDIENCE_CHOSEN, user_ids=primary_owner_ids(entry))
    return TABLE


def legacy_visibility(item: dict) -> str:
    """An item's old ``visibility`` word, for an export or the old page.
    An item with an ``audience`` narrower than the table but not GMs-only
    has no old word that means it; it is written as ``gm``, never wider."""
    wire = item.get("audience")
    if isinstance(wire, dict):
        kind = wire.get("kind")
        return "public" if kind == AUDIENCE_TABLE else "gm"
    visibility = item.get("visibility") or "public"
    return visibility if visibility in {"public", "gm", "player_private"} else "public"


_READERS = {
    "gm": "GMs only",
    "party": "a party and the GMs",
    "chosen": "chosen people and the GMs",
    "mine": "one person and the GMs",
}


def readers_in_words(item: dict) -> str | None:
    """Who can read a fact or timeline row, for the readable pages of an
    export; ``None`` for the whole table. Never names anyone."""
    wire = item.get("audience")
    if isinstance(wire, dict):
        kind = wire.get("kind")
        return None if kind == AUDIENCE_TABLE else _READERS.get(kind, _READERS["gm"])
    return {"gm": _READERS["gm"], "player_private": _READERS["chosen"]}.get(
        legacy_visibility(item)
    )


def item_visible(viewer: Viewer, item: dict, entry: LoreEntry) -> bool:
    return viewer.can_see(item_audience(item, entry))


# ── Other names (#1377) ──────────────────────────────────────────────────────


def alias_audience(alias, entry: LoreEntry) -> Audience:
    """Who may read one of a page's other names. An ``alias`` is the page's
    own audience's to read (the page is already gated); a ``former`` name is
    the GMs' only unless it was given an audience."""
    if getattr(alias, "kind", "alias") != FORMER_KIND:
        return TABLE
    wire = getattr(alias, "audience", None)
    if not isinstance(wire, dict):
        return Audience(AUDIENCE_GM)
    return item_audience({"audience": wire}, entry)


def alias_visible(viewer: Viewer, alias, entry: LoreEntry) -> bool:
    return viewer.can_see(alias_audience(alias, entry))


def visible_aliases(viewer: Viewer, entry: LoreEntry) -> list:
    """The other names (aliases and former names) *viewer* may read."""
    return [
        a
        for a in (entry.__dict__.get("aliases") or [])
        if alias_visible(viewer, a, entry)
    ]


def visible_items(
    viewer: Viewer, items: list[dict] | None, entry: LoreEntry
) -> list[dict]:
    """The items *viewer* may read, each with a ``visibility`` the old page
    understands (an item written with an ``audience`` gets one derived)."""
    out = []
    for item in items or []:
        if not isinstance(item, dict) or not item_visible(viewer, item, entry):
            continue
        if "audience" in item and "visibility" not in item:
            kind = item_audience(item, entry).kind
            item = {
                **item,
                "visibility": "public"
                if kind == AUDIENCE_TABLE
                else "gm"
                if kind == AUDIENCE_GM
                else "player_private",
            }
        out.append(item)
    return out


def item_audience_from_request(
    item: dict, roster: Roster, writer: Viewer
) -> dict | None:
    """Normalise an incoming item's ``audience`` (if it has one) to the stored
    wire shape, or raise :class:`AudienceError`. ``None`` when it has none."""
    wire = item.get("audience")
    if wire is None:
        return None
    audience = from_wire(
        AudienceIn.model_validate(wire), roster, writer_id=writer.user_id
    )
    return stored_audience(audience)


def stored_audience(audience: Audience) -> dict:
    """*audience* in the shape a fact, a former name or an old version keeps
    it in; :func:`item_audience` reads it back."""
    stored: dict = {"kind": audience.kind}
    if audience.user_id:
        stored["user_id"] = str(audience.user_id)
    if audience.party_id:
        stored["party_id"] = str(audience.party_id)
    people = [{"user_id": str(u)} for u in sorted(audience.user_ids)] + [
        {"character_id": str(c)} for c in sorted(audience.character_ids)
    ]
    if people:
        stored["people"] = people
    return stored


# ── The old page's private-notes box ─────────────────────────────────────────


def is_character_page(entry_type) -> bool:
    value = getattr(entry_type, "value", entry_type)
    return value == "player_character"


def _nameable(name: str | None) -> bool:
    return bool(name and name.strip()) and "," not in name and not name.startswith("@")


async def private_notes_header(db: AsyncSession, entry: LoreEntry) -> str:
    """:func:`private_header_for` *entry*, loading what it needs."""
    from app.models.campaign_character import CampaignCharacter
    from app.models.lore_entry import LoreEntryOwner
    from app.services.audience_service import load_roster

    roster = await load_roster(db, entry.campaign_id)
    owner_ids = (
        (
            await db.execute(
                select(LoreEntryOwner.user_id).where(
                    LoreEntryOwner.lore_entry_id == entry.id,
                    LoreEntryOwner.owner_role == LoreEntryOwnerRole.primary,
                )
            )
        )
        .scalars()
        .all()
    )
    linked = (
        (
            await db.execute(
                select(CampaignCharacter.id).where(
                    CampaignCharacter.lore_entry_id == entry.id
                )
            )
        )
        .scalars()
        .all()
    )
    return private_header_for(entry.id, list(owner_ids), set(linked), roster)


def private_header_for(
    entry_id: uuid.UUID, owner_ids, linked_ids: set, roster: Roster
) -> str:
    """The ``:::for`` line for a page's private notes: who read the old box.

    The rule the migration (``8a1b2c3d4e5f``) used: the primary owners'
    characters linked to the page (*linked_ids*), when those cover every
    primary owner and each name is one character's; else the primary owners
    by name; else the GMs only. It never names anyone who couldn't read the
    old box.
    """
    key = wiki_text._key
    owners = [u for u in owner_ids if u in roster.people]
    linked = [
        c
        for cid, c in roster.characters.items()
        if cid in linked_ids and c.user_id in owners
    ]
    character_keys = [key(c.name) for c in roster.characters.values()]
    names = sorted({c.name for c in linked})
    if (
        names
        and {c.user_id for c in linked} >= set(owners)
        and all(_nameable(n) and character_keys.count(key(n)) == 1 for n in names)
    ):
        return wiki_text.header_for(character_names=tuple(names))
    people_keys = [key(p.name) for p in roster.people.values() if p.name]
    people = sorted(roster.people[u].name for u in owners)
    if people and all(_nameable(n) and people_keys.count(key(n)) == 1 for n in people):
        return wiki_text.header_for(player_names=tuple(people))
    return ":::gm"


# ── The text ─────────────────────────────────────────────────────────────────


def render(entry: LoreEntry, viewer: Viewer, roster: Roster | None) -> str:
    """The page's text as *viewer* reads it (the page itself must already
    be visible to them)."""
    return wiki_text.render_for(entry.body, viewer, roster)


def gm_text(entry: LoreEntry) -> str:
    """What the page's GMs read and nobody else: its ``:::gm`` blocks
    (wiki_text.gm_block_text), and, on a page whose audience is the GMs only,
    its open text too. Never ``:::for`` or ``:::party`` text. For copies that
    go to GMs alone."""
    blocks = wiki_text.gm_block_text(entry.body)
    if page_audience(entry).kind != AUDIENCE_GM:
        return blocks
    open_text = wiki_text.strip_markers(
        wiki_text.render_for(entry.body, wiki_text.TABLE_VIEWER)
    ).strip()
    return "\n\n".join(p for p in (open_text, blocks) if p)


def table_text(entry: LoreEntry) -> str:
    """What everyone at the table reads of this page's text, markers and
    all stripped — for a model's prompt, a summary, a shelf card's face. A
    page narrower than the table has none: its text is not the table's."""
    if page_audience(entry).kind != AUDIENCE_TABLE:
        return ""
    return wiki_text.strip_markers(
        wiki_text.render_for(entry.body, wiki_text.TABLE_VIEWER)
    )


__all__ = [
    "NOT_SHARED",
    "PEOPLE",
    "AudienceError",
    "audience_from_request",
    "audience_out",
    "audience_to_keep",
    "can_see_page",
    "item_audience",
    "item_audience_from_request",
    "is_unidentified",
    "item_visible",
    "page_audience",
    "page_audiences",
    "primary_owner_ids",
    "render",
    "set_page_audience",
    "sql_page_visible",
    "sql_table_pages",
    "sql_table_title",
    "sql_title_for",
    "stored_audience",
    "table_text",
    "table_title",
    "title_for",
    "visible_items",
]
