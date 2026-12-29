"""A session's prep sheet (lane 6, #732, D38–D41).

The sheet is made lazily, on its first save: until then a session's sheet
reads at ``version`` 0 with nothing on it but the session's beats. Every save
names the version it was made on (D40); a save made on an older one is a
:class:`SheetChanged`, which the route turns into a 409 carrying the sheet as
it now is. ``version`` counts what the GM types (what they want, the beats);
what the server writes (the plan) and what is put into the sheet (items,
pins) never move it, so they can't set off a conflict in another window.

**The beats** stay in ``sessions.beat_notes`` (a named contract) and are saved
under the sheet's version. Until the old Prep page goes, its beat-notes
endpoint is a second writer; it calls :func:`beats_changed`, so a save from
either editor is a change the other meets as a conflict.

**Items** (D39) are what the GM put into a sheet, kept for good; with no
session they are For later (IS-352, P11). **Pins** are shared with the shelf,
and ride the sheets and the shelves from two starts (P3; the rule is
``shelf_service.sheet_start_id`` / ``shelf_start_id``).

**The plan** (D38) is drafted by the ``session_prep`` tool on the worker, and
the worker writes it into the sheet (:func:`land_plan`), so a GM who closes the
tab finds it there.

Who may open a sheet is the route's: every GM of the campaign (P7).
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import ai_use
from app.models.campaign import Campaign
from app.models.generation_result import (
    GENERATION_STATUS_READY,
    GenerationResult,
)
from app.models.lore_entry import LoreEntry, LoreType
from app.models.prep_item import PrepItem
from app.models.prep_sheet import PrepSheet
from app.models.session import Session
from app.models.shelf_card import (
    SHELF_CARD_KIND_GENERATION,
    SHELF_CARD_KIND_LORE,
    SHELF_CARD_KIND_NOTE,
    ShelfCard,
)
from app.models.shelf_pin import ShelfPin
from app.schemas.prep import PrepItemCreate, PrepSheetUpdate
from app.schemas.shelf import ShelfCardCreate
from app.services import history_service, shelf_service, text_versions

#: The tool that drafts the plan.
PLAN_TOOL_ID = "session_prep"

#: P10(a): where an inserted item lands. A wiki article has its own section,
#: after Rules & bestiary. For (b), "under Generated", ``lore`` would map to
#: ``generated``.
SECTION_FOR_KIND = {
    "generation": "generated",
    "note": "generated",
    "rule": "rules",
    "lore": "wiki",
}
#: The sheet's order of its sections.
SECTION_ORDER = ("generated", "rules", "wiki")

#: The parts of a plan that go to the shelf one at a time (IS-330).
SHELF_PARTS = ("scenes", "secrets", "npcs")


class SheetChanged(Exception):
    """A save made on a version the sheet has moved on from, or a plan edit
    made on a draft that has since been replaced."""

    moved_on = (
        "This sheet changed in another window since you opened it. "
        "Wayside Table didn't save over it."
    )
    redrafted = (
        "A new draft of the plan arrived while you were editing it. "
        "Wayside Table didn't save over it."
    )

    def __init__(self, detail: str | None = None):
        super().__init__(detail or self.moved_on)
        self.detail = detail or self.moved_on


def _stored_plan(sheet: PrepSheet | None) -> dict | None:
    """The stored plan, in the shape an edit is written in, to tell whether an
    edit changes anything."""
    if sheet is None or sheet.plan is None:
        return None
    from app.schemas.prep import PrepPlanIn

    return PrepPlanIn.model_validate(sheet.plan).model_dump(mode="json")


class Refused(ValueError):
    """A request the sheet can't do as asked (a 422, with this sentence)."""


class NotHere(LookupError):
    """What was named isn't on this sheet (a 404)."""


class PlanUnavailable(RuntimeError):
    """The plan can't be drafted right now (a 503, with this sentence)."""


async def get_sheet(
    db: AsyncSession, session_id: uuid.UUID, *, for_update: bool = False
) -> PrepSheet | None:
    query = select(PrepSheet).where(PrepSheet.session_id == session_id)
    if for_update:
        query = query.with_for_update()
    return await db.scalar(query)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def plan_stale(sheet: PrepSheet | None) -> bool:
    """IS-329: what the plan was drafted from changed after it was drafted."""
    if sheet is None or sheet.plan_drafted_at is None:
        return False
    changed = _aware(sheet.inputs_changed_at)
    return changed is not None and changed > _aware(sheet.plan_drafted_at)


