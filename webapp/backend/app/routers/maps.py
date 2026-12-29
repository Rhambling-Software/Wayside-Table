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
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.addons import policy
from app.auth.dependencies import require_campaign_member, require_gm
from app.auth.limits import UPLOADS
from app.database import get_db
from app.models.audience import AUDIENCE_TABLE
from app.models.map import Atlas, Map, MapMarker
from app.models.user import User
from app.services import (
    files_service,
    map_audience,
    map_links,
    map_service,
    trash_service,
)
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


class AtlasPatch(BaseModel):
    """Any subset; what is not sent is left alone."""

    name: str | None = Field(default=None, max_length=200)
    audience: AudienceIn | None = None
    root_map_id: uuid.UUID | None = None


class MapPatch(BaseModel):
    """Any subset. ``scale_label`` and ``parent_marker_id`` are cleared by an
    explicit null."""

    name: str | None = Field(default=None, max_length=200)
    scale_label: str | None = Field(default=None, max_length=200)
    audience: AudienceIn | None = None
    parent_marker_id: uuid.UUID | None = None
    #: The GM has read why a new picture was refused, and the map is on the
    #: picture it had: ``tiles_failure_reason`` is cleared (#1702).
    picture_refusal_seen: bool = False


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


class MarkerPatch(BaseModel):
    """Any subset. ``line`` and the three links are cleared by an explicit
    null; ``label``, ``kind``, ``x`` and ``y`` cannot be."""

    x: float | None = None
    y: float | None = None
    kind: Literal["place", "quest", "note", "holding", "portal", "danger"] | None = None
    label: str | None = Field(default=None, max_length=200)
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
    audience: AudienceIn | None = None
    """``table`` (the default) or ``gm``: who sees the link."""


class TrailStopIn(BaseModel):
    session_id: uuid.UUID | None = None
    marker_id: uuid.UUID | None = None
    map_id: uuid.UUID | None = None
    x: float | None = None
    y: float | None = None
    days_on_road: int | None = Field(default=None, ge=0)
    jumped: bool = False


class TrailMoveIn(BaseModel):
    direction: Literal["earlier", "later"]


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
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that. Check the link and try again.",
        )
    return atlas


async def _map_or_404(
    db: AsyncSession, campaign_id: uuid.UUID, map_id: uuid.UUID
) -> Map:
    m = await map_service.get_map(db, map_id)
    if m is None or m.campaign_id != campaign_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that. Check the link and try again.",
        )
    return m


async def _viewable_map(
    db: AsyncSession, campaign_id, map_id, viewer
) -> tuple[Map, Atlas]:
    m = await _map_or_404(db, campaign_id, map_id)
    atlas = await _atlas_or_404(db, campaign_id, m.atlas_id)
    if not map_audience.may_view_map(viewer, m, atlas):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that. Check the link and try again.",
        )
    return m, atlas


def _atlas_out(atlas: Atlas, roster, links: map_links.Links) -> dict:
    return {
        "id": atlas.id,
        "campaign_id": atlas.campaign_id,
        "name": atlas.name,
        "root_map_id": links.map(atlas.root_map_id),
        "audience": to_wire(map_audience.atlas_audience(atlas), roster),
    }


def _map_out(m: Map, roster, links: map_links.Links) -> dict:
    return {
        "id": m.id,
        "atlas_id": m.atlas_id,
        "parent_marker_id": links.marker(m.parent_marker_id),
        "name": m.name,
        "scale_label": m.scale_label,
        "width": m.width,
        "height": m.height,
        "tiles_status": m.tiles_status,
        "tiles_failure_reason": m.tiles_failure_reason,
        "has_image": m.image_path is not None,
        # Changes when the picture does (#1701): the page adds it to the
        # picture's, the tiles' and the thumbnail's addresses, so that a
        # browser never shows the old picture from its cache.
        "image_version": files_service.map_image_version(m.image_path),
        # The lowest zoom level whose tiles are complete (#1282): 0 until the
        # worker (or the backfill) has cut the levels below.
        "tiles_min_zoom": files_service.map_lowest_zoom(m.campaign_id, m.id)
        if m.tiles_status == "ready"
        else 0,
        "audience": to_wire(map_audience.map_audience(m), roster),
    }


