"""Turns (#1553): the fight a session is running.
``docs/design/turns-and-lines.md`` is the contract. Any member reads it (a
player's view leaves out hidden entries, D399); only a GM changes it, and not
while Foundry runs it (D398). Errors are ``{"detail": "..."}``.
"""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import (
    get_current_user,
    get_session_for_gm,
    get_session_for_member,
)
from app.database import get_db
from app.models.campaign import CampaignMember, MemberRole
from app.models.session import Session
from app.models.user import User
from app.services import turns_service as svc

router = APIRouter(tags=["turns"])


class FightIn(BaseModel):
    entries: list[dict] = Field(max_length=svc.MAX_ENTRIES)
    round: int = Field(ge=1, le=svc.ROUND_MAX)
    current: str | None = Field(default=None, max_length=svc.ID_MAX)
    # The fight's ``updated_at`` as the page last saw it (#1640).
    expected_updated_at: datetime | None = None


def _raise(exc: svc.TurnsError):
    raise HTTPException(status_code=exc.status_code, detail=exc.detail)


@router.get("/sessions/{session_id}/turns")
async def get_turns(
    session: Session = Depends(get_session_for_member),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    role = await db.scalar(
        select(CampaignMember.role).where(
            CampaignMember.campaign_id == session.campaign_id,
            CampaignMember.user_id == user.id,
        )
    )
    fight = await svc.get_fight(db, session.id)
    if fight is None:
        return {"active": False}
    return svc.fight_out(fight, gm=role == MemberRole.gm)


@router.post("/sessions/{session_id}/turns", status_code=201)
async def start_turns(
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    try:
        fight = await svc.start(db, session)
    except svc.TurnsError as exc:
        _raise(exc)
    return svc.fight_out(fight, gm=True)


@router.put("/sessions/{session_id}/turns")
async def put_turns(
    body: FightIn,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    try:
        fight = await svc.replace(
            db,
            session,
            body.entries,
            body.round,
            body.current,
            body.expected_updated_at,
        )
    except svc.TurnsError as exc:
        _raise(exc)
    return svc.fight_out(fight, gm=True)


@router.post("/sessions/{session_id}/turns/next")
async def next_turn(
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    try:
        fight = await svc.advance(db, session)
    except svc.TurnsError as exc:
        _raise(exc)
    return svc.fight_out(fight, gm=True)


@router.delete("/sessions/{session_id}/turns", status_code=204)
async def end_turns(
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    try:
        await svc.end(db, session)
    except svc.TurnsError as exc:
        _raise(exc)
    return Response(status_code=204)


__all__ = ["router"]