def _session_view(session: Session) -> dict:
    status = session.status
    return {
        "id": session.id,
        "campaign_id": session.campaign_id,
        "number": session.number,
        "title": session.title,
        "status": status.value if hasattr(status, "value") else str(status),
        "confirmed_time": session.confirmed_time,
        "series_id": session.series_id,
    }


def _plan_view(plan: dict | None, live_card_ids: set[str]) -> dict | None:
    """The stored plan, with whether each part is on this shelf now."""
    if plan is None:
        return None
    view = {
        "strong_start": plan.get("strong_start") or "",
        "loose_ends": [str(x) for x in plan.get("loose_ends") or []],
    }
    for key in SHELF_PARTS:
        view[key] = [
            {**part, "on_shelf": part.get("shelf_card_id") in live_card_ids}
            for part in plan.get(key) or []
            if isinstance(part, dict)
        ]
    return view


def _run_view(run: GenerationResult | None) -> dict | None:
    if run is None:
        return None
    return {
        "id": run.id,
        "status": run.status,
        "error": run.error,
        "created_at": run.created_at,
    }


async def sheet_view(db: AsyncSession, session: Session) -> dict:
    """The sheet as ``PrepSheetOut`` reads it.

    Reconciles the shelf's pins first, as reading a shelf does, so that
    ``on_shelf`` is true of a pin that rides this shelf even if the shelf
    itself hasn't been opened since.
    """
    await shelf_service.reconcile_pins(db, session)
    sheet = await get_sheet(db, session.id)
    people = await text_versions.people(db, [sheet.updated_by] if sheet else [])
    live_cards = await shelf_service.list_cards(db, session.id)
    run = (
        await db.get(GenerationResult, sheet.plan_result_id)
        if sheet is not None and sheet.plan_result_id
        else None
    )
    items = await db.scalars(
        select(PrepItem).where(
            PrepItem.session_id == session.id, PrepItem.removed_at.is_(None)
        )
    )
    return {
        "session": _session_view(session),
        "want": sheet.want if sheet else None,
        "beat_notes": session.beat_notes,
        "plan": _plan_view(
            sheet.plan if sheet else None, {str(c.id) for c in live_cards}
        ),
        "plan_run": _run_view(run),
        "plan_drafted_at": sheet.plan_drafted_at if sheet else None,
        "inputs_changed_at": sheet.inputs_changed_at if sheet else None,
        "plan_stale": plan_stale(sheet),
        "version": sheet.version if sheet else 0,
        "updated_at": sheet.updated_at if sheet else None,
        "updated_by": people.get(sheet.updated_by) if sheet else None,
        "where_we_left": await shelf_service.previously_on(db, session, as_gm=True),
        "items": await item_views(db, list(items.all()), live_cards=live_cards),
        "carried": await shelf_service.carried_onto_sheet(db, session),
        "history": await history_service.sheet_history(db, session),
    }


def _new_sheet(session: Session, user_id: uuid.UUID | None) -> PrepSheet:
    return PrepSheet(
        campaign_id=session.campaign_id,
        session_id=session.id,
        version=0,  # the first save the GM makes moves it to 1
        updated_by=user_id,
    )


def _moved(sheet: PrepSheet, now: datetime, user_id: uuid.UUID | None, *, inputs: bool):
    """Stamp a change: a new version, who and when, and (for a change to what
    the plan is drafted from) when the inputs last changed. That is stamped
    whether or not a plan is drafted yet, so a change made while one is
    drafting makes it stale when it lands."""
    sheet.version += 1
    sheet.updated_by = user_id
    # Stamped explicitly: Postgres ``now()`` is the transaction's start, so
    # the column's onupdate would not move within one transaction.
    sheet.updated_at = now
    if inputs:
        sheet.inputs_changed_at = now


