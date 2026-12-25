"""Prep sheets, story arcs and the shelf in a campaign's export, and back in on
import (#830; export schema 15).

Three sections of ``data.json``, each marked ``"audience": {"kind": "gm"}``:
they are the GMs' in every Wayside Table (every route that reads them is a GM's),
and the mark says so to whoever opens the file. The importer does not read the
mark, because there is no audience column for it to set: what it writes can
only ever be read by a GM. The one exception is a **reveal**, which is what the
table was shown, so each reveal carries the audience it was shown to.

**What goes out**

* ``story_arcs``: every arc that isn't deleted, in its order.
* ``prep``: each session's sheet (what the GM wants, the beats, which live in
  ``sessions.beat_notes``, and the drafted plan) and every live item, For later
  included.
* ``shelf``: the campaign's live scenes, its pins, every session's cards and
  every reveal.

**What comes back in**, and how each reference is found again

* A **session**, a **wiki page**, a **scene**, a **pin** and a **card** are
  named by the file's own keys, and come back as the new campaign's rows. A
  key that names nothing comes back as no link, never as a guess.
* A **Workbench run** does not travel (the run history is the old server's).
  A card, a pin or an item of one comes back with no live link and reads from
  its snapshot, which is what it does already when a run is swept.
* A **rule** is a record of a content pack the new server may not have. Since
  schema 19 (#1070) the file names the pack and the record
  (``rules_archive``), and the card, pin or item is linked again where this
  server has both; otherwise, and in every older file, it comes back with no
  live link and reads from its snapshot, as it does when a pack is
  re-imported.
* A plan's parts name their cards and its NPCs their pages, by key.
* **Members are not named anywhere**: whoever made a card or showed a reveal
  comes back as the importer, as the rest of the import does.

**Audiences, which an import must never widen**

* A reveal **taken back** comes back taken back.
* A reveal shown to the table or the main party comes back as it was. One
  shown to named people, to one person, or to a party other than the main one
  comes back as **the GMs'**: nobody it names has an account in the new
  campaign (``discussion_archive`` has the same rule).
* A reveal of a page the file does not carry is left out: with no page to
  hang its audience on it would read as a card's reveal, and a card's reveal
  is the whole table's.
* **A page in the bin is in the file (#1009), so what is made of it is too.**
  A wiki card, a pin and a prep item of a binned page travel, naming it by
  its key, and so does a reveal of it (D265: what was shown stays shown until
  a GM takes it back). They come back beside a page that is in the bin, which
  is where they are in the old campaign: the card and the item read from
  their snapshot until the page is restored, and the handouts list leaves the
  reveal out until then (``handout_service.list_revealed_to``).
* **A page's own reveal that has a session on it stays on that session's
  "Shown at the table" while its page is in the bin** (a handout shown with a
  session, a stat block shown during play): ``shelf_service.list_reveals``
  asks the reveal's audience and never its page. That is D265 on the old
  server, and it travels: the player who read it under the session there
  reads it under the session here, by the title it was shown with (the
  table's, never an unidentified item's true name). Only the handouts list
  drops it; only "Take it back" removes it.
* **A proposal in the bin is not (#990)**, like every proposal. A card, pin
  or item of one is left out: its snapshot is a copy of a page the file does
  not hold (``archive_bin``).

**What does not travel, and why**

* Discord message and channel ids (``shelf_reveals.discord_*``,
  ``shelf_reveal_messages``): they name posts on another server. A reveal
  comes back shown in Wayside Table only, so "discord" is dropped from its
  ``targets`` and a later showing can post to the new channel.
* Workbench runs, the plan's run (``plan_result_id``) and History.
* Removed prep items, deleted arcs and deleted scenes: each is an undo, and
  the undo is offered only on the page that made it. A card filed in a deleted
  scene comes back unfiled, which is how it read.
* **A card taken off the shelf does travel, as taken off.** It still stands
  for its pin on its session, and without it the pin would put the card back.

**Pins ride as before.** A pin is an interval over the sessions, so its three
session keys are all it needs. Where a pin covers a shelf that already has a
card of the same source and nobody has opened that shelf since, the source
campaign would make that card the pin's on the next read
(``shelf_service.reconcile_pins``). The export writes that adoption into the
file, because a generated card, and a rule card whose pack the new server does
not have, has no source id after the import for the new campaign to match it
by.
"""

from __future__ import annotations

import logging
import uuid
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import NamedTuple

