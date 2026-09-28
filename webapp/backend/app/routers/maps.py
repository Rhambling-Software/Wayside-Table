"""The map's server (lane 8 PR 6, #734, §3.9): atlases, maps, markers, links
and trail stops. Mounted under ``/api/campaigns``.

**Privacy (W7).** A map's image and its tiles are never handed out directly:
``GET .../maps/{id}/image`` and ``.../tiles/{z}/{x}/{y}`` both decide, on
every request, whether the caller is inside the map's (and its atlas's)
audience through :mod:`app.services.map_audience`, then answer with
``X-Accel-Redirect`` to nginx's ``internal`` location — the exact mechanism
:mod:`app.services.files_service` already serves a handout's attachment
through. Nobody outside that audience gets so much as a 403: a 404, so that
confirming a map (or a marker's page) exists to someone outside its audience
is not itself a leak (the same reasoning as a handout's file and a reference
entry, D167).
"""

from __future__ import annotations

import uuid

from typing import Literal

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Response,
    UploadFile,
    status,
)
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_campaign_member, require_gm
from app.database import get_db
from app.models.map import Atlas, Map, MapMarker
from app.models.user import User
from app.services import files_service, map_audience, map_service
from app.services.audience_service import (
    AudienceError,
    AudienceIn,
    load_roster,
    to_wire,
)
from app.services.map_service import MapError

router = APIRouter(tags=["maps"])


def _raise(exc: MapError, status_code: int = status.HTTP_422_UNPROCESSABLE_ENTITY):
    raise HTTPException(status_code=status_code, detail=str(exc)) from exc


# ── Bodies ───────────────────────────────────────────────────────────────────


class AtlasIn(BaseModel):
    name: str = Field(max_length=200)
    audience: AudienceIn | None = None


class MapIn(BaseModel):
    name: str = Field(max_length=200)
    scale_label: str | None = Field(default=None, max_length=200)
    parent_marker_id: uuid.UUID | None = None
    audience: AudienceIn | None = None


class MarkerIn(BaseModel):
    x: float
    y: float
    kind: Literal["place", "quest", "note", "holding", "portal", "danger"]
    label: str = Field(max_length=200)
    line: str | None = Field(default=None, max_length=2000)
    lore_entry_id: uuid.UUID | None = None
    child_map_id: uuid.UUID | None = None
    org_entry_id: uuid.UUID | None = None
    audience: AudienceIn | None = None


class RevealIn(BaseModel):
    audience: AudienceIn


class LinkIn(BaseModel):
    from_marker_id: uuid.UUID
    to_marker_id: uuid.UUID
    note: str | None = Field(default=None, max_length=500)


class TrailStopIn(BaseModel):
    session_id: uuid.UUID | None = None
    marker_id: uuid.UUID | None = None
    map_id: uuid.UUID | None = None
    x: float | None = None
    y: float | None = None
    days_on_road: int | None = Field(default=None, ge=0)


# ── Helpers ──────────────────────────────────────────────────────────────────


async def _audience_or_table(roster, wire, writer_id):
    from app.models.audience import AUDIENCE_TABLE
    from app.services.audience_service import Audience, from_wire

    if wire is None:
        return Audience(AUDIENCE_TABLE)
    try:
        return from_wire(wire, roster, writer_id=writer_id)
    except AudienceError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail)


async def _atlas_or_404(
    db: AsyncSession, campaign_id: uuid.UUID, atlas_id: uuid.UUID
) -> Atlas:
    atlas = await map_service.get_atlas(db, atlas_id)
    if atlas is None or atlas.campaign_id != campaign_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    return atlas


async def _map_or_404(
    db: AsyncSession, campaign_id: uuid.UUID, map_id: uuid.UUID
) -> Map:
    m = await map_service.get_map(db, map_id)
    if m is None or m.campaign_id != campaign_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    return m


