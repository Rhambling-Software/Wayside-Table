"""Business logic for the Session Reference Shelf (#239, carry-forward #254).

A shelf is the set of ``ShelfCard`` rows for a session. Adding a card captures a
self-sufficient snapshot from the referenced GenerationResult or LoreEntry.

Carry-forward (#254): a ``ShelfPin`` is a campaign-level interval over the
session timeline (ordered by scheduled date). Reading a session's shelf lazily
*materializes* every active pin that covers it — one card per pin, deduped
against manual cards. Lore cards render **live** from the current entry;
generated cards stay frozen to their snapshot. Unpinning ends the interval at
the current session and drops the now-orphaned future cards, sweeping any wiki
notes on them into the entry's GM notes.
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.generation_result import GenerationResult
from app.models.lore_entry import LoreEntry
from app.models.session import Session, SessionStatus
from app.models.shelf_card import (
    SHELF_CARD_KIND_GENERATION,
    SHELF_CARD_KIND_LORE,
    ShelfCard,
)
from app.models.shelf_pin import ShelfPin
from app.schemas.shelf import ShelfCardCreate, ShelfCardUpdate

_SUMMARY_MAX = 500


async def list_cards(db: AsyncSession, session_id: uuid.UUID) -> list[ShelfCard]:
    """Return a session's shelf cards, oldest first."""
    result = await db.execute(
        select(ShelfCard)
        .where(ShelfCard.session_id == session_id)
        .order_by(ShelfCard.created_at)
    )
    return list(result.scalars().all())


def _generation_snapshot(gen: GenerationResult) -> dict:
    output = gen.output if isinstance(gen.output, dict) else {}
    title = (
        output.get("title")
        or output.get("name")
        or gen.tool_id.replace("_", " ").title()
    )
    return {
        "kind": "generation",
        "tool_id": gen.tool_id,
        "title": title,
        "output": gen.output,
    }


def _lore_snapshot(entry: LoreEntry) -> dict:
    entry_type = (
        entry.entry_type.value
        if hasattr(entry.entry_type, "value")
        else str(entry.entry_type)
    )
    summary = (entry.summary or entry.body or "").strip()
    return {
        "kind": "lore",
        "entry_type": entry_type,
        "title": entry.title,
        "summary": summary[:_SUMMARY_MAX],
    }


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


async def _campaign_sessions(db: AsyncSession, campaign_id: uuid.UUID) -> list[Session]:
    result = await db.execute(select(Session).where(Session.campaign_id == campaign_id))
    return list(result.scalars().all())


def _session_label(session: Session | None) -> str:
    if session is None:
        return "a later session"
    if session.title:
        return session.title
    if session.confirmed_time is not None:
        return session.confirmed_time.date().isoformat()
    return "a later session"


# ── Response views (live lore + carry-forward state) ─────────────────────────


def _view(card: ShelfCard, pin: ShelfPin | None, entry: LoreEntry | None) -> dict:
    """Build the API view for a card: live lore snapshot + carry-forward flags."""
    if card.card_kind == SHELF_CARD_KIND_LORE and entry is not None:
        snapshot = _lore_snapshot(entry)
    else:
        snapshot = card.snapshot
    return {
        "id": card.id,
        "session_id": card.session_id,
        "card_kind": card.card_kind,
        "generation_result_id": card.generation_result_id,
        "lore_entry_id": card.lore_entry_id,
        "snapshot": snapshot,
        "position": card.position,
        "tonight_notes": card.tonight_notes,
        "scene": card.scene,
        "pinned": pin is not None and pin.end_session_id is None,
        "pin_origin_session_id": pin.start_session_id if pin is not None else None,
        "created_at": card.created_at,
        "updated_at": card.updated_at,
    }


async def card_view(db: AsyncSession, card: ShelfCard) -> dict:
    """Build the view for a single card (used by add/update/pin/unpin)."""
    pin = await db.get(ShelfPin, card.pin_id) if card.pin_id else None
    entry = None
    if card.card_kind == SHELF_CARD_KIND_LORE and card.lore_entry_id:
        entry = await db.get(LoreEntry, card.lore_entry_id)
    return _view(card, pin, entry)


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
        rows = await db.execute(select(LoreEntry).where(LoreEntry.id.in_(lore_ids)))
        entries = {e.id: e for e in rows.scalars()}

    return [_view(c, pins.get(c.pin_id), entries.get(c.lore_entry_id)) for c in cards]


# ── Carry-forward materialization ────────────────────────────────────────────


