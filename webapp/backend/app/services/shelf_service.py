"""Business logic for the Session Reference Shelf (#239, carry-forward #254).

A shelf is the set of ``ShelfCard`` rows for a session. Adding a card captures a
self-sufficient snapshot from the referenced GenerationResult, LoreEntry or
content pack record (a rule card), or from what the GM wrote (a note, D119).
Taking a card off is a soft delete with an undo (D12).

Carry-forward (#254): a ``ShelfPin`` is a campaign-level interval over the
session timeline (ordered by scheduled date). Reading a session's shelf lazily
*materializes* every active pin that covers it — one card per pin, deduped
against manual cards. Lore cards render **live** from the current entry;
generated cards stay frozen to their snapshot. Unpinning ends the interval at
the current session and drops the now-orphaned future cards, sweeping any wiki
notes on them into the entry's GM notes.
"""

import logging
import re
import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.audience import AUDIENCE_TABLE
from app.models.generation_result import GenerationResult
from app.models.lore_entry import LoreEntry, LoreType
from app.models.plot_thread import QuestStatus
from app.models.quest import QuestDetails
from app.models.scene import Scene
from app.models.session import Session, SessionStatus
from app.models.shelf_card import (
    SHELF_CARD_KIND_GENERATION,
    SHELF_CARD_KIND_LORE,
    SHELF_CARD_KIND_NOTE,
    SHELF_CARD_KIND_RULE,
    ShelfCard,
)
from app.models.shelf_pin import ShelfPin
from app.models.shelf_reveal import (
    REVEAL_KIND_STAT_BLOCK,
    REVEAL_TARGET_DISCORD,
    REVEAL_TARGET_PLAYERS,
    REVEAL_TARGET_SCREEN,
    ShelfReveal,
)
from app.schemas.shelf import ShelfCardCreate, ShelfCardUpdate, ShelfRevealCreate
from app.services import wiki_links, wiki_text
from app.services.audience_service import Viewer

logger = logging.getLogger(__name__)

_SUMMARY_MAX = 500


async def list_cards(
    db: AsyncSession, session_id: uuid.UUID, *, include_removed: bool = False
) -> list[ShelfCard]:
    """Return a session's shelf cards, oldest first.

    A card taken off the shelf (D12) is left out unless *include_removed*:
    only carry-forward and the copy's dedupe need to see it, because a removed
    card still stands for its source on this session.
    """
    query = select(ShelfCard).where(ShelfCard.session_id == session_id)
    if not include_removed:
        query = query.where(ShelfCard.removed_at.is_(None))
    result = await db.execute(query.order_by(ShelfCard.created_at))
    return list(result.scalars().all())


def put_back(card: ShelfCard) -> None:
    """Put a card that was taken off its shelf back on it.

    A card its pin's end took off comes back as the GM's own: the pin is over
    here, so it doesn't carry the card any more. (:func:`reconcile_pins` sets
    the pin again for a card that comes back because the pin does.)
    """
    card.removed_at = None
    if card.off_with_pin:
        card.off_with_pin = False
        card.pin_id = None


async def _card_on_shelf(
    db: AsyncSession,
    session_id: uuid.UUID,
    card_id: uuid.UUID,
    *,
    include_removed: bool = False,
    lock: bool = False,
) -> ShelfCard | None:
    """The card, if it is on this session's shelf (or was, with
    *include_removed*); else ``None``, which the routes make a 404.

    *lock* reads the row as it is now and holds it until the commit, for a
    change worked out from what the card already says (#1659)."""
    card = await db.get(
        ShelfCard,
        card_id,
        with_for_update=True if lock else None,
        populate_existing=lock,
    )
    if card is None or card.session_id != session_id:
        return None
    if card.removed_at is not None and not include_removed:
        return None
    return card


def _generation_snapshot_fields(tool_id: str | None, output) -> dict:
    """Self-sufficient generation snapshot from a tool id + raw output dict.

    Shared by results-backed cards and inline draw-pool cards (#155 draw tools
    have no persisted GenerationResult, so they add to the shelf by snapshot).
    """
    data = output if isinstance(output, dict) else {}
    title = (
        data.get("title")
        or data.get("name")
        or (tool_id or "generation").replace("_", " ").title()
    )
    return {"kind": "generation", "tool_id": tool_id, "title": title, "output": data}


def _generation_snapshot(gen: GenerationResult) -> dict:
    return _generation_snapshot_fields(gen.tool_id, gen.output)


def _lore_snapshot(entry: LoreEntry) -> dict:
    entry_type = (
        entry.entry_type.value
        if hasattr(entry.entry_type, "value")
        else str(entry.entry_type)
    )
    # The card's face, which a reveal can post to the table and to Discord:
    # the table's view of the text, never a block (lane 8).
    summary = (entry.summary or wiki_text.table_view(entry.body)).strip()
    from app.services import wiki_audience

    return {
        "kind": "lore",
        "entry_type": entry_type,
        # An unidentified item by the name the table knows (IS-122).
        "title": wiki_audience.table_title(entry),
        "summary": summary[:_SUMMARY_MAX],
        # The card face's pronouns and stat block (IS-235). The shelf is the
        # GM's alone, so the whole stat envelope goes, its visibility with it;
        # a reveal shows only the player-safe text, never these.
        "pronouns": entry.pronouns,
        "stats": entry.stats,
    }


async def _rule_snapshot(
    db: AsyncSession, campaign_id: uuid.UUID, reference_entry_id: uuid.UUID, user_id
) -> dict:
    """A rule card's snapshot, from a content pack's record (IS-177).

    Who may add a record is decided as ``GET /reference/{id}`` decides it
    (``search_service.get_entry``), narrowed to what Find offers this campaign:
    the instance's packs and this campaign's own. Raises ``ValueError`` (422)
    for anything else, without saying which, as ``/reference`` does.
    """
    from app.models.content_pack import ContentPack
    from app.models.game_system import GameSystem
    from app.models.reference_entry import ReferenceEntry
    from app.models.user import User
    from app.reference import search_service

    user = await db.get(User, user_id) if user_id else None
    record = await search_service.get_entry(
        db, reference_entry_id, user=user, campaign_id=campaign_id
    )
    pack = await db.get(ContentPack, record["source"]["pack_id"]) if record else None
    if (
        record is None
        or pack is None
        or (pack.scope == "campaign" and pack.campaign_id != campaign_id)
    ):
        raise ValueError("Rule not found for this campaign.")
    entry = await db.get(ReferenceEntry, reference_entry_id)
    system = await db.get(GameSystem, entry.system_id)
    summary = (record["summary"] or record["body_md"] or "").strip()
    return {
        "kind": "rule",
        "title": record["name"],
        "summary": summary[:_SUMMARY_MAX],
        "entry_kind": record["kind"],
        "level": record["level"],
        "traits": record["traits"],
        "stats": record["stats"],
        "system": system.short_name if system is not None else None,
        "source": pack.name,
        # A pack's re-import replaces its records, which nulls the card's link;
        # the pack and slug are what find the record again.
        "pack_id": str(pack.id),
        "slug": record["slug"],
        # Where the pack lives ("campaign" or "instance") and whether the
        # record is the GM's alone, for the prep sheet's pack chip and its
        # "GM only" (lane 6, PREP-1/PREP-2). Frozen with the rest.
        "scope": pack.scope,
        "gm": record.get("visibility") == "gm",
    }


def _note_snapshot(title: str | None, text: str | None) -> dict:
    """A written note (D119). Its text is ``summary``, the key a wiki card's
    text has, so one card face reads both. Blank parts are left out."""
    snapshot = {"kind": "note"}
    if (title or "").strip():
        snapshot["title"] = title.strip()
    if (text or "").strip():
        snapshot["summary"] = text.strip()
    return snapshot


# ── Session timeline ordering ────────────────────────────────────────────────
#
# Canonical play-order: confirmed_time ascending, nulls last, created_at
# tiebreaker (mirrors the campaign export query). Undated/proposed sessions sort
# to the end. The key is a plain tuple so pin intervals compare with ``<=``.


def _sort_key(session: Session) -> tuple:
    return (
        session.confirmed_time is None,
        session.confirmed_time or session.created_at,
        session.created_at,
    )


async def _campaign_sessions(db: AsyncSession, campaign_id: uuid.UUID) -> list:
    """The campaign's sessions as plain rows of what the shelf reads of them:
    never whole, as the shelf is polled and a transcript is long."""
    result = await db.execute(
        select(
            Session.id,
            Session.campaign_id,
            Session.number,
            Session.title,
            Session.status,
            Session.confirmed_time,
            Session.created_at,
            Session.summary,
            Session.content_approved_at,
        ).where(Session.campaign_id == campaign_id)
    )
    return list(result.all())


def _covers(start_key: tuple | None, end_key: tuple | None, key: tuple) -> bool:
    """Whether an interval from *start_key* to *end_key* (inclusive; None is
    open-ended) covers the session at *key*. No start covers nothing."""
    if start_key is None:
        return False
    return start_key <= key and (end_key is None or key <= end_key)


# ── Where a pin rides (lane 6, D39, P3) ──────────────────────────────────────
#
# One pin is shared by a sheet's item and its shelf card (D39), so a pin has
# two starts. These two functions are the whole of P3's answer; everything that
# asks "does this pin reach that sheet / that shelf?" goes through them.
#
# P3(a), the answer built: a pin always rides the later sheets from where it
# was pinned, and the later shelves only from its shelf start (null until the
# GM puts it on a shelf; the table's pin sets both at once). For (b), "every
# pin rides both", ``shelf_start_id`` would return ``pin.start_session_id``.


def sheet_start_id(pin: ShelfPin) -> uuid.UUID:
    """The session from which *pin* rides the prep sheets."""
    return pin.start_session_id


def shelf_start_id(pin: ShelfPin) -> uuid.UUID | None:
    """The session from which *pin* rides the shelves; None if it doesn't."""
    return pin.shelf_start_session_id


def _started_here(pin: ShelfPin, session_id: uuid.UUID) -> bool:
    """Whether *pin*'s card on this session's shelf is the GM's own act there
    (pinned here, or put on the shelf here) rather than something that rode
    in."""
    return session_id in (pin.start_session_id, shelf_start_id(pin))


def _session_label(session: Session | None) -> str:
    """How the shelf's harvest blocks name a session: "Session 14" (D86).

    The number, because it is the name that does not change: a title can be
    edited after the notes were written into the wiki, and a date is not how
    anybody at the table refers to an evening. The title and then the date
    are the fallbacks for a session that somehow has no number.
    """
    if session is None:
        return "a later session"
    if session.number is not None:
        return f"Session {session.number}"
    if session.title:
        return session.title
    if session.confirmed_time is not None:
        return session.confirmed_time.date().isoformat()
    return "a later session"


# ── Response views (live lore + carry-forward state) ─────────────────────────


def _snapshot_now(card: ShelfCard, entry: LoreEntry | None) -> dict:
    """What the card says now: a wiki card reads its page as it stands, and
    keeps the copy taken when it was added only once the page is gone."""
    if card.card_kind == SHELF_CARD_KIND_LORE and entry is not None:
        return _lore_snapshot(entry)
    return card.snapshot or {}


async def snapshot_now(db: AsyncSession, card: ShelfCard) -> dict:
    """:func:`_snapshot_now`, reading the page itself."""
    entry = None
    if card.card_kind == SHELF_CARD_KIND_LORE and card.lore_entry_id:
        entry = await db.get(LoreEntry, card.lore_entry_id)
    return _snapshot_now(card, entry)


