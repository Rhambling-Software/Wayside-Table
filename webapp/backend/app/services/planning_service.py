"""The campaign-wide Planning page (lane 6, #732, PREP-4, D41).

Everything here reads; nothing here materialises a shelf. Planning counts the
cards a pin *would* put on a shelf nobody has opened (``shelf_service.
shelf_counts``) rather than putting them there, because two reads doing that
at once could each add the same carried card (the reason ``list_scenes``
doesn't either).

Where the owner's answers live:

* **P8(a)**, unpinning from Planning: :func:`stop_pin`.
* **"Prep · Session n"** and the order of Sessions ahead: :func:`ahead_order`,
  one rule for both, so the Contents and the page can't disagree.
* **P3**, what a pin rides: ``shelf_service.sheet_start_id`` /
  ``shelf_start_id``, which :func:`_pin_view` reads.
* **P2(a)**, no Foundry: ``app.schemas.planning``'s docstring.
* **P7**, every GM: the routes' ``require_gm``.
"""

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from app.models.campaign import Campaign
from app.models.campaign_arc import CampaignArc
from app.models.lore_entry import LoreEntry, LoreType
from app.models.plot_thread import QuestStatus
from app.models.prep_item import PrepItem
from app.models.prep_sheet import PrepSheet
from app.models.quest import QuestDetails
from app.models.scene import Scene
from app.models.session import Session, SessionStatus
from app.models.shelf_card import SHELF_CARD_KIND_LORE, ShelfCard
from app.models.shelf_pin import ShelfPin
from app.services import prep_service, shelf_service, wiki_text

#: A session that has been played, or is being played: P8's "played".
PLAYED = (SessionStatus.completed, SessionStatus.in_progress)
#: A session still to come, or being played: Sessions ahead.
AHEAD = (SessionStatus.in_progress, SessionStatus.confirmed, SessionStatus.proposed)
#: How many ended pins Planning lists ("Ended: …"), most recent first.
ENDED_PINS_SHOWN = 5
#: Open quests, for the margin's quests window.
OPEN_QUESTS = (QuestStatus.rumored, QuestStatus.active)


class NotHere(LookupError):
    """What was named isn't this campaign's (a 404)."""


def _status(value) -> str:
    return value.value if hasattr(value, "value") else str(value)


# ── Which session comes next ─────────────────────────────────────────────────


def ahead_order(sessions: list[Session]) -> list[Session]:
    """Sessions ahead, in the order a GM preps them.

    Being played first; then by date, soonest first; then the undated (a vote
    still open) in the order they were made. It is ``AddToShelf``'s
    ``defaultSessionId`` rule, moved to the server so the Contents' "Prep ·
    Session n", the top of Sessions ahead and the sheet agree. Only sessions
    in :data:`AHEAD` are kept.
    """
    ahead = [s for s in sessions if s.status in AHEAD]
    return sorted(
        ahead,
        key=lambda s: (
            s.status != SessionStatus.in_progress,
            s.confirmed_time is None,
            s.confirmed_time or s.created_at,
            s.created_at,
            s.number or 0,
        ),
    )


async def prep_sessions(
    db: AsyncSession, campaign_ids: list[uuid.UUID]
) -> dict[uuid.UUID, Session]:
    """The session each campaign would prep next ("Prep · Session n"), by
    :func:`ahead_order`. One query for every campaign; a campaign with nothing
    ahead is left out."""
    if not campaign_ids:
        return {}
    rows = await db.scalars(
        select(Session).where(
            Session.campaign_id.in_(campaign_ids), Session.status.in_(AHEAD)
        )
    )
    by_campaign: dict[uuid.UUID, list[Session]] = {}
    for session in rows:
        by_campaign.setdefault(session.campaign_id, []).append(session)
    return {
        campaign_id: ahead_order(sessions)[0]
        for campaign_id, sessions in by_campaign.items()
    }


# ── What a sheet holds ───────────────────────────────────────────────────────


def beat_count(beat_notes: str | None) -> int:
    """The beats: the non-blank lines of the session's beat notes."""
    return sum(1 for line in (beat_notes or "").splitlines() if line.strip())


