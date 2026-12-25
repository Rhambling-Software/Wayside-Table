"""Fill it in (#1328, docs/design/fill-it-in.md): the routes' work.

Rolling is stateless: nothing is written. Saving a bundle is one transaction,
every title and link checked before the first write, and every page checked
the way a hand-made page is. The dice themselves are ``app.fill.engine``; the
four open decisions are ``app.fill.policy``.
"""

from __future__ import annotations

import random
import uuid
from dataclasses import dataclass, field

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.fill import engine, policy
from app.models.campaign import Campaign
from app.models.lore_entry import LoreEntry, LoreType
from app.names.pronouns import PronounMix, parse_mix
from app.schemas.fill import (
    MAX_NEW_PAGES,
    MAX_OFFERS,
    FillCompanyIn,
    FillPageIn,
    FillRollIn,
    FillSaveIn,
)
from app.services import (
    lore_service,
    name_service,
    wiki_audience,
    wiki_edit,
    wiki_facts,
    wiki_links,
    wiki_text,
)
from app.services.audience_service import AudienceError

_OFFER_POOL = 60  # newest pages looked at to find MAX_OFFERS the reader can see
EDITORS_PAGE = "page"  # the key a clash gives the editor's own page
_VISIBILITIES = {"public", "gm", "player_private"}


class FillStale(Exception):
    """The editor's page has changed since the version the save started from."""


class FillClash(Exception):
    """D72: titles that another page already has. Nothing is renamed."""

    def __init__(self, clashes: list[dict]):
        super().__init__("A name is already a page.")
        self.clashes = clashes


def _bad(detail: str, code: int = status.HTTP_422_UNPROCESSABLE_ENTITY):
    return HTTPException(status_code=code, detail=detail)


def _entry_type(value: str) -> LoreType:
    try:
        return LoreType(value)
    except ValueError:
        raise _bad(
            f"Invalid entry_type. Must be one of: {[t.value for t in LoreType]}"
        ) from None


# ── Rolling ──────────────────────────────────────────────────────────────────


async def _system(db: AsyncSession, campaign_id: uuid.UUID) -> str:
    campaign = await db.get(Campaign, campaign_id)
    return await wiki_facts.campaign_system(db, campaign)


async def _mix(db: AsyncSession, campaign_id: uuid.UUID) -> PronounMix:
    """The campaign's pronoun mix for a rolled person (#1376)."""
    campaign = await db.get(Campaign, campaign_id)
    return parse_mix(campaign.pronoun_mix if campaign is not None else None)


async def _avoid(
    db: AsyncSession, campaign_id: uuid.UUID, reader, extra=()
) -> list[str]:
    """Names a draw leaves out, so a rolled page doesn't clash at Save. A GM's
    draw leaves out every page's name (compared, never shown); a player's only
    what she is told (the title on the editor)."""
    keys = (
        set(await name_service.excluded_keys(db, campaign_id))
        if reader.is_gm
        else set()
    )
    keys.update(x for x in extra if x)
    return list(keys)


async def existing_offers(
    db: AsyncSession, campaign_id: uuid.UUID, viewer, types: tuple[str, ...]
) -> list[dict]:
    """Up to :data:`MAX_OFFERS` of the campaign's pages of these types that
    *viewer* may see (the "One you have..." menu), named as they read them."""
    rows = (
        await db.execute(
            select(
                LoreEntry.id,
                LoreEntry.title,
                LoreEntry.player_title,
                LoreEntry.identified_at,
            )
            .where(
                LoreEntry.campaign_id == campaign_id,
                LoreEntry.deleted_at.is_(None),
                LoreEntry.proposed_by_bot.is_(False),
                LoreEntry.entry_type.in_([LoreType(t) for t in types]),
            )
            .order_by(LoreEntry.updated_at.desc(), LoreEntry.id)
            .limit(_OFFER_POOL)
        )
    ).all()
    seen = await wiki_audience.visible_page_ids(db, viewer, [r.id for r in rows])
    return [
        {"id": str(r.id), "title": wiki_audience.title_for(r, viewer)}
        for r in rows
        if r.id in seen
    ][:MAX_OFFERS]


def _rolled_wire(rolled: engine.Rolled) -> dict:
    if rolled.kind == "value":
        return {"label": rolled.label, "value": rolled.value, "kind": "value"}
    return {
        "label": rolled.label,
        "kind": "page",
        "new": rolled.new.to_wire() if rolled.new else None,
    }