async def update_sheet(
    db: AsyncSession,
    session: Session,
    payload: PrepSheetUpdate,
    user_id: uuid.UUID,
) -> None:
    """Save the fields *payload* sent, if it was made on the current version.

    Raises :class:`SheetChanged` if it wasn't, having saved nothing. A save
    that changes nothing keeps the version, so an autosave of what is already
    there can't set off a conflict in another window. Commits.
    """
    sent = payload.model_fields_set
    sheet = await get_sheet(db, session.id, for_update=True)
    current = sheet.version if sheet is not None else 0
    if payload.expected_version != current:
        raise SheetChanged

    plan = None
    if "plan" in sent:
        # A plan edit names the draft it was made on. A draft that landed
        # since doesn't move the version (it isn't the GM's typing), so this
        # is what keeps the edit from writing over it.
        drafted_at = sheet.plan_drafted_at if sheet is not None else None
        if _aware(payload.plan_drafted_at) != _aware(drafted_at):
            raise SheetChanged(SheetChanged.redrafted)
        plan = (
            payload.plan.model_dump(mode="json") if payload.plan is not None else None
        )

    want_changed = "want" in sent and payload.want != (sheet.want if sheet else None)
    beats_changed_ = "beat_notes" in sent and payload.beat_notes != session.beat_notes
    plan_changed = "plan" in sent and plan != _stored_plan(sheet)
    if not (want_changed or beats_changed_ or plan_changed):
        return

    now = datetime.now(timezone.utc)
    if sheet is None:
        sheet = _new_sheet(session, user_id)
        db.add(sheet)
    if want_changed:
        sheet.want = payload.want
    if beats_changed_:
        session.beat_notes = payload.beat_notes
        # The old beat-notes editor's token is the session's ``updated_at``;
        # move it, so that editor meets this save as a conflict too.
        session.updated_at = now
    if plan_changed:
        # Not a change to what the plan was drafted from, so not "stale".
        sheet.plan = plan
    _moved(sheet, now, user_id, inputs=want_changed or beats_changed_)
    try:
        await db.flush()
    except IntegrityError:
        # Two first saves at once: the other one made the sheet.
        await db.rollback()
        raise SheetChanged from None
    await db.commit()


async def beats_changed(
    db: AsyncSession, session: Session, user_id: uuid.UUID | None
) -> None:
    """The old Prep page saved the beats: move the sheet's version.

    Makes the sheet if there isn't one, so a page that loaded it at version 0
    meets the change too. Mutates in place; the caller commits.
    """
    sheet = await get_sheet(db, session.id, for_update=True)
    if sheet is None:
        sheet = _new_sheet(session, user_id)
        db.add(sheet)
    _moved(sheet, datetime.now(timezone.utc), user_id, inputs=True)


async def _sheet_for_server_write(db: AsyncSession, session: Session) -> PrepSheet:
    """The sheet, made at version 0 if nobody has saved it: a server write is
    not a save of the GM's, so a page still at version 0 saves without a
    conflict."""
    sheet = await get_sheet(db, session.id, for_update=True)
    if sheet is None:
        sheet = _new_sheet(session, None)
        db.add(sheet)
        await db.flush()
    return sheet


# ── Items (D39, P10, P11) ────────────────────────────────────────────────────


def _source(item_or_payload) -> dict:
    return {
        "lore_entry_id": item_or_payload.lore_entry_id,
        "reference_entry_id": item_or_payload.reference_entry_id,
        "generation_result_id": item_or_payload.generation_result_id,
    }


async def item_views(
    db: AsyncSession,
    items: list[PrepItem],
    *,
    live_cards: list[ShelfCard] | None = None,
) -> list[dict]:
    """``PrepItemOut`` for *items*, in the sheet's order: by section, then
    newest at the bottom.

    ``on_shelf`` and ``shelf_card_id`` are the card on the item's session's
    shelf that is its pin's or holds its source (a note with no pin can't be
    told from another note, so it never says so). A wiki item reads live, as a
    card does.
    """
    if not items:
        return []
    campaign_id = items[0].campaign_id
    _, by_id = await shelf_service.timeline(db, campaign_id)

    pin_ids = {i.pin_id for i in items if i.pin_id}
    pins = (
        {
            p.id: p
            for p in await db.scalars(select(ShelfPin).where(ShelfPin.id.in_(pin_ids)))
        }
        if pin_ids
        else {}
    )
    lore_ids = {i.lore_entry_id for i in items if i.lore_entry_id}
    entries = (
        {
            e.id: e
            for e in await db.scalars(
                select(LoreEntry).where(
                    LoreEntry.id.in_(lore_ids), LoreEntry.deleted_at.is_(None)
                )
            )
        }
        if lore_ids
        else {}
    )
    cards_by_session: dict[uuid.UUID, list[ShelfCard]] = {}
    for session_id in {i.session_id for i in items if i.session_id}:
        if live_cards is not None and len({i.session_id for i in items}) == 1:
            cards_by_session[session_id] = live_cards
        else:
            cards_by_session[session_id] = await shelf_service.list_cards(
                db, session_id
            )

    def order(item: PrepItem):
        return (
            SECTION_ORDER.index(item.section)
            if item.section in SECTION_ORDER
            else len(SECTION_ORDER),
            item.sort,
            item.created_at,
        )

    views = []
    for item in sorted(items, key=order):
        pin = pins.get(item.pin_id) if item.pin_id else None
        card = None
        if item.session_id is not None:
            card = shelf_service.source_card(
                cards_by_session.get(item.session_id, []),
                pin_id=item.pin_id,
                **_source(item),
            )
        entry = entries.get(item.lore_entry_id) if item.lore_entry_id else None
        views.append(
            {
                "id": item.id,
                "campaign_id": item.campaign_id,
                "session_id": item.session_id,
                "section": item.section,
                "kind": item.kind,
                **_source(item),
                "snapshot": shelf_service._lore_snapshot(entry)
                if entry
                else item.snapshot,
                "sort": item.sort,
                "pin": shelf_service.pin_view(pin, by_id) if pin else None,
                "on_shelf": card is not None,
                "shelf_card_id": card.id if card else None,
                "removed_at": item.removed_at,
                "created_at": item.created_at,
            }
        )
    return views