def _view(
    card: ShelfCard,
    pin: ShelfPin | None,
    entry: LoreEntry | None,
    revealed: bool = False,
    scene: Scene | None = None,
    copies: int | None = None,
) -> dict:
    """Build the API view for a card: live lore snapshot + carry-forward flags.

    ``copies`` is how many cards of its rule the session has (D318); it is
    only carried by a rule card.

    A card filed in a deleted scene reads as Unfiled (``scene_id`` and
    ``scene`` both null) while it keeps the pointer, so the scene's undo files
    it back (#689, IS-318).
    """
    snapshot = _snapshot_now(card, entry)
    live_scene = scene if scene is not None and scene.deleted_at is None else None
    return {
        "id": card.id,
        "session_id": card.session_id,
        "card_kind": card.card_kind,
        "generation_result_id": card.generation_result_id,
        "lore_entry_id": card.lore_entry_id,
        "reference_entry_id": card.reference_entry_id,
        "copy_number": card.copy_number or 1,
        "copies": copies if card.reference_entry_id is not None else None,
        "snapshot": snapshot,
        "position": card.position,
        "tonight_notes": card.tonight_notes,
        "scene_id": live_scene.id if live_scene is not None else None,
        # The scene's name, for the page that still files by name; it goes
        # when that page does (lane 5, PR 4b).
        "scene": live_scene.name if live_scene is not None else None,
        "player_text": written_player_text(card) or None,
        "default_player_text": default_player_text(card, snapshot) or None,
        # A rules card's own hit points and conditions (D207, lane 11 PR 12).
        "resources": card.resources,
        "revealed": revealed,
        "pinned": pin is not None and pin.end_session_id is None,
        "pin_origin_session_id": pin.start_session_id if pin is not None else None,
        "created_at": card.created_at,
        "updated_at": card.updated_at,
    }


async def _live_reveal_card_ids(
    db: AsyncSession, session_id: uuid.UUID
) -> tuple[set[uuid.UUID], set[uuid.UUID]]:
    """What has an un-revoked reveal on this session (#245): the shelf cards
    shown as cards, and the wiki pages whose stat block was shown from the page
    (Show the table, D206; ``kind`` ``stat_block``). A wiki card of such a page
    reads as shown too, wherever the showing was made."""
    rows = await db.execute(
        select(
            ShelfReveal.shelf_card_id, ShelfReveal.lore_entry_id, ShelfReveal.kind
        ).where(
            ShelfReveal.session_id == session_id,
            ShelfReveal.revoked_at.is_(None),
        )
    )
    cards: set[uuid.UUID] = set()
    pages: set[uuid.UUID] = set()
    for card_id, lore_id, kind in rows.all():
        if card_id is not None:
            cards.add(card_id)
        if kind == REVEAL_KIND_STAT_BLOCK and lore_id is not None:
            pages.add(lore_id)
    return cards, pages


def _is_revealed(card: ShelfCard, shown: tuple[set[uuid.UUID], set[uuid.UUID]]) -> bool:
    cards, pages = shown
    return card.id in cards or (
        card.card_kind == SHELF_CARD_KIND_LORE
        and card.lore_entry_id is not None
        and card.lore_entry_id in pages
    )


async def card_view(db: AsyncSession, card: ShelfCard) -> dict:
    """Build the view for a single card (used by add/update/pin/unpin)."""
    pin = await db.get(ShelfPin, card.pin_id) if card.pin_id else None
    entry = None
    if card.card_kind == SHELF_CARD_KIND_LORE and card.lore_entry_id:
        entry = await db.get(LoreEntry, card.lore_entry_id)
    revealed = _is_revealed(card, await _live_reveal_card_ids(db, card.session_id))
    scene = await db.get(Scene, card.scene_id) if card.scene_id else None
    copies = None
    if card.reference_entry_id is not None:
        copies = await _rule_copies(db, card.session_id, card.reference_entry_id)
    view = _view(card, pin, entry, revealed, scene, copies)
    owner = await db.get(Session, card.session_id)
    if owner is not None:
        await _attach_links(db, owner.campaign_id, [view])
    return view


async def _rule_copies(
    db: AsyncSession, session_id: uuid.UUID, reference_entry_id: uuid.UUID
) -> int:
    """How many cards of this rule are on the shelf (removed ones not counted)."""
    return (
        await db.scalar(
            select(func.count())
            .select_from(ShelfCard)
            .where(
                ShelfCard.session_id == session_id,
                ShelfCard.reference_entry_id == reference_entry_id,
                ShelfCard.removed_at.is_(None),
            )
        )
    ) or 0


async def _attach_links(
    db: AsyncSession, campaign_id: uuid.UUID, views: list[dict]
) -> None:
    """Each card's ``links``: the wiki links in its face text that the reader
    may open (D296). The shelf is the GM's alone, so the reader is a GM. One
    batch for the whole shelf, however many cards or links."""
    texts = [(v["snapshot"] or {}).get("summary") for v in views]
    found = await wiki_links.visible_links_as_gm(db, campaign_id, *texts)
    by_key = {wiki_links.key(link["target"]): link for link in found}
    for view, text in zip(views, texts):
        view["links"] = (
            [
                by_key[wiki_links.key(link.title)]
                for link in wiki_links.parse(text)[0]
                if not link.embed and wiki_links.key(link.title) in by_key
            ]
            if text and "[[" in text
            else []
        )


async def list_shelf(db: AsyncSession, session: Session) -> list[dict]:
    """Materialize active pins onto this session, then return enriched views."""
    await reconcile_pins(db, session)
    cards = await list_cards(db, session.id)

    pin_ids = {c.pin_id for c in cards if c.pin_id}
    pins: dict[uuid.UUID, ShelfPin] = {}
    if pin_ids:
        rows = await db.execute(select(ShelfPin).where(ShelfPin.id.in_(pin_ids)))
        pins = {p.id: p for p in rows.scalars()}

    lore_ids = {
        c.lore_entry_id
        for c in cards
        if c.card_kind == SHELF_CARD_KIND_LORE and c.lore_entry_id
    }
    entries: dict[uuid.UUID, LoreEntry] = {}
    if lore_ids:
        rows = await db.execute(
            select(LoreEntry).where(
                LoreEntry.id.in_(lore_ids),
                # The card keeps its own snapshot (#239), so a trashed entry
                # still renders from that — this is the live entry behind it.
                LoreEntry.deleted_at.is_(None),
            )
        )
        entries = {e.id: e for e in rows.scalars()}

    revealed = await _live_reveal_card_ids(db, session.id)

    scene_ids = {c.scene_id for c in cards if c.scene_id}
    scenes: dict[uuid.UUID, Scene] = {}
    if scene_ids:
        rows = await db.execute(select(Scene).where(Scene.id.in_(scene_ids)))
        scenes = {s.id: s for s in rows.scalars()}

    rule_copies: dict[uuid.UUID, int] = {}
    for c in cards:
        if c.reference_entry_id:
            rule_copies[c.reference_entry_id] = (
                rule_copies.get(c.reference_entry_id, 0) + 1
            )

    views = [
        _view(
            c,
            pins.get(c.pin_id),
            entries.get(c.lore_entry_id),
            _is_revealed(c, revealed),
            scenes.get(c.scene_id),
            rule_copies.get(c.reference_entry_id),
        )
        for c in cards
    ]
    await _attach_links(db, session.campaign_id, views)
    return views


# ── Carry-forward materialization ────────────────────────────────────────────


async def reconcile_pins(db: AsyncSession, session: Session) -> None:
    """Ensure every active pin covering *session* has a card on its shelf.

    Idempotent. Canceled sessions receive nothing (they are skipped, not a
    boundary). A pin covers the shelf when its interval — by scheduled-date
    order, from its **shelf start** (P3, :func:`shelf_start_id`) — contains
    it: a pin made on a prep sheet rides the sheets, and reaches no shelf
    before the GM puts it on one. New cards dedupe against existing manual
    cards by source, adopting them into the pin instead of inserting a
    duplicate.

    A card the GM took off this shelf (D12) still counts, both as the pin's
    card here and as a manual card of its source: the pin must never put back
    what the GM removed. That was the bug where a removed carried card came
    back on the next poll.

    A card that went off because its pin ended (#1597) is the other case: when
    a pin of the same thing rides here again, that card comes back, with its
    notes, place and scene.
    """
    if session.status == SessionStatus.cancelled:
        return

    sessions = await _campaign_sessions(db, session.campaign_id)
    smap = {s.id: _sort_key(s) for s in sessions}
    key_here = smap.get(session.id)
    if key_here is None:
        return

    pins = (
        (
            await db.execute(
                select(ShelfPin).where(ShelfPin.campaign_id == session.campaign_id)
            )
        )
        .scalars()
        .all()
    )
    if not pins:
        return

    cards = await list_cards(db, session.id, include_removed=True)
    if not _pins_arriving(pins, smap, key_here, cards):
        return
    # Something to put on it: one request at a time, and against the shelf as
    # the one before left it, or two opening it at once each add the card
    # (#1665). The same lock as :func:`add_card`'s.
    await db.execute(
        select(Session.id)
        .where(Session.id == session.id)
        .with_for_update(key_share=True)
    )
    for card in cards:
        db.expire(card)
    cards = await list_cards(db, session.id, include_removed=True)
    arriving = _pins_arriving(pins, smap, key_here, cards)
    for pin, card in arriving:
        if card is not None:
            # Dedupe: a manual card for the same source becomes the pin's, and
            # a card an earlier unpin took off comes back.
            put_back(card)
            card.pin_id = pin.id
            continue

        new_card = ShelfCard(
            session_id=session.id,
            card_kind=pin.card_kind,
            generation_result_id=pin.generation_result_id,
            lore_entry_id=pin.lore_entry_id,
            reference_entry_id=pin.reference_entry_id,
            snapshot=pin.snapshot,
            position={},
            # Filed where the pin says (#689). A manual card adopted above
            # keeps its own filing: the GM put it there on this shelf.
            scene_id=pin.scene_id,
            pin_id=pin.id,
            created_by=pin.created_by,
        )
        db.add(new_card)

    await db.commit()


#: A card :func:`_pins_arriving` would make, standing in for it while the rest
#: of the pins are matched.
_ARRIVING = object()


def _pins_arriving(
    pins, smap: dict, key_here: tuple, cards: list[ShelfCard]
) -> list[tuple[ShelfPin, ShelfCard | None]]:
    """What :func:`reconcile_pins` would do to a shelf, without doing it.

    *cards* is the shelf's cards, removed ones included. Each ``(pin, card)``
    is a pin that rides this shelf and has no card here yet: *card* is the
    GM's own card of the same source, which the pin adopts, or the card that
    went off when the pin ended (``off_with_pin``), which comes back, or
    ``None`` for a new card. A card the GM removed counts, so the pin never
    puts back what the GM took off. Pure, so Planning can count a shelf nobody
    has opened (lane 6).
    """
    went_off = [c for c in cards if c.off_with_pin]
    cards = [c for c in cards if not c.off_with_pin]
    have_pin = {c.pin_id for c in cards if c.pin_id}
    by_lore = {c.lore_entry_id: c for c in cards if c.lore_entry_id}
    # A rule can have copies (D318): the pin meets the lowest-numbered card
    # of it, copy 1 unless that one was taken off, and never an arbitrary one.
    by_rule: dict[uuid.UUID, ShelfCard] = {}
    for c in sorted(cards, key=lambda c: c.copy_number or 1):
        if c.reference_entry_id:
            by_rule.setdefault(c.reference_entry_id, c)
    by_gen = {c.generation_result_id: c for c in cards if c.generation_result_id}
    adopted: set[uuid.UUID] = set()

    arriving: list[tuple[ShelfPin, ShelfCard | None]] = []
    for pin in pins:
        shelf_start = shelf_start_id(pin)
        start_key = smap.get(shelf_start) if shelf_start else None
        end_key = smap.get(pin.end_session_id) if pin.end_session_id else None
        if not _covers(start_key, end_key, key_here) or pin.id in have_pin:
            continue

        # Dedupe against a manual card for the same source, else insert.
        held = None
        for source, index in (
            (pin.lore_entry_id, by_lore),
            (pin.reference_entry_id, by_rule),
            (pin.generation_result_id, by_gen),
        ):
            if source and source in index:
                held = index[source]
                break
        if held is not None:
            if held is not _ARRIVING and held.pin_id is None and held.id not in adopted:
                adopted.add(held.id)
                arriving.append((pin, held))
            continue

        back = source_card(
            went_off,
            pin_id=pin.id,
            lore_entry_id=pin.lore_entry_id,
            reference_entry_id=pin.reference_entry_id,
            generation_result_id=pin.generation_result_id,
        )
        if back is not None:
            went_off.remove(back)
        arriving.append((pin, back))
        have_pin.add(pin.id)
        for source, index in (
            (pin.lore_entry_id, by_lore),
            (pin.reference_entry_id, by_rule),
            (pin.generation_result_id, by_gen),
        ):
            if source:
                index[source] = _ARRIVING
    return arriving