async def roll(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    reader,
    data: FillRollIn,
    *,
    rng: random.Random | None = None,
) -> dict:
    """``POST .../fill/roll``: one fact, or the rest of a page. Stateless."""
    entry_type = _entry_type(data.entry_type)
    rng = rng or random.Random()
    system = await _system(db, campaign_id)
    mix = await _mix(db, campaign_id)
    draw = engine.make_draw(
        rng, await _avoid(db, campaign_id, reader, [data.context.title or ""])
    )
    keys = engine.Keys()
    try:
        if data.fact is not None:
            rolled = [
                engine.roll_fact(
                    system,
                    entry_type.value,
                    data.fact,
                    rng=rng,
                    context=data.filled,
                    keys=keys,
                    draw=draw,
                    mix=mix,
                )
            ]
        else:
            rolled = engine.roll_page(
                system,
                entry_type.value,
                rng=rng,
                filled=data.filled,
                known=data.known,
                keys=keys,
                draw=draw,
                mix=mix,
            )
    except engine.FillError as exc:
        raise _bad(str(exc)) from None
    facts = []
    for r in rolled:
        wire = _rolled_wire(r)
        if r.kind == "page":
            wire["existing"] = await existing_offers(
                db, campaign_id, reader.viewer, r.target_types
            )
        facts.append(wire)
    return {"facts": facts}


async def _place(
    db: AsyncSession, campaign_id: uuid.UUID, viewer, place_id: uuid.UUID
) -> tuple[str, str]:
    row = (
        await db.execute(
            select(
                LoreEntry.id,
                LoreEntry.title,
                LoreEntry.player_title,
                LoreEntry.identified_at,
            ).where(
                LoreEntry.id == place_id,
                LoreEntry.campaign_id == campaign_id,
                LoreEntry.deleted_at.is_(None),
                LoreEntry.proposed_by_bot.is_(False),
                LoreEntry.entry_type == LoreType.settlement,
            )
        )
    ).first()
    if row is None or row.id not in await wiki_audience.visible_page_ids(
        db, viewer, [row.id]
    ):
        raise _bad("Choose a settlement you can see.")
    return str(row.id), wiki_audience.title_for(row, viewer)


async def roll_company(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    reader,
    data: FillCompanyIn,
    *,
    rng: random.Random | None = None,
) -> dict:
    """``POST .../fill/company``: the template's draft. Stateless."""
    rng = rng or random.Random()
    system = await _system(db, campaign_id)
    place = None
    if data.location_id is not None:
        place = await _place(db, campaign_id, reader.viewer, data.location_id)
    draw = engine.make_draw(rng, await _avoid(db, campaign_id, reader))
    try:
        draft = engine.roll_company(
            system,
            rng=rng,
            size=data.size,
            trade=data.trade,
            place=place,
            draw=draw,
            include_gm=reader.is_gm,
            mix=await _mix(db, campaign_id),
        )
    except engine.FillError as exc:
        if str(exc) == "magic is switched off":
            raise _bad("That trade isn't offered in this game system.") from None
        raise _bad(str(exc)) from None
    return draft.to_wire()


# ── Saving ───────────────────────────────────────────────────────────────────


@dataclass
class SaveResult:
    #: The editor's page (None for a suggestion).
    page: LoreEntry | None
    #: ``(key, entry)`` for each new page of the bundle.
    made: list[tuple[str, LoreEntry]]
    suggested: bool = False
    #: Pages to queue the one-line summary for, after the commit.
    summarise: list[LoreEntry] = field(default_factory=list)


@dataclass
class _Draft:
    key: str
    id: uuid.UUID
    entry_type: LoreType
    title: str
    body: str
    facts: list[dict]
    #: What a hand-made page takes besides text and facts (the editor's own
    #: new page only): audience, pronouns, timeline, caption, picture.
    extras: dict = field(default_factory=dict)


def _new_page_extras(page: FillPageIn) -> dict:
    """What a new page other than the editor's own takes besides its text and
    facts: a person's pronouns (#1376), and nothing else."""
    pronouns = " ".join((page.pronouns or "").split())
    if pronouns and page.entry_type.strip() in _PRONOUN_TYPES:
        return {"pronouns": pronouns}
    return {}


#: The page types that carry pronouns (the frontend's ``HAS_PRONOUNS``).
_PRONOUN_TYPES = frozenset({"npc", "player_character", "deity"})