async def _viewable_map(
    db: AsyncSession, campaign_id, map_id, viewer
) -> tuple[Map, Atlas]:
    m = await _map_or_404(db, campaign_id, map_id)
    atlas = await _atlas_or_404(db, campaign_id, m.atlas_id)
    if not map_audience.may_view_map(viewer, m, atlas):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    return m, atlas


def _atlas_out(atlas: Atlas, roster) -> dict:
    return {
        "id": atlas.id,
        "campaign_id": atlas.campaign_id,
        "name": atlas.name,
        "root_map_id": atlas.root_map_id,
        "audience": to_wire(map_audience.atlas_audience(atlas), roster),
    }


def _map_out(m: Map, roster) -> dict:
    return {
        "id": m.id,
        "atlas_id": m.atlas_id,
        "parent_marker_id": m.parent_marker_id,
        "name": m.name,
        "scale_label": m.scale_label,
        "width": m.width,
        "height": m.height,
        "tiles_status": m.tiles_status,
        "tiles_failure_reason": m.tiles_failure_reason,
        "has_image": m.image_path is not None,
        "audience": to_wire(map_audience.map_audience(m), roster),
    }


def _marker_out(marker: MapMarker, roster) -> dict:
    return {
        "id": marker.id,
        "map_id": marker.map_id,
        "x": marker.x,
        "y": marker.y,
        "kind": marker.kind,
        "label": marker.label,
        "line": marker.line,
        "lore_entry_id": marker.lore_entry_id,
        "child_map_id": marker.child_map_id,
        "org_entry_id": marker.org_entry_id,
        "revealed_at": marker.revealed_at,
        "audience": to_wire(map_audience.marker_audience(marker), roster),
    }


# ── Atlases ──────────────────────────────────────────────────────────────────