async def shelf_counts(
    db: AsyncSession, campaign_id: uuid.UUID, session_ids: list[uuid.UUID]
) -> dict[uuid.UUID, int]:
    """How many cards each of these shelves has on it, counting the pins that
    ride it but haven't arrived because nobody has opened it since (lane 6,
    Planning's "5 cards on the shelf"). Writes nothing. A cancelled session's
    shelf is only what is on it."""
    if not session_ids:
        return {}
    sessions = await _campaign_sessions(db, campaign_id)
    smap = {s.id: _sort_key(s) for s in sessions}
    by_id = {s.id: s for s in sessions}
    pins = list(
        (
            await db.scalars(
                select(ShelfPin).where(ShelfPin.campaign_id == campaign_id)
            )
        ).all()
    )
    rows = await db.scalars(
        select(ShelfCard)
        .where(ShelfCard.session_id.in_(session_ids))
        .order_by(ShelfCard.created_at)
    )
    cards_by_session: dict[uuid.UUID, list[ShelfCard]] = {}
    for card in rows:
        cards_by_session.setdefault(card.session_id, []).append(card)

    counts = {}
    for session_id in session_ids:
        cards = cards_by_session.get(session_id, [])
        live = sum(1 for c in cards if c.removed_at is None)
        session = by_id.get(session_id)
        if session is None or session.status == SessionStatus.cancelled or not pins:
            counts[session_id] = live
            continue
        arriving = _pins_arriving(pins, smap, smap[session_id], cards)
        counts[session_id] = live + sum(
            1 for _, card in arriving if card is None or card.removed_at is not None
        )
    return counts


def _session_ref(session: Session | None) -> dict | None:
    if session is None:
        return None
    return {"session_id": session.id, "number": session.number, "title": session.title}


def pin_view(pin: ShelfPin, sessions_by_id: dict[uuid.UUID, Session]) -> dict:
    """A pin's span as the prep sheet reads it (``PinSpanOut``): where it was
    pinned, where it ended (if it did), and where it reached the shelves."""
    shelf_start = shelf_start_id(pin)
    return {
        "pin_id": pin.id,
        "scene_id": pin.scene_id,
        "start": _session_ref(sessions_by_id.get(sheet_start_id(pin))),
        "end": _session_ref(sessions_by_id.get(pin.end_session_id))
        if pin.end_session_id
        else None,
        "shelf_start": _session_ref(sessions_by_id.get(shelf_start))
        if shelf_start
        else None,
        "pinned": pin.end_session_id is None,
    }


async def timeline(
    db: AsyncSession, campaign_id: uuid.UUID
) -> tuple[dict[uuid.UUID, tuple], dict[uuid.UUID, Session]]:
    """The campaign's sessions in play order: ``(sort key by id, session by id)``."""
    sessions = await _campaign_sessions(db, campaign_id)
    return {s.id: _sort_key(s) for s in sessions}, {s.id: s for s in sessions}


def pin_rides_sheet(pin: ShelfPin, smap: dict, session_id: uuid.UUID) -> bool:
    """Whether *pin* rides the prep sheet of *session_id* (from its sheet
    start to its end, inclusive; P3)."""
    key = smap.get(session_id)
    if key is None:
        return False
    end_key = smap.get(pin.end_session_id) if pin.end_session_id else None
    return _covers(smap.get(sheet_start_id(pin)), end_key, key)


def source_card(
    cards: list[ShelfCard],
    *,
    pin_id: uuid.UUID | None = None,
    lore_entry_id: uuid.UUID | None = None,
    reference_entry_id: uuid.UUID | None = None,
    generation_result_id: uuid.UUID | None = None,
) -> ShelfCard | None:
    """The card among *cards* that is this pin's, or holds this source. Of a
    rule's copies (D318) that is the lowest-numbered."""
    for card in cards:
        if pin_id is not None and card.pin_id == pin_id:
            return card
    for card in sorted(cards, key=lambda c: c.copy_number or 1):
        if (
            (lore_entry_id is not None and card.lore_entry_id == lore_entry_id)
            or (
                reference_entry_id is not None
                and card.reference_entry_id == reference_entry_id
            )
            or (
                generation_result_id is not None
                and card.generation_result_id == generation_result_id
            )
        ):
            return card
    return None


async def source_snapshot(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    kind: str,
    *,
    generation_result_id: uuid.UUID | None = None,
    lore_entry_id: uuid.UUID | None = None,
    reference_entry_id: uuid.UUID | None = None,
    title: str | None = None,
    text: str | None = None,
    user_id: uuid.UUID | None = None,
) -> dict:
    """The self-sufficient snapshot of a source, as a card of it keeps one.

    For a prep sheet's item (lane 6), which renders from it as a card does.
    Raises ``ValueError`` (422) for a source that is missing or another
    campaign's.
    """
    if kind == SHELF_CARD_KIND_GENERATION:
        gen = await db.get(GenerationResult, generation_result_id)
        if gen is None or gen.campaign_id != campaign_id:
            raise ValueError("Generation result not found for this campaign.")
        return _generation_snapshot(gen)
    if kind == SHELF_CARD_KIND_LORE:
        entry = await db.get(LoreEntry, lore_entry_id)
        if (
            entry is None
            or entry.campaign_id != campaign_id
            or entry.deleted_at is not None
        ):
            raise ValueError("Wayside Table can't find that page in this campaign.")
        return _lore_snapshot(entry)
    if kind == SHELF_CARD_KIND_RULE:
        return await _rule_snapshot(db, campaign_id, reference_entry_id, user_id)
    return _note_snapshot(title, text)


async def shelve_pin(
    db: AsyncSession,
    session: Session,
    pin: ShelfPin,
    scene_id: uuid.UUID | None,
    user_id: uuid.UUID | None,
) -> ShelfCard:
    """Put *pin* on *session*'s shelf: "Add to shelf" on a pinned item or a
    carried block of a prep sheet (lane 6, D39, P3).

    A pin with no shelf start gets this session as its shelf start, so it rides
    the later shelves from here and no earlier shelf changes. A pin already on
    the shelves from a later session gets its card here and keeps its start,
    so the shelves in between don't change either. ``scene_id`` files the card
    here and becomes the pin's scene, so later cards arrive in it. A card the
    GM took off this shelf is put back. Raises ``ValueError`` for a scene that
    can't take it. Mutates; the caller commits.
    """
    filed_in = await _scene_to_add_into(db, session, scene_id)
    if shelf_start_id(pin) is None:
        pin.shelf_start_session_id = session.id
    if scene_id is not None:
        pin.scene_id = filed_in
    await db.flush()

    cards = await list_cards(db, session.id, include_removed=True)
    card = source_card(
        cards,
        pin_id=pin.id,
        lore_entry_id=pin.lore_entry_id,
        reference_entry_id=pin.reference_entry_id,
        generation_result_id=pin.generation_result_id,
    )
    if card is None:
        card = ShelfCard(
            session_id=session.id,
            card_kind=pin.card_kind,
            generation_result_id=pin.generation_result_id,
            lore_entry_id=pin.lore_entry_id,
            reference_entry_id=pin.reference_entry_id,
            snapshot=pin.snapshot,
            position={},
            scene_id=pin.scene_id,
            created_by=user_id,
        )
        db.add(card)
    put_back(card)
    card.pin_id = pin.id
    if scene_id is not None:
        card.scene_id = filed_in
    await db.flush()
    return card


async def carried_onto_sheet(db: AsyncSession, session: Session) -> list[dict]:
    """The pins riding onto *session*'s prep sheet from an earlier one (D39).

    A pin rides every later sheet from :func:`sheet_start_id`, whether or not
    it ever reached a shelf (P3). A pin made on this session's own sheet is not
    *carried* here: the sheet shows it where it was put. A cancelled session
    is skipped, as a shelf is. Oldest pin first.

    ``on_shelf`` is whether this session's shelf has the pin's content on it:
    its carried card, or a card of the same source the GM put there by hand.
    Read after :func:`reconcile_pins`, so a pin that rides this shelf has
    arrived on it. A card the GM took off the shelf is not on it.

    Read-only; the caller reconciles first.
    """
    if session.status == SessionStatus.cancelled:
        return []
    sessions = await _campaign_sessions(db, session.campaign_id)
    smap = {s.id: _sort_key(s) for s in sessions}
    by_id = {s.id: s for s in sessions}
    key_here = smap.get(session.id)
    if key_here is None:
        return []

    pins = (
        await db.scalars(
            select(ShelfPin)
            .where(ShelfPin.campaign_id == session.campaign_id)
            .order_by(ShelfPin.created_at)
        )
    ).all()
    riding = []
    for pin in pins:
        start = sheet_start_id(pin)
        end_key = smap.get(pin.end_session_id) if pin.end_session_id else None
        if start == session.id or not _covers(smap.get(start), end_key, key_here):
            continue
        riding.append(pin)
    if not riding:
        return []

    cards = await list_cards(db, session.id)
    on_pin = {c.pin_id for c in cards if c.pin_id}
    lore_here = {c.lore_entry_id for c in cards if c.lore_entry_id}
    rules_here = {c.reference_entry_id for c in cards if c.reference_entry_id}
    runs_here = {c.generation_result_id for c in cards if c.generation_result_id}

    lore_ids = {
        p.lore_entry_id
        for p in riding
        if p.card_kind == SHELF_CARD_KIND_LORE and p.lore_entry_id
    }
    entries: dict[uuid.UUID, LoreEntry] = {}
    if lore_ids:
        rows = await db.scalars(
            select(LoreEntry).where(
                LoreEntry.id.in_(lore_ids), LoreEntry.deleted_at.is_(None)
            )
        )
        entries = {e.id: e for e in rows}

    views = []
    for pin in sorted(riding, key=lambda p: (smap[sheet_start_id(p)], p.created_at)):
        entry = entries.get(pin.lore_entry_id) if pin.lore_entry_id else None
        views.append(
            {
                "pin_id": pin.id,
                "card_kind": pin.card_kind,
                "generation_result_id": pin.generation_result_id,
                "lore_entry_id": pin.lore_entry_id,
                "reference_entry_id": pin.reference_entry_id,
                # A wiki pin reads live, as its shelf card does.
                "snapshot": _lore_snapshot(entry) if entry else pin.snapshot,
                **pin_view(pin, by_id),
                "on_shelf": pin.id in on_pin
                or (pin.lore_entry_id is not None and pin.lore_entry_id in lore_here)
                or (
                    pin.reference_entry_id is not None
                    and pin.reference_entry_id in rules_here
                )
                or (
                    pin.generation_result_id is not None
                    and pin.generation_result_id in runs_here
                ),
            }
        )
    return views


# ── Add / update / delete ────────────────────────────────────────────────────


IN_THE_TRASH = "This page is in the trash. Restore it first."