def _facts_for(
    page: FillPageIn,
    key: str | None,
    ids: dict[str, uuid.UUID],
    titles: dict[str, str],
    linked_titles: dict[uuid.UUID, str],
    *,
    reader,
) -> list[dict]:
    out = []
    for f in page.facts:
        label = f.label.strip()
        if not label:
            raise _bad("A fact needs a name.")
        if f.visibility not in _VISIBILITIES:
            raise _bad("visibility must be public, gm, or player_private")
        if f.audience is not None:
            try:
                seen_by = {
                    "audience": wiki_audience.item_audience_from_request(
                        {"audience": f.audience}, reader.roster, reader.viewer
                    )
                }
            except AudienceError as exc:
                raise HTTPException(exc.status, detail=exc.detail) from None
        elif not reader.is_gm and f.visibility != "public":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You can't set who sees that structured item.",
            )
        else:
            seen_by = {"visibility": f.visibility}
        if f.page_key is not None and f.related_entry_id is not None:
            raise _bad(f"{label} can point at one page.")
        value = (f.value or "").strip()
        related: uuid.UUID | None = None
        if f.page_key is not None:
            if f.page_key not in ids:
                raise _bad(f"{label} points at a page that isn't in this save.")
            if f.page_key == key:
                raise _bad(f"{label} can't point at its own page.")
            related = ids[f.page_key]
            value = titles[f.page_key]
        elif f.related_entry_id is not None:
            related = f.related_entry_id
            value = value or linked_titles.get(related, "")
        if not value:
            raise _bad(f"{label} needs a value.")
        out.append(
            {
                "id": str(uuid.uuid4()),
                "label": label,
                "value": value,
                **seen_by,
                "related_entry_id": str(related) if related else None,
                "start_session_id": None,
                "end_session_id": None,
            }
        )
    return out


async def _linked(
    db: AsyncSession, campaign_id: uuid.UUID, viewer, wanted: set[uuid.UUID]
) -> dict[uuid.UUID, str]:
    """The pages of *this campaign* the reader can see, among *wanted*, by
    title as they read it. Anything else is refused alike (a page of another
    campaign and one she can't see are not told apart)."""
    if not wanted:
        return {}
    rows = (
        await db.execute(
            select(
                LoreEntry.id,
                LoreEntry.title,
                LoreEntry.player_title,
                LoreEntry.identified_at,
            ).where(
                LoreEntry.campaign_id == campaign_id,
                LoreEntry.id.in_(wanted),
                LoreEntry.deleted_at.is_(None),
            )
        )
    ).all()
    seen = await wiki_audience.visible_page_ids(db, viewer, [r.id for r in rows])
    found = {r.id: wiki_audience.title_for(r, viewer) for r in rows if r.id in seen}
    if set(found) != wanted:
        raise _bad("A fact can only link to a page in this campaign that you can see.")
    return found