def _marker_out(marker: MapMarker, roster, links: map_links.Links) -> dict:
    return {
        "id": marker.id,
        "map_id": marker.map_id,
        "x": marker.x,
        "y": marker.y,
        "kind": marker.kind,
        "label": marker.label,
        "line": marker.line,
        "lore_entry_id": links.page(marker.lore_entry_id),
        "child_map_id": links.map(marker.child_map_id),
        "org_entry_id": links.page(marker.org_entry_id),
        "revealed_at": marker.revealed_at,
        "created_by": marker.created_by,
        "audience": to_wire(map_audience.marker_audience(marker), roster),
    }


#: A player's marker (IS-076): a note, a place or a danger, and one of three
#: audiences — hers and the GMs', the party's, or the table's. Never a link
#: to a page, a map or a holding: those are the GM's to draw.
PLAYER_MARKER_KINDS = frozenset({"note", "place", "danger"})
PLAYER_MARKER_AUDIENCES = frozenset({"mine", "party", "table"})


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
    seen = [a for a in atlases if map_audience.may_view_atlas(viewer, a)]
    links = await map_links.for_reader(db, campaign_id, viewer, atlases=seen)
    return [_atlas_out(a, roster, links) for a in seen]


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
    return _atlas_out(atlas, roster, map_links.GM)


@router.patch("/{campaign_id}/atlases/{atlas_id}")
async def update_atlas(
    campaign_id: uuid.UUID,
    atlas_id: uuid.UUID,
    body: AtlasPatch,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Rename an atlas, change who sees it, or choose its first map (GM
    only). Answers as the atlas list does."""
    atlas = await _atlas_or_404(db, campaign_id, atlas_id)
    fields = body.model_fields_set
    if "name" in fields and body.name is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="An atlas needs a name.",
        )
    roster = await load_roster(db, campaign_id)
    audience = None
    if body.audience is not None:
        audience = await _audience_or_table(roster, body.audience, current_user.id)
    try:
        await map_service.update_atlas(
            db,
            atlas,
            name=body.name,
            audience=audience,
            root_map_id=body.root_map_id,
        )
    except MapError as exc:
        _raise(exc)
    await db.commit()
    return _atlas_out(atlas, roster, map_links.GM)


@router.delete(
    "/{campaign_id}/atlases/{atlas_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_atlas(
    campaign_id: uuid.UUID,
    atlas_id: uuid.UUID,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """Move an atlas, and so all its maps, to the bin (GM only). Recoverable
    until the purge; see ``GET .../maps-bin``."""
    atlas = await _atlas_or_404(db, campaign_id, atlas_id)
    await map_service.trash(db, atlas, deleted_by=current_user.id)
    await _audit(
        db,
        "map.atlas_trashed",
        f"Atlas '{atlas.name}' moved to the trash",
        (current_user.id, campaign_id, "atlas", atlas.id),
    )
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ── The bin (#1263, the wiki bin's pattern, #408) ────────────────────────────


async def _audit(db: AsyncSession, event: str, description: str, who) -> None:
    from app.services import audit_service

    actor_id, campaign_id, target_type, target_id = who
    await audit_service.log_event(
        db,
        event=event,
        description=description,
        actor_id=actor_id,
        campaign_id=campaign_id,
        target_type=target_type,
        target_id=str(target_id),
    )


@router.get("/{campaign_id}/maps-bin")
async def list_maps_bin(
    campaign_id: uuid.UUID,
    _current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[dict]:
    """The maps and atlases in the bin (GM only), the newest first. Each has
    ``kind`` (``atlas`` or ``map``), ``id``, ``name``, ``atlas_id`` and
    ``atlas_name`` (maps; null for an atlas), ``deleted_at``, ``deleted_by``
    (``{user_id, name}``, or null) and ``purge_at`` (null while the campaign
    is read-only: its trash isn't emptied). A map inside a binned atlas is not
    listed: it comes back with its atlas."""
    from app.retention import trash_purge_at
    from app.services import campaign_access
    from app.services.settings_service import get_trash_retention_days

    roster = await load_roster(db, campaign_id)
    retention_days = await get_trash_retention_days(db)
    stays = await campaign_access.is_read_only(db, campaign_id)
    atlases, maps = await map_service.list_trashed(db, campaign_id)
    names: dict = {}
    for m in maps:
        if m.atlas_id not in names:
            atlas = await map_service.get_atlas(db, m.atlas_id, include_deleted=True)
            names[m.atlas_id] = atlas.name if atlas is not None else None

    def row(kind: str, r, atlas_id, atlas_name) -> dict:
        at = None if stays else trash_purge_at(r.deleted_at, retention_days)
        who = r.deleted_by_id
        return {
            "kind": kind,
            "id": r.id,
            "name": r.name,
            "atlas_id": atlas_id,
            "atlas_name": atlas_name,
            "deleted_at": r.deleted_at.isoformat() if r.deleted_at else None,
            "deleted_by": (
                {"user_id": who, "name": roster.name(who) or "Deleted user"}
                if who is not None
                else None
            ),
            "purge_at": at.isoformat() if at else None,
        }

    out = [row("atlas", a, None, None) for a in atlases] + [
        row("map", m, m.atlas_id, names.get(m.atlas_id)) for m in maps
    ]
    out.sort(key=lambda r: r["deleted_at"] or "", reverse=True)
    return out


@router.post("/{campaign_id}/atlases/{atlas_id}/restore")
async def restore_atlas(
    campaign_id: uuid.UUID,
    atlas_id: uuid.UUID,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Take an atlas, with its maps, back out of the bin (GM only)."""
    await trash_service.lock_row(db, Atlas, atlas_id)
    atlas = await map_service.get_atlas(db, atlas_id, include_deleted=True)
    if atlas is None or atlas.campaign_id != campaign_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that. Check the link and try again.",
        )
    if atlas.deleted_at is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="That atlas isn't in the trash.",
        )
    await map_service.restore(db, atlas)
    await _audit(
        db,
        "map.atlas_restored",
        f"Atlas '{atlas.name}' restored from the trash",
        (current_user.id, campaign_id, "atlas", atlas.id),
    )
    await db.commit()
    roster = await load_roster(db, campaign_id)
    return _atlas_out(atlas, roster, map_links.GM)