async def add_card(
    db: AsyncSession,
    session: Session,
    payload: ShelfCardCreate,
    user_id: uuid.UUID,
    *,
    commit: bool = True,
) -> ShelfCard:
    """Add a card to *session*'s shelf, capturing a self-sufficient snapshot.

    Raises ``ValueError`` if the referenced source is missing or belongs to a
    different campaign than the session, or for a scene the card can't be
    filed in. Adding a wiki entry or a rule already on this session's shelf is
    idempotent — the existing card is returned (one card per source per
    session). A rule with ``another`` set is added as a new copy instead
    (D318): ``copy_number`` is one past the highest the session has, taken-off
    copies included, and its HP starts fresh. If the GM had taken that card off the shelf, adding it again
    puts it back as it was (filed in ``scene_id`` when one is given).

    With *commit* off the caller commits, and keeps its own locks until then.
    """
    # One add at a time per session: two at once would both find the card (or
    # the next copy number) free, and one would fail on the unique index (#1640).
    await db.execute(
        select(Session.id)
        .where(Session.id == session.id)
        .with_for_update(key_share=True)
    )
    scene_id = await _scene_to_add_into(db, session, payload.scene_id)

    existing = None
    copy_number = 1
    if payload.card_kind == SHELF_CARD_KIND_LORE and payload.lore_entry_id:
        existing = await db.scalar(
            select(ShelfCard).where(
                ShelfCard.session_id == session.id,
                ShelfCard.lore_entry_id == payload.lore_entry_id,
            )
        )
    elif payload.card_kind == SHELF_CARD_KIND_RULE and payload.reference_entry_id:
        # A rule can be on the shelf more than once (D318). Without "another"
        # the card already there comes back: a card on the shelf before one
        # that was taken off, then the lowest number.
        held = await db.scalars(
            select(ShelfCard)
            .where(
                ShelfCard.session_id == session.id,
                ShelfCard.reference_entry_id == payload.reference_entry_id,
            )
            .order_by(ShelfCard.removed_at.is_not(None), ShelfCard.copy_number)
        )
        held = list(held)
        if held and not payload.another:
            existing = held[0]
        elif held:
            copy_number = max(c.copy_number or 1 for c in held) + 1
    if existing is not None:
        if existing.removed_at is not None:
            put_back(existing)
            if payload.scene_id is not None:
                existing.scene_id = scene_id
            if commit:
                await db.commit()
                await db.refresh(existing)
        return existing

    if payload.card_kind == SHELF_CARD_KIND_GENERATION:
        if payload.generation_result_id is not None:
            gen = await db.get(GenerationResult, payload.generation_result_id)
            if gen is None or gen.campaign_id != session.campaign_id:
                raise ValueError("Generation result not found for this campaign.")
            snapshot = _generation_snapshot(gen)
        else:
            # Inline draw item — #155 draw tools (Instant NPC) have no persisted
            # GenerationResult, so the card is added by its self-sufficient
            # snapshot built from the raw output.
            snapshot = _generation_snapshot_fields(
                payload.generation_tool_id, payload.generation_output
            )
    elif payload.card_kind == SHELF_CARD_KIND_LORE:
        entry = await db.get(LoreEntry, payload.lore_entry_id)
        if entry is None or entry.campaign_id != session.campaign_id:
            raise ValueError("Wayside Table can't find that page in this campaign.")
        if entry.deleted_at is not None:
            raise ValueError(IN_THE_TRASH)
        snapshot = _lore_snapshot(entry)
    elif payload.card_kind == SHELF_CARD_KIND_RULE:
        snapshot = await _rule_snapshot(
            db, session.campaign_id, payload.reference_entry_id, user_id
        )
    else:  # note (D119)
        snapshot = _note_snapshot(payload.title, payload.text)

    card = ShelfCard(
        session_id=session.id,
        card_kind=payload.card_kind,
        copy_number=copy_number,
        generation_result_id=payload.generation_result_id,
        lore_entry_id=payload.lore_entry_id,
        reference_entry_id=payload.reference_entry_id,
        snapshot=snapshot,
        position=payload.position or {},
        scene_id=scene_id,
        created_by=user_id,
    )
    db.add(card)
    if not commit:
        await db.flush()
        return card
    await db.commit()
    await db.refresh(card)
    return card


async def _scene_to_add_into(
    db: AsyncSession, session: Session, scene_id: uuid.UUID | None
) -> uuid.UUID | None:
    """The live scene of this campaign a new card is filed in, or ``None``.
    Raises ``ValueError`` (422) as filing an existing card does."""
    if scene_id is None:
        return None
    files, filed_in = await _scene_to_file_in(
        db, session, ShelfCardUpdate(scene_id=scene_id), None
    )
    return filed_in if files else None


async def _scene_to_file_in(
    db: AsyncSession,
    session: Session,
    payload: ShelfCardUpdate,
    user_id: uuid.UUID | None,
) -> tuple[bool, uuid.UUID | None]:
    """Whether *payload* files the card, and in which scene (``None`` = Unfiled).

    ``scene_id`` is the way to file a card (#689): a live scene of this
    campaign, or an explicit null to unfile it. The old page's ``scene`` (a
    name) still works until that page goes: blank unfiles, and a name files the
    card in the live scene of that name, made if there is none (matched as
    D114 matches: case and spacing ignored). Raises ``ValueError`` (422) for a
    scene that isn't this campaign's, or has been deleted.
    """
    from app.services import scene_service

    if "scene_id" in payload.model_fields_set:
        if payload.scene_id is None:
            return True, None
        scene = await scene_service.get_scene(
            db, session.campaign_id, payload.scene_id, include_deleted=True
        )
        if scene is None:
            raise ValueError("Scene not found for this campaign.")
        if scene.deleted_at is not None:
            raise ValueError(
                "That scene has been deleted. Restore it before filing cards in it."
            )
        return True, scene.id
    if payload.scene is not None:
        # `None` already means "leave unchanged", so an empty/blank string is
        # the only way to take a card out of its scene by name (#244).
        if not payload.scene.strip():
            return True, None
        scene = await scene_service.find_or_create(
            db, session.campaign_id, payload.scene, user_id
        )
        return True, scene.id
    return False, None


class NotesChanged(Exception):
    """Somebody else has rewritten a card's notes for tonight since the text
    this save was made from was read (#1659). Nothing was saved."""

    def __init__(self, card: ShelfCard) -> None:
        super().__init__(
            "Somebody else changed these notes while you were writing. "
            "Read theirs, then save yours again."
        )
        self.card = card


async def update_card(
    db: AsyncSession,
    session: Session,
    card_id: uuid.UUID,
    payload: ShelfCardUpdate,
    user_id: uuid.UUID | None = None,
) -> ShelfCard | None:
    """Patch a card's position / tonight-notes / scene, or a note's title and
    text. None if not on this shelf.

    Raises ``ValueError`` for a scene the card can't be filed in, or a title
    or text for a card that isn't a note, and :class:`NotesChanged` when the
    notes are no longer the ones ``tonight_notes_was`` says they were.
    """
    card = await _card_on_shelf(db, session.id, card_id, lock=True)
    if card is None:
        return None
    stored = card.tonight_notes or ""
    if (
        payload.tonight_notes is not None
        and payload.tonight_notes_was is not None
        and stored not in (payload.tonight_notes_was, payload.tonight_notes)
    ):
        raise NotesChanged(card)
    rewrites = payload.title is not None or payload.text is not None
    if rewrites and card.card_kind != SHELF_CARD_KIND_NOTE:
        raise ValueError("Only a note card's title and text can be edited here.")
    files, scene_id = await _scene_to_file_in(db, session, payload, user_id)
    if rewrites:
        current = card.snapshot or {}
        card.snapshot = _note_snapshot(
            current.get("title") if payload.title is None else payload.title,
            current.get("summary") if payload.text is None else payload.text,
        )
    if payload.position is not None:
        card.position = payload.position
    if payload.tonight_notes is not None:
        if payload.tonight_notes != card.tonight_notes:
            # Copied to the page before, by an unpin or an earlier completion:
            # these aren't, so the next completion copies them (#1597).
            card.notes_harvested_at = None
        card.tonight_notes = payload.tonight_notes
    if files:
        card.scene_id = scene_id
        # A carried card's filing is its pin's too, so the cards the pin puts
        # on later shelves arrive where the GM last filed it (#689). Shelves it
        # has already reached keep their own filing.
        if card.pin_id:
            pin = await db.get(ShelfPin, card.pin_id)
            if pin is not None and pin.end_session_id is None:
                pin.scene_id = scene_id
    if payload.player_text is not None:
        # Same sentinel as scene: blank clears the player-safe layer (#245).
        card.player_text = payload.player_text.strip() or None
    await db.commit()
    await db.refresh(card)
    return card


async def delete_card(
    db: AsyncSession, session_id: uuid.UUID, card_id: uuid.UUID
) -> bool:
    """Take a card off the shelf (D12). False if it was never on this shelf.

    A soft delete: the row stays, stamped ``removed_at``, so the undo
    (:func:`restore_card`) puts it back exactly as it was, and a pin covering
    this session sees its card is here and doesn't make another. Removing a
    removed card changes nothing. The sweep's "Let it go" is this too.
    """
    card = await _card_on_shelf(db, session_id, card_id, include_removed=True)
    if card is None:
        return False
    if card.removed_at is None:
        card.removed_at = datetime.now(timezone.utc)
        await db.commit()
    return True


async def restore_card(
    db: AsyncSession, session_id: uuid.UUID, card_id: uuid.UUID
) -> ShelfCard | None:
    """Undo a removal (D12): the card is back where it was, with its place,
    notes, scene, player text and pin. None if it was never on this shelf;
    restoring a card on the shelf changes nothing."""
    card = await _card_on_shelf(db, session_id, card_id, include_removed=True)
    if card is None:
        return None
    if card.removed_at is not None:
        put_back(card)
        await db.commit()
        await db.refresh(card)
    return card


# ── Pin / unpin ──────────────────────────────────────────────────────────────


def ended_here(pin: ShelfPin, session: Session) -> bool:
    """Whether *pin* stopped at *session*, so pinning its card there again is
    the undo of that unpin and not a new pin."""
    return pin.end_session_id == session.id


async def pin_card(
    db: AsyncSession, session: Session, card_id: uuid.UUID, user_id: uuid.UUID
) -> ShelfCard | None:
    """Pin a card from *session* forward. None if the card is not on this shelf.

    A card whose pin ended at this session opens the same pin again (Unpin's
    undo), so the cards the unpin took off the later shelves come back.
    """
    card = await _card_on_shelf(db, session.id, card_id)
    if card is None:
        return None
    if card.pin_id:
        existing = await db.get(ShelfPin, card.pin_id)
        if existing is not None and existing.end_session_id is None:
            return card  # already actively carried forward
        if existing is not None and ended_here(existing, session):
            existing.end_session_id = None
            existing.snapshot = card.snapshot
            existing.scene_id = card.scene_id
            if existing.shelf_start_session_id is None:
                existing.shelf_start_session_id = session.id
            await db.commit()
            await db.refresh(card)
            return card

    pin = ShelfPin(
        campaign_id=session.campaign_id,
        card_kind=card.card_kind,
        generation_result_id=card.generation_result_id,
        lore_entry_id=card.lore_entry_id,
        reference_entry_id=card.reference_entry_id,
        snapshot=card.snapshot,
        scene_id=card.scene_id,
        # Pinned at the table: it rides the sheets and the shelves from here.
        start_session_id=session.id,
        shelf_start_session_id=session.id,
        end_session_id=None,
        created_by=user_id,
    )
    db.add(pin)
    await db.flush()
    card.pin_id = pin.id
    await db.commit()
    await db.refresh(card)
    return card


async def unpin_card(
    db: AsyncSession, session: Session, card_id: uuid.UUID
) -> ShelfCard | None:
    """End a card's carry-forward at *session*.

    What that does to the later shelves is :func:`end_pin`'s. None if not on
    this shelf.
    """
    card = await _card_on_shelf(db, session.id, card_id)
    if card is None:
        return None
    if not card.pin_id:
        return card
    pin = await db.get(ShelfPin, card.pin_id)
    if pin is None:
        card.pin_id = None
        await db.commit()
        await db.refresh(card)
        return card

    await end_pin(db, pin, session)
    await db.commit()
    await db.refresh(card)
    return card


async def _binned_pages(db: AsyncSession, cards) -> set[uuid.UUID]:
    """The pages of *cards* that are in the trash. Notes for one stay on their
    card: added to the page, they would go with it (#1599)."""
    ids = {c.lore_entry_id for c in cards if c.lore_entry_id}
    if not ids:
        return set()
    return set(
        await db.scalars(
            select(LoreEntry.id).where(
                LoreEntry.id.in_(ids), LoreEntry.deleted_at.is_not(None)
            )
        )
    )


