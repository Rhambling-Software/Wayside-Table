"""A campaign's scenes (#689, D33, lane 5).

Mounted under ``/api``. Every route is the campaign GM's (``require_gm``): the
scenes file the cards on the GM's shelf, which players never see. A card is
filed through the shelf itself (``PATCH /sessions/{id}/shelf/{card}
{scene_id}``).

A name another live scene has is a 409 carrying that scene
(``SceneConflictResponse``), so a page can offer to use it.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_gm
from app.database import get_db
from app.models.scene import Scene
from app.models.session import Session
from app.models.user import User
from app.schemas.scene import (
    SceneConflictResponse,
    SceneCreate,
    SceneMapPair,
    SceneOut,
    SceneUpdate,
)
from app.services import foundry_link, foundry_push, foundry_scenes, scene_service

router = APIRouter(tags=["scenes"])

_CONFLICT = {status.HTTP_409_CONFLICT: {"model": SceneConflictResponse}}


def _conflict(exc: scene_service.SceneNameTaken) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content=SceneConflictResponse(
            detail=str(exc), scene=SceneOut(**scene_service.view(exc.scene))
        ).model_dump(mode="json"),
    )


async def _scene_or_404(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    scene_id: uuid.UUID,
    *,
    include_deleted: bool = False,
) -> Scene:
    scene = await scene_service.get_scene(
        db, campaign_id, scene_id, include_deleted=include_deleted
    )
    if scene is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that scene. Check the link and try again.",
        )
    return scene


@router.get("/campaigns/{campaign_id}/scenes", response_model=list[SceneOut])
async def list_scenes(
    campaign_id: uuid.UUID,
    session_id: uuid.UUID | None = Query(default=None),
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """The campaign's scenes in bar order. With ``session_id``, each says how
    many of that session's cards are filed in it ("3 cards tonight", or
    "empty")."""
    if session_id is not None:
        session = await db.get(Session, session_id)
        if session is None or session.campaign_id != campaign_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Wayside Table can't find that session. Check the link and try again.",
            )
    return await scene_service.list_scenes(db, campaign_id, session_id=session_id)


@router.post(
    "/campaigns/{campaign_id}/scenes",
    response_model=SceneOut,
    status_code=status.HTTP_201_CREATED,
    responses=_CONFLICT,
)
async def create_scene(
    campaign_id: uuid.UUID,
    payload: SceneCreate,
    user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Make a scene, at the end of the bar unless ``sort`` says otherwise.
    ``session_id`` is the session it is made for (a prep sheet's Shelf
    section); another campaign's is a 404."""
    if payload.session_id is not None:
        session_campaign = await db.scalar(
            select(Session.campaign_id).where(Session.id == payload.session_id)
        )
        if session_campaign != campaign_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Wayside Table can't find that session. Check the link and try again.",
            )
    try:
        scene = await scene_service.create_scene(
            db,
            campaign_id,
            payload.name,
            user.id,
            sort=payload.sort,
            session_id=payload.session_id,
        )
    except scene_service.SceneNameTaken as exc:
        return _conflict(exc)
    return scene_service.view(scene)


@router.patch(
    "/campaigns/{campaign_id}/scenes/{scene_id}",
    response_model=SceneOut,
    responses=_CONFLICT,
)
async def update_scene(
    campaign_id: uuid.UUID,
    scene_id: uuid.UUID,
    payload: SceneUpdate,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Rename a scene, or move it in the bar. A deleted scene is a 404."""
    scene = await _scene_or_404(db, campaign_id, scene_id)
    try:
        scene = await scene_service.update_scene(
            db, scene, name=payload.name, sort=payload.sort
        )
    except scene_service.SceneNameTaken as exc:
        return _conflict(exc)
    return scene_service.view(scene)


@router.delete("/campaigns/{campaign_id}/scenes/{scene_id}", response_model=SceneOut)
async def delete_scene(
    campaign_id: uuid.UUID,
    scene_id: uuid.UUID,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Delete a scene, keeping its cards: they read as Unfiled until the
    scene is restored. Returns the deleted scene, for the undo."""
    scene = await _scene_or_404(db, campaign_id, scene_id, include_deleted=True)
    return scene_service.view(await scene_service.delete_scene(db, scene))


@router.post(
    "/campaigns/{campaign_id}/scenes/{scene_id}/restore",
    response_model=SceneOut,
    responses=_CONFLICT,
)
async def restore_scene(
    campaign_id: uuid.UUID,
    scene_id: uuid.UUID,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Undo a delete: the scene comes back where it was in the bar, with every
    card that was filed in it. A 409 if a live scene has taken its name."""
    scene = await _scene_or_404(db, campaign_id, scene_id, include_deleted=True)
    try:
        scene = await scene_service.restore_scene(db, scene)
    except scene_service.SceneNameTaken as exc:
        return _conflict(exc)
    return scene_service.view(scene)


@router.put(
    "/campaigns/{campaign_id}/scenes/{scene_id}/foundry-map",
    response_model=SceneOut,
)
async def pair_scene_map(
    campaign_id: uuid.UUID,
    scene_id: uuid.UUID,
    payload: SceneMapPair,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Pair a scene with one of the connected world's maps (#689, D383). A map
    paired with another scene moves here: one map, one scene. 409 while no
    world is open, 404 for a map the world does not have."""
    scene = await _scene_or_404(db, campaign_id, scene_id)
    world = await foundry_scenes.connected_world(
        db, foundry_link.redis_client(), campaign_id
    )
    if world is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=foundry_push.MSG_NO_WORLD
        )
    found = next((m for m in world.scenes if m["id"] == payload.map_id), None)
    if found is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=foundry_push.MSG_NOT_FOUND
        )
    await foundry_scenes.pair(db, scene, found["id"], found["name"])
    return scene_service.view(scene)


@router.delete(
    "/campaigns/{campaign_id}/scenes/{scene_id}/foundry-map",
    response_model=SceneOut,
)
async def unpair_scene_map(
    campaign_id: uuid.UUID,
    scene_id: uuid.UUID,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Take a scene's pairing off. Works with no world open: the scene keeps
    its cards either way."""
    scene = await _scene_or_404(db, campaign_id, scene_id)
    await foundry_scenes.unpair(db, scene)
    return scene_service.view(scene)
