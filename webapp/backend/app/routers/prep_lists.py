"""Prep's tools that need no AI (#1858): an NPC, a voice, random tables. GM only."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_gm
from app.database import get_db
from app.models.user import User
from app.routers.campaign_common import _run_session_or_404
from app.schemas.prep import GenerationResultResponse
from app.services import prep_lists_service as lists
from app.services.generation_service import load_campaign

router = APIRouter()


class VoiceIn(BaseModel):
    entry_id: uuid.UUID


class ChangeIn(BaseModel):
    field: str = Field(max_length=20)


class TableIn(BaseModel):
    name: str = Field(max_length=1000)
    results: list[str] = Field(max_length=1000)


class TableOut(BaseModel):
    id: str
    name: str
    results: list[str]


class TablesOut(BaseModel):
    own: list[TableOut]
    written: list[TableOut]


def _unprocessable(exc: lists.ListError) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
    )


def _not_found(what: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=f"Wayside Table can't find that {what} in this campaign.",
    )


@router.post("/{campaign_id}/prep-lists/npc", response_model=GenerationResultResponse)
async def make_listed_npc(
    campaign_id: uuid.UUID,
    session_id: uuid.UUID | None = Query(default=None),
    user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> GenerationResultResponse:
    """An NPC from the written lists, as an ``instant_npc`` run."""
    session_id = await _run_session_or_404(db, campaign_id, session_id)
    campaign = await load_campaign(db, campaign_id)
    try:
        run = await lists.make_npc(db, campaign, session_id=session_id, user_id=user.id)
    except lists.ListError as exc:
        raise _unprocessable(exc)
    return GenerationResultResponse.model_validate(run)


@router.post("/{campaign_id}/prep-lists/voice", response_model=GenerationResultResponse)
async def make_listed_voice(
    campaign_id: uuid.UUID,
    data: VoiceIn,
    session_id: uuid.UUID | None = Query(default=None),
    user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> GenerationResultResponse:
    """A voice for an NPC in the wiki, as an ``npc_voice`` run."""
    session_id = await _run_session_or_404(db, campaign_id, session_id)
    campaign = await load_campaign(db, campaign_id)
    try:
        run = await lists.make_voice(
            db, campaign, data.entry_id, session_id=session_id, user_id=user.id
        )
    except lists.ListError as exc:
        raise _unprocessable(exc)
    return GenerationResultResponse.model_validate(run)


@router.post(
    "/{campaign_id}/prep-lists/runs/{result_id}/change",
    response_model=GenerationResultResponse,
)
async def change_listed_line(
    campaign_id: uuid.UUID,
    result_id: uuid.UUID,
    data: ChangeIn,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> GenerationResultResponse:
    """Replace 1 line of an NPC or a voice and keep the rest."""
    try:
        run = await lists.change_line(db, campaign_id, result_id, data.field)
    except lists.ListError as exc:
        raise _unprocessable(exc)
    if run is None:
        raise _not_found("result")
    return GenerationResultResponse.model_validate(run)


@router.get("/{campaign_id}/prep-lists/tables", response_model=TablesOut)
async def list_random_tables(
    campaign_id: uuid.UUID,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """The GMs' own tables, and the ones that come with Wayside Table."""
    return {
        "own": [lists.table_wire(t) for t in await lists.own_tables(db, campaign_id)],
        "written": lists.written_tables(),
    }


@router.post(
    "/{campaign_id}/prep-lists/tables",
    response_model=TableOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_random_table(
    campaign_id: uuid.UUID,
    data: TableIn,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    try:
        row = await lists.create_table(db, campaign_id, data.name, data.results)
    except lists.ListError as exc:
        raise _unprocessable(exc)
    return lists.table_wire(row)


@router.put("/{campaign_id}/prep-lists/tables/{table_id}", response_model=TableOut)
async def update_random_table(
    campaign_id: uuid.UUID,
    table_id: uuid.UUID,
    data: TableIn,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    row = await lists.own_table(db, campaign_id, table_id)
    if row is None:
        raise _not_found("table")
    try:
        row = await lists.update_table(db, row, data.name, data.results)
    except lists.ListError as exc:
        raise _unprocessable(exc)
    return lists.table_wire(row)


@router.delete(
    "/{campaign_id}/prep-lists/tables/{table_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_random_table(
    campaign_id: uuid.UUID,
    table_id: uuid.UUID,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    row = await lists.own_table(db, campaign_id, table_id)
    if row is None:
        raise _not_found("table")
    await db.delete(row)
    await db.commit()


@router.post(
    "/{campaign_id}/prep-lists/tables/{table_id}/keep",
    response_model=GenerationResultResponse,
)
async def keep_random_table(
    campaign_id: uuid.UUID,
    table_id: str,
    session_id: uuid.UUID | None = Query(default=None),
    user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> GenerationResultResponse:
    """A table as a ``random_table`` run, for a sheet or a shelf to hold."""
    session_id = await _run_session_or_404(db, campaign_id, session_id)
    run = await lists.keep_table(
        db, campaign_id, table_id, session_id=session_id, user_id=user.id
    )
    if run is None:
        raise _not_found("table")
    return GenerationResultResponse.model_validate(run)