async def end_pin(db: AsyncSession, pin: ShelfPin, session: Session) -> None:
    """End *pin* at *session* (inclusive): the table's Unpin and the prep
    sheet's (lane 6) share this.

    Sessions after this one lose the pin's cards; any wiki notes on those
    dropped cards are swept into the entry's GM notes. The cards themselves are
    kept, off their shelves (``off_with_pin``), so pinning again puts them back
    with their notes, places and scenes (#1597). A card the GM had already
    taken off is left as it is. Mutates in place — the caller commits.
    """
    pin.end_session_id = session.id

    sessions = await _campaign_sessions(db, session.campaign_id)
    smap = {s.id: _sort_key(s) for s in sessions}
    sessions_by_id = {s.id: s for s in sessions}
    key_here = smap.get(session.id)

    pin_cards = (
        (await db.execute(select(ShelfCard).where(ShelfCard.pin_id == pin.id)))
        .scalars()
        .all()
    )

    now = datetime.now(timezone.utc)
    binned = await _binned_pages(db, pin_cards)
    notes_by_entry: dict[uuid.UUID, list[tuple[uuid.UUID, str]]] = {}
    for fc in pin_cards:
        if fc.removed_at is not None:
            continue  # off already: the GM's doing, or an earlier unpin's
        fkey = smap.get(fc.session_id)
        if fkey is None or key_here is None or fkey <= key_here:
            continue  # keep cards at/before the boundary
        if (
            fc.card_kind == SHELF_CARD_KIND_LORE
            and fc.lore_entry_id
            and (fc.tonight_notes or "").strip()
            and fc.notes_harvested_at is None
            and fc.lore_entry_id not in binned
        ):
            notes_by_entry.setdefault(fc.lore_entry_id, []).append(
                (fc.session_id, fc.tonight_notes)
            )
            fc.notes_harvested_at = now
        fc.removed_at = now
        fc.off_with_pin = True

    for entry_id, items in notes_by_entry.items():
        entry = await db.get(LoreEntry, entry_id)
        if entry is None:
            continue
        blocks = [
            f"[From an unpinned shelf card — {_session_label(sessions_by_id.get(sid))}]"
            f"\n{note.strip()}"
            for sid, note in items
        ]
        appended = "\n\n".join(blocks)
        # Into the GM block at the top of the text (lane 8), which is where
        # the old GM notes went.
        entry.body = wiki_text.append_gm_note(entry.body, appended)
        entry.version_id = uuid.uuid4()
        await wiki_links.index_page(db, entry)


# ── Lifecycle: harvest / prune / copy (#254 PR 2) ────────────────────────────


async def harvest_notes_on_complete(db: AsyncSession, session: Session) -> None:
    """Copy each wiki card's tonight-notes into the entry's GM notes, once.

    Fired when a session completes, so the shelf's live scratch notes become
    durable canon. Idempotent per card via ``notes_harvested_at``. Mutates in
    place — the caller commits within its own transaction.
    """
    cards = await list_cards(db, session.id)
    label = _session_label(session)
    entries: dict[uuid.UUID, LoreEntry] = {}
    binned = await _binned_pages(db, cards)
    stamp = datetime.now(timezone.utc)
    for card in cards:
        if (
            card.card_kind != SHELF_CARD_KIND_LORE
            or not card.lore_entry_id
            or not (card.tonight_notes or "").strip()
            or card.notes_harvested_at is not None
            or card.lore_entry_id in binned
        ):
            continue
        entry = entries.get(card.lore_entry_id)
        if entry is None:
            entry = await db.get(LoreEntry, card.lore_entry_id)
            entries[card.lore_entry_id] = entry
        if entry is None:
            continue
        block = f"[Shelf notes — {label}]\n{card.tonight_notes.strip()}"
        entry.body = wiki_text.append_gm_note(entry.body, block)
        entry.version_id = uuid.uuid4()
        card.notes_harvested_at = stamp
    for entry in entries.values():
        if entry is not None:
            # The notes' links are records like any others (lane 8 PR 2a).
            await wiki_links.index_page(db, entry)


async def prune_shelf_on_cancel(db: AsyncSession, session: Session) -> None:
    """Drop carried-forward cards with no notes when a session is cancelled.

    Session-specific work is kept: a manually-added card, any card with notes,
    and a card that *originated* here (pinned from this session, or put on the
    shelf here by a pin made on a prep sheet). Anything that
    merely rode in from an earlier session and was never touched is removed, so
    a cancelled session doesn't retain a shelf it never used. Mutates in place —
    the caller commits.
    """
    cards = await list_cards(db, session.id)
    for card in cards:
        if (card.tonight_notes or "").strip():
            continue  # session-specific: keep
        if card.pin_id is None:
            continue  # manual card: keep
        pin = await db.get(ShelfPin, card.pin_id)
        if pin is not None and _started_here(pin, session.id):
            continue  # originated here: keep
        await db.delete(card)


async def copy_cards_from(
    db: AsyncSession,
    target_session: Session,
    source_session_id: uuid.UUID,
    user_id: uuid.UUID,
) -> list[dict]:
    """Copy a source session's cards onto *target_session* as one-off cards.

    Same-campaign only. Respects the one-card-per-wiki-entry and per-rule rule
    and skips a generation already present. Copies carry their notes but not
    their pin (a copy is a fresh card — pin it again to carry it forward).
    Cards taken off the source shelf are not copied, and a source the GM took
    off the *target* shelf stays off it: a bulk copy doesn't undo a removal.
    A card that is off the target only because its pin ended comes back.
    Commits and returns the target's enriched shelf.

    Raises ``ValueError`` if the source is missing, in another campaign, or the
    target itself.
    """
    source = await db.get(Session, source_session_id)
    if source is None or source.campaign_id != target_session.campaign_id:
        raise ValueError("Source session not found for this campaign.")
    if source.id == target_session.id:
        raise ValueError("Cannot copy a session's shelf onto itself.")

    source_cards = await list_cards(db, source_session_id)
    existing = await list_cards(db, target_session.id, include_removed=True)
    have_lore = {c.lore_entry_id for c in existing if c.lore_entry_id}
    # A rule can have copies (D318): as many come over as the source has more of.
    rules_here: dict[uuid.UUID, int] = {}
    last_copy: dict[uuid.UUID, int] = {}
    for c in existing:
        if c.reference_entry_id:
            rid = c.reference_entry_id
            rules_here[rid] = rules_here.get(rid, 0) + 1
            last_copy[rid] = max(last_copy.get(rid, 0), c.copy_number or 1)
    have_gen = {c.generation_result_id for c in existing if c.generation_result_id}

    went_off = [c for c in existing if c.off_with_pin]
    for sc in source_cards:
        back = source_card(
            went_off,
            lore_entry_id=sc.lore_entry_id,
            reference_entry_id=sc.reference_entry_id,
            generation_result_id=sc.generation_result_id,
        )
        if back is not None:
            went_off.remove(back)
            put_back(back)
            if back.reference_entry_id:
                rules_here[back.reference_entry_id] -= 1
            continue
        if sc.lore_entry_id and sc.lore_entry_id in have_lore:
            continue
        if rules_here.get(sc.reference_entry_id):
            rules_here[sc.reference_entry_id] -= 1
            continue
        if sc.generation_result_id and sc.generation_result_id in have_gen:
            continue
        db.add(
            ShelfCard(
                session_id=target_session.id,
                card_kind=sc.card_kind,
                generation_result_id=sc.generation_result_id,
                lore_entry_id=sc.lore_entry_id,
                reference_entry_id=sc.reference_entry_id,
                snapshot=sc.snapshot,
                position=sc.position or {},
                tonight_notes=sc.tonight_notes,
                # Added to the article already: not a second time (#1665).
                notes_harvested_at=sc.notes_harvested_at,
                copy_number=last_copy.get(sc.reference_entry_id, 0) + 1,
                scene_id=sc.scene_id,
                created_by=user_id,
            )
        )
        if sc.lore_entry_id:
            have_lore.add(sc.lore_entry_id)
        if sc.reference_entry_id:
            last_copy[sc.reference_entry_id] = (
                last_copy.get(sc.reference_entry_id, 0) + 1
            )
        if sc.generation_result_id:
            have_gen.add(sc.generation_result_id)

    await db.commit()
    return await list_shelf(db, target_session)


# ── Warm cold-open (#248) ────────────────────────────────────────────────────
#
# Session N+1 should not start from a blank board. Three things make it start
# warm, and all three are *derived*, never materialized: the shelf's carried
# cards (already handled by the pins in #254), the loops still open, and a
# "previously on" line from the last session that actually happened.
#
# Deriving rather than snapshotting means the panel can't drift out of date if
# the GM resolves a thread or edits a summary between sessions.

_RECAP_MAX = 1200
_OPEN_LOOP_STATUSES = (QuestStatus.rumored, QuestStatus.active)
#: How many of the recap's closing paragraphs the session page leads with.
_CLOSING_PARAGRAPHS = 2


def _closing_paragraphs(summary: str) -> list[str]:
    """The recap's last paragraphs, whole: where the story stopped (#730)."""
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", summary) if p.strip()]
    return paragraphs[-_CLOSING_PARAGRAPHS:]


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


async def _previous_played_session(
    db: AsyncSession, session: Session
) -> Session | None:
    """The most recent session before *session* that actually has a recap.

    Walks back in play order rather than taking "the previous row": a cancelled
    session, or one that was never summarised, has nothing to say, so the recap
    skips it and reaches for the last session that does.
    """
    sessions = await _campaign_sessions(db, session.campaign_id)
    key_here = next((_sort_key(s) for s in sessions if s.id == session.id), None)
    if key_here is None:
        return None

    earlier = [
        s
        for s in sessions
        if s.id != session.id
        and _sort_key(s) < key_here
        and s.status != SessionStatus.cancelled
        and (s.summary or "").strip()
    ]
    if not earlier:
        return None
    return max(earlier, key=_sort_key)


def _recap(previous: Session | None) -> dict | None:
    """The "previously on" of the session after *previous* (``ColdOpenRecap``)."""
    if previous is None:
        return None
    # A recap that fits goes out with its wiki links, for the app to draw as
    # links (D296). One that is cut goes out as words, stripped *before* the
    # cut so it never ends in half a ``[[`` (#1135). Closing paragraphs are
    # whole paragraphs, so they keep theirs.
    full = (previous.summary or "").strip()
    words = wiki_links.plain_text(full).strip()
    truncated = len(words) > _RECAP_MAX
    summary = words if truncated else full
    return {
        "session_id": previous.id,
        "number": previous.number,
        "title": previous.title,
        "confirmed_time": previous.confirmed_time,
        "summary": summary[:_RECAP_MAX],
        "truncated": truncated,
        "closing_paragraphs": _closing_paragraphs(full),
        "links": [],
    }


async def previously_on(
    db: AsyncSession,
    session: Session,
    *,
    user_id: uuid.UUID | None = None,
    as_gm: bool = False,
) -> dict | None:
    """The last recap before *session*: the cold open's, and the prep sheet's
    "Where we left it" (lane 6). One implementation for both.

    With *user_id* (or *as_gm*, for the GM-only prep sheet) the recap also
    carries the wiki links in it that reader may open (D296)."""
    recap = _recap(await _previous_played_session(db, session))
    if recap is not None and (user_id is not None or as_gm):
        texts = [recap["summary"], *recap["closing_paragraphs"]]
        if as_gm:
            recap["links"] = await wiki_links.visible_links_as_gm(
                db, session.campaign_id, *texts
            )
        else:
            recap["links"] = await wiki_links.visible_links_for_user(
                db, session.campaign_id, user_id, *texts
            )
    return recap