async def item_view(db: AsyncSession, item: PrepItem) -> dict:
    (view,) = await item_views(db, [item])
    return view


async def _next_sort(
    db: AsyncSession, campaign_id: uuid.UUID, session_id: uuid.UUID | None, section: str
) -> int:
    query = select(func.max(PrepItem.sort)).where(
        PrepItem.campaign_id == campaign_id, PrepItem.section == section
    )
    query = query.where(
        PrepItem.session_id.is_(None)
        if session_id is None
        else PrepItem.session_id == session_id
    )
    current = await db.scalar(query)
    return 0 if current is None else current + 1


async def insert_item(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    session_id: uuid.UUID | None,
    payload: PrepItemCreate,
    user_id: uuid.UUID,
) -> PrepItem:
    """Put something into a sheet (Insert), or For later with no session
    (P11's Keep for later). Kept for good (D39).

    One item per source per sheet: inserting a run, an article or a rule the
    sheet already has returns that item, put back if it had been removed. A
    note is always a new item. Raises :class:`Refused` for a missing source,
    another campaign's, or a run that hasn't finished. Commits.
    """
    if payload.kind != SHELF_CARD_KIND_NOTE:
        # One at a time, so a double click finds the first one's item (#1665).
        await db.execute(
            select(Campaign.id)
            .where(Campaign.id == campaign_id)
            .with_for_update(key_share=True)
        )
        query = select(PrepItem).where(
            PrepItem.campaign_id == campaign_id,
            PrepItem.kind == payload.kind,
            PrepItem.session_id.is_(None)
            if session_id is None
            else PrepItem.session_id == session_id,
        )
        for column, value in (
            (PrepItem.lore_entry_id, payload.lore_entry_id),
            (PrepItem.reference_entry_id, payload.reference_entry_id),
            (PrepItem.generation_result_id, payload.generation_result_id),
        ):
            if value is not None:
                query = query.where(column == value)
        existing = await db.scalar(query.limit(1))
        if existing is not None:
            if existing.removed_at is not None:
                existing.removed_at = None
                await db.commit()
            return existing

    if payload.kind == SHELF_CARD_KIND_GENERATION:
        run = await db.get(GenerationResult, payload.generation_result_id)
        if run is not None and run.status != GENERATION_STATUS_READY:
            raise Refused("That run has not finished, so there is nothing to keep yet.")
    try:
        snapshot = await shelf_service.source_snapshot(
            db,
            campaign_id,
            payload.kind,
            **_source(payload),
            title=payload.title,
            text=payload.text,
            user_id=user_id,
        )
    except ValueError as exc:
        raise Refused(str(exc)) from None

    section = SECTION_FOR_KIND[payload.kind]
    item = PrepItem(
        campaign_id=campaign_id,
        session_id=session_id,
        section=section,
        kind=payload.kind,
        **_source(payload),
        snapshot=snapshot,
        sort=await _next_sort(db, campaign_id, session_id, section),
        created_by=user_id,
    )
    db.add(item)
    await db.commit()
    await db.refresh(item)
    return item


async def later_items(db: AsyncSession, campaign_id: uuid.UUID) -> list[PrepItem]:
    """What is kept For later (IS-352), live only."""
    rows = await db.scalars(
        select(PrepItem).where(
            PrepItem.campaign_id == campaign_id,
            PrepItem.session_id.is_(None),
            PrepItem.removed_at.is_(None),
        )
    )
    return list(rows.all())


async def remove_item(db: AsyncSession, item: PrepItem) -> None:
    """Remove, with an undo. A pinned item leaves this sheet only: its pin
    still carries it forward."""
    if item.removed_at is None:
        item.removed_at = datetime.now(timezone.utc)
        await db.commit()


async def restore_item(db: AsyncSession, item: PrepItem) -> None:
    if item.removed_at is not None:
        item.removed_at = None
        await db.commit()