@router.post("/{campaign_id}/maps/{map_id}/restore")
async def restore_map(
    campaign_id: uuid.UUID,
    map_id: uuid.UUID,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Take a map back out of the bin (GM only). A map whose atlas is in the
    bin comes back with the atlas, not before."""
    # Its atlas first, in the purge's own order: that may take the map with it.
    atlas_id = await db.scalar(select(Map.atlas_id).where(Map.id == map_id))
    if atlas_id is not None:
        await trash_service.lock_row(db, Atlas, atlas_id)
    await trash_service.lock_row(db, Map, map_id)
    m = await map_service.get_map(db, map_id, include_deleted=True)
    if m is None or m.campaign_id != campaign_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that. Check the link and try again.",
        )
    if m.deleted_at is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="That map isn't in the trash."
        )
    if await map_service.get_atlas(db, m.atlas_id) is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Its atlas is in the trash. Restore the atlas first.",
        )
    await map_service.restore(db, m)
    await _audit(
        db,
        "map.map_restored",
        f"Map '{m.name}' restored from the trash",
        (current_user.id, campaign_id, "map", m.id),
    )
    await db.commit()
    roster = await load_roster(db, campaign_id)
    return _map_out(m, roster, map_links.GM)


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
    seen = [m for m in maps if map_audience.may_view_map(viewer, m, atlas)]
    links = await map_links.for_reader(db, campaign_id, viewer, maps=seen)
    return [_map_out(m, roster, links) for m in seen]


@router.post(
    "/{campaign_id}/atlases/{atlas_id}/maps",
    status_code=status.HTTP_201_CREATED,
    dependencies=[UPLOADS],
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
    try:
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
    except MapError as exc:
        _raise(exc)
    await db.commit()
    return _map_out(m, roster, map_links.GM)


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
    links = await map_links.for_reader(db, campaign_id, viewer, maps=[m])
    return _map_out(m, roster, links)


@router.patch("/{campaign_id}/maps/{map_id}")
async def update_map(
    campaign_id: uuid.UUID,
    map_id: uuid.UUID,
    body: MapPatch,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Rename a map, set or clear its scale label, change who sees it, or
    change the marker it opens from (GM only). Answers as ``GET`` does."""
    m = await _map_or_404(db, campaign_id, map_id)
    fields = body.model_fields_set
    if "name" in fields and body.name is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A map needs a name.",
        )
    roster = await load_roster(db, campaign_id)
    audience = None
    if body.audience is not None:
        audience = await _audience_or_table(roster, body.audience, current_user.id)
    try:
        await map_service.update_map(
            db,
            m,
            fields,
            name=body.name,
            scale_label=body.scale_label,
            audience=audience,
            parent_marker_id=body.parent_marker_id,
            picture_refusal_seen=body.picture_refusal_seen,
        )
    except MapError as exc:
        _raise(exc)
    await db.commit()
    return _map_out(m, roster, map_links.GM)