async def reconcile_pins(db: AsyncSession, session: Session) -> None:
    """Ensure every active pin covering *session* has a card on its shelf.

    Idempotent. Canceled sessions receive nothing (they are skipped, not a
    boundary). A pin covers the session when its interval — by scheduled-date
    order — contains it. New cards dedupe against existing manual cards by
    source, adopting them into the pin instead of inserting a duplicate.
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

    cards = await list_cards(db, session.id)
    have_pin = {c.pin_id for c in cards if c.pin_id}
    by_lore = {c.lore_entry_id: c for c in cards if c.lore_entry_id}
    by_gen = {c.generation_result_id: c for c in cards if c.generation_result_id}

    changed = False
    for pin in pins:
        start_key = smap.get(pin.start_session_id)
        if start_key is None:
            continue
        end_key = smap.get(pin.end_session_id) if pin.end_session_id else None
        covered = start_key <= key_here and (end_key is None or key_here <= end_key)
        if not covered or pin.id in have_pin:
            continue

        # Dedupe against a manual card for the same source, else insert.
        if pin.lore_entry_id and pin.lore_entry_id in by_lore:
            card = by_lore[pin.lore_entry_id]
            if card.pin_id is None:
                card.pin_id = pin.id
                changed = True
            continue
        if pin.generation_result_id and pin.generation_result_id in by_gen:
            card = by_gen[pin.generation_result_id]
            if card.pin_id is None:
                card.pin_id = pin.id
                changed = True
            continue

        new_card = ShelfCard(
            session_id=session.id,
            card_kind=pin.card_kind,
            generation_result_id=pin.generation_result_id,
            lore_entry_id=pin.lore_entry_id,
            snapshot=pin.snapshot,
            position={},
            pin_id=pin.id,
            created_by=pin.created_by,
        )
        db.add(new_card)
        have_pin.add(pin.id)
        if pin.lore_entry_id:
            by_lore[pin.lore_entry_id] = new_card
        if pin.generation_result_id:
            by_gen[pin.generation_result_id] = new_card
        changed = True

    if changed:
        await db.commit()


# ── Add / update / delete ────────────────────────────────────────────────────


async def add_card(
    db: AsyncSession, session: Session, payload: ShelfCardCreate, user_id: uuid.UUID
) -> ShelfCard:
    """Add a card to *session*'s shelf, capturing a self-sufficient snapshot.

    Raises ``ValueError`` if the referenced source is missing or belongs to a
    different campaign than the session. Adding a wiki entry already on this
    session's shelf is idempotent — the existing card is returned (one wiki
    card per session).
    """
    if payload.card_kind == SHELF_CARD_KIND_GENERATION:
        gen = await db.get(GenerationResult, payload.generation_result_id)
        if gen is None or gen.campaign_id != session.campaign_id:
            raise ValueError("Generation result not found for this campaign.")
        snapshot = _generation_snapshot(gen)
    elif payload.card_kind == SHELF_CARD_KIND_LORE:
        entry = await db.get(LoreEntry, payload.lore_entry_id)
        if entry is None or entry.campaign_id != session.campaign_id:
            raise ValueError("Lore entry not found for this campaign.")
        existing = await db.scalar(
            select(ShelfCard).where(
                ShelfCard.session_id == session.id,
                ShelfCard.lore_entry_id == payload.lore_entry_id,
            )
        )
        if existing is not None:
            return existing
        snapshot = _lore_snapshot(entry)
    else:  # note
        snapshot = {"kind": "note"}

    card = ShelfCard(
        session_id=session.id,
        card_kind=payload.card_kind,
        generation_result_id=payload.generation_result_id,
        lore_entry_id=payload.lore_entry_id,
        snapshot=snapshot,
        position=payload.position or {},
        created_by=user_id,
    )
    db.add(card)
    await db.commit()
    await db.refresh(card)
    return card


async def update_card(
    db: AsyncSession,
    session_id: uuid.UUID,
    card_id: uuid.UUID,
    payload: ShelfCardUpdate,
) -> ShelfCard | None:
    """Patch a card's position / tonight-notes / scene. None if not on this shelf."""
    card = await db.get(ShelfCard, card_id)
    if card is None or card.session_id != session_id:
        return None
    if payload.position is not None:
        card.position = payload.position
    if payload.tonight_notes is not None:
        card.tonight_notes = payload.tonight_notes
    if payload.scene is not None:
        card.scene = payload.scene
    await db.commit()
    await db.refresh(card)
    return card


async def delete_card(
    db: AsyncSession, session_id: uuid.UUID, card_id: uuid.UUID
) -> bool:
    """Remove a card from the shelf. False if it is not on this session's shelf."""
    card = await db.get(ShelfCard, card_id)
    if card is None or card.session_id != session_id:
        return False
    await db.delete(card)
    await db.commit()
    return True


# ── Pin / unpin ──────────────────────────────────────────────────────────────


