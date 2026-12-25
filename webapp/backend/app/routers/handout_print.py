"""Printing a handout (#1554, v5.4.0, D396).

What the players were shown, for paper: each reveal's frozen title and player
text, and its kind. Nothing else of the card or the page, so a GM-only field
can't reach a printed sheet through a stylesheet. GM-only, like the shelf.
Contract: docs/design/printing-handouts.md.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_session_for_gm
from app.database import get_db
from app.models.campaign import Campaign
from app.models.session import Session
from app.models.shelf_card import ShelfCard
from app.models.shelf_reveal import REVEAL_KIND_HANDOUT, ShelfReveal
from app.services import shelf_service

router = APIRouter()

NOTHING_ON_CARD = "There's nothing for the players to see on this card yet."
NOTHING_TO_PRINT = "Wayside Table can't find anything shown in this session to print."


class PrintedHandout(BaseModel):
    id: uuid.UUID
    kind: str
    title: str
    player_text: str


class PrintOut(BaseModel):
    campaign_name: str
    session_number: int | None
    session_title: str | None
    handouts: list[PrintedHandout]


@router.get("/sessions/{session_id}/handouts/print", response_model=PrintOut)
async def print_handouts(
    reveal: list[uuid.UUID] = Query(default_factory=list),
    card: uuid.UUID | None = None,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> PrintOut:
    campaign = await db.get(Campaign, session.campaign_id)
    if card is not None:
        row = await db.scalar(
            select(ShelfCard).where(
                ShelfCard.id == card,
                ShelfCard.session_id == session.id,
                ShelfCard.removed_at.is_(None),
            )
        )
        if row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Wayside Table can't find that card on this session's shelf.",
            )
        text = shelf_service.written_player_text(row)
        if not text:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail=NOTHING_ON_CARD
            )
        snapshot = await shelf_service.snapshot_now(db, row)
        title = str(snapshot.get("title") or "Untitled")
        handouts = [
            PrintedHandout(
                id=row.id, kind=REVEAL_KIND_HANDOUT, title=title, player_text=text
            )
        ]
    else:
        query = (
            select(ShelfReveal)
            .where(
                ShelfReveal.session_id == session.id, ShelfReveal.revoked_at.is_(None)
            )
            .order_by(ShelfReveal.revealed_at)
        )
        if reveal:
            query = query.where(ShelfReveal.id.in_(reveal))
        rows = (await db.scalars(query)).all()
        handouts = [
            PrintedHandout(
                id=r.id, kind=r.kind, title=r.title, player_text=r.player_text
            )
            for r in rows
        ]
    if not handouts:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=NOTHING_TO_PRINT
        )
    return PrintOut(
        campaign_name=campaign.name if campaign else "",
        session_number=session.number,
        session_title=session.title,
        handouts=handouts,
    )