@router.delete("/{campaign_id}/maps/{map_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_map(
    campaign_id: uuid.UUID,
    map_id: uuid.UUID,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """Move a map to the bin (GM only). Its markers and picture stay until
    the purge; see ``GET .../maps-bin``."""
    m = await _map_or_404(db, campaign_id, map_id)
    await map_service.trash(db, m, deleted_by=current_user.id)
    await _audit(
        db,
        "map.map_trashed",
        f"Map '{m.name}' moved to the trash",
        (current_user.id, campaign_id, "map", m.id),
    )
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{campaign_id}/maps/{map_id}/image", response_model=None, dependencies=[UPLOADS]
)
async def upload_map_image(
    campaign_id: uuid.UUID,
    map_id: uuid.UUID,
    file: UploadFile = File(...),
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Upload a map's image (GM only, up to the map cap, W9).

    The picture is checked in the worker, not here (#1074): this answers as
    soon as the file is stored, with the map "cutting", and its page polls
    until the worker has checked the picture and cut its tiles. What needs
    no decoding is refused at once, 422: over the size cap, not an image a
    map takes, or more pixels than the worker checks. A map that already had
    a picture keeps it until the new one has passed."""
    m = await _map_or_404(db, campaign_id, map_id)
    await policy.require_for(
        db, "file.store", campaign_id, actor_id=current_user.id, size=file.size
    )
    try:
        m = await map_service.upload_map_image(db, m, file)
    except MapError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        )
    roster = await load_roster(db, campaign_id)
    return _map_out(m, roster, map_links.GM)


def _private_file(relative: str, m: Map, atlas: Atlas) -> Response:
    """Hand *relative* to nginx (W7). A browser may keep it for an hour only
    when the whole table may see it, which takes the map's audience and its
    atlas's: a map for the table in an atlas for the GMs is the GMs'."""
    whole_table = m.audience_kind == atlas.audience_kind == AUDIENCE_TABLE
    return Response(
        status_code=status.HTTP_200_OK,
        headers={
            "X-Accel-Redirect": files_service.internal_redirect_path(relative),
            "Cache-Control": "private, max-age=3600"
            if whole_table
            else "private, no-store",
        },
    )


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
    m, atlas = await _viewable_map(db, campaign_id, map_id, viewer)
    if not m.image_path:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that. Check the link and try again.",
        )

    return _private_file(m.image_path, m, atlas)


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
    m, atlas = await _viewable_map(db, campaign_id, map_id, viewer)
    if m.tiles_status != "ready" or not (-16 <= z <= 0) or x < 0 or y < 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that. Check the link and try again.",
        )

    relative = files_service.map_tile_relative(campaign_id, map_id, z, x, y)
    return _private_file(relative, m, atlas)


@router.get("/{campaign_id}/maps/{map_id}/thumb")
async def download_map_thumb(
    campaign_id: uuid.UUID,
    map_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """A map's thumbnail (#1263): a JPEG of at most 1024 px for a page that
    shows the map in passing. The same audience check, redirect and caching as
    a tile; a 404 until the worker has written it."""
    roster = await load_roster(db, campaign_id)
    viewer = roster.viewer(current_user.id)
    m, atlas = await _viewable_map(db, campaign_id, map_id, viewer)
    if (
        m.tiles_status != "ready"
        or not files_service.map_thumb_path(campaign_id, map_id).is_file()
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that. Check the link and try again.",
        )

    relative = files_service.map_thumb_relative(campaign_id, map_id)
    return _private_file(relative, m, atlas)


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
    seen = [mk for mk in markers if map_audience.may_view_marker(viewer, mk, m, atlas)]
    links = await map_links.for_reader(db, campaign_id, viewer, markers=seen)
    return [_marker_out(mk, roster, links) for mk in seen]


@router.post(
    "/{campaign_id}/maps/{map_id}/markers", status_code=status.HTTP_201_CREATED
)
async def create_marker(
    campaign_id: uuid.UUID,
    map_id: uuid.UUID,
    body: MarkerIn,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Add a marker. A GM draws any kind for any audience; a player adds her
    own (IS-076) on a map she can see: a note, a place or a danger, for
    herself and the GMs, the party, or the table, and nothing linked."""
    roster = await load_roster(db, campaign_id)
    viewer = roster.viewer(current_user.id)
    await _viewable_map(db, campaign_id, map_id, viewer)
    if not viewer.is_gm:
        if body.audience is None or body.audience.kind not in PLAYER_MARKER_AUDIENCES:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Choose who sees it: just you, the party, or everyone at the table.",
            )
        if body.kind not in PLAYER_MARKER_KINDS:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="A player's marker is a note, a place or a danger.",
            )
        if body.lore_entry_id or body.child_map_id or body.org_entry_id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Only a GM links a marker to a page or a map.",
            )
    audience = await _audience_or_table(roster, body.audience, current_user.id)
    await _check_marker_links(db, campaign_id, body)
    try:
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
    except MapError as exc:
        _raise(exc)
    await db.commit()
    links = await map_links.for_reader(db, campaign_id, viewer, markers=[marker])
    return _marker_out(marker, roster, links)