async def cold_open(
    db: AsyncSession,
    session: Session,
    *,
    gm_view: bool = True,
    user_id: uuid.UUID | None = None,
) -> dict:
    """What a table needs to start this session warm (#248, players #388).

    Returns the previous session's recap, the campaign's still-open loops, and
    how many cards on this shelf rode in from an earlier session. Read-only —
    it materializes nothing and mutates nothing.

    ``gm_view=False`` is the players' cut of the same data, and it is a
    narrowing, not a second implementation:

    * the recap is unchanged — ``Session.summary`` is already returned to every
      campaign member by the session detail endpoint, so nothing new is exposed;
    * ``open_loops`` drops quests narrower than the table (lane 8 PR 4: a
      quest is a page now, and its audience does what ``player_visible`` did),
      the same filter the Discord pre-session brief and the bot's thread
      endpoint apply (see ``app.tasks.reminder_tasks`` and
      ``app.routers.bot``) — a rumour the party has not heard of is exactly
      what a GM-only audience is for. A ``party``- or ``chosen``-audience
      quest is dropped too here, a simplification over the exact per-viewer
      audience check: the players' cut has no character context to check a
      *particular* party or player against, so it narrows to what every
      player, whoever they are, may see;
    * ``carried_count`` is reported as 0, because it counts cards on the GM's
      private shelf, which players have no view of at all.
    """
    previous = await _previous_played_session(db, session)
    previously_on = _recap(previous)
    if previously_on is not None and user_id is not None:
        previously_on["links"] = await wiki_links.visible_links_for_user(
            db,
            session.campaign_id,
            user_id,
            previously_on["summary"],
            *previously_on["closing_paragraphs"],
        )
    # "New last time": opened since the last played session began. Nothing is
    # new with no last session to be new since.
    since = _aware(previous.confirmed_time) if previous is not None else None

    thread_query = (
        select(LoreEntry, QuestDetails)
        .join(QuestDetails, QuestDetails.lore_entry_id == LoreEntry.id)
        .where(
            LoreEntry.campaign_id == session.campaign_id,
            LoreEntry.entry_type == LoreType.quest,
            LoreEntry.deleted_at.is_(None),
            QuestDetails.status.in_(_OPEN_LOOP_STATUSES),
        )
    )
    if not gm_view:
        thread_query = thread_query.where(LoreEntry.audience_kind == AUDIENCE_TABLE)
    rows = await db.execute(thread_query.order_by(LoreEntry.updated_at.desc()))
    from app.services import wiki_audience

    # The players' cold open names a page as the table reads it (#877); the
    # GM's is their own.
    reader = wiki_text.GM_VIEWER if gm_view else wiki_text.TABLE_VIEWER
    open_loops = [
        {
            "id": entry.id,
            "title": wiki_audience.title_for(entry, reader),
            "status": details.status.value
            if hasattr(details.status, "value")
            else str(details.status),
            "player_visible": entry.audience_kind == AUDIENCE_TABLE,
            "new_last_time": since is not None
            and entry.created_at is not None
            and _aware(entry.created_at) >= since,
        }
        for entry, details in rows
    ]

    # Cards that rode in from an earlier session — a card pinned *here*, or put
    # on this shelf by a pin from a prep sheet, doesn't count as carried: it
    # originated tonight. GM-only: the shelf it counts is the GM's board.
    pin_ids: set[uuid.UUID] = set()
    carried = 0
    if gm_view:
        cards = await list_cards(db, session.id)
        pin_ids = {c.pin_id for c in cards if c.pin_id}
    if pin_ids:
        rows = await db.execute(select(ShelfPin).where(ShelfPin.id.in_(pin_ids)))
        by_id = {p.id: p for p in rows.scalars()}
        carried = sum(
            1
            for c in cards
            if c.pin_id in by_id and not _started_here(by_id[c.pin_id], session.id)
        )

    return {
        "previously_on": previously_on,
        "open_loops": open_loops,
        "carried_count": carried,
    }


# ── Reveal to table (#245) ───────────────────────────────────────────────────
#
# A card is GM-only by default. Revealing it shows the *player-safe layer* — the
# card's `player_text` — on one or more surfaces, and records what was shown as
# a frozen ShelfReveal row.
#
# Surfaces are a registry, not a branch, so the Foundry pillar (v4.x) can add
# "push into the live scene" as one more entry without touching this flow.
# A dispatcher takes (db, session, reveal) and raises to fail the reveal.

# Generation output fields that are safe to read aloud. Deliberately a strict
# allowlist rather than a denylist: an unknown tool's output contributes nothing
# instead of leaking whatever it happens to call its secret. Never includes
# `secret`, `want`, `truth`, GM notes, or stat blocks.
_PLAYER_SAFE_GENERATION_FIELDS = ("read_aloud", "one_liner", "paragraph", "flavor")


def default_player_text(card: ShelfCard, snapshot: dict) -> str:
    """Conservative player-safe text derived from a card, for seeding a reveal.

    *snapshot* is what the card says now (:func:`snapshot_now`), so a wiki card
    never shows what its page has since hidden or renamed (#1658).

    Wiki cards fall back to the entry summary (the public-facing blurb — never
    `gm_notes`); generation cards to their read-aloud fields only. Returns "" when
    nothing is confidently safe, which the caller turns into a refusal rather
    than guessing.
    """
    if card.card_kind == SHELF_CARD_KIND_LORE:
        # Seeds a reveal, which goes to the table and Discord: words (D296).
        return wiki_links.plain_text(snapshot.get("summary")).strip()
    if card.card_kind == SHELF_CARD_KIND_GENERATION:
        output = snapshot.get("output")
        output = output if isinstance(output, dict) else {}
        parts = [
            str(output[field]).strip()
            for field in _PLAYER_SAFE_GENERATION_FIELDS
            if str(output.get(field) or "").strip()
        ]
        return "\n\n".join(parts)
    # Note cards carry GM scratch text, and a rule card is shown to the players
    # as its name and what the GM writes (IS-177): neither is ever auto-safe.
    return ""


def written_player_text(card: ShelfCard) -> str:
    """The player-safe text the GM wrote on the card, or "".

    A reveal used to save the page's own summary here too. That copy goes
    stale, so on a wiki card it doesn't count as the GM's words (#1658).
    """
    text = (card.player_text or "").strip()
    if card.card_kind == SHELF_CARD_KIND_LORE and text == default_player_text(
        card, card.snapshot or {}
    ):
        return ""
    return text


async def _discord_campaign(db: AsyncSession, session: Session):
    """The session's campaign, if it has a Discord channel to post in.
    Raises ``ValueError`` when it doesn't."""
    from app.models.campaign import Campaign

    campaign = await db.get(Campaign, session.campaign_id)
    if (
        campaign is None
        or not campaign.guild_id
        or not campaign.notification_channel_id
    ):
        raise ValueError(
            "This campaign has no Discord channel configured, so it cannot be "
            "revealed to Discord."
        )
    return campaign


async def _dispatch_discord(
    db: AsyncSession, session: Session, reveal: ShelfReveal
) -> None:
    """Post the player-safe layer to the campaign's Discord channel via the bot.

    Additive event on the durable bot-event stream, so no BOT_CONTRACT_VERSION
    bump (that governs the `/api/bot/*` shape, not the event vocabulary).
    """
    from app.services.bot_post_facts import session_facts
    from app.services.bot_pubsub import publish_bot_event_async, session_url_extra

    campaign = await _discord_campaign(db, session)
    await publish_bot_event_async(
        {
            "event_type": "shelf_reveal",
            "session_id": str(session.id),
            "campaign_id": str(session.campaign_id),
            "guild_id": campaign.guild_id,
            "channel_id": campaign.notification_channel_id,
            "extra": {
                # The session's number, additively (lane 10, EX-032).
                **session_facts(session, campaign),
                "title": reveal.title,
                "player_text": reveal.player_text,
                "campaign_name": campaign.name,
                # The link points at the session the card was revealed in, not
                # at the card: the GM-only side of a shelf card never leaves
                # Wayside Table, and a URL is not an enrichment of player_text.
                **session_url_extra(session.id),
                # The bot echoes it straight back on
                # ``POST /api/bot/reveals/{id}/message`` (O10, lane 10 PR 4b),
                # which is how "take back" later knows what to delete.
                "reveal_id": str(reveal.id),
            },
        }
    )


async def _screen_is_paired(db: AsyncSession, session: Session) -> None:
    """The shared screen reads its newest reveal itself (#1552), so there is
    nothing to send. It only refuses when no screen is paired."""
    from app.services import table_screen_service

    if not await table_screen_service.has_paired_screen(db, session.id):
        raise table_screen_service.ScreenError(409, table_screen_service.NO_SCREEN)


# Surface name → what can refuse a reveal there, and what sends it. The row is
# itself the surface for the players and the screen, so only Discord sends.
# Adding a surface is an entry here plus the name in `REVEAL_TARGETS`
# (models/shelf_reveal.py) — no schema change.
_REVEAL_CHECK = {
    REVEAL_TARGET_SCREEN: _screen_is_paired,
    REVEAL_TARGET_DISCORD: _discord_campaign,
}
_REVEAL_DISPATCH = {REVEAL_TARGET_DISCORD: _dispatch_discord}


class RevealNotSent(Exception):
    """Discord could not be told about a reveal, so it was taken back."""

    def __init__(self) -> None:
        super().__init__(
            "Wayside Table couldn't send this to Discord, so nothing was shown. "
            "Try again."
        )


async def reveal_card(
    db: AsyncSession,
    session: Session,
    card_id: uuid.UUID,
    payload: ShelfRevealCreate,
    user_id: uuid.UUID,
) -> ShelfReveal | None:
    """Show a card's player-safe layer to the table (#245).

    ``None`` if the card is not on this session's shelf (the router turns that
    into a 404). Raises ``ValueError`` (422) when there is no player-safe text to
    show, or when a target can't be dispatched to, and :class:`RevealNotSent`
    when Discord was wanted and could not be told.

    An explicit ``player_text`` is saved back onto the card, so the GM's redaction
    is authored once and reused by later reveals. A wiki card's own summary isn't
    saved: the page is read again each time, so what it hides stays hidden (#1658).
    """
    card = await _card_on_shelf(db, session.id, card_id)
    if card is None:
        return None

    snapshot = await snapshot_now(db, card)
    default = default_player_text(card, snapshot)
    if payload.player_text is not None:
        text = payload.player_text.strip()
    else:
        text = written_player_text(card) or default

    if not text:
        raise ValueError(
            "This card has no player-safe text yet. Write what the players "
            "should see before revealing it."
        )

    # Every surface is asked first, so one that refuses (no Discord channel, no
    # paired screen) leaves nothing behind claiming the table was shown it.
    for target in payload.targets:
        if target in _REVEAL_CHECK:
            await _REVEAL_CHECK[target](db, session)

    # Whatever was shown becomes the card's player-safe layer, so the next
    # showing starts from it. Not a wiki page's own words: a copy of those
    # would outlive an edit that hides them.
    from_the_page = card.card_kind == SHELF_CARD_KIND_LORE and text == default
    card.player_text = None if from_the_page else text

    reveal = ShelfReveal(
        session_id=session.id,
        shelf_card_id=card.id,
        title=snapshot.get("title") or "Untitled",
        player_text=text,
        targets=list(payload.targets),
        revealed_by=user_id,
    )

    # Saved before anything outside the database hears of it: a post with no
    # reveal behind it could never be taken back (#1660).
    db.add(reveal)
    await db.commit()
    await db.refresh(reveal)
    try:
        for target in payload.targets:
            if target in _REVEAL_DISPATCH:
                await _REVEAL_DISPATCH[target](db, session, reveal)
    except Exception as exc:
        # Taken back rather than deleted: if the event did get through, the bot
        # reports its post against this reveal and is told to delete it.
        logger.warning("A reveal could not be sent to Discord", exc_info=True)
        reveal.revoked_at = datetime.now(timezone.utc)
        await db.commit()
        raise RevealNotSent() from exc
    if REVEAL_TARGET_PLAYERS in payload.targets:
        await _reveal_in_foundry(db, session, reveal, user_id)
    return reveal