async def _hold(db: AsyncSession, item: PrepItem) -> None:
    """Lock the item until the commit and read again where it is, so of two GMs
    changing it at once the second sees what the first did (#1665)."""
    await db.refresh(
        item, attribute_names=["session_id", "pin_id"], with_for_update=True
    )


async def _same_pin_here(
    db: AsyncSession, pin: ShelfPin, session: Session
) -> ShelfPin | None:
    """Another open pin of the same thing that rides this sheet already. Two
    would be against "one pin" (D39)."""
    sources = [
        column == value
        for column, value in (
            (ShelfPin.lore_entry_id, pin.lore_entry_id),
            (ShelfPin.reference_entry_id, pin.reference_entry_id),
            (ShelfPin.generation_result_id, pin.generation_result_id),
        )
        if value is not None
    ]
    if not sources:
        return None
    others = await db.scalars(
        select(ShelfPin)
        .where(
            ShelfPin.campaign_id == pin.campaign_id,
            ShelfPin.id != pin.id,
            ShelfPin.end_session_id.is_(None),
            *sources,
        )
        .order_by(ShelfPin.created_at, ShelfPin.id)
    )
    smap, _ = await shelf_service.timeline(db, session.campaign_id)
    return next(
        (p for p in others if shelf_service.pin_rides_sheet(p, smap, session.id)), None
    )


async def move_item(db: AsyncSession, item: PrepItem, session: Session) -> None:
    """ "Move to Session 14's sheet": something kept For later goes onto a
    sheet, at the bottom of its section."""
    await _hold(db, item)
    if item.session_id is not None:
        raise Refused("Only something kept for later moves onto a sheet.")
    item.session_id = session.id
    item.sort = await _next_sort(db, item.campaign_id, session.id, item.section)
    await db.commit()


async def _item_session(db: AsyncSession, item: PrepItem, what: str) -> Session:
    if item.session_id is None:
        raise Refused(f"Move it onto a sheet to {what} it.")
    session = await db.scalar(select(Session).where(Session.id == item.session_id))
    if session is None:
        raise NotHere
    return session


async def pin_item(db: AsyncSession, item: PrepItem, user_id: uuid.UUID) -> None:
    """Pin an item (D39): one pin, shared with its shelf card.

    It rides every later sheet from this one. It rides the later shelves only
    if the item is on this session's shelf already (P3): then that card
    becomes the pin's and the shelves start here. An ended pin is opened again
    ("Pin again": the same pin). An item whose card a table pin already
    carries joins that pin. Commits.
    """
    await _hold(db, item)
    session = await _item_session(db, item, "pin")
    if item.pin_id is not None:
        pin = await db.get(ShelfPin, item.pin_id)
        if pin is not None:
            other = (
                await _same_pin_here(db, pin, session) if pin.end_session_id else None
            )
            if other is not None:
                item.pin_id = other.id
            else:
                pin.end_session_id = None
            await db.commit()
            return

    cards = await shelf_service.list_cards(db, session.id)
    card = shelf_service.source_card(cards, **_source(item))
    if card is not None and card.pin_id is not None:
        carried_by = await db.get(ShelfPin, card.pin_id)
        if carried_by is not None and carried_by.end_session_id is None:
            item.pin_id = carried_by.id
            await db.commit()
            return
        if carried_by is not None and shelf_service.ended_here(carried_by, session):
            carried_by.end_session_id = None
            item.pin_id = carried_by.id
            await db.commit()
            return

    pin = ShelfPin(
        campaign_id=item.campaign_id,
        card_kind=item.kind,
        **_source(item),
        snapshot=item.snapshot,
        scene_id=card.scene_id if card else None,
        start_session_id=session.id,
        shelf_start_session_id=session.id if card else None,
        created_by=user_id,
    )
    db.add(pin)
    await db.flush()
    if card is not None:
        card.pin_id = pin.id
    item.pin_id = pin.id
    await db.commit()


async def unpin_item(db: AsyncSession, item: PrepItem) -> None:
    """End the item's pin at its own sheet: no later sheet or shelf has it."""
    session = await _item_session(db, item, "unpin")
    pin = await db.get(ShelfPin, item.pin_id) if item.pin_id else None
    if pin is not None and pin.end_session_id is None:
        await shelf_service.end_pin(db, pin, session)
        await db.commit()