async def _check_marker_links(db: AsyncSession, campaign_id: uuid.UUID, body) -> None:
    """A marker's page, holding and zoom map are this campaign's own: an id
    from another campaign is refused as if it did not exist, and so is a page
    in the wiki's bin (422) and a map in the maps' bin (404)."""
    from app.models.lore_entry import LoreEntry

    for entry_id in (body.lore_entry_id, body.org_entry_id):
        if entry_id is not None:
            entry = await db.get(LoreEntry, entry_id)
            if entry is None or entry.campaign_id != campaign_id:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="That page isn't in this campaign.",
                )
            if entry.deleted_at is not None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="That page is in the trash. Restore it first.",
                )
    if body.child_map_id is not None:
        await _map_or_404(db, campaign_id, body.child_map_id)


_NOT_NULL_MARKER_FIELDS = {
    "label": "A marker needs a label.",
    "kind": "A marker needs a kind.",
    "x": "A marker needs a position.",
    "y": "A marker needs a position.",
}


@router.patch("/{campaign_id}/markers/{marker_id}")
async def update_marker(
    campaign_id: uuid.UUID,
    marker_id: uuid.UUID,
    body: MarkerPatch,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Edit a marker (#1260). A GM edits any; a player only her own, as a
    note, a place or a danger, with no links, for one of her three
    audiences. An explicit null clears ``line`` and each link. A marker the
    caller can't see is a 404."""
    from types import SimpleNamespace

    marker = await _marker_or_404(db, campaign_id, marker_id)
    roster = await load_roster(db, campaign_id)
    viewer = roster.viewer(current_user.id)
    m, atlas = await _viewable_map(db, campaign_id, marker.map_id, viewer)
    if not map_audience.may_view_marker(viewer, marker, m, atlas):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that. Check the link and try again.",
        )

    fields = body.model_fields_set
    for name, sentence in _NOT_NULL_MARKER_FIELDS.items():
        if name in fields and getattr(body, name) is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=sentence
            )

    links = {"lore_entry_id", "child_map_id", "org_entry_id"}
    if not viewer.is_gm:
        if marker.created_by != current_user.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only the GMs and whoever added it can change a marker.",
            )
        if (body.kind or marker.kind) not in PLAYER_MARKER_KINDS:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="A player's marker is a note, a place or a danger.",
            )
        if any(getattr(body, f) is not None for f in links):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Only a GM links a marker to a page or a map.",
            )
        if body.audience is not None and body.audience.kind not in (
            PLAYER_MARKER_AUDIENCES
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Choose who sees it: just you, the party, or everyone at the table.",
            )
    if (
        body.kind is not None
        and body.kind != marker.kind
        and marker.kind == "portal"
        and await map_service.list_links_for_markers(db, [marker.id])
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Remove its links to other maps first.",
        )

    # Only the links being set are checked: a marker whose page has since gone
    # to the bin can still be relabelled.
    await _check_marker_links(
        db,
        campaign_id,
        SimpleNamespace(
            **{f: getattr(body, f) if f in fields else None for f in links}
        ),
    )

    audience = None
    if body.audience is not None:
        audience = await _audience_or_table(roster, body.audience, current_user.id)
    changes = {
        f: getattr(body, f)
        for f in ("label", "line", "kind", "x", "y", *sorted(links))
        if f in fields
    }
    if audience is not None:
        changes["revealed_at"] = None
    try:
        await map_service.update_marker(db, marker, changes, audience=audience)
    except MapError as exc:
        _raise(exc)
    await db.commit()
    links = await map_links.for_reader(db, campaign_id, viewer, markers=[marker])
    return _marker_out(marker, roster, links)