async def _reveal_in_foundry(
    db: AsyncSession, session: Session, reveal: ShelfReveal, user_id: uuid.UUID
) -> None:
    """Also make the reveal a journal in the campaign's open Foundry world (D389).
    Best effort: the table was shown it either way, and this never fails the
    reveal. Records ``foundry`` in the targets only when a journal is on its way."""
    from app.models.shelf_reveal import REVEAL_TARGET_FOUNDRY
    from app.services import foundry_handouts, foundry_link

    try:
        queued = await foundry_handouts.send_reveal(
            db,
            foundry_link.redis_client(),
            session.campaign_id,
            reveal,
            user_id=user_id,
        )
        if queued:
            reveal.targets = [*(reveal.targets or []), REVEAL_TARGET_FOUNDRY]
            await db.commit()
            await db.refresh(reveal)
    except Exception:  # noqa: BLE001 - Foundry must not fail the reveal
        logger.warning("A reveal could not be sent to Foundry")
        await db.rollback()


async def list_reveals(
    db: AsyncSession, session_id: uuid.UUID, *, viewer: Viewer
) -> list[ShelfReveal]:
    """This session's live reveals *viewer* may know about, newest first.

    A shelf card's reveal was shown to the whole table, so every member
    sees it. A handout shown during the session (lane 8 PR 5, §3.8) sits on
    the same table with an audience of its own, and is listed only for the
    people in it and the GMs — ``handout_service.reveal_visible_to``, the
    rule the file itself is guarded by. *viewer* is required so no caller
    can list them unfiltered by accident.
    """
    from app.services.handout_service import reveal_visible_to

    rows = await db.execute(
        select(ShelfReveal)
        .options(selectinload(ShelfReveal.audience_people))
        .where(
            ShelfReveal.session_id == session_id,
            ShelfReveal.revoked_at.is_(None),
        )
        .order_by(ShelfReveal.revealed_at.desc())
    )
    return [
        r
        for r in rows.scalars().all()
        if reveal_visible_to(r, viewer)
        # Shown on the shared screen alone (#1552): not on the players' own
        # screens, so only the GMs see it listed.
        and (viewer.is_gm or set(r.targets or []) != {REVEAL_TARGET_SCREEN})
    ]


async def take_back(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    reveal: ShelfReveal,
    *,
    subject_type: str,
    subject_id: uuid.UUID,
    revoked_by: uuid.UUID | None,
) -> None:
    """Take any reveal back down: the one path for a shelf card (O10, lane 10)
    and a handout's Undo (§2.10; D157/D238, #896).

    Idempotent: an already-revoked reveal keeps its original stamp and
    neither side effect fires again. Otherwise, in this order:

    1. stamp ``revoked_at`` and tell the campaign's *other* GMs (D238; the
       one who pressed it already knows — see ``notify_reveal_taken_back``);
    2. commit, so the take-back is durable before anything outside the
       database hears of it;
    3. ask the bot to delete every post or DM the reveal made
       (:func:`_take_back_discord`).

    The callers differ only in how they *find* the reveal — a shelf card is
    checked against its session, a handout against its page's campaign — and
    in what the GMs' bell row points at (*subject_type*/*subject_id*: the
    session, or the handout's page).
    """
    if reveal.revoked_at is not None:
        return
    from app.models.campaign import Campaign
    from app.services.notification_service import notify_reveal_taken_back

    reveal.revoked_at = datetime.now(timezone.utc)
    await notify_reveal_taken_back(
        db,
        campaign_id,
        subject_type=subject_type,
        subject_id=subject_id,
        actor_id=revoked_by,
    )
    await db.commit()
    campaign = await db.get(Campaign, campaign_id)
    await _take_back_discord(db, campaign, reveal)
    await _take_back_foundry(db, campaign_id, reveal)


async def _take_back_foundry(
    db: AsyncSession, campaign_id: uuid.UUID, reveal: ShelfReveal
) -> None:
    """Hide the reveal's journal in Foundry too (D389). Best effort."""
    from app.services import foundry_handouts, foundry_link

    try:
        await foundry_handouts.take_back_reveal(
            db, foundry_link.redis_client(), campaign_id, reveal
        )
    except Exception:  # noqa: BLE001 - the take-back is already durable
        logger.warning("A taken-back reveal could not be hidden in Foundry")
        await db.rollback()


async def _take_back_discord(db: AsyncSession, campaign, reveal: ShelfReveal) -> None:
    """The bot deletes its own post — or every one of its DMs — too, when
    there were any (O10; D157, #896).

    Every place a reveal landed is collected into one list: the single
    channel post (``discord_message_id``/``discord_channel_id`` — a shelf
    card, or a handout shown to the table or a party) plus one
    :class:`ShelfRevealMessage` row per DM (a handout shown to a ``chosen``
    audience). One ``reveal_taken_back`` event carries the lot as
    ``extra.messages``.

    Additive on the durable bot-event stream, so no contract bump: the
    top-level ``channel_id`` and ``extra.message_id`` keep lane 10's
    single-post shape whenever there is a channel post, so a bot that
    predates ``messages`` still deletes that post. (Such a bot cannot delete
    DMs; the two images ship together, so that is only ever a mid-upgrade
    window.)

    A reveal shown only in Wayside Table has nothing to take back, and a
    campaign that has since lost its guild has nowhere to send the deletion —
    both silent no-ops, because the reveal is already taken back in the one
    place that matters.
    """
    from app.models.shelf_reveal import ShelfRevealMessage

    if campaign is None or not campaign.guild_id:
        return

    # The bot stores a post's ids after posting it, so they may have landed
    # since this reveal was read. A post that lands after this read is deleted
    # by :func:`delete_late_message` instead (#1618).
    await db.refresh(reveal, ["discord_channel_id", "discord_message_id"])
    post = None
    if reveal.discord_message_id and reveal.discord_channel_id:
        post = {
            "channel_id": reveal.discord_channel_id,
            "message_id": reveal.discord_message_id,
        }
    rows = await db.execute(
        select(ShelfRevealMessage)
        .where(ShelfRevealMessage.reveal_id == reveal.id)
        .order_by(ShelfRevealMessage.created_at)
    )
    messages = ([post] if post else []) + [
        {"channel_id": m.channel_id, "message_id": m.message_id} for m in rows.scalars()
    ]
    if messages:
        await _ask_bot_to_delete(campaign, reveal, messages, post)


async def _ask_bot_to_delete(
    campaign, reveal: ShelfReveal, messages: list[dict], post: dict | None
) -> None:
    """Publish one ``reveal_taken_back``; *post* is the channel post, if any."""
    from app.services.bot_pubsub import publish_bot_event_async

    extra: dict = {"messages": messages}
    if post:
        extra["message_id"] = post["message_id"]
    await publish_bot_event_async(
        {
            "event_type": "reveal_taken_back",
            "session_id": str(reveal.session_id) if reveal.session_id else "",
            "campaign_id": str(campaign.id),
            "guild_id": campaign.guild_id,
            "channel_id": post["channel_id"] if post else "",
            "extra": extra,
        }
    )


async def delete_late_message(
    db: AsyncSession,
    reveal: ShelfReveal,
    *,
    channel_id: str,
    message_id: str,
    dm: bool,
) -> None:
    """Delete a post the bot reports only after its reveal was taken back
    (#1618).

    The GM can press Undo while the bot is still posting. ``take_back`` then
    finds no message to delete, so whoever stores the message has to look.
    Call this once the message is committed: each side commits before it reads
    the other's half, so at least one of them sees both. Asking twice is
    harmless, since the bot ignores a message that is already gone.
    """
    from app.models.campaign import Campaign
    from app.models.lore_entry import LoreEntry
    from app.models.session import Session

    await db.refresh(reveal, ["revoked_at"])
    if reveal.revoked_at is None:
        return
    campaign_id = None
    if reveal.session_id:
        campaign_id = await db.scalar(
            select(Session.campaign_id).where(Session.id == reveal.session_id)
        )
    elif reveal.lore_entry_id:
        campaign_id = await db.scalar(
            select(LoreEntry.campaign_id).where(LoreEntry.id == reveal.lore_entry_id)
        )
    campaign = await db.get(Campaign, campaign_id) if campaign_id else None
    if campaign is None or not campaign.guild_id:
        return
    message = {"channel_id": channel_id, "message_id": message_id}
    await _ask_bot_to_delete(campaign, reveal, [message], None if dm else message)


async def revoke_reveal(
    db: AsyncSession,
    session: Session,
    reveal_id: uuid.UUID,
    *,
    revoked_by: uuid.UUID | None = None,
) -> ShelfReveal | None:
    """Take a reveal back down (O10). The row stays as history of it having been shown.

    Idempotent; see :func:`take_back`, which this shares with a handout's
    Undo (#896).
    """
    reveal = await db.get(ShelfReveal, reveal_id)
    if reveal is None or reveal.session_id != session.id:
        return None
    if reveal.revoked_at is None:
        await take_back(
            db,
            session.campaign_id,
            reveal,
            subject_type="session",
            subject_id=session.id,
            revoked_by=revoked_by,
        )
        await db.refresh(reveal)
    return reveal


# ── A rules card's hit points and conditions (D207, lane 11 PR 12) ─────────
#
# A creature from the rules has no page and no sheet, so the fight's damage
# and conditions are kept on its card (``shelf_cards.resources``): the shape
# a sheet's hot half has — ``{"hp": {"current", "temp"}, "conditions":
# {slug: {"value", "until"?}}}`` — changed with the ops route #7 takes. The
# card is the session's alone: another session's card of the same monster
# starts fresh.

_HP_KEYS = ("hp.max", "hit_points", "hp")


class CardResourcesError(ValueError):
    """A 422: ``detail`` and ``errors: [{path, message}]``."""

    def __init__(self, detail: str, errors: list[dict] | None = None):
        super().__init__(detail)
        self.detail = detail
        self.errors = errors or []