async def pin_card(
    db: AsyncSession, session: Session, card_id: uuid.UUID, user_id: uuid.UUID
) -> ShelfCard | None:
    """Pin a card from *session* forward. None if the card is not on this shelf."""
    card = await db.get(ShelfCard, card_id)
    if card is None or card.session_id != session.id:
        return None
    if card.pin_id:
        existing = await db.get(ShelfPin, card.pin_id)
        if existing is not None and existing.end_session_id is None:
            return card  # already actively carried forward

    pin = ShelfPin(
        campaign_id=session.campaign_id,
        card_kind=card.card_kind,
        generation_result_id=card.generation_result_id,
        lore_entry_id=card.lore_entry_id,
        snapshot=card.snapshot,
        start_session_id=session.id,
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

    Sessions after this one lose the card; any wiki notes on those dropped cards
    are swept into the entry's GM notes. None if not on this shelf.
    """
    card = await db.get(ShelfCard, card_id)
    if card is None or card.session_id != session.id:
        return None
    if not card.pin_id:
        return card
    pin = await db.get(ShelfPin, card.pin_id)
    if pin is None:
        card.pin_id = None
        await db.commit()
        await db.refresh(card)
        return card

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

    notes_by_entry: dict[uuid.UUID, list[tuple[uuid.UUID, str]]] = {}
    for fc in pin_cards:
        fkey = smap.get(fc.session_id)
        if fkey is None or key_here is None or fkey <= key_here:
            continue  # keep cards at/before the boundary
        if (
            fc.card_kind == SHELF_CARD_KIND_LORE
            and fc.lore_entry_id
            and (fc.tonight_notes or "").strip()
        ):
            notes_by_entry.setdefault(fc.lore_entry_id, []).append(
                (fc.session_id, fc.tonight_notes)
            )
        await db.delete(fc)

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
        entry.gm_notes = (
            f"{entry.gm_notes}\n\n{appended}"
            if (entry.gm_notes or "").strip()
            else appended
        )

    await db.commit()
    await db.refresh(card)
    return card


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
    stamp = datetime.now(timezone.utc)
    for card in cards:
        if (
            card.card_kind != SHELF_CARD_KIND_LORE
            or not card.lore_entry_id
            or not (card.tonight_notes or "").strip()
            or card.notes_harvested_at is not None
        ):
            continue
        entry = entries.get(card.lore_entry_id)
        if entry is None:
            entry = await db.get(LoreEntry, card.lore_entry_id)
            entries[card.lore_entry_id] = entry
        if entry is None:
            continue
        block = f"[Shelf notes — {label}]\n{card.tonight_notes.strip()}"
        entry.gm_notes = (
            f"{entry.gm_notes}\n\n{block}" if (entry.gm_notes or "").strip() else block
        )
        card.notes_harvested_at = stamp


async def prune_shelf_on_cancel(db: AsyncSession, session: Session) -> None:
    """Drop carried-forward cards with no notes when a session is cancelled.

    Session-specific work is kept: a manually-added card, any card with notes,
    and a card that *originated* here (pinned from this session). Anything that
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
        if pin is not None and pin.start_session_id == session.id:
            continue  # originated here: keep
        await db.delete(card)


async def copy_cards_from(
    db: AsyncSession,
    target_session: Session,
    source_session_id: uuid.UUID,
    user_id: uuid.UUID,
) -> list[dict]:
    """Copy a source session's cards onto *target_session* as one-off cards.

    Same-campaign only. Respects the one-wiki-card-per-session rule and skips a
    generation already present. Copies carry their notes but not their pin (a
    copy is a fresh card — pin it again to carry it forward). Commits and returns
    the target's enriched shelf.

    Raises ``ValueError`` if the source is missing, in another campaign, or the
    target itself.
    """
    source = await db.get(Session, source_session_id)
    if source is None or source.campaign_id != target_session.campaign_id:
        raise ValueError("Source session not found for this campaign.")
    if source.id == target_session.id:
        raise ValueError("Cannot copy a session's shelf onto itself.")

    source_cards = await list_cards(db, source_session_id)
    existing = await list_cards(db, target_session.id)
    have_lore = {c.lore_entry_id for c in existing if c.lore_entry_id}
    have_gen = {c.generation_result_id for c in existing if c.generation_result_id}

    for sc in source_cards:
        if sc.lore_entry_id and sc.lore_entry_id in have_lore:
            continue
        if sc.generation_result_id and sc.generation_result_id in have_gen:
            continue
        db.add(
            ShelfCard(
                session_id=target_session.id,
                card_kind=sc.card_kind,
                generation_result_id=sc.generation_result_id,
                lore_entry_id=sc.lore_entry_id,
                snapshot=sc.snapshot,
                position=sc.position or {},
                tonight_notes=sc.tonight_notes,
                scene=sc.scene,
                created_by=user_id,
            )
        )
        if sc.lore_entry_id:
            have_lore.add(sc.lore_entry_id)
        if sc.generation_result_id:
            have_gen.add(sc.generation_result_id)

    await db.commit()
    return await list_shelf(db, target_session)