from pydantic import ValidationError
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.audience import AUDIENCE_GM, AUDIENCE_PARTY, AUDIENCE_TABLE
from app.models.campaign_arc import ArcStatus, CampaignArc
from app.models.campaign_character import CampaignCharacter
from app.models.prep_item import PREP_ITEM_KINDS, PREP_ITEM_SECTIONS, PrepItem
from app.models.prep_sheet import PrepSheet
from app.models.scene import Scene
from app.models.lore_entry import LoreEntry
from app.models.session import Session, SessionStatus
from app.models.shelf_card import SHELF_CARD_KIND_RULE, SHELF_CARD_KINDS, ShelfCard
from app.models.shelf_pin import ShelfPin
from app.models.shelf_reveal import (
    REVEAL_KIND_HANDOUT,
    REVEAL_KIND_STAT_BLOCK,
    REVEAL_KINDS,
    REVEAL_TARGET_PLAYERS,
    REVEAL_TARGET_SCREEN,
    ShelfReveal,
)
from app.schemas.prep import WANT_MAX, PrepPlanIn
from app.schemas.scene import SCENE_NAME_MAX, clean_scene_name
from app.services import archive_json as J
from app.services import (
    archive_bin,
    import_bounds,
    rules_archive,
    scene_service,
    shelf_service,
)

logger = logging.getLogger(__name__)

#: How each section says whose it is.
GM_ONLY = {"kind": AUDIENCE_GM}

#: A reveal's audiences an import keeps as they are; any other becomes the GMs'.
KEPT_ON_IMPORT = (AUDIENCE_TABLE, AUDIENCE_PARTY)


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt is not None else None


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _rows(value) -> list[dict]:
    return [r for r in value if isinstance(r, dict)] if isinstance(value, list) else []


def _live_rows(value, marks: tuple[str, ...] = archive_bin.DELETED_MARKS) -> list[dict]:
    """The file's rows, without any that says it was deleted (#990): there is
    no importing a row into the bin, so it must not come back live."""
    return [r for r in _rows(value) if not archive_bin.marked_deleted(r, marks)]


def _text(value) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _key(value) -> str | None:
    """A reference as the file's maps are keyed: a string, or no reference."""
    return None if value is None or isinstance(value, bool) else str(value)


# ── Export ───────────────────────────────────────────────────────────────────


def _plan_out(plan, card_key: dict, lore_key: dict) -> dict | None:
    """A stored plan with its ids as the file's keys."""
    if not isinstance(plan, dict):
        return None

    def ref(value, keys: dict) -> str | None:
        try:
            return keys.get(uuid.UUID(str(value))) if value else None
        except ValueError:
            return None

    out = {
        "strong_start": str(plan.get("strong_start") or ""),
        "loose_ends": [str(x) for x in plan.get("loose_ends") or []],
    }
    for part in ("scenes", "secrets"):
        out[part] = [
            {
                "text": str(p.get("text") or ""),
                "shelf_card_key": ref(p.get("shelf_card_id"), card_key),
            }
            for p in _rows(plan.get(part))
        ]
    out["npcs"] = [
        {
            "name": str(p.get("name") or ""),
            "note": str(p.get("note") or ""),
            "lore_key": ref(p.get("lore_entry_id"), lore_key),
            "shelf_card_key": ref(p.get("shelf_card_id"), card_key),
        }
        for p in _rows(plan.get("npcs"))
    ]
    return out


async def live_arcs(db: AsyncSession, campaign_id: uuid.UUID) -> list[CampaignArc]:
    """The campaign's story arcs that are not deleted, in their order. An
    arc's place in this list is its key in the file (schema 17, #991), which
    a quest names its arc by (``quest_archive``)."""
    return list(
        (
            await db.scalars(
                select(CampaignArc)
                .where(
                    CampaignArc.campaign_id == campaign_id,
                    CampaignArc.deleted_at.is_(None),
                )
                .order_by(
                    CampaignArc.sort_order, CampaignArc.created_at, CampaignArc.id
                )
            )
        ).all()
    )