@router.delete(
    "/{campaign_id}/markers/{marker_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_marker(
    campaign_id: uuid.UUID,
    marker_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """Remove a marker: a GM any, a player only her own. A marker she cannot
    see is a 404 to her, the same as one that isn't there."""
    marker = await _marker_or_404(db, campaign_id, marker_id)
    roster = await load_roster(db, campaign_id)
    viewer = roster.viewer(current_user.id)
    m, atlas = await _viewable_map(db, campaign_id, marker.map_id, viewer)
    if not map_audience.may_view_marker(viewer, marker, m, atlas):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that. Check the link and try again.",
        )
    if not viewer.is_gm and marker.created_by != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the GMs and whoever added it can remove a marker.",
        )
    await map_service.remove_marker(db, marker)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _marker_or_404(
    db: AsyncSession, campaign_id: uuid.UUID, marker_id: uuid.UUID
) -> MapMarker:
    marker = await map_service.get_marker(db, marker_id)
    if marker is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that. Check the link and try again.",
        )
    m = await map_service.get_map(db, marker.map_id)
    if m is None or m.campaign_id != campaign_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that. Check the link and try again.",
        )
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
    return _marker_out(marker, roster, map_links.GM)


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
    return _marker_out(marker, roster, map_links.GM)


# ── On the map (IS-102, IS-087) ─────────────────────────────────────────────


@router.get("/{campaign_id}/lore/{entry_id}/markers")
async def list_page_markers(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[dict]:
    """Where a page is on the map: the markers that open it, or that mark a
    holding of it (a group's), each with its map's name. A page the reader
    can't see is a 404; a marker she can't see, on a map she can't see, is
    left out."""
    from sqlalchemy import or_, select
    from sqlalchemy.orm import selectinload

    from app.models.lore_entry import LoreEntry
    from app.services import handout_service, wiki_audience

    roster = await load_roster(db, campaign_id)
    viewer = roster.viewer(current_user.id)
    entry = await db.get(LoreEntry, entry_id)
    if (
        entry is None
        or entry.campaign_id != campaign_id
        or entry.deleted_at is not None
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that. Check the link and try again.",
        )
    # A handout shown to this reader opens the page (#916), so it is a page she
    # may ask about too: the answer is its markers she can see, usually none,
    # not a 404 the browser logs as an error.
    if not wiki_audience.can_see_page(
        viewer, entry
    ) and not await handout_service.revealed_to(db, entry, viewer):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that. Check the link and try again.",
        )

    rows = await db.execute(
        select(MapMarker)
        .options(selectinload(MapMarker.audience_people))
        .where(
            or_(MapMarker.lore_entry_id == entry_id, MapMarker.org_entry_id == entry_id)
        )
        .order_by(MapMarker.created_at)
    )
    seen = []
    for marker in rows.scalars().all():
        m = await map_service.get_map(db, marker.map_id)
        if m is None or m.campaign_id != campaign_id:
            continue
        atlas = await map_service.get_atlas(db, m.atlas_id)
        if atlas is None or not map_audience.may_view_marker(viewer, marker, m, atlas):
            continue
        seen.append((marker, m.name))
    links = await map_links.for_reader(
        db, campaign_id, viewer, markers=[marker for marker, _name in seen]
    )
    return [
        {**_marker_out(marker, roster, links), "map_name": name}
        for marker, name in seen
    ]


