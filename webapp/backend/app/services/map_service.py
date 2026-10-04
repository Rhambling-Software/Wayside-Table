"""The map's server: atlases, maps, markers, links and trail stops (lane 8
PR 6, #734, §3.9).

**Privacy (W7).** A map's image and its tiles are private files, stored and
served exactly the way a handout's attachment is
(:mod:`app.services.files_service`): under ``media_root/private/...``, never
reachable through nginx's public ``/media/`` alias, and handed out only
through ``app.routers.maps``'s download routes, which call
:func:`app.services.map_audience.may_view_map` on every request. Every read
in this module goes through that same audience check — there is no path here
that hands back a map, a marker or a tile address without it.

**Reveal with undo (§3.9).** Only a ``gm``-audience marker is ever revealed
— the drawing's own rule — so :func:`undo_reveal_marker` always narrows back
to exactly ``gm``, with nothing else to remember (see
``app.models.map.MapMarker``'s docstring).

**The tiling task** is published through :func:`app.enqueue.enqueue`
(#850): never a direct Celery publish from this ``async def`` module.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.enqueue import enqueue
from app.models.audience import AUDIENCE_GM
from app.models.map import (
    Atlas,
    AtlasAudiencePerson,
    Map,
    MapAudiencePerson,
    MapLink,
    MapMarker,
    MapMarkerAudiencePerson,
    TrailStop,
)
from app.services import files_service
from app.services.audience_service import Audience

logger = logging.getLogger(__name__)


class MapError(ValueError):
    """A map action that cannot be done as asked (422)."""


# ── Atlases ──────────────────────────────────────────────────────────────────


async def create_atlas(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    name: str,
    audience: Audience,
    *,
    created_by: uuid.UUID | None,
) -> Atlas:
    atlas = Atlas(
        campaign_id=campaign_id,
        name=name,
        audience_kind=audience.kind,
        audience_user_id=audience.user_id,
        audience_party_id=audience.party_id,
        created_by=created_by,
        audience_people=[],
    )
    db.add(atlas)
    await db.flush()
    await _set_people(db, atlas, AtlasAudiencePerson, audience)
    return atlas


async def list_atlases(db: AsyncSession, campaign_id: uuid.UUID) -> list[Atlas]:
    rows = await db.execute(
        select(Atlas)
        .options(selectinload(Atlas.audience_people))
        .where(Atlas.campaign_id == campaign_id)
        .order_by(Atlas.created_at)
    )
    return list(rows.scalars().all())


async def get_atlas(db: AsyncSession, atlas_id: uuid.UUID) -> Atlas | None:
    rows = await db.execute(
        select(Atlas)
        .options(selectinload(Atlas.audience_people))
        .where(Atlas.id == atlas_id)
    )
    return rows.scalar_one_or_none()


# ── Maps ─────────────────────────────────────────────────────────────────────


async def create_map(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    atlas_id: uuid.UUID,
    name: str,
    audience: Audience,
    *,
    parent_marker_id: uuid.UUID | None = None,
    scale_label: str | None = None,
    created_by: uuid.UUID | None,
) -> Map:
    map_ = Map(
        campaign_id=campaign_id,
        atlas_id=atlas_id,
        parent_marker_id=parent_marker_id,
        name=name,
        scale_label=scale_label,
        audience_kind=audience.kind,
        audience_user_id=audience.user_id,
        audience_party_id=audience.party_id,
        created_by=created_by,
        audience_people=[],
    )
    db.add(map_)
    await db.flush()
    await _set_people(db, map_, MapAudiencePerson, audience)
    return map_


async def get_map(db: AsyncSession, map_id: uuid.UUID) -> Map | None:
    rows = await db.execute(
        select(Map).options(selectinload(Map.audience_people)).where(Map.id == map_id)
    )
    return rows.scalar_one_or_none()


async def list_maps(db: AsyncSession, atlas_id: uuid.UUID) -> list[Map]:
    rows = await db.execute(
        select(Map)
        .options(selectinload(Map.audience_people))
        .where(Map.atlas_id == atlas_id)
        .order_by(Map.created_at)
    )
    return list(rows.scalars().all())


async def upload_map_image(db: AsyncSession, map_: Map, upload) -> Map:
    """Take *upload* (the route's ``UploadFile``) as *map_*'s picture to be,
    and ask the worker to check it and cut its tiles (#1074). **Commits.**

    The picture is not decoded here. Checking a map's picture takes memory
    by its pixels, and a legitimate 70 MB map took more than the backend has
    (``files_service``, "A map's picture is checked in the worker"). So the
    upload is copied to disk in pieces, beside where the map's image lives,
    and the worker checks it there, exactly as it does a picture that came
    in an import. What can be told without decoding is told now, as
    :class:`MapError`: the size cap, the type by its first bytes, and the
    pixels by its header.

    The map answers "cutting" until the worker is done, which is what its
    page already polls on (§4). A map that had a picture keeps it, and keeps
    showing it, until the new one has passed; if the new one fails, the
    page says why and the old one stays.

    The row is committed before the task is queued, so the worker never
    finishes ahead of a "cutting" that would then be written over its
    "ready". If the task cannot be queued the map says so, and the file that
    was waiting is removed.
    """
    try:
        await asyncio.to_thread(
            files_service.store_uploaded_map,
            upload.file,
            getattr(upload, "size", None),
            map_.campaign_id,
            map_.id,
        )
    except files_service.AttachmentError as exc:
        raise MapError(str(exc)) from exc
    except asyncio.CancelledError:
        # The client went away while the copy ran. The thread finished the
        # copy and renamed the file into place, but the row is not committed
        # and no task is queued, so the file would sit unread (#1078 fix 8).
        # Remove it. If it is already gone, or the delete loses a race with a
        # retry, the hourly sweep (fix 3) is the backstop.
        files_service.uploaded_map_path(map_.campaign_id, map_.id).unlink(
            missing_ok=True
        )
        raise

    # A picture that came in an import and is still waiting for the worker
    # to check it (#991) is not this map's picture any more: the GM has
    # just given it one. Removed, so the check finds nothing to put in its
    # place.
    files_service.imported_map_path(map_.campaign_id, map_.id).unlink(missing_ok=True)

    map_.tiles_status = "cutting"
    map_.tiles_failure_reason = None
    await db.commit()

    from app.tasks.map_tiles import restore_imported_map, uploaded_words

    try:
        await enqueue(restore_imported_map, str(map_.id))
    except Exception:  # noqa: BLE001 — the broker is down; told on the map
        logger.warning("Could not queue the check of map %s's upload", map_.id)
        files_service.uploaded_map_path(map_.campaign_id, map_.id).unlink(
            missing_ok=True
        )
        map_.tiles_status = "failed"
        map_.tiles_failure_reason = uploaded_words(
            "The server couldn't start checking that picture.",
            had_picture=map_.image_path is not None,
        )
        await db.commit()
    return map_


# ── Markers ──────────────────────────────────────────────────────────────────


async def create_marker(
    db: AsyncSession,
    map_id: uuid.UUID,
    *,
    x: float,
    y: float,
    kind: str,
    label: str,
    audience: Audience,
    line: str | None = None,
    lore_entry_id: uuid.UUID | None = None,
    child_map_id: uuid.UUID | None = None,
    org_entry_id: uuid.UUID | None = None,
    created_by: uuid.UUID | None,
) -> MapMarker:
    marker = MapMarker(
        map_id=map_id,
        x=x,
        y=y,
        kind=kind,
        label=label,
        line=line,
        lore_entry_id=lore_entry_id,
        child_map_id=child_map_id,
        org_entry_id=org_entry_id,
        audience_kind=audience.kind,
        audience_user_id=audience.user_id,
        audience_party_id=audience.party_id,
        created_by=created_by,
        audience_people=[],
    )
    db.add(marker)
    await db.flush()
    await _set_people(db, marker, MapMarkerAudiencePerson, audience)
    return marker


async def list_markers(db: AsyncSession, map_id: uuid.UUID) -> list[MapMarker]:
    rows = await db.execute(
        select(MapMarker)
        .options(selectinload(MapMarker.audience_people))
        .where(MapMarker.map_id == map_id)
        .order_by(MapMarker.created_at)
    )
    return list(rows.scalars().all())


async def get_marker(db: AsyncSession, marker_id: uuid.UUID) -> MapMarker | None:
    rows = await db.execute(
        select(MapMarker)
        .options(selectinload(MapMarker.audience_people))
        .where(MapMarker.id == marker_id)
    )
    return rows.scalar_one_or_none()


async def reveal_marker(
    db: AsyncSession, marker: MapMarker, audience: Audience
) -> MapMarker:
    """Widen a GM-only marker to *audience* (§3.9's "Reveal it…").

    :class:`MapError` for anything but a ``gm``-audience marker (module and
    model docstrings: only a GM-only marker is ever revealed, which is what
    makes the undo unambiguous).
    """
    if marker.audience_kind != AUDIENCE_GM:
        raise MapError("Only a GM-only marker can be revealed.")
    marker.audience_kind = audience.kind
    marker.audience_user_id = audience.user_id
    marker.audience_party_id = audience.party_id
    marker.revealed_at = datetime.now(timezone.utc)
    await _set_people(db, marker, MapMarkerAudiencePerson, audience)
    await db.flush()
    return marker


async def undo_reveal_marker(db: AsyncSession, marker: MapMarker) -> MapMarker:
    """Narrow a revealed marker straight back to ``gm`` (§3.9's undo)."""
    if marker.revealed_at is None:
        raise MapError("This marker has not been revealed.")
    marker.audience_kind = AUDIENCE_GM
    marker.audience_user_id = None
    marker.audience_party_id = None
    marker.revealed_at = None
    await _set_people(db, marker, MapMarkerAudiencePerson, Audience(AUDIENCE_GM))
    await db.flush()
    return marker


# ── Links ────────────────────────────────────────────────────────────────────


async def create_link(
    db: AsyncSession,
    from_marker_id: uuid.UUID,
    to_marker_id: uuid.UUID,
    *,
    note: str | None = None,
    audience_kind: str = "table",
) -> MapLink:
    link = MapLink(
        from_marker_id=from_marker_id,
        to_marker_id=to_marker_id,
        note=note,
        audience_kind=audience_kind,
    )
    db.add(link)
    await db.flush()
    return link


async def list_links_for_markers(
    db: AsyncSession, marker_ids: list[uuid.UUID]
) -> list[MapLink]:
    if not marker_ids:
        return []
    rows = await db.execute(
        select(MapLink).where(
            (MapLink.from_marker_id.in_(marker_ids))
            | (MapLink.to_marker_id.in_(marker_ids))
        )
    )
    return list(rows.scalars().all())


# ── Trail stops ──────────────────────────────────────────────────────────────


async def add_trail_stop(
    db: AsyncSession,
    party_id: uuid.UUID,
    *,
    session_id: uuid.UUID | None = None,
    marker_id: uuid.UUID | None = None,
    map_id: uuid.UUID | None = None,
    x: float | None = None,
    y: float | None = None,
    days_on_road: int | None = None,
    created_by: uuid.UUID | None,
) -> TrailStop:
    if marker_id is None and (map_id is None or x is None or y is None):
        raise MapError("A trail stop needs a marker, or a map and a position.")
    stop = TrailStop(
        party_id=party_id,
        session_id=session_id,
        marker_id=marker_id,
        map_id=map_id,
        x=x,
        y=y,
        days_on_road=days_on_road,
        created_by=created_by,
    )
    db.add(stop)
    await db.flush()
    return stop


async def list_trail(db: AsyncSession, party_id: uuid.UUID) -> list[TrailStop]:
    rows = await db.execute(
        select(TrailStop)
        .where(TrailStop.party_id == party_id)
        .order_by(TrailStop.created_at)
    )
    return list(rows.scalars().all())


# ── Helpers ──────────────────────────────────────────────────────────────────


async def _set_people(db: AsyncSession, owner, model, audience: Audience) -> None:
    """Replace *owner*'s named people with *audience*'s (module pattern
    shared by the atlas, map and marker audiences).

    Assigns the relationship directly rather than a raw ``DELETE`` plus
    ``db.add`` (lane 8 PR 5's ``handout_service.create_reveal`` comment on
    ``MissingGreenlet``): *owner*'s ``audience_people`` must already be
    loaded (a freshly created row's is empty by default; every read path
    here loads it with ``selectinload``), so the collection in memory and
    the rows on disk never disagree, and a reader built from *owner*
    straight after this call sees the people it just wrote without a
    re-fetch.
    """
    people = []
    if audience.kind == "chosen":
        for user_id in sorted(audience.user_ids):
            people.append(model(user_id=user_id))
        for character_id in sorted(audience.character_ids):
            people.append(model(character_id=character_id))
    owner.audience_people = people
    await db.flush()


__all__ = [
    "MapError",
    "add_trail_stop",
    "create_atlas",
    "create_link",
    "create_map",
    "create_marker",
    "get_atlas",
    "get_map",
    "get_marker",
    "list_atlases",
    "list_links_for_markers",
    "list_markers",
    "list_maps",
    "list_trail",
    "reveal_marker",
    "undo_reveal_marker",
    "upload_map_image",
]