async def sheet_stats(
    db: AsyncSession, campaign_id: uuid.UUID, sessions: list[Session]
) -> dict[uuid.UUID, dict]:
    """For each session, what its prep sheet holds: ``beats``,
    ``plan_drafted``, ``has_sheet``, ``items`` (live) and ``shelf_cards``
    (with the pins riding it). Shared by Planning and This week."""
    ids = [s.id for s in sessions]
    if not ids:
        return {}
    sheets = {
        sheet.session_id: sheet
        for sheet in await db.scalars(
            select(PrepSheet).where(PrepSheet.session_id.in_(ids))
        )
    }
    items = dict(
        (
            await db.execute(
                select(PrepItem.session_id, func.count())
                .where(PrepItem.session_id.in_(ids), PrepItem.removed_at.is_(None))
                .group_by(PrepItem.session_id)
            )
        ).all()
    )
    cards = await shelf_service.shelf_counts(db, campaign_id, ids)
    return {
        s.id: {
            "beats": beat_count(s.beat_notes),
            "plan_drafted": s.id in sheets and sheets[s.id].plan is not None,
            "has_sheet": s.id in sheets,
            "items": int(items.get(s.id, 0)),
            "shelf_cards": cards.get(s.id, 0),
        }
        for s in sessions
    }


# ── Pins ─────────────────────────────────────────────────────────────────────


def _pin_view(
    pin: ShelfPin,
    smap: dict,
    by_id: dict[uuid.UUID, Session],
    entries: dict[uuid.UUID, LoreEntry],
) -> dict:
    """``PlanningPinOut``. ``on_shelf`` is P3's: the pin reached a shelf, and
    did so before it ended."""
    entry = entries.get(pin.lore_entry_id) if pin.lore_entry_id else None
    snapshot = shelf_service._lore_snapshot(entry) if entry else (pin.snapshot or {})
    shelf_start = shelf_service.shelf_start_id(pin)
    on_shelf = shelf_start is not None and (
        pin.end_session_id is None
        or (
            shelf_start in smap
            and pin.end_session_id in smap
            and smap[shelf_start] <= smap[pin.end_session_id]
        )
    )
    return {
        "card_kind": pin.card_kind,
        "title": snapshot.get("title"),
        "snapshot": snapshot,
        "generation_result_id": pin.generation_result_id,
        "lore_entry_id": pin.lore_entry_id,
        "reference_entry_id": pin.reference_entry_id,
        **shelf_service.pin_view(pin, by_id),
        "on_shelf": on_shelf,
    }


async def _live_entries(
    db: AsyncSession, pins: list[ShelfPin]
) -> dict[uuid.UUID, LoreEntry]:
    ids = {
        p.lore_entry_id
        for p in pins
        if p.card_kind == SHELF_CARD_KIND_LORE and p.lore_entry_id
    }
    if not ids:
        return {}
    rows = await db.scalars(
        select(LoreEntry).where(LoreEntry.id.in_(ids), LoreEntry.deleted_at.is_(None))
    )
    return {e.id: e for e in rows}


async def pin_views(
    db: AsyncSession, campaign_id: uuid.UUID
) -> tuple[list[dict], list[dict]]:
    """``(carried now, recently ended)``: the open pins, oldest start first;
    the last :data:`ENDED_PINS_SHOWN` to end, most recent first."""
    smap, by_id = await shelf_service.timeline(db, campaign_id)
    pins = [
        p
        for p in (
            await db.scalars(
                select(ShelfPin)
                .where(ShelfPin.campaign_id == campaign_id)
                .order_by(ShelfPin.created_at)
            )
        ).all()
        if p.start_session_id in smap
    ]
    open_pins = sorted(
        (p for p in pins if p.end_session_id is None),
        key=lambda p: smap[p.start_session_id],
    )
    ended = sorted(
        (p for p in pins if p.end_session_id in smap),
        key=lambda p: smap[p.end_session_id],
        reverse=True,
    )[:ENDED_PINS_SHOWN]
    entries = await _live_entries(db, [*open_pins, *ended])
    return (
        [_pin_view(p, smap, by_id, entries) for p in open_pins],
        [_pin_view(p, smap, by_id, entries) for p in ended],
    )


async def _campaign_pin(
    db: AsyncSession, campaign_id: uuid.UUID, pin_id: uuid.UUID
) -> ShelfPin:
    pin = await db.get(ShelfPin, pin_id)
    if pin is None or pin.campaign_id != campaign_id:
        raise NotHere
    return pin