async def save(
    db: AsyncSession,
    *,
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    reader,
    right: str,
    data: FillSaveIn,
    extras: dict | None = None,
) -> SaveResult:
    """``POST .../fill/save``. Every check first, then every write in one
    transaction (a savepoint, so a failure part-way leaves nothing); the caller
    commits once and queues ``SaveResult.summarise``."""
    page = data.page
    editors_new = page.id is None
    if len(data.pages) + (1 if editors_new else 0) > MAX_NEW_PAGES:
        raise _bad(f"A save makes at most {MAX_NEW_PAGES} new pages.")

    # The editor's page that already exists: only its facts, and only by
    # someone who may edit it.
    existing = None
    if not editors_new:
        existing = await lore_service.get_lore_entry(db, page.id, campaign_id)
        if existing is None or existing.id not in await wiki_audience.visible_page_ids(
            db, reader.viewer, [existing.id]
        ):
            raise HTTPException(
                status_code=404,
                detail="Wayside Table can't find that page. Check the link and try again.",
            )
        if reader.right(existing) != wiki_edit.EDIT:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=wiki_edit.refusal(reader.edit_mode),
            )
        if right != wiki_edit.EDIT:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=wiki_edit.refusal(reader.edit_mode),
            )

        if page.base_version_id is not None:
            # Held until the request ends, as PATCH /lore holds it.
            now = await db.scalar(
                select(LoreEntry.version_id)
                .where(LoreEntry.id == existing.id)
                .with_for_update()
            )
            if now != page.base_version_id:
                raise FillStale

    # Keys, ids and titles.
    ids: dict[str, uuid.UUID] = {}
    titles: dict[str, str] = {}
    for p in data.pages:
        key = (p.key or "").strip()
        if not key:
            raise _bad("Each new page needs a key.")
        if key in ids or key == EDITORS_PAGE:
            raise _bad(f"The key {key} is used twice.")
        ids[key] = uuid.uuid4()
        titles[key] = p.title.strip()
    drafts_in: list[tuple[str | None, FillPageIn]] = [
        (p.key.strip(), p) for p in data.pages
    ]  # type: ignore[union-attr]
    if editors_new:
        drafts_in.append((None, page))
    for _key, p in drafts_in:
        if not p.title.strip():
            raise _bad("A page needs a name.")

    # Links: every id a fact names is a page of this campaign the reader sees.
    wanted = {
        f.related_entry_id
        for _k, p in drafts_in + ([(None, page)] if existing else [])
        for f in p.facts
        if f.related_entry_id is not None
    }
    linked = await _linked(db, campaign_id, reader.viewer, wanted)

    drafts: list[_Draft] = []
    for key, p in drafts_in:
        entry_type = _entry_type(p.entry_type)
        try:
            wiki_text.check_writable(p.body, reader.roster, reader.viewer)
        except wiki_text.WikiTextError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.detail) from None
        drafts.append(
            _Draft(
                key=key or EDITORS_PAGE,
                id=ids[key] if key else uuid.uuid4(),
                entry_type=entry_type,
                title=p.title.strip(),
                body=p.body,
                facts=_facts_for(p, key, ids, titles, linked, reader=reader),
                # A new person page the roll made carries the pronouns it
                # rolled (#1376); the editor's own page takes all its extras.
                extras=(extras or {}) if key is None else _new_page_extras(p),
            )
        )
    existing_facts = (
        _facts_for(page, None, ids, titles, linked, reader=reader) if existing else []
    )

    if right == wiki_edit.EDIT:
        # D72: every title is checked before anything is written. A clash is
        # reported by key; nothing is renamed.
        clashes: list[dict] = []
        seen_keys: dict[str, str] = {}
        for d in drafts:
            k = wiki_links.key(d.title)
            if k in seen_keys:
                clashes.append({"key": d.key, "title": d.title, "existing_id": None})
                continue
            seen_keys[k] = d.key
            other = await wiki_links.title_clash(
                db, campaign_id, d.title, reader.viewer
            )
            if other is not None:
                clashes.append(
                    {"key": d.key, "title": d.title, "existing_id": str(other.id)}
                )
        if clashes:
            raise FillClash(clashes)

    # The writes: one transaction.
    result = SaveResult(page=None, made=[], suggested=right != wiki_edit.EDIT)
    last = len(drafts) - 1
    async with db.begin_nested():
        for i, d in enumerate(drafts):
            if right == wiki_edit.SUGGEST:
                # IS-054: a player's page waits in the GMs' queue, as a
                # hand-made one does.
                from datetime import datetime, timezone

                entry = LoreEntry(
                    id=d.id,
                    campaign_id=campaign_id,
                    created_by=user_id,
                    entry_type=d.entry_type,
                    title=d.title,
                    body=wiki_text.normalise(d.body),
                    sidebar_fields=d.facts,
                    pronouns=d.extras.get("pronouns"),
                    timeline_events=d.extras.get("timeline_events") or [],
                    facts_dismissed=d.extras.get("facts_dismissed") or [],
                    proposed_by_bot=True,
                    bot_proposed_at=datetime.now(timezone.utc),
                )
                db.add(entry)
                await db.flush()
                if d.extras.get("audience") is not None:
                    await wiki_audience.set_page_audience(
                        db, entry, d.extras["audience"]
                    )
                await wiki_links.index_page(db, entry, fresh=True)
            else:
                entry = await lore_service.create_lore_entry_draft(
                    db,
                    campaign_id=campaign_id,
                    creator_id=user_id,
                    entry_type=d.entry_type,
                    title=d.title,
                    body=d.body,
                    linked_session_id=None,
                    sidebar_fields=d.facts,
                    entry_id=d.id,
                    relink=i == last,
                    **d.extras,
                )
                if policy.should_summarise(d.body):
                    result.summarise.append(entry)
            if d.key == EDITORS_PAGE:
                result.page = entry
            else:
                result.made.append((d.key, entry))
        if existing is not None:
            # Read again under the lock: the facts are written back as a whole.
            existing = await lore_service.get_lore_entry(
                db, existing.id, campaign_id, include_deleted=True, for_update=True
            )
            have = {
                str(f.get("label") or "").strip().casefold()
                for f in wiki_audience.visible_items(
                    reader.viewer, existing.sidebar_fields or [], existing
                )
                if isinstance(f, dict) and str(f.get("value") or "").strip()
            }
            added = [f for f in existing_facts if f["label"].casefold() not in have]
            if added:
                await lore_service.update_lore_entry(
                    db,
                    existing,
                    {"sidebar_fields": list(existing.sidebar_fields or []) + added},
                    editor_id=user_id,
                    commit=False,
                )
            result.page = existing
    return result