def _whole(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def rule_hp_max(snapshot: dict | None) -> int | None:
    """A rules card's maximum hit points, from the record's stats."""
    values = ((snapshot or {}).get("stats") or {}).get("values") or {}
    for key in _HP_KEYS:
        found = values.get(key)
        if isinstance(found, dict):
            found = found.get("max")
        if _whole(found) and found > 0:
            return int(found)
    return None


def _card_condition(conditions: dict, slug: str, kind, value, where, problems) -> None:
    if not slug or len(slug) > 60 or not all(c.isalnum() or c in "-_" for c in slug):
        problems.append({"path": f"{where}.path", "message": "names a condition"})
        return
    if kind == "reset" or (kind == "set" and value is None):
        conditions.pop(slug, None)
        return
    if kind == "set":
        if not isinstance(value, dict):
            problems.append(
                {
                    "path": f"{where}.value",
                    "message": "This must have a value, and can have an until.",
                }
            )
            return
        amount = value.get("value")
        if amount is not None and not (_whole(amount) and 0 <= amount <= 99):
            problems.append(
                {
                    "path": f"{where}.value.value",
                    "message": "This must be a number from 0 to 99.",
                }
            )
            return
        cond = {"value": int(amount) if _whole(amount) else None}
        if isinstance(value.get("until"), str) and value["until"].strip():
            cond["until"] = value["until"].strip()[:100]
        conditions[slug] = cond
        return
    if kind == "add" and _whole(value):
        current = conditions.get(slug) or {}
        now = current.get("value") if _whole(current.get("value")) else 0
        new = min(99, int(now + value))
        if new <= 0:
            conditions.pop(slug, None)
        else:
            conditions[slug] = {**current, "value": new}
        return
    problems.append(
        {"path": f"{where}.op", "message": "This must be set, add or reset."}
    )


async def apply_card_resources(
    db: AsyncSession, session: Session, card_id: uuid.UUID, ops: list[dict]
) -> dict | None:
    """Route #19: change a rules card's hit points and conditions. ``None``
    if the card isn't on this shelf (404); :class:`CardResourcesError` for
    any other card, or an op that doesn't fit (422, nothing changed)."""
    import copy

    card = await _card_on_shelf(db, session.id, card_id, lock=True)
    if card is None:
        return None
    if card.card_kind != SHELF_CARD_KIND_RULE:
        raise CardResourcesError(
            "Only a card from the rules keeps its own hit points; a page's "
            "are on its sheet."
        )
    res = copy.deepcopy(card.resources or {})
    hp_max = rule_hp_max(card.snapshot)
    problems: list[dict] = []
    for i, op in enumerate(ops):
        where = f"ops[{i}]"
        path = str(op.get("path") or "")
        kind = op.get("op")
        value = op.get("value")
        if op.get("row") is not None or op.get("column") is not None:
            problems.append({"path": f"{where}.row", "message": "A card has no rows."})
            continue
        if path.startswith("conditions."):
            conditions = dict(res.get("conditions") or {})
            _card_condition(
                conditions, path[len("conditions.") :], kind, value, where, problems
            )
            if conditions:
                res["conditions"] = conditions
            else:
                res.pop("conditions", None)
            continue
        if path != "hp":
            problems.append(
                {"path": f"{where}.path", "message": "This must be hp or a condition."}
            )
            continue
        if kind == "reset":
            res.pop("hp", None)
            continue
        if kind not in ("set", "add") or not _whole(value):
            problems.append(
                {"path": f"{where}.value", "message": "This must be a whole number."}
            )
            continue
        hp = dict(res.get("hp") or {})
        if (op.get("part") or "current") == "temp":
            now = hp.get("temp") or 0
            hp["temp"] = max(0, int(value if kind == "set" else now + value))
        else:
            if hp_max is None:
                problems.append(
                    {"path": f"{where}.path", "message": "This card has no hit points."}
                )
                continue
            now = hp.get("current")
            now = hp_max if now is None else now
            hp["current"] = min(
                hp_max, max(0, int(value if kind == "set" else now + value))
            )
        res["hp"] = hp
    if problems:
        raise CardResourcesError("Some of that doesn't fit the card.", problems)
    card.resources = res or None
    await db.commit()
    return {"resources": card.resources, "hp_max": hp_max}


# ── Promote a card to a wiki entry (#247) ────────────────────────────────────
#
# End-of-session sweep: turn a shelf card's live-play scratch content into a
# clean, AI-drafted wiki entry. The draft rail is entirely per-entry, so a
# brand-new subject gets an entry created immediately from the card's content (a
# stub) which the promote draft then cleans; an existing subject is drafted into
# in place (merging the card's material). No nullable-FK, no new review UI.

# Maps a GM Workbench generation tool_id → a LoreType value string. The task
# brief said loot_parcel→"item" and else→"other", but the real LoreType enum
# (app/models/lore_entry.py) has neither: "artifact" is the item-like category
# and "concept" is the catch-all, so those are the faithful mappings here.
_TOOL_ID_TO_LORE_TYPE = {
    "instant_npc": "npc",
    "npc_voice": "npc",
    "loot_parcel": "artifact",
}


def _bullet(x) -> str:
    """Port of generationPreview.js `bullet`: a bulleted line for a list item."""
    if isinstance(x, str):
        return f"• {x}"
    if isinstance(x, dict):
        return f"• {x.get('text') or x.get('title') or x.get('name') or ''}"
    return "• "


def _format_prep(o: dict) -> str:
    """Port of generationPreview.js `formatPrep` (session prep sheet shape)."""
    parts: list[str] = []
    if o.get("strong_start"):
        parts.append(str(o["strong_start"]))
    if o.get("scenes"):
        parts.append(
            "Scenes:\n" + "\n".join(f"{i + 1}. {s}" for i, s in enumerate(o["scenes"]))
        )
    if o.get("secrets_and_clues"):
        parts.append(
            "Secrets & clues:\n" + "\n".join(f"• {s}" for s in o["secrets_and_clues"])
        )
    if o.get("npcs"):
        parts.append(
            "NPCs:\n"
            + "\n".join(
                f"• {n.get('name', '')}" + (f": {n['note']}" if n.get("note") else "")
                for n in o["npcs"]
                if isinstance(n, dict)
            )
        )
    if o.get("loose_ends"):
        parts.append("Loose ends:\n" + "\n".join(f"• {s}" for s in o["loose_ends"]))
    return "\n\n".join(parts)


def _generation_preview_text(output) -> str:
    """Reduce a generation `output` to readable prose.

    A Python port of ``generationPreviewText`` in
    ``webapp/frontend/src/components/generationPreview.js`` — keep the known
    shapes in sync when a tool's output changes.
    """
    o = output if isinstance(output, dict) else {}

    # description / read-aloud
    if o.get("one_liner") or o.get("paragraph"):
        return "\n\n".join(x for x in [o.get("one_liner"), o.get("paragraph")] if x)

    # rumor mill — list of rumors, each with a truth tag
    if isinstance(o.get("rumors"), list):
        return "\n".join(
            f"• {r.get('text', '')}" + (f" ({r['truth']})" if r.get("truth") else "")
            for r in o["rumors"]
            if isinstance(r, dict)
        )

    # random table — roll → result rows
    if isinstance(o.get("entries"), list):
        return "\n".join(
            f"{e.get('roll')}. {e.get('text', '')}"
            for e in o["entries"]
            if isinstance(e, dict)
        )

    # loot parcel — optional flavor line, then items
    if isinstance(o.get("items"), list):
        lines = []
        for it in o["items"]:
            if not isinstance(it, dict):
                continue
            qty = f" ×{it['qty']}" if it.get("qty") else ""
            value = ""
            if it.get("est_value"):
                value = f" — {it['est_value']} {it.get('currency', '')}".rstrip()
            lines.append(f"• {it.get('name', '')}{qty}{value}")
        flavor = [o["flavor"]] if o.get("flavor") else []
        return "\n".join(flavor + lines)

    # NPC voice cues — list of strings
    if isinstance(o.get("cues"), list):
        return "\n".join(f"• {c}" for c in o["cues"])

    # session prep sheet
    if (
        o.get("strong_start")
        or o.get("scenes")
        or o.get("secrets_and_clues")
        or o.get("npcs")
        or o.get("loose_ends")
    ):
        return _format_prep(o)

    # instant NPC — a single NPC object
    if o.get("name") and (
        o.get("occupation")
        or o.get("want")
        or o.get("secret")
        or o.get("voice_cue")
        or o.get("pronouns")
    ):
        return "\n".join(
            x
            for x in [
                o.get("pronouns"),
                f"Occupation: {o['occupation']}" if o.get("occupation") else None,
                f"Wants: {o['want']}" if o.get("want") else None,
                f"Secret: {o['secret']}" if o.get("secret") else None,
                f"Looks: {o['look']}" if o.get("look") else None,
                f"Voice: {o['voice_cue']}" if o.get("voice_cue") else None,
            ]
            if x
        )

    # read-aloud flavor-only
    if o.get("flavor"):
        return str(o["flavor"])

    # generic fallback: the first list-shaped field, then any string fields
    for v in o.values():
        if isinstance(v, list) and v:
            lines = [_bullet(x) for x in v]
            return "\n".join(line for line in lines if line != "• ")
    return "\n\n".join(str(v) for v in o.values() if isinstance(v, str) and v.strip())


def _promote_text(card: ShelfCard) -> str:
    """Readable text drawn from a card, used as the wiki entry's seed content.

    Generation cards reduce their frozen ``output`` snapshot to prose (with the
    snapshot title as a heading). Lore/note cards use the snapshot summary/title
    (notes fall back to their own tonight-notes when the snapshot is thin).
    """
    snapshot = card.snapshot or {}
    title = (snapshot.get("title") or "").strip()

    if card.card_kind == SHELF_CARD_KIND_GENERATION:
        body = _generation_preview_text(snapshot.get("output"))
        heading = f"# {title}" if title else ""
        return f"{heading}\n\n{body}".strip() if body else heading

    # lore / note
    parts: list[str] = []
    if title:
        parts.append(f"# {title}")
    summary = wiki_links.plain_text(snapshot.get("summary")).strip()
    if summary:
        parts.append(summary)
    elif card.card_kind == SHELF_CARD_KIND_NOTE and (card.tonight_notes or "").strip():
        parts.append(card.tonight_notes.strip())
    return "\n\n".join(parts).strip()


def _infer_entry_type(card: ShelfCard) -> str:
    """Infer a LoreType value string for the entry a card should promote into."""
    snapshot = card.snapshot or {}
    if card.card_kind == SHELF_CARD_KIND_GENERATION:
        return _TOOL_ID_TO_LORE_TYPE.get(snapshot.get("tool_id") or "", "concept")
    if card.card_kind == SHELF_CARD_KIND_LORE:
        return snapshot.get("entry_type") or "concept"
    return "concept"  # note


class PromoteBlocked(ValueError):
    """A promote that cannot go ahead (422), and the entry it is about.

    ``entry_id`` is the wiki entry whose open draft is in the way, so the
    sweep's row can offer to open it rather than only saying no. It is None
    when there is no entry to point at (a wiki card whose entry has gone).
    """

    def __init__(self, message: str, entry_id: uuid.UUID | None = None):
        super().__init__(message)
        self.entry_id = entry_id


async def promote_card(
    db: AsyncSession, session: Session, card_id: uuid.UUID, user_id: uuid.UUID
) -> dict | None:
    """Promote a shelf card to a wiki entry via an AI-cleaned draft (#247).

    Returns ``{"entry_id", "draft_id"}`` on success, or ``None`` if the card is
    not on this session's shelf (the router turns that into a 404). Raises
    ``PromoteBlocked`` (a ``ValueError``, 422) when the target entry already
    has an open draft, carrying that entry's id, or when a wiki card's entry
    has gone, carrying none.

    Decision:
      * lore card → draft into its own entry (pure clean-up, no new material);
      * generation/note card whose inferred (type, title) matches an existing
        approved entry → draft into that entry, merging the card's derived text;
      * otherwise → create a stub entry from the card's derived text and draft a
        clean-up pass on it.
    """
    # Local imports: draft_service/lore_service don't import shelf_service, so a
    # top-level import wouldn't cycle — but keep them local to stay robust to
    # future import-order changes (draft_service pulls in the reminder task).
    from app.services import draft_service, lore_service

    card = await _card_on_shelf(db, session.id, card_id)
    if card is None:
        return None

    # Tonight's notes are the GM's live-play observations — the "what happened"
    # that turns improv into canon. Fold them into whatever gets drafted (#247).
    notes = (card.tonight_notes or "").strip()
    session_notes = f"Notes from tonight's session:\n{notes}" if notes else ""

    if card.card_kind == SHELF_CARD_KIND_LORE and card.lore_entry_id:
        target = await db.get(LoreEntry, card.lore_entry_id)
        if target is None:
            raise PromoteBlocked("This wiki card's entry no longer exists.")
        if target.deleted_at is not None:
            raise PromoteBlocked(IN_THE_TRASH)
        # The entry is already canon; the new material to merge is tonight's notes.
        source_text = session_notes
    else:
        entry_type = LoreType(_infer_entry_type(card))
        title = (card.snapshot or {}).get("title") or ""
        derived = _promote_text(card)
        approved = await lore_service.list_lore_entries(db, session.campaign_id)
        match = lore_service._find_existing_lore_match(approved, entry_type, title)
        if match is not None:
            target = match
            source_text = "\n\n".join(p for p in (derived, session_notes) if p)
        else:
            # The stub carries both the card content and tonight's notes so
            # nothing is lost if the clean-up draft is later discarded.
            stub_body = "\n\n".join(p for p in (derived, session_notes) if p)
            # D166: a page saved from a GM's tool starts at GMs only; the GM
            # widens it when it's ready. Its text is the card's, escaped, so
            # nothing in a card can open a block.
            from app.models.audience import AUDIENCE_GM
            from app.services.audience_service import Audience

            target = await lore_service.create_lore_entry(
                db,
                session.campaign_id,
                user_id,
                entry_type,
                title or "Untitled entry",
                wiki_text.escape_markers(stub_body) or "(promoted from the shelf)",
                session.id,
                audience=Audience(AUDIENCE_GM),
            )
            source_text = ""

    if await draft_service.get_draft_for_entry(db, target.id) is not None:
        raise PromoteBlocked(
            "This wiki entry already has an open draft. Resolve it before promoting.",
            entry_id=target.id,
        )

    draft = await draft_service.start_promote_draft(
        db, target, source_text=source_text, requested_by=user_id
    )
    return {"entry_id": target.id, "draft_id": draft.id}