# ── Links ────────────────────────────────────────────────────────────────────


@router.get("/{campaign_id}/maps/{map_id}/links")
async def list_links(
    campaign_id: uuid.UUID,
    map_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[dict]:
    """The travel links with an end on this map (IS-071), each with where
    its far end is. A link shows only when the reader can see **both** its
    markers: a portal to a map she hasn't found must not name that map."""
    roster = await load_roster(db, campaign_id)
    viewer = roster.viewer(current_user.id)
    await _viewable_map(db, campaign_id, map_id, viewer)
    here = await map_service.list_markers(db, map_id)
    links = await map_service.list_links_for_markers(db, [mk.id for mk in here])

    seen: dict = {}

    async def visible(marker_id):
        """(marker, map) when the reader may see that marker, else None."""
        if marker_id not in seen:
            seen[marker_id] = None
            marker = await map_service.get_marker(db, marker_id)
            if marker is not None:
                m = await map_service.get_map(db, marker.map_id)
                if m is not None and m.campaign_id == campaign_id:
                    atlas = await map_service.get_atlas(db, m.atlas_id)
                    if atlas is not None and map_audience.may_view_marker(
                        viewer, marker, m, atlas
                    ):
                        seen[marker_id] = (marker, m)
        return seen[marker_id]

    out = []
    for link in links:
        a = await visible(link.from_marker_id)
        b = await visible(link.to_marker_id)
        if a is None or b is None:
            continue
        if link.audience_kind == "gm" and not viewer.is_gm:
            continue
        out.append(
            {
                "id": link.id,
                "note": link.note,
                "audience": link.audience_kind,
                "ends": [
                    {
                        "marker_id": mk.id,
                        "label": mk.label,
                        "map_id": m.id,
                        "map_name": m.name,
                    }
                    for mk, m in (a, b)
                ],
            }
        )
    return out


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
            detail="A link needs at least 1 marker on this map.",
        )
    if from_marker.id == to_marker.id:
        # Two portals on one map may be linked (#1273); one to itself may not.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A portal can't link to itself.",
        )
    kind = "table" if body.audience is None else body.audience.kind
    if kind not in ("table", "gm"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A link is for the table or for GMs only.",
        )
    link = await map_service.create_link(
        db,
        body.from_marker_id,
        body.to_marker_id,
        note=body.note,
        audience_kind=kind,
    )
    await db.commit()
    return {
        "id": link.id,
        "from_marker_id": link.from_marker_id,
        "to_marker_id": link.to_marker_id,
        "note": link.note,
        "audience": link.audience_kind,
    }


@router.delete("/{campaign_id}/links/{link_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_link(
    campaign_id: uuid.UUID,
    link_id: uuid.UUID,
    _current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """Remove a travel link (GM only). Another campaign's link is a 404."""
    link = await map_service.get_link(db, link_id)
    marker = (
        await map_service.get_marker(db, link.from_marker_id)
        if link is not None
        else None
    )
    m = (
        await map_service.get_map(db, marker.map_id, include_deleted=True)
        if marker is not None
        else None
    )
    if link is None or m is None or m.campaign_id != campaign_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that. Check the link and try again.",
        )
    await db.delete(link)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ── Trail stops ──────────────────────────────────────────────────────────────


async def _party_or_404(db: AsyncSession, campaign_id: uuid.UUID, party_id: uuid.UUID):
    """The party, when it is this campaign's: another campaign's party is a
    404 however its id was learned."""
    from app.models.party import Party

    party = await db.get(Party, party_id)
    if party is None or party.campaign_id != campaign_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that. Check the link and try again.",
        )
    return party