async def pin_view(db: AsyncSession, pin: ShelfPin) -> dict:
    smap, by_id = await shelf_service.timeline(db, pin.campaign_id)
    return _pin_view(pin, smap, by_id, await _live_entries(db, [pin]))


async def stop_pin(
    db: AsyncSession, campaign_id: uuid.UUID, pin_id: uuid.UUID
) -> tuple[ShelfPin, Session]:
    """Unpin from Planning (P8(a)): the pin stops at the last session played
    or being played. The played sessions keep it; every upcoming sheet and
    shelf drops it (``shelf_service.end_pin``, whose tail also sweeps the
    dropped cards' wiki notes into the article).

    A pin made on a sheet ahead of every played session stops at that sheet,
    where it was pinned, as unpinning there would: it never rode anything
    earlier, and what the GM put on that shelf stays. A pin that has already
    ended keeps its end, so a second press (or a second window) changes
    nothing. For P8(b), "the next session", the stop would be the first
    session ahead of the last played one instead.

    Returns the pin and where it stopped, for the undo banner. Commits.
    """
    pin = await _campaign_pin(db, campaign_id, pin_id)
    smap, by_id = await shelf_service.timeline(db, campaign_id)
    if pin.end_session_id is not None and pin.end_session_id in by_id:
        return pin, by_id[pin.end_session_id]

    start = by_id[shelf_service.sheet_start_id(pin)]
    played = [s for s in by_id.values() if s.status in PLAYED]
    last_played = max(played, key=lambda s: smap[s.id], default=None)
    stop = (
        last_played
        if last_played is not None and smap[last_played.id] > smap[start.id]
        else start
    )
    await shelf_service.end_pin(db, pin, stop)
    await db.commit()
    return pin, stop


async def pin_again(
    db: AsyncSession, campaign_id: uuid.UUID, pin_id: uuid.UUID
) -> ShelfPin:
    """Unpin's Undo, from Planning: the same pin, open-ended again (D39's one
    pin). The later shelves get its cards back when they are next read."""
    pin = await _campaign_pin(db, campaign_id, pin_id)
    if pin.end_session_id is not None:
        pin.end_session_id = None
        await db.commit()
    return pin


# ── Scenes ───────────────────────────────────────────────────────────────────


async def scene_views(db: AsyncSession, campaign_id: uuid.UUID) -> list[dict]:
    """The scene library: each live scene, the sessions whose shelves have
    live cards filed in it (a called-off session's aren't counted), how many,
    and the session it was made for."""
    scenes = list(
        (
            await db.scalars(
                select(Scene)
                .where(Scene.campaign_id == campaign_id, Scene.deleted_at.is_(None))
                .order_by(Scene.sort, Scene.created_at, Scene.id)
            )
        ).all()
    )
    if not scenes:
        return []
    smap, by_id = await shelf_service.timeline(db, campaign_id)
    rows = (
        await db.execute(
            select(ShelfCard.scene_id, ShelfCard.session_id, func.count())
            .join(Session, Session.id == ShelfCard.session_id)
            .where(
                ShelfCard.scene_id.in_([s.id for s in scenes]),
                ShelfCard.removed_at.is_(None),
                Session.status != SessionStatus.cancelled,
            )
            .group_by(ShelfCard.scene_id, ShelfCard.session_id)
        )
    ).all()
    per_scene: dict[uuid.UUID, dict[uuid.UUID, int]] = {}
    for scene_id, session_id, count in rows:
        per_scene.setdefault(scene_id, {})[session_id] = int(count)

    views = []
    for scene in scenes:
        counts = per_scene.get(scene.id, {})
        views.append(
            {
                "id": scene.id,
                "name": scene.name,
                "sort": scene.sort,
                "made_for": shelf_service._session_ref(by_id.get(scene.session_id))
                if scene.session_id
                else None,
                "sessions": [
                    shelf_service._session_ref(by_id[sid])
                    for sid in sorted(counts, key=lambda sid: smap[sid])
                ],
                "total_cards": sum(counts.values()),
                "created_at": scene.created_at,
                "updated_at": scene.updated_at,
            }
        )
    return views


# ── Arcs (IS-351, PR-019, PR-053) ────────────────────────────────────────────