async def shelve_item(
    db: AsyncSession, item: PrepItem, scene_id: uuid.UUID | None, user_id: uuid.UUID
) -> None:
    """Add to shelf, into a scene (TB-085): a card on this session's shelf.

    A pinned item's card is its pin's, and the pin rides the later shelves
    from here (P3, ``shelf_service.shelve_pin``). An unpinned item's is one
    card here; pressing it again is the same card, put back if it was taken
    off. Raises :class:`Refused` for a scene that can't take it. Commits.
    """
    session = await _item_session(db, item, "shelve")
    try:
        if item.pin_id is not None:
            pin = await db.get(ShelfPin, item.pin_id)
            if pin is not None:
                await shelf_service.shelve_pin(db, session, pin, scene_id, user_id)
                await db.commit()
                return
        cards = await shelf_service.list_cards(db, session.id, include_removed=True)
        card = shelf_service.source_card(cards, **_source(item))
        if card is not None:
            filed = await shelf_service._scene_to_add_into(db, session, scene_id)
            shelf_service.put_back(card)
            if scene_id is not None:
                card.scene_id = filed
            await db.commit()
            return
        await shelf_service.add_card(db, session, _card_for(item, scene_id), user_id)
    except ValueError as exc:
        raise Refused(str(exc)) from None


def _card_for(item: PrepItem, scene_id: uuid.UUID | None) -> ShelfCardCreate:
    """The shelf card of an item: its source, or its snapshot when the source
    has gone (a swept run is added by its output, as a draw is)."""
    snapshot = item.snapshot or {}
    if item.kind == SHELF_CARD_KIND_GENERATION and item.generation_result_id is None:
        return ShelfCardCreate(
            card_kind=SHELF_CARD_KIND_GENERATION,
            generation_tool_id=snapshot.get("tool_id") or "generation",
            generation_output=snapshot.get("output") or {},
            scene_id=scene_id,
        )
    if item.kind == SHELF_CARD_KIND_NOTE or (
        item.lore_entry_id is None
        and item.reference_entry_id is None
        and item.generation_result_id is None
    ):
        return ShelfCardCreate(
            card_kind=SHELF_CARD_KIND_NOTE,
            title=snapshot.get("title"),
            text=snapshot.get("summary"),
            scene_id=scene_id,
        )
    return ShelfCardCreate(card_kind=item.kind, **_source(item), scene_id=scene_id)


# ── A carried pin, from a later sheet (D39, P3) ──────────────────────────────


async def _pin_on_sheet(
    db: AsyncSession, session: Session, pin_id: uuid.UUID
) -> ShelfPin:
    """The campaign's pin *pin_id*, if it rides this sheet; else :class:`NotHere`."""
    pin = await db.get(ShelfPin, pin_id)
    if pin is None or pin.campaign_id != session.campaign_id:
        raise NotHere
    smap, _ = await shelf_service.timeline(db, session.campaign_id)
    if not shelf_service.pin_rides_sheet(pin, smap, session.id):
        raise NotHere
    return pin


async def unpin_on_sheet(db: AsyncSession, session: Session, pin_id: uuid.UUID) -> None:
    """Unpin at this sheet: it stays on this one and the ones before, and no
    later sheet or shelf has it."""
    pin = await _pin_on_sheet(db, session, pin_id)
    if pin.end_session_id is None:
        await shelf_service.end_pin(db, pin, session)
        await db.commit()


async def pin_again_on_sheet(
    db: AsyncSession, session: Session, pin_id: uuid.UUID
) -> None:
    """Pin again (and Unpin's undo): the same pin, open-ended once more."""
    pin = await _pin_on_sheet(db, session, pin_id)
    if pin.end_session_id is None or await _same_pin_here(db, pin, session):
        return
    pin.end_session_id = None
    await db.commit()


async def shelve_on_sheet(
    db: AsyncSession,
    session: Session,
    pin_id: uuid.UUID,
    scene_id: uuid.UUID | None,
    user_id: uuid.UUID,
) -> None:
    """Add to shelf on a carried block: the pin rides the shelves from here."""
    pin = await _pin_on_sheet(db, session, pin_id)
    try:
        await shelf_service.shelve_pin(db, session, pin, scene_id, user_id)
    except ValueError as exc:
        raise Refused(str(exc)) from None
    await db.commit()


# ── The plan (D38) ───────────────────────────────────────────────────────────


