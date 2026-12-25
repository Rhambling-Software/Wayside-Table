"""The shared screen (#1552): a TV or tablet the table reads, paired by a code.

``docs/design/shared-screen.md`` is the contract. The screen's own routes have
no user (``X-Screen-Token``); the GM's routes are ``get_session_for_gm``. Errors
are ``{"detail": "..."}``. Tokens and codes are never logged.
"""

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user, get_screen, get_session_for_gm
from app.database import get_db
from app.limiter import get_user_rate_limit_key, limiter
from app.models.session import Session
from app.models.table_screen import TableScreen
from app.models.user import User
from app.services import safety_service, turns_service
from app.services import table_screen_service as svc

router = APIRouter(tags=["screens"])


class ScreenCreated(BaseModel):
    screen_id: uuid.UUID
    token: str
    code: str
    code_expires_at: datetime


class PairIn(BaseModel):
    code: str = Field(min_length=1, max_length=32)


class ScreenOut(BaseModel):
    id: uuid.UUID
    number: int | None
    paired_at: datetime | None
    last_seen_at: datetime | None


class ScreensOut(BaseModel):
    screens: list[ScreenOut]
    # Whether the table's lines and veils are up on the screens now (#1555).
    lines_shown: bool = False


def _out(screen: TableScreen) -> ScreenOut:
    return ScreenOut(
        id=screen.id,
        number=screen.number,
        paired_at=screen.paired_at,
        last_seen_at=screen.last_seen_at,
    )


@router.post("/screens", response_model=ScreenCreated, status_code=201)
# Per address: 10 a minute, and 30 an hour, so one client stays far below the
# whole-server backstop in table_screen_service (#1552 security review).
@limiter.limit("10/minute;30/hour")
async def create_screen(
    request: Request,
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """A new screen and its first pairing code. No sign-in."""
    try:
        screen, token = await svc.create_screen(db)
    except svc.ScreenError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)
    return ScreenCreated(
        screen_id=screen.id,
        token=token,
        code=screen.code,
        code_expires_at=screen.code_expires_at,
    )


@router.get("/screens/me")
async def screen_me(
    screen: TableScreen = Depends(get_screen),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """What this screen shows now: its code before pairing, then only the newest
    reveal made to it. Nothing GM-only, no member names."""
    now = datetime.now(timezone.utc)
    await svc.touch(db, screen, now)
    if screen.session_id is None:
        await svc.live_code(db, screen, now)
        return {
            "paired": False,
            "code": screen.code,
            "code_expires_at": screen.code_expires_at,
        }
    found = await svc.session_and_campaign(db, screen)
    if found is None:
        raise HTTPException(status_code=401, detail=svc.SCREEN_GONE)
    session, campaign = found
    reveal = await svc.showing(db, session.id)
    turns = turns_service.screen_view(await turns_service.get_fight(db, session.id))
    lines = None
    paused = svc.paused(session, reveal)
    if session.screen_lines_shown_at is not None:
        # Only what a player already reads on Table rules & safety (D401).
        entries = await safety_service.list_entries(db, campaign.id)
        lines = {
            "lines": [e.text for e in entries if e.kind == "line"],
            "veils": [e.text for e in entries if e.kind == "veil"],
        }
    return {
        "paired": True,
        "campaign_name": campaign.name,
        "session_title": session.title,
        "showing": None
        if reveal is None
        else {
            "id": reveal.id,
            "kind": reveal.kind,
            "title": reveal.title,
            "player_text": reveal.player_text,
            "revealed_at": reveal.revealed_at,
        },
        "turns": turns,
        "lines": lines,
        "paused": paused,
    }


@router.post(
    "/sessions/{session_id}/screens", response_model=ScreenOut, status_code=201
)
@limiter.limit("10/minute", key_func=get_user_rate_limit_key)
async def pair_screen(
    request: Request,
    body: PairIn,
    session: Session = Depends(get_session_for_gm),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    try:
        screen = await svc.pair(db, session, body.code, user.id)
    except svc.ScreenError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)
    return _out(screen)


@router.get("/sessions/{session_id}/screens", response_model=ScreensOut)
async def list_screens(
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    return ScreensOut(
        screens=[_out(s) for s in await svc.list_screens(db, session.id)],
        lines_shown=session.screen_lines_shown_at is not None,
    )


@router.post("/sessions/{session_id}/screens/lines")
async def show_lines(
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Put the table's lines and veils on the shared screen (#1555, D401)."""
    if not await svc.has_paired_screen(db, session.id):
        raise HTTPException(status_code=409, detail=svc.NO_SCREEN)
    session.screen_lines_shown_at = datetime.now(timezone.utc)
    await db.flush()
    return {"lines_shown": True}


@router.delete("/sessions/{session_id}/screens/lines", status_code=204)
async def take_lines_down(
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    session.screen_lines_shown_at = None
    await db.flush()
    return Response(status_code=204)


@router.post("/sessions/{session_id}/break")
async def start_break(
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """The table is on a break (#1555): the shared screen says so. It ends when
    the GM ends it, or when recording starts again."""
    if session.status not in svc.ON:
        raise HTTPException(status_code=409, detail=svc.NOT_ON)
    session.break_started_at = datetime.now(timezone.utc)
    await db.flush()
    return {"break_started_at": session.break_started_at}


@router.delete("/sessions/{session_id}/break", status_code=204)
async def end_break(
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    session.break_started_at = None
    await db.flush()
    return Response(status_code=204)


@router.delete("/sessions/{session_id}/screens/{screen_id}", status_code=204)
async def unpair_screen(
    screen_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    if not await svc.unpair(db, session.id, screen_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that screen.",
        )
    # With no screen left, the lines come down: a screen paired later must not
    # open on them (#1555, D401: only when the GM puts them up).
    if not await svc.has_paired_screen(db, session.id):
        session.screen_lines_shown_at = None
        await db.flush()
    return Response(status_code=204)