async def export_sections(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    *,
    sessions: list,
    lore_entries: list,
    member_key: dict[uuid.UUID, str],
    session_key: dict[uuid.UUID, str],
    lore_key: dict[uuid.UUID, str],
    main_party: uuid.UUID | None,
    binned_lore_ids: set[uuid.UUID] | frozenset = frozenset(),
) -> dict:
    """``story_arcs``, ``prep`` and ``shelf`` for ``data.json``.

    *sessions* and *lore_entries* are the rows the export already wrote, and
    the three ``*_key`` maps the keys it gave them; *lore_key* names the
    pages in the bin as well, which travel (#1009). *binned_lore_ids* are
    what is in the bin and was not written: the proposals (#990).
    """
    session_ids = list(session_key)

    def of_a_binned_page(row) -> bool:
        return row.lore_entry_id is not None and row.lore_entry_id in binned_lore_ids

    arcs = await live_arcs(db, campaign_id)

    scenes = (
        await db.scalars(
            select(Scene)
            .where(Scene.campaign_id == campaign_id, Scene.deleted_at.is_(None))
            .order_by(Scene.sort, Scene.created_at, Scene.id)
        )
    ).all()
    scene_key = {s.id: str(i) for i, s in enumerate(scenes)}

    pins = (
        await db.scalars(
            select(ShelfPin)
            .where(ShelfPin.campaign_id == campaign_id)
            .order_by(ShelfPin.created_at, ShelfPin.id)
        )
    ).all()
    # A pin whose first session the file does not carry has nowhere to start,
    # and a pin of a binned proposal is a copy of a page the file does not
    # hold (#990). A binned page's pin travels with its page (#1009).
    pins = [
        p for p in pins if p.start_session_id in session_key and not of_a_binned_page(p)
    ]
    pin_key = {p.id: str(i) for i, p in enumerate(pins)}

    cards: list[ShelfCard] = []
    if session_ids:
        cards = list(
            (
                await db.scalars(
                    select(ShelfCard)
                    .join(Session, Session.id == ShelfCard.session_id)
                    .where(Session.campaign_id == campaign_id)
                    .order_by(ShelfCard.created_at, ShelfCard.id)
                )
            ).all()
        )
    # The same for a card: one of a binned proposal is left out (#990), taken
    # off the shelf or not, since its pin is left out too.
    cards = [c for c in cards if not of_a_binned_page(c)]
    card_key = {c.id: str(i) for i, c in enumerate(cards)}

    # The adoptions the next read of each shelf would make (see the module's
    # "Pins ride as before"): a card of a pin's source becomes the pin's.
    adopted: dict[uuid.UUID, uuid.UUID] = {}
    if pins and cards:
        smap = {s.id: shelf_service._sort_key(s) for s in sessions}
        by_session: dict[uuid.UUID, list[ShelfCard]] = {}
        for card in cards:
            by_session.setdefault(card.session_id, []).append(card)
        for session in sessions:
            here = by_session.get(session.id)
            if not here or session.status == SessionStatus.cancelled:
                continue
            arriving = shelf_service._pins_arriving(pins, smap, smap[session.id], here)
            for pin, card in arriving:
                if card is not None:
                    adopted[card.id] = pin.id

    sheets = {}
    items: list[PrepItem] = []
    if session_ids:
        sheets = {
            s.session_id: s
            for s in (
                await db.scalars(
                    select(PrepSheet)
                    .join(Session, Session.id == PrepSheet.session_id)
                    .where(Session.campaign_id == campaign_id)
                )
            ).all()
        }
    items = [
        i
        for i in (
            await db.scalars(
                select(PrepItem)
                .where(
                    PrepItem.campaign_id == campaign_id,
                    PrepItem.removed_at.is_(None),
                )
                .order_by(PrepItem.created_at, PrepItem.id)
            )
        ).all()
        if (i.session_id is None or i.session_id in session_key)
        and not of_a_binned_page(i)
    ]

    # The rules-pack record behind each rule (v19, #1070), named the way
    # another server can find it: never its id. See ``rules_archive``.
    rule_refs = await rules_archive.refs_out(
        db, [row.reference_entry_id for row in (*pins, *cards, *items)]
    )

    return {
        "story_arcs": {
            "audience": GM_ONLY,
            "arcs": [
                {
                    # What a quest names its arc by (schema 17, #991).
                    "key": str(position),
                    "title": a.title,
                    "status": a.status.value,
                    "sort_order": a.sort_order,
                    "notes": a.notes,
                    "created_at": _iso(a.created_at),
                }
                for position, a in enumerate(arcs)
            ],
        },
        "prep": {
            "audience": GM_ONLY,
            "sheets": [
                {
                    "session_key": session_key[s.id],
                    "want": sheet.want if sheet else None,
                    "beat_notes": s.beat_notes,
                    "plan": _plan_out(sheet.plan, card_key, lore_key)
                    if sheet
                    else None,
                    "plan_drafted_at": _iso(sheet.plan_drafted_at) if sheet else None,
                    "inputs_changed_at": _iso(sheet.inputs_changed_at)
                    if sheet
                    else None,
                    # Autosave's token (D40). None: the session has beats and
                    # no sheet of its own yet.
                    "version": sheet.version if sheet else None,
                    "updated_at": _iso(sheet.updated_at) if sheet else None,
                }
                for s in sessions
                if (sheet := sheets.get(s.id)) is not None
                or (s.beat_notes or "").strip()
            ],
            "items": [
                {
                    # None is For later (IS-352).
                    "session_key": session_key.get(i.session_id),
                    "section": i.section,
                    "kind": i.kind,
                    "lore_key": lore_key.get(i.lore_entry_id),
                    rules_archive.CARD_REF: rule_refs.get(i.reference_entry_id),
                    "snapshot": i.snapshot or {},
                    "pin_key": pin_key.get(i.pin_id),
                    "sort": i.sort,
                    "created_at": _iso(i.created_at),
                }
                for i in items
            ],
        },
        "shelf": {
            "audience": GM_ONLY,
            "scenes": [
                {
                    "key": scene_key[s.id],
                    "name": s.name,
                    "sort": s.sort,
                    "made_for_session_key": session_key.get(s.session_id),
                    "created_at": _iso(s.created_at),
                }
                for s in scenes
            ],
            "pins": [
                {
                    "key": pin_key[p.id],
                    "card_kind": p.card_kind,
                    "lore_key": lore_key.get(p.lore_entry_id),
                    rules_archive.CARD_REF: rule_refs.get(p.reference_entry_id),
                    "snapshot": p.snapshot or {},
                    "scene_key": scene_key.get(p.scene_id),
                    "start_session_key": session_key[p.start_session_id],
                    "shelf_start_session_key": session_key.get(
                        p.shelf_start_session_id
                    ),
                    "end_session_key": session_key.get(p.end_session_id),
                    "created_at": _iso(p.created_at),
                }
                for p in pins
            ],
            "cards": [
                {
                    "key": card_key[c.id],
                    "session_key": session_key[c.session_id],
                    "card_kind": c.card_kind,
                    "lore_key": lore_key.get(c.lore_entry_id),
                    rules_archive.CARD_REF: rule_refs.get(c.reference_entry_id),
                    "snapshot": c.snapshot or {},
                    # A rules creature's own hit points and conditions (D207).
                    "resources": c.resources,
                    "position": c.position or {},
                    "tonight_notes": c.tonight_notes,
                    "scene_key": scene_key.get(c.scene_id),
                    # What the table may see of it (#245).
                    "player_text": c.player_text,
                    "pin_key": pin_key.get(c.pin_id or adopted.get(c.id)),
                    "notes_harvested_at": _iso(c.notes_harvested_at),
                    "removed_at": _iso(c.removed_at),
                    "off_with_pin": c.off_with_pin,
                    "created_at": _iso(c.created_at),
                }
                for c in cards
            ],
            "reveals": await _reveals_out(
                db,
                campaign_id,
                member_key=member_key,
                session_key=session_key,
                lore_key=lore_key,
                card_key=card_key,
                main_party=main_party,
                binned_lore_ids=binned_lore_ids,
            ),
        },
    }