async def draft_plan(db: AsyncSession, session: Session, user_id: uuid.UUID) -> None:
    """Draft the plan (and Redraft, and Try again): queue ``session_prep`` with
    what the GM wants as its direction, and name the run on the sheet.

    A run the sheet no longer names never lands, so a redraft simply replaces
    the one before (which becomes "Replaced" in History, lane 6 PR 2). Raises
    :class:`PlanUnavailable` with no model configured, or when the queue can't
    be reached (the run is then marked failed). Commits.
    """
    from app.services import (
        generation_result_service,
        generation_service,
        settings_service,
    )

    llm_cfg = await settings_service.get_llm_config(db, campaign_id=session.campaign_id)
    if llm_cfg is None:
        raise PlanUnavailable(
            "LLM endpoint not configured. Set it in Admin → AI models."
        )
    await ai_use.ask(
        db, session.campaign_id, "workbench.plan", llm_cfg, actor_id=user_id
    )
    sheet = await _sheet_for_server_write(db, session)
    tool = generation_service.get_tool(PLAN_TOOL_ID)
    params = tool.input_model(session_id=str(session.id), direction=sheet.want)
    run = GenerationResult(
        campaign_id=session.campaign_id,
        tool_id=PLAN_TOOL_ID,
        params=params.model_dump(),
        session_id=session.id,
        created_by=user_id,
    )
    db.add(run)
    await db.flush()
    sheet.plan_result_id = run.id
    await db.commit()

    from app.enqueue import enqueue
    from app.tasks.wiki_tasks import run_workbench_generation

    try:
        await enqueue(run_workbench_generation, str(run.id))
    except Exception:
        # The broker fails fast (#413): say so, rather than leave a run that
        # would say "Drafting…" for ever.
        await generation_result_service.mark_failed(
            db, run.id, error="The draft could not be queued."
        )
        raise PlanUnavailable(
            "Wayside Table could not start drafting the plan. Try again."
        ) from None


async def _wiki_names(
    db: AsyncSession, campaign_id: uuid.UUID, names: list[str]
) -> dict[str, uuid.UUID]:
    """Live wiki articles of the campaign by lower-cased title, for the NPCs a
    plan names; an NPC article wins a tie."""
    wanted = {n.strip().lower() for n in names if n.strip()}
    if not wanted:
        return {}
    rows = await db.scalars(
        select(LoreEntry).where(
            LoreEntry.campaign_id == campaign_id,
            LoreEntry.deleted_at.is_(None),
            func.lower(func.btrim(LoreEntry.title)).in_(wanted),
        )
    )
    found: dict[str, LoreEntry] = {}
    for entry in rows:
        key = entry.title.strip().lower()
        held = found.get(key)
        if held is None or (
            entry.entry_type == LoreType.npc and held.entry_type != LoreType.npc
        ):
            found[key] = entry
    return {key: entry.id for key, entry in found.items()}


async def plan_from_output(
    db: AsyncSession, campaign_id: uuid.UUID, output: dict | None
) -> dict:
    """The sheet's plan from a ``session_prep`` run's output: five parts, each
    scene, secret and NPC ready to go to the shelf on its own, and each NPC
    linked to its wiki article when one has that name."""
    output = output or {}
    npcs = [n for n in output.get("npcs") or [] if isinstance(n, dict)]
    wiki = await _wiki_names(db, campaign_id, [str(n.get("name") or "") for n in npcs])
    return {
        "strong_start": str(output.get("strong_start") or ""),
        "scenes": [
            {"text": str(t), "shelf_card_id": None} for t in output.get("scenes") or []
        ],
        "secrets": [
            {"text": str(t), "shelf_card_id": None}
            for t in output.get("secrets_and_clues") or []
        ],
        "npcs": [
            {
                "name": str(n.get("name") or ""),
                "note": str(n.get("note") or ""),
                "lore_entry_id": str(wiki[key])
                if (key := str(n.get("name") or "").strip().lower()) in wiki
                else None,
                "shelf_card_id": None,
            }
            for n in npcs
        ],
        "loose_ends": [str(t) for t in output.get("loose_ends") or []],
    }


async def land_plan(
    db: AsyncSession,
    result_id: uuid.UUID,
    *,
    output: dict,
    token_usage: dict | None = None,
    drafted_at: datetime,
) -> None:
    """The worker's write (headline 6): a ``session_prep`` run finishes, and
    its plan goes into the sheet that still names it — **in one commit**.

    One commit, because the sheet's poll stops at the run's status: a reader
    that saw the run ``ready`` a moment before the plan landed would stop
    asking, and show "Nothing drafted yet" beside a plan that was already
    written (J3 found it, #732). So the run turns ready in the same
    transaction that writes its plan, and nobody can read one without the
    other.

    *drafted_at* is when the worker began, so a change the GM made while it
    was drafting leaves the plan stale (IS-329). A run no sheet names (it was
    redrafted, or run from the old Prep page) is only marked ready. Called
    from ``run_workbench_generation_core`` on the worker's
    ``task_session()``, in place of ``mark_ready``. Commits.
    """
    run = await db.get(
        GenerationResult, result_id, with_for_update=True, populate_existing=True
    )
    if run is None or run.status == GENERATION_STATUS_READY:
        # Gone, or landed by another delivery: the GM may have changed the plan.
        await db.commit()
        return
    run.status = GENERATION_STATUS_READY
    run.output = output
    run.error = None
    if token_usage is not None:
        run.token_usage = token_usage
    sheet = await db.scalar(
        select(PrepSheet).where(PrepSheet.plan_result_id == run.id).with_for_update()
    )
    if sheet is not None:
        sheet.plan = await plan_from_output(db, run.campaign_id, output)
        sheet.plan_drafted_at = drafted_at
    await db.commit()


