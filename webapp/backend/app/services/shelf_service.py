"""Business logic for the Session Reference Shelf (#239).

A shelf is simply the set of ``ShelfCard`` rows for a session. Adding a card
captures a self-sufficient snapshot from the referenced GenerationResult or
LoreEntry so the card renders even after the source is pruned/deleted.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.generation_result import GenerationResult
from app.models.lore_entry import LoreEntry
from app.models.session import Session
from app.models.shelf_card import (
    SHELF_CARD_KIND_GENERATION,
    SHELF_CARD_KIND_LORE,
    ShelfCard,
)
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


async def add_card(
    db: AsyncSession, session: Session, payload: ShelfCardCreate, user_id: uuid.UUID
) -> ShelfCard:
    """Add a card to *session*'s shelf, capturing a self-sufficient snapshot.

    Raises ``ValueError`` if the referenced source is missing or belongs to a
    different campaign than the session.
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