async def live_arcs(db: AsyncSession, campaign_id: uuid.UUID) -> list[CampaignArc]:
    """The campaign's arcs in their order, deleted ones left out."""
    rows = await db.scalars(
        select(CampaignArc)
        .where(CampaignArc.campaign_id == campaign_id, CampaignArc.deleted_at.is_(None))
        .order_by(CampaignArc.sort_order, CampaignArc.created_at, CampaignArc.id)
    )
    return list(rows.all())


async def reorder_arcs(
    db: AsyncSession, campaign_id: uuid.UUID, ids: list[uuid.UUID]
) -> list[CampaignArc]:
    """Put the arcs in the order *ids* gives (PR-053: either way).

    Tolerant of another window: an arc deleted since the page loaded is
    skipped, and a live arc the list doesn't name keeps its place after the
    ones it does. Raises ``ValueError`` (a 422) for an id that is not one of
    this campaign's arcs, or one named twice. Commits.
    """
    if len(set(ids)) != len(ids):
        raise ValueError("Each arc may be named once.")
    known = {
        arc.id: arc
        for arc in await db.scalars(
            select(CampaignArc).where(
                CampaignArc.campaign_id == campaign_id, CampaignArc.id.in_(ids)
            )
        )
    }
    if len(known) != len(ids):
        raise ValueError("Those are not all this campaign's arcs.")
    live = await live_arcs(db, campaign_id)
    named = [known[i] for i in ids if known[i].deleted_at is None]
    rest = [arc for arc in live if arc.id not in known]
    for position, arc in enumerate([*named, *rest], start=1):
        arc.sort_order = position
        # Moving an arc is no change to its words, so the version somebody
        # editing it holds stays good. Named in the write, or onupdate moves it.
        flag_modified(arc, "updated_at")
    await db.commit()
    return await live_arcs(db, campaign_id)


# ── The page ─────────────────────────────────────────────────────────────────


async def planning_view(db: AsyncSession, campaign: Campaign) -> dict:
    """``PlanningOut``: the page in one read."""
    sessions = list(
        (
            await db.scalars(
                select(Session).where(
                    Session.campaign_id == campaign.id, Session.status.in_(AHEAD)
                )
            )
        ).all()
    )
    ahead = ahead_order(sessions)
    stats = await sheet_stats(db, campaign.id, ahead)
    pins, ended = await pin_views(db, campaign.id)
    quests = (
        await db.execute(
            select(LoreEntry, QuestDetails)
            .join(QuestDetails, QuestDetails.lore_entry_id == LoreEntry.id)
            .where(
                LoreEntry.campaign_id == campaign.id,
                LoreEntry.entry_type == LoreType.quest,
                LoreEntry.deleted_at.is_(None),
                QuestDetails.status.in_(OPEN_QUESTS),
            )
            .order_by(LoreEntry.created_at, LoreEntry.id)
        )
    ).all()
    return {
        "campaign": {"id": campaign.id, "name": campaign.name},
        "sessions_ahead": [
            {
                "id": s.id,
                "number": s.number,
                "title": s.title,
                "status": _status(s.status),
                "scheduling_mode": _status(s.scheduling_mode),
                "confirmed_time": s.confirmed_time,
                **stats[s.id],
            }
            for s in ahead
        ],
        "pins": pins,
        "ended_pins": ended,
        "scenes": await scene_views(db, campaign.id),
        "arcs": [
            {
                "id": a.id,
                "campaign_id": a.campaign_id,
                "title": a.title,
                "status": _status(a.status),
                "sort_order": a.sort_order,
                "notes": a.notes,
                "created_at": a.created_at,
                "updated_at": a.updated_at,
            }
            for a in await live_arcs(db, campaign.id)
        ],
        "quests": [
            # A quest is a wiki page now (lane 8 PR 4): its GM notes are the
            # top ':::gm' block, and "player_visible" is its own audience.
            # ``linked_lore_entry_id`` moved to a "concerns" relationship and
            # isn't surfaced on this margin window yet — a P5 follow-up.
            {
                "id": entry.id,
                "title": entry.title,
                "status": _status(details.status),
                "notes": wiki_text.split_legacy(entry.body, foot=False).gm_notes,
                "player_visible": entry.audience_kind == "table",
                "introduced_session_id": details.started_session_id,
                "linked_lore_entry_id": None,
            }
            for entry, details in quests
        ],
        "later": await prep_service.item_views(
            db, await prep_service.later_items(db, campaign.id)
        ),
    }