async def _reveals_out(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    *,
    member_key: dict,
    session_key: dict,
    lore_key: dict,
    card_key: dict,
    main_party: uuid.UUID | None,
    binned_lore_ids: set[uuid.UUID] | frozenset,
) -> list[dict]:
    if not session_key and not lore_key:
        return []
    reveals = (
        await db.scalars(
            select(ShelfReveal)
            .options(selectinload(ShelfReveal.audience_people))
            .where(
                or_(
                    # The campaign's sessions and pages, as subqueries and not
                    # lists of their keys, which would carry an argument each
                    # (#1113). ``session_key`` is every session; ``lore_key``
                    # every page, live or binned, but a proposal.
                    ShelfReveal.session_id.in_(
                        select(Session.id).where(Session.campaign_id == campaign_id)
                    ),
                    ShelfReveal.lore_entry_id.in_(
                        select(LoreEntry.id).where(
                            LoreEntry.campaign_id == campaign_id,
                            LoreEntry.proposed_by_bot == False,  # noqa: E712
                        )
                    ),
                )
            )
            .order_by(ShelfReveal.revealed_at, ShelfReveal.id)
        )
    ).all()
    if not reveals:
        return []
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

    out = []
    for r in reveals:
        if r.lore_entry_id is not None:
            # A page's reveal needs its page: see the module docstring.
            if r.lore_entry_id not in lore_key or r.lore_entry_id in binned_lore_ids:
                continue
        elif r.session_id not in session_key:
            continue
        kind = r.audience_kind
        if kind == AUDIENCE_PARTY and r.audience_party_id not in (None, main_party):
            # Another party than the main one: the import has only one.
            kind = AUDIENCE_GM
        named = [p.user_id for p in r.audience_people if p.user_id is not None]
        if r.audience_user_id is not None:
            named.append(r.audience_user_id)
        out.append(
            {
                "session_key": session_key.get(r.session_id),
                "card_key": card_key.get(r.shelf_card_id),
                "lore_key": lore_key.get(r.lore_entry_id),
                "piece_label": r.piece_label,
                "kind": r.kind,
                "audience": {
                    "kind": kind,
                    "member_keys": sorted(
                        {member_key[u] for u in named if u in member_key}
                    ),
                    "characters": [
                        {
                            "member_key": member_key.get(
                                characters[p.character_id].user_id
                            ),
                            "name": characters[p.character_id].name,
                        }
                        for p in r.audience_people
                        if p.character_id is not None and p.character_id in characters
                    ],
                },
                # Frozen when it was shown (#245): what the table read.
                "title": r.title,
                "player_text": r.player_text,
                "targets": list(r.targets or []),
                "revealed_at": _iso(r.revealed_at),
                "taken_back": r.revoked_at is not None,
                "taken_back_at": _iso(r.revoked_at),
            }
        )
    return out