@router.get("/{campaign_id}/parties/{party_id}/trail")
async def list_trail(
    campaign_id: uuid.UUID,
    party_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[dict]:
    """The party's trail, oldest stop first (IS-077, IS-093). Every stop is
    listed with its session and its days on the road, but **where** it is
    (the map, the position, the place) only when the reader can see that
    map and marker: a stop on a GM-only map must not say where the party
    went. A stop's position is its marker's when it has one."""
    await _party_or_404(db, campaign_id, party_id)
    roster = await load_roster(db, campaign_id)
    viewer = roster.viewer(current_user.id)
    stops = await map_service.list_trail(db, party_id)

    maps: dict = {}

    async def viewable(map_id):
        if map_id not in maps:
            maps[map_id] = None
            m = await map_service.get_map(db, map_id)
            if m is not None and m.campaign_id == campaign_id:
                atlas = await map_service.get_atlas(db, m.atlas_id)
                if atlas is not None and map_audience.may_view_map(viewer, m, atlas):
                    maps[map_id] = (m, atlas)
        return maps[map_id]

    out = []
    for s in stops:
        where = {"marker_id": None, "map_id": None, "x": None, "y": None, "place": None}
        if s.marker_id is not None:
            marker = await map_service.get_marker(db, s.marker_id)
            seen = marker is not None and await viewable(marker.map_id)
            if seen and map_audience.may_view_marker(viewer, marker, *seen):
                where = {
                    "marker_id": marker.id,
                    "map_id": marker.map_id,
                    "x": marker.x,
                    "y": marker.y,
                    "place": marker.label,
                }
        elif (
            s.map_id is not None
            # Its marker is gone, and it was not the table's: the place is the
            # GMs' to see still (#1263).
            and (s.marker_audience_kind in (None, "table") or viewer.is_gm)
            and await viewable(s.map_id)
        ):
            where = {
                "marker_id": None,
                "map_id": s.map_id,
                "x": s.x,
                "y": s.y,
                "place": None,
            }
        out.append(
            {
                "id": s.id,
                "party_id": s.party_id,
                "session_id": s.session_id,
                "days_on_road": s.days_on_road,
                "jumped": s.jumped,
                "after_session_number": s.after_session_number,
                **where,
            }
        )
    return out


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
    """ "Where did the party end…?" (IS-077): a stop at a marker, or at a
    point on a map. The party, the session, the marker and the map must all
    be this campaign's."""
    await _party_or_404(db, campaign_id, party_id)
    if body.marker_id is not None:
        await _marker_or_404(db, campaign_id, body.marker_id)
    if body.map_id is not None:
        await _map_or_404(db, campaign_id, body.map_id)
    if body.session_id is not None:
        from app.models.session import Session

        session = await db.get(Session, body.session_id)
        if session is None or session.campaign_id != campaign_id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="That session isn't in this campaign.",
            )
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
            jumped=body.jumped,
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
        "jumped": stop.jumped,
    }


@router.post("/{campaign_id}/parties/{party_id}/trail/{stop_id}/move")
async def move_trail_stop(
    campaign_id: uuid.UUID,
    party_id: uuid.UUID,
    stop_id: uuid.UUID,
    body: TrailMoveIn,
    _current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[uuid.UUID]:
    """Move a stop one place earlier or later among its session's stops (GM,
    #1275). Answers the ids of that session's stops in their new order. A
    stop of another party, or another campaign's, is a 404."""
    await _party_or_404(db, campaign_id, party_id)
    stop = await map_service.get_trail_stop(db, stop_id)
    if stop is None or stop.party_id != party_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that. Check the link and try again.",
        )
    try:
        group = await map_service.move_trail_stop(db, stop, body.direction)
    except MapError as exc:
        _raise(exc)
    await db.commit()
    return [s.id for s in group]


@router.delete(
    "/{campaign_id}/parties/{party_id}/trail/{stop_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_trail_stop(
    campaign_id: uuid.UUID,
    party_id: uuid.UUID,
    stop_id: uuid.UUID,
    _current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """Remove a stop from a party's trail (GM only). A stop of another party,
    or another campaign's, is a 404."""
    await _party_or_404(db, campaign_id, party_id)
    stop = await map_service.get_trail_stop(db, stop_id)
    if stop is None or stop.party_id != party_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that. Check the link and try again.",
        )
    await db.delete(stop)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