async def use_draft(db: AsyncSession, session: Session, result_id: uuid.UUID) -> None:
    """ "Use this draft": put a finished earlier draft of this sheet's plan back.

    It is dated by its run, so it reads stale if the beats changed since.
    Raises :class:`Refused` for anything but a finished ``session_prep`` run
    made for this session. Commits.
    """
    run = await db.get(GenerationResult, result_id)
    if (
        run is None
        or run.campaign_id != session.campaign_id
        or run.tool_id != PLAN_TOOL_ID
        or run.session_id != session.id
        or run.status != GENERATION_STATUS_READY
    ):
        raise Refused("That is not a finished draft of this sheet's plan.")
    sheet = await _sheet_for_server_write(db, session)
    sheet.plan = await plan_from_output(db, run.campaign_id, run.output)
    sheet.plan_result_id = run.id
    sheet.plan_drafted_at = run.created_at
    await db.commit()


def _headline(text: str, limit: int = 60) -> str:
    """A note card's title from a line of the plan: the line, cut at a word."""
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0].rstrip(",;:.") + "…"


async def plan_part_to_shelf(
    db: AsyncSession,
    session: Session,
    part: str,
    index: int,
    scene_id: uuid.UUID | None,
    user_id: uuid.UUID,
) -> None:
    """One scene, secret or NPC of the plan onto this session's shelf (IS-330).

    An NPC with a wiki article goes as that wiki card; anything else as a note
    (a scene or secret: its words; an NPC: its name and note). The card's id is
    kept in the plan, so pressing it again is the same card, put back if it was
    taken off. Raises :class:`Refused` if there is no such part. Commits.
    """
    sheet = await get_sheet(db, session.id, for_update=True)
    if sheet is None or not sheet.plan:
        raise Refused("Nothing is drafted yet.")
    parts = sheet.plan.get(part) if part in SHELF_PARTS else None
    if not isinstance(parts, list) or not 0 <= index < len(parts):
        raise Refused("That part of the plan is not there.")
    entry = dict(parts[index])

    try:
        card = None
        if entry.get("shelf_card_id"):
            card = await db.get(ShelfCard, uuid.UUID(entry["shelf_card_id"]))
            if card is not None and card.session_id != session.id:
                card = None
        if card is not None:
            filed = await shelf_service._scene_to_add_into(db, session, scene_id)
            shelf_service.put_back(card)
            if scene_id is not None:
                card.scene_id = filed
        else:
            lore_id = entry.get("lore_entry_id") if part == "npcs" else None
            lore = await db.get(LoreEntry, uuid.UUID(lore_id)) if lore_id else None
            if lore is not None and lore.deleted_at is None:
                create = ShelfCardCreate(
                    card_kind=SHELF_CARD_KIND_LORE,
                    lore_entry_id=lore.id,
                    scene_id=scene_id,
                )
            elif part == "npcs":
                create = ShelfCardCreate(
                    card_kind=SHELF_CARD_KIND_NOTE,
                    title=entry.get("name") or None,
                    text=entry.get("note") or None,
                    scene_id=scene_id,
                )
            else:
                text = entry.get("text") or ""
                create = ShelfCardCreate(
                    card_kind=SHELF_CARD_KIND_NOTE,
                    title=_headline(text) or None,
                    text=text or None,
                    scene_id=scene_id,
                )
            # Not committed yet: the sheet stays locked until the plan has the
            # card's id, or pressing twice makes two (#1665).
            card = await shelf_service.add_card(
                db, session, create, user_id, commit=False
            )
            if card.removed_at is not None:
                shelf_service.put_back(card)
    except ValueError as exc:
        raise Refused(str(exc)) from None

    entry["shelf_card_id"] = str(card.id)
    plan = dict(sheet.plan)
    plan[part] = [*parts[:index], entry, *parts[index + 1 :]]
    # A new dict, so the JSONB column sees the change.
    sheet.plan = plan
    await db.commit()