# ── Import ───────────────────────────────────────────────────────────────────


def _plan_in(plan, card_by_key: dict, lore_by_key: dict, session_id) -> dict | None:
    """The file's plan as the sheet stores one, or None if it isn't a plan.

    A part's card must be on this sheet's own shelf, as
    ``prep_service.plan_part_to_shelf`` insists.
    """
    if not isinstance(plan, dict):
        return None

    def card(part: dict) -> str | None:
        found = card_by_key.get(_key(part.get("shelf_card_key")))
        if found is None or found.session_id != session_id:
            return None
        return str(found.id)

    def page(part: dict) -> str | None:
        found = lore_by_key.get(_key(part.get("lore_key")))
        return str(found.id) if found is not None else None

    try:
        shaped = {
            "strong_start": plan.get("strong_start") or "",
            "loose_ends": plan.get("loose_ends") or [],
            "scenes": [
                {"text": p.get("text") or "", "shelf_card_id": card(p)}
                for p in _rows(plan.get("scenes"))
            ],
            "secrets": [
                {"text": p.get("text") or "", "shelf_card_id": card(p)}
                for p in _rows(plan.get("secrets"))
            ],
            "npcs": [
                {
                    "name": p.get("name") or "",
                    "note": p.get("note") or "",
                    "lore_entry_id": page(p),
                    "shelf_card_id": card(p),
                }
                for p in _rows(plan.get("npcs"))
            ],
        }
        return PrepPlanIn.model_validate(shaped).model_dump(mode="json")
    except ValidationError:
        return None


def _resources(value) -> dict | None:
    """A rules card's hit points and conditions, if they have the shape
    ``shelf_service.apply_card_resources`` writes."""
    if not isinstance(value, dict):
        return None
    for part in ("hp", "conditions"):
        if part in value and not isinstance(value[part], dict):
            return None
    return value


class _Made(NamedTuple):
    """A pin or a card this import made, as what points at it needs it: its
    id, and a card's session. Kept in place of the row itself, which is then
    let go once it is written (#1105): a hundred thousand cards held whole
    is what the count is for."""

    id: uuid.UUID
    session_id: uuid.UUID | None = None


def _sections_in(data: dict) -> dict[str, list[dict]]:
    """The file's rows of each kind, as :func:`import_sections` loops over
    them: the one place they are read, for the import and for its count."""
    shelf = _dict(data.get("shelf"))
    prep = _dict(data.get("prep"))
    return {
        "story_arcs": _live_rows(_dict(data.get("story_arcs")).get("arcs")),
        "scenes": _live_rows(shelf.get("scenes")),
        "shelf_pins": _live_rows(shelf.get("pins")),
        # ``removed_at`` is not a deletion here: a card taken off its shelf
        # comes in, taken off. ``deleted_at`` is.
        "shelf_cards": _live_rows(shelf.get("cards")),
        "reveals": _live_rows(shelf.get("reveals")),
        "prep_sheets": _live_rows(prep.get("sheets")),
        "prep_items": _live_rows(prep.get("items"), archive_bin.REMOVED_MARKS),
    }


def count(data: dict) -> dict[str, int]:
    """How many rows of each kind :func:`import_sections` would loop over,
    for the count an import takes before it builds anything
    (``import_bounds``, #1105)."""
    return {kind: len(rows) for kind, rows in _sections_in(data).items()}