@router.get("/{campaign_id}/atlases")
async def list_atlases(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[dict]:
    roster = await load_roster(db, campaign_id)
    viewer = roster.viewer(current_user.id)
    atlases = await map_service.list_atlases(db, campaign_id)
    return [
        _atlas_out(a, roster) for a in atlases if map_audience.may_view_atlas(viewer, a)
    ]


@router.post("/{campaign_id}/atlases", status_code=status.HTTP_201_CREATED)
async def create_atlas(
    campaign_id: uuid.UUID,
    body: AtlasIn,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    roster = await load_roster(db, campaign_id)
    audience = await _audience_or_table(roster, body.audience, current_user.id)
    atlas = await map_service.create_atlas(
        db, campaign_id, body.name, audience, created_by=current_user.id
    )
    await db.commit()
    return _atlas_out(atlas, roster)


# ── Maps ─────────────────────────────────────────────────────────────────────


@router.get("/{campaign_id}/atlases/{atlas_id}/maps")
async def list_maps(
    campaign_id: uuid.UUID,
    atlas_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[dict]:
    roster = await load_roster(db, campaign_id)
    viewer = roster.viewer(current_user.id)
    atlas = await _atlas_or_404(db, campaign_id, atlas_id)
    maps = await map_service.list_maps(db, atlas_id)
    return [
        _map_out(m, roster) for m in maps if map_audience.may_view_map(viewer, m, atlas)
    ]


@router.post(
    "/{campaign_id}/atlases/{atlas_id}/maps", status_code=status.HTTP_201_CREATED
)
async def create_map(
    campaign_id: uuid.UUID,
    atlas_id: uuid.UUID,
    body: MapIn,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    await _atlas_or_404(db, campaign_id, atlas_id)
    roster = await load_roster(db, campaign_id)
    audience = await _audience_or_table(roster, body.audience, current_user.id)
    m = await map_service.create_map(
        db,
        campaign_id,
        atlas_id,
        body.name,
        audience,
        parent_marker_id=body.parent_marker_id,
        scale_label=body.scale_label,
        created_by=current_user.id,
    )
    await db.commit()
    return _map_out(m, roster)


@router.get("/{campaign_id}/maps/{map_id}")
async def get_map(
    campaign_id: uuid.UUID,
    map_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    roster = await load_roster(db, campaign_id)
    viewer = roster.viewer(current_user.id)
    m, _atlas = await _viewable_map(db, campaign_id, map_id, viewer)
    return _map_out(m, roster)


@router.post("/{campaign_id}/maps/{map_id}/image", response_model=None)
async def upload_map_image(
    campaign_id: uuid.UUID,
    map_id: uuid.UUID,
    file: UploadFile = File(...),
    _current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Upload a map's image (GM only, up to the map cap, W9). Starts tiling
    (§4) and starts the map's tiles over if it already had one."""
    m = await _map_or_404(db, campaign_id, map_id)
    data = await file.read()
    try:
        m = await map_service.upload_map_image(db, m, data)
    except MapError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        )
    await db.commit()
    roster = await load_roster(db, campaign_id)
    return _map_out(m, roster)


@router.get("/{campaign_id}/maps/{map_id}/image")
async def download_map_image(
    campaign_id: uuid.UUID,
    map_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """The private files route for a map's original image (W7): the same
    ``X-Accel-Redirect`` mechanism a handout's attachment uses."""
    roster = await load_roster(db, campaign_id)
    viewer = roster.viewer(current_user.id)
    m, _atlas = await _viewable_map(db, campaign_id, map_id, viewer)
    if not m.image_path:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")

    resp = Response(status_code=status.HTTP_200_OK)
    resp.headers["X-Accel-Redirect"] = files_service.internal_redirect_path(
        m.image_path
    )
    narrower_than_table = m.audience_kind != "table"
    resp.headers["Cache-Control"] = (
        "private, no-store" if narrower_than_table else "private, max-age=3600"
    )
    return resp


@router.get("/{campaign_id}/maps/{map_id}/tiles/{z}/{x}/{y}")
async def download_map_tile(
    campaign_id: uuid.UUID,
    map_id: uuid.UUID,
    z: int,
    x: int,
    y: int,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """One tile of a map's pyramid (W7): the same audience check as the
    image itself — a private map's tiles are private too, never reachable
    under nginx's public ``/media/`` alias."""
    roster = await load_roster(db, campaign_id)
    viewer = roster.viewer(current_user.id)
    m, _atlas = await _viewable_map(db, campaign_id, map_id, viewer)
    if m.tiles_status != "ready":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")

    relative = files_service.map_tile_relative(campaign_id, map_id, z, x, y)
    resp = Response(status_code=status.HTTP_200_OK)
    resp.headers["X-Accel-Redirect"] = files_service.internal_redirect_path(relative)
    narrower_than_table = m.audience_kind != "table"
    resp.headers["Cache-Control"] = (
        "private, no-store" if narrower_than_table else "private, max-age=3600"
    )
    return resp


# ── Markers ──────────────────────────────────────────────────────────────────


@router.get("/{campaign_id}/maps/{map_id}/markers")
async def list_markers(
    campaign_id: uuid.UUID,
    map_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[dict]:
    roster = await load_roster(db, campaign_id)
    viewer = roster.viewer(current_user.id)
    m, atlas = await _viewable_map(db, campaign_id, map_id, viewer)
    markers = await map_service.list_markers(db, map_id)
    return [
        _marker_out(mk, roster)
        for mk in markers
        if map_audience.may_view_marker(viewer, mk, m, atlas)
    ]


@router.post(
    "/{campaign_id}/maps/{map_id}/markers", status_code=status.HTTP_201_CREATED
)
async def create_marker(
    campaign_id: uuid.UUID,
    map_id: uuid.UUID,
    body: MarkerIn,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    await _map_or_404(db, campaign_id, map_id)
    roster = await load_roster(db, campaign_id)
    audience = await _audience_or_table(roster, body.audience, current_user.id)
    marker = await map_service.create_marker(
        db,
        map_id,
        x=body.x,
        y=body.y,
        kind=body.kind,
        label=body.label,
        audience=audience,
        line=body.line,
        lore_entry_id=body.lore_entry_id,
        child_map_id=body.child_map_id,
        org_entry_id=body.org_entry_id,
        created_by=current_user.id,
    )
    await db.commit()
    return _marker_out(marker, roster)


async def _marker_or_404(
    db: AsyncSession, campaign_id: uuid.UUID, marker_id: uuid.UUID
) -> MapMarker:
    marker = await map_service.get_marker(db, marker_id)
    if marker is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    m = await map_service.get_map(db, marker.map_id)
    if m is None or m.campaign_id != campaign_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    return marker


@router.post("/{campaign_id}/markers/{marker_id}/reveal")
async def reveal_marker(
    campaign_id: uuid.UUID,
    marker_id: uuid.UUID,
    body: RevealIn,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """ "Reveal it…" (§3.9): widen a GM-only marker to *audience*."""
    marker = await _marker_or_404(db, campaign_id, marker_id)
    roster = await load_roster(db, campaign_id)
    audience = await _audience_or_table(roster, body.audience, current_user.id)
    try:
        marker = await map_service.reveal_marker(db, marker, audience)
    except MapError as exc:
        _raise(exc)
    await db.commit()
    return _marker_out(marker, roster)


@router.post("/{campaign_id}/markers/{marker_id}/reveal/undo")
async def undo_reveal_marker(
    campaign_id: uuid.UUID,
    marker_id: uuid.UUID,
    _current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """The undo of "Reveal it…": narrows the marker straight back to GM
    only."""
    marker = await _marker_or_404(db, campaign_id, marker_id)
    roster = await load_roster(db, campaign_id)
    try:
        marker = await map_service.undo_reveal_marker(db, marker)
    except MapError as exc:
        _raise(exc)
    await db.commit()
    return _marker_out(marker, roster)


# ── Links ────────────────────────────────────────────────────────────────────


@router.post("/{campaign_id}/maps/{map_id}/links", status_code=status.HTTP_201_CREATED)
async def create_link(
    campaign_id: uuid.UUID,
    map_id: uuid.UUID,
    body: LinkIn,
    _current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    await _map_or_404(db, campaign_id, map_id)
    from_marker = await _marker_or_404(db, campaign_id, body.from_marker_id)
    to_marker = await _marker_or_404(db, campaign_id, body.to_marker_id)
    if from_marker.map_id != map_id and to_marker.map_id != map_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A travel link needs at least one marker on this map.",
        )
    link = await map_service.create_link(
        db, body.from_marker_id, body.to_marker_id, note=body.note
    )
    await db.commit()
    return {
        "id": link.id,
        "from_marker_id": link.from_marker_id,
        "to_marker_id": link.to_marker_id,
        "note": link.note,
    }


# ── Trail stops ──────────────────────────────────────────────────────────────


@router.get("/{campaign_id}/parties/{party_id}/trail")
async def list_trail(
    campaign_id: uuid.UUID,
    party_id: uuid.UUID,
    _current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[dict]:
    stops = await map_service.list_trail(db, party_id)
    return [
        {
            "id": s.id,
            "party_id": s.party_id,
            "session_id": s.session_id,
            "marker_id": s.marker_id,
            "map_id": s.map_id,
            "x": s.x,
            "y": s.y,
            "days_on_road": s.days_on_road,
        }
        for s in stops
    ]


@router.post(
    "/{campaign_id}/parties/{party_id}/trail", status_code=status.HTTP_201_CREATED
)
async def add_trail_stop(
    campaign_id: uuid.UUID,
    party_id: uuid.UUID,
    body: TrailStopIn,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    try:
        stop = await map_service.add_trail_stop(
            db,
            party_id,
            session_id=body.session_id,
            marker_id=body.marker_id,
            map_id=body.map_id,
            x=body.x,
            y=body.y,
            days_on_road=body.days_on_road,
            created_by=current_user.id,
        )
    except MapError as exc:
        _raise(exc)
    await db.commit()
    return {
        "id": stop.id,
        "party_id": stop.party_id,
        "session_id": stop.session_id,
        "marker_id": stop.marker_id,
        "map_id": stop.map_id,
        "x": stop.x,
        "y": stop.y,
        "days_on_road": stop.days_on_road,
    }