async def import_sections(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    data: dict,
    *,
    importing_user_id: uuid.UUID,
    session_by_key: dict,
    lore_by_key: dict,
    rules: rules_archive.Links | None = None,
) -> dict[str, CampaignArc]:
    """Add the archive's arcs, prep and shelf to the new campaign, inside the
    caller's transaction. An archive from before schema 15 has none of the
    three and adds nothing. Anything malformed is skipped, as the rest of the
    import does.

    Returns the arcs it made by the file's keys (schema 17), for the quests
    that name one; the first arc to claim a key keeps it.

    *rules* is what this server holds of the rules-pack records the file
    names (v19, #1070): a rule's card, pin or item is linked to its record
    again through it, and stands alone when it finds none. Without it (a file
    older than 19) every rule stands alone, as it always did."""
    now = datetime.now(timezone.utc)
    left_out: Counter[str] = Counter()
    rules = rules if rules is not None else rules_archive.Links()
    sections = _sections_in(data)
    # Rows are written as they come, a few thousand at a time (#1105).
    written = import_bounds.Written(db)

    def rule_of(raw: dict, kind, *, unless=None) -> tuple:
        """A rule row's record here, and its snapshot. The snapshot is the
        row's own copy and comes in as it is; where the link is made its
        ``pack_id``, the old server's, is this server's pack."""
        snapshot = _dict(raw.get("snapshot"))
        if kind != SHELF_CARD_KIND_RULE:
            return None, snapshot
        found = rules.link(raw.get(rules_archive.CARD_REF), unless=unless)
        if found is None:
            return None, snapshot
        if "pack_id" in snapshot:
            snapshot = {**snapshot, "pack_id": str(found.pack_id)}
        return found.entry_id, snapshot

    # The rows these point at (sessions, pages) must exist before they do.
    await db.flush()

    def session_for(value):
        return session_by_key.get(_key(value))

    def page_for(value):
        return lore_by_key.get(_key(value))

    def made(raw: dict, index: int) -> datetime:
        """When a row was made; without one, the file's order."""
        return J.parse_time(raw.get("created_at")) or now + timedelta(
            microseconds=index
        )

    # ── Story arcs ────────────────────────────────────────────────────────
    arc_by_key: dict[str, CampaignArc] = {}
    for position, raw in enumerate(sections["story_arcs"]):
        title = _text(raw.get("title"))
        if title is None:
            left_out["story_arcs"] += 1
            continue
        try:
            arc_status = ArcStatus(raw.get("status") or "planned")
        except ValueError:
            arc_status = ArcStatus.planned
        sort_order = raw.get("sort_order")
        arc = CampaignArc(
            id=uuid.uuid4(),
            campaign_id=campaign_id,
            title=title.strip(),
            status=arc_status,
            sort_order=sort_order
            if isinstance(sort_order, int) and not isinstance(sort_order, bool)
            else position,
            notes=raw.get("notes") if isinstance(raw.get("notes"), str) else None,
            created_at=made(raw, position),
        )
        db.add(arc)
        arc_key = _key(raw.get("key"))
        if arc_key is not None:
            arc_by_key.setdefault(arc_key, arc)

    # ── Scenes ────────────────────────────────────────────────────────────
    # Two live scenes can't share a name (D114). The index is the judge of
    # "the same name", so a second one is found by asking it, and files its
    # cards in the first.
    scene_by_key: dict[str, Scene] = {}
    for position, raw in enumerate(sections["scenes"]):
        key = _key(raw.get("key"))
        name = clean_scene_name(raw["name"]) if isinstance(raw.get("name"), str) else ""
        if key is None or not name or len(name) > SCENE_NAME_MAX:
            left_out["scenes"] += 1
            continue
        sort = raw.get("sort")
        made_for = session_for(raw.get("made_for_session_key"))
        scene = Scene(
            id=uuid.uuid4(),
            campaign_id=campaign_id,
            name=name,
            sort=sort
            if isinstance(sort, int) and not isinstance(sort, bool) and sort >= 0
            else position,
            session_id=made_for.id if made_for else None,
            created_by=importing_user_id,
            created_at=made(raw, position),
        )
        try:
            async with db.begin_nested():
                db.add(scene)
                await db.flush()
        except IntegrityError:
            scene = await scene_service.find_live_by_name(db, campaign_id, name)
            if scene is None:
                left_out["scenes"] += 1
                continue
        scene_by_key[key] = scene

    # ── Pins ──────────────────────────────────────────────────────────────
    pin_by_key: dict[str, _Made] = {}
    for position, raw in enumerate(sections["shelf_pins"]):
        key = _key(raw.get("key"))
        start = session_for(raw.get("start_session_key"))
        if key is None or start is None or raw.get("card_kind") not in SHELF_CARD_KINDS:
            left_out["shelf_pins"] += 1
            continue
        page = page_for(raw.get("lore_key"))
        scene = scene_by_key.get(_key(raw.get("scene_key")))
        shelf_start = session_for(raw.get("shelf_start_session_key"))
        end = session_for(raw.get("end_session_key"))
        if raw.get("end_session_key") is not None and end is None:
            # An ended pin whose end can't be found would ride for ever.
            left_out["shelf_pins"] += 1
            continue
        rule_id, snapshot = rule_of(raw, raw["card_kind"])
        pin = ShelfPin(
            id=uuid.uuid4(),
            campaign_id=campaign_id,
            card_kind=raw["card_kind"],
            lore_entry_id=page.id if page else None,
            reference_entry_id=rule_id,
            snapshot=snapshot,
            scene_id=scene.id if scene else None,
            start_session_id=start.id,
            shelf_start_session_id=shelf_start.id if shelf_start else None,
            end_session_id=end.id if end else None,
            created_by=importing_user_id,
            created_at=made(raw, position),
        )
        db.add(pin)
        pin_by_key[key] = _Made(pin.id)
        await written.more()
    await db.flush()

    # ── Cards ─────────────────────────────────────────────────────────────
    card_by_key: dict[str, _Made] = {}
    # A shelf has one card of a page (``uq_shelf_cards_session_lore``); a
    # second in the file stands for the first.
    page_cards: dict[tuple[uuid.UUID, uuid.UUID], _Made] = {}
    # And one card of a pack's record (``uq_shelf_cards_session_reference``).
    # A second in the file keeps its own notes and its own copy, so it comes
    # in as a card of its own, standing alone.
    rule_cards: set[tuple[uuid.UUID, uuid.UUID]] = set()
    for position, raw in enumerate(sections["shelf_cards"]):
        key = _key(raw.get("key"))
        session = session_for(raw.get("session_key"))
        if (
            key is None
            or session is None
            or raw.get("card_kind") not in SHELF_CARD_KINDS
        ):
            left_out["shelf_cards"] += 1
            continue
        page = page_for(raw.get("lore_key"))
        if page is not None and (session.id, page.id) in page_cards:
            card_by_key[key] = page_cards[(session.id, page.id)]
            continue
        scene = scene_by_key.get(_key(raw.get("scene_key")))
        pin = pin_by_key.get(_key(raw.get("pin_key")))
        removed = J.parse_time(raw.get("removed_at"))
        rule_id, snapshot = rule_of(
            raw,
            raw["card_kind"],
            unless=lambda found, shelf_id=session.id: (shelf_id, found.entry_id)
            in rule_cards,
        )
        if rule_id is not None:
            rule_cards.add((session.id, rule_id))
        card = ShelfCard(
            id=uuid.uuid4(),
            session_id=session.id,
            card_kind=raw["card_kind"],
            lore_entry_id=page.id if page else None,
            reference_entry_id=rule_id,
            snapshot=snapshot,
            resources=_resources(raw.get("resources")),
            position=_dict(raw.get("position")),
            tonight_notes=_text(raw.get("tonight_notes")),
            scene_id=scene.id if scene else None,
            player_text=_text(raw.get("player_text")),
            pin_id=pin.id if pin else None,
            notes_harvested_at=J.parse_time(raw.get("notes_harvested_at")),
            # Anything in ``removed_at`` that isn't a time still means "off
            # the shelf": the card must not come back on it.
            removed_at=removed or (now if raw.get("removed_at") else None),
            off_with_pin=bool(raw.get("removed_at"))
            and raw.get("off_with_pin") is True,
            created_by=importing_user_id,
            created_at=made(raw, position),
        )
        db.add(card)
        card_by_key[key] = _Made(card.id, card.session_id)
        if page is not None:
            page_cards[(session.id, page.id)] = card_by_key[key]
        await written.more()
    await db.flush()

    # ── Reveals ───────────────────────────────────────────────────────────
    for raw in sections["reveals"]:
        kind = raw.get("kind") or REVEAL_KIND_HANDOUT
        if kind not in REVEAL_KINDS:
            left_out["reveals"] += 1
            continue
        session = session_for(raw.get("session_key"))
        of_a_page = raw.get("lore_key") is not None
        page = page_for(raw.get("lore_key"))
        audience = _dict(raw.get("audience")).get("kind")
        narrowed = audience if audience in KEPT_ON_IMPORT else AUDIENCE_GM
        if of_a_page or kind == REVEAL_KIND_STAT_BLOCK:
            if page is None:
                left_out["reveals"] += 1
                continue
        elif session is None or narrowed != AUDIENCE_TABLE:
            # A card's reveal is its session's, and the whole table's: the
            # readers never ask its audience (``reveal_visible_to``). One
            # marked for anybody narrower is not brought in as that.
            left_out["reveals"] += 1
            continue
        card = card_by_key.get(_key(raw.get("card_key")))
        if card is not None and (session is None or card.session_id != session.id):
            card = None
        taken_back = bool(raw.get("taken_back")) or bool(raw.get("taken_back_at"))
        targets = raw.get("targets") if isinstance(raw.get("targets"), list) else []
        reveal = ShelfReveal(
            id=uuid.uuid4(),
            session_id=session.id if session else None,
            lore_entry_id=page.id if page else None,
            piece_label=_text(raw.get("piece_label")),
            kind=kind,
            audience_kind=narrowed,
            shelf_card_id=card.id if card else None,
            title=_text(raw.get("title")) or "Untitled",
            player_text=raw.get("player_text")
            if isinstance(raw.get("player_text"), str)
            else "",
            # Wayside Table's own surfaces only: the Discord post and Foundry's
            # copy belong to the campaign the file came from.
            targets=[
                target
                for target in (REVEAL_TARGET_PLAYERS, REVEAL_TARGET_SCREEN)
                if target in targets
            ],
            revealed_by=importing_user_id,
            revealed_at=J.parse_time(raw.get("revealed_at")) or now,
            revoked_at=(J.parse_time(raw.get("taken_back_at")) or now)
            if taken_back
            else None,
        )
        # Touched, as ``handout_service.create_reveal`` does: nobody is named.
        reveal.audience_people = []
        db.add(reveal)
        await written.more()

    # ── Prep ──────────────────────────────────────────────────────────────
    seen_sheets: set[uuid.UUID] = set()
    for raw in sections["prep_sheets"]:
        session = session_for(raw.get("session_key"))
        if session is None or session.id in seen_sheets:
            left_out["prep_sheets"] += 1
            continue
        seen_sheets.add(session.id)
        if _text(raw.get("beat_notes")) is not None:
            session.beat_notes = raw["beat_notes"]
        want = _text(raw.get("want"))
        plan = _plan_in(raw.get("plan"), card_by_key, lore_by_key, session.id)
        version = raw.get("version")
        has_sheet = isinstance(version, int) and not isinstance(version, bool)
        if want is None and plan is None and not has_sheet:
            left_out["prep_sheets"] += 1
            continue
        db.add(
            PrepSheet(
                id=uuid.uuid4(),
                campaign_id=campaign_id,
                session_id=session.id,
                want=want[:WANT_MAX] if want else None,
                plan=plan,
                plan_drafted_at=J.parse_time(raw.get("plan_drafted_at"))
                if plan
                else None,
                inputs_changed_at=J.parse_time(raw.get("inputs_changed_at")),
                version=version if has_sheet and version >= 0 else 1,
                updated_by=importing_user_id,
                updated_at=J.parse_time(raw.get("updated_at")) or now,
            )
        )

    for position, raw in enumerate(sections["prep_items"]):
        if (
            raw.get("kind") not in PREP_ITEM_KINDS
            or raw.get("section") not in PREP_ITEM_SECTIONS
        ):
            left_out["prep_items"] += 1
            continue
        session = session_for(raw.get("session_key"))
        if raw.get("session_key") is not None and session is None:
            # Its sheet isn't here; For later is not where it was kept.
            left_out["prep_items"] += 1
            continue
        page = page_for(raw.get("lore_key"))
        pin = pin_by_key.get(_key(raw.get("pin_key")))
        sort = raw.get("sort")
        rule_id, snapshot = rule_of(raw, raw["kind"])
        db.add(
            PrepItem(
                id=uuid.uuid4(),
                campaign_id=campaign_id,
                session_id=session.id if session else None,
                section=raw["section"],
                kind=raw["kind"],
                lore_entry_id=page.id if page else None,
                reference_entry_id=rule_id,
                snapshot=snapshot,
                pin_id=pin.id if pin else None,
                sort=sort
                if isinstance(sort, int) and not isinstance(sort, bool)
                else position,
                created_by=importing_user_id,
                created_at=made(raw, position),
            )
        )
        await written.more()
    await db.flush()
    if left_out:
        logger.warning(
            "import: campaign %s left out rows it couldn't use: %s",
            campaign_id,
            dict(left_out),
        )
    return arc_by_key
