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

from sqlalchemy import and_, delete, exists, func, select, update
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
from app.models.party import Party
from app.models.session import Session, SessionStatus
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
    """The campaign's atlases that are not in the bin."""
    rows = await db.execute(
        select(Atlas)
        .options(selectinload(Atlas.audience_people))
        .where(Atlas.campaign_id == campaign_id, Atlas.deleted_at.is_(None))
        .order_by(Atlas.created_at)
    )
    return list(rows.scalars().all())


async def get_atlas(
    db: AsyncSession, atlas_id: uuid.UUID, *, include_deleted: bool = False
) -> Atlas | None:
    """An atlas, or ``None`` when there is none or it is in the bin.
    ``include_deleted`` is the opt-in of the bin's own routes."""
    query = (
        select(Atlas)
        .options(selectinload(Atlas.audience_people))
        .where(Atlas.id == atlas_id)
    )
    if not include_deleted:
        query = query.where(Atlas.deleted_at.is_(None))
    rows = await db.execute(query)
    return rows.scalar_one_or_none()


async def update_atlas(
    db: AsyncSession,
    atlas: Atlas,
    *,
    name: str | None = None,
    audience: Audience | None = None,
    root_map_id: uuid.UUID | None = None,
) -> Atlas:
    """Rename an atlas, change who sees it, or name its first map. The new
    root must be a live map of this atlas (:class:`MapError`)."""
    if name is not None:
        atlas.name = name
    if audience is not None:
        atlas.audience_kind = audience.kind
        atlas.audience_user_id = audience.user_id
        atlas.audience_party_id = audience.party_id
        await _set_people(db, atlas, AtlasAudiencePerson, audience)
    if root_map_id is not None:
        root = await get_map(db, root_map_id)
        if root is None or root.atlas_id != atlas.id:
            raise MapError("The first map has to be a map in this atlas.")
        atlas.root_map_id = root_map_id
    await db.flush()
    return atlas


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
    """Make a map. :class:`MapError` for a parent marker that isn't on a live
    map in this campaign."""
    if parent_marker_id is not None:
        await _marker_to_open_from(db, campaign_id, parent_marker_id)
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


def _map_is_live():
    """A map that is not in the bin, in an atlas that is not in the bin: a
    binned atlas hides all its maps."""
    return and_(
        Map.deleted_at.is_(None),
        ~exists().where(Atlas.id == Map.atlas_id, Atlas.deleted_at.is_not(None)),
    )


async def get_map(
    db: AsyncSession, map_id: uuid.UUID, *, include_deleted: bool = False
) -> Map | None:
    """A map, or ``None`` when there is none or it (or its atlas) is in the
    bin. Every read of a map goes through here, so the bin hides it from the
    picture and the tiles, its markers, links and trail, and a page's "On the
    map" at once. ``include_deleted`` is the opt-in of the bin's own routes."""
    query = (
        select(Map).options(selectinload(Map.audience_people)).where(Map.id == map_id)
    )
    if not include_deleted:
        query = query.where(_map_is_live())
    rows = await db.execute(query)
    return rows.scalar_one_or_none()


async def list_maps(db: AsyncSession, atlas_id: uuid.UUID) -> list[Map]:
    rows = await db.execute(
        select(Map)
        .options(selectinload(Map.audience_people))
        .where(Map.atlas_id == atlas_id, _map_is_live())
        .order_by(Map.created_at)
    )
    return list(rows.scalars().all())


async def _descendant_map_ids(db: AsyncSession, map_id: uuid.UUID) -> set[uuid.UUID]:
    """*map_id* and every map reached from it through opening markers
    (``Map.parent_marker_id``), binned ones included."""
    seen = {map_id}
    frontier = {map_id}
    while frontier:
        rows = await db.execute(
            select(Map.id)
            .join(MapMarker, MapMarker.id == Map.parent_marker_id)
            .where(MapMarker.map_id.in_(frontier))
        )
        frontier = {r for r in rows.scalars().all() if r not in seen}
        seen |= frontier
    return seen


async def _marker_to_open_from(
    db: AsyncSession, campaign_id: uuid.UUID, marker_id: uuid.UUID
) -> MapMarker:
    """The marker a map is to open from: this campaign's, on a live map."""
    marker = await get_marker(db, marker_id)
    host = await get_map(db, marker.map_id) if marker is not None else None
    if host is None or host.campaign_id != campaign_id:
        raise MapError("That marker isn't on a map in this campaign.")
    return marker


async def update_map(
    db: AsyncSession,
    map_: Map,
    fields: set[str],
    *,
    name: str | None = None,
    scale_label: str | None = None,
    audience: Audience | None = None,
    parent_marker_id: uuid.UUID | None = None,
    picture_refusal_seen: bool = False,
) -> Map:
    """Change the *fields* named (so that an explicit ``None`` clears
    ``scale_label`` or ``parent_marker_id``). A new parent marker has to be
    this campaign's, on a live map, and not on this map or one inside it
    (:class:`MapError`): a map cannot open from itself."""
    if "name" in fields and name is not None:
        map_.name = name
    if "scale_label" in fields:
        map_.scale_label = scale_label
    if audience is not None:
        map_.audience_kind = audience.kind
        map_.audience_user_id = audience.user_id
        map_.audience_party_id = audience.party_id
        await _set_people(db, map_, MapAudiencePerson, audience)
    if "parent_marker_id" in fields:
        if parent_marker_id is not None:
            marker = await _marker_to_open_from(db, map_.campaign_id, parent_marker_id)
            if marker.map_id in await _descendant_map_ids(db, map_.id):
                raise MapError(
                    "A map can't open from a marker on itself or on a map inside it."
                )
        map_.parent_marker_id = parent_marker_id
    if picture_refusal_seen and map_.tiles_status == "ready":
        map_.tiles_failure_reason = None
    await db.flush()
    return map_


async def trash(
    db: AsyncSession, row: Atlas | Map, *, deleted_by: uuid.UUID | None
) -> None:
    """Move an atlas or a map to the bin. Nothing is deleted: the markers, the
    picture and its tiles stay until the purge."""
    row.deleted_at = datetime.now(timezone.utc)
    row.deleted_by_id = deleted_by
    await db.flush()


async def restore(db: AsyncSession, row: Atlas | Map) -> None:
    row.deleted_at = None
    row.deleted_by_id = None
    await db.flush()


async def list_trashed(
    db: AsyncSession, campaign_id: uuid.UUID
) -> tuple[list[Atlas], list[Map]]:
    """What the campaign's bin holds: binned atlases, and binned maps in an
    atlas that is not itself binned (a map inside a binned atlas comes back
    with the atlas)."""
    atlases = await db.execute(
        select(Atlas)
        .options(selectinload(Atlas.audience_people))
        .where(Atlas.campaign_id == campaign_id, Atlas.deleted_at.is_not(None))
        .order_by(Atlas.deleted_at)
    )
    maps = await db.execute(
        select(Map)
        .options(selectinload(Map.audience_people))
        .where(
            Map.campaign_id == campaign_id,
            Map.deleted_at.is_not(None),
            ~exists().where(Atlas.id == Map.atlas_id, Atlas.deleted_at.is_not(None)),
        )
        .order_by(Map.deleted_at)
    )
    return list(atlases.scalars().all()), list(maps.scalars().all())


async def purge_trashed(
    db: AsyncSession, retention_days: int, now: datetime
) -> tuple[list[Atlas | Map], list[tuple[uuid.UUID, uuid.UUID]]]:
    """Delete the atlases and maps whose grace period is over. Returns the
    rows deleted and ``(campaign_id, map_id)`` for every map whose files are
    to be removed (after the commit). **Does not commit.**

    A trail stop with neither a marker nor a map left would break
    ``ck_trail_stops_where`` when the FKs set them NULL, so the stops that
    stand on a purged map, or on a marker of one, are deleted first."""
    from app.services import trash_service

    # Atlases first, so an atlas and a map inside it are always locked in the
    # same order.
    kept: dict[type, list] = {Atlas: [], Map: []}
    for model, found in kept.items():
        ids, _ = await trash_service.due_ids(db, model, retention_days, now)
        for row_id in ids:
            row = await trash_service.lock_if_due(
                db, model, row_id, retention_days, now
            )
            if row is not None:
                found.append(row)
    atlases, maps = kept[Atlas], kept[Map]
    if not atlases and not maps:
        return [], []

    atlas_ids = [a.id for a in atlases]
    gone: dict[uuid.UUID, Map] = {m.id: m for m in maps}
    if atlas_ids:
        inside = await db.execute(select(Map).where(Map.atlas_id.in_(atlas_ids)))
        for m in inside.scalars().all():
            gone[m.id] = m
    gone_ids = list(gone)
    if gone_ids:
        on_these = select(MapMarker.id).where(MapMarker.map_id.in_(gone_ids))
        await db.execute(
            delete(TrailStop).where(
                (TrailStop.map_id.in_(gone_ids)) | (TrailStop.marker_id.in_(on_these))
            )
        )
    files = [(m.campaign_id, m.id) for m in gone.values()]
    rows: list[Atlas | Map] = [*atlases, *maps]
    # Bulk deletes, so the database's own cascades do the rest.
    if gone_ids:
        await db.execute(delete(Map).where(Map.id.in_(gone_ids)))
    if atlas_ids:
        await db.execute(delete(Atlas).where(Atlas.id.in_(atlas_ids)))
    await db.flush()
    return rows, files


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
    page already polls on (§4). A map that had a picture keeps it until the
    new one has passed, though its tiles and thumbnail answer 404 while it is
    "cutting"; if the new one fails, the page says why and the old one stays.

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

    from app.tasks.map_tiles import refuse_upload, restore_imported_map

    try:
        await enqueue(restore_imported_map, str(map_.id))
    except Exception:  # noqa: BLE001 — the broker is down; told on the map
        logger.warning("Could not queue the check of map %s's upload", map_.id)
        files_service.uploaded_map_path(map_.campaign_id, map_.id).unlink(
            missing_ok=True
        )
        refuse_upload(map_, "The server couldn't start checking that picture.")
        await db.commit()
    return map_


# ── Markers ──────────────────────────────────────────────────────────────────


#: Further out than any map reaches: a picture's side is 16,384 at most.
FURTHEST = 1_000_000


def _check_position(*coordinates: float | None) -> None:
    """:class:`MapError` for a position no map has: not a number, endless, or
    so far out that nobody could get to it. ``None`` is no position."""
    for value in coordinates:
        # NaN compares false with everything, so it is refused here too.
        if value is not None and not abs(value) <= FURTHEST:
            raise MapError("That position isn't on the map.")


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
    """Place a marker. :class:`MapError` for a position no map has."""
    _check_position(x, y)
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


async def update_marker(
    db: AsyncSession,
    marker: MapMarker,
    changes: dict,
    *,
    audience: Audience | None = None,
) -> MapMarker:
    """Apply *changes* (column name to value; a ``None`` value clears) to a
    marker, and *audience* when one is given. The route has decided who may
    change what. :class:`MapError` for a position no map has."""
    _check_position(changes.get("x"), changes.get("y"))
    for key, value in changes.items():
        setattr(marker, key, value)
    if audience is not None:
        marker.audience_kind = audience.kind
        marker.audience_user_id = audience.user_id
        marker.audience_party_id = audience.party_id
        await _set_people(db, marker, MapMarkerAudiencePerson, audience)
    await db.flush()
    return marker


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
        raise MapError("Players can't see this marker yet.")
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


async def get_link(db: AsyncSession, link_id: uuid.UUID) -> MapLink | None:
    return await db.get(MapLink, link_id)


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
    jumped: bool = False,
    created_by: uuid.UUID | None,
) -> TrailStop:
    if marker_id is None and (map_id is None or x is None or y is None):
        raise MapError("A trail stop needs a marker, or a map and a position.")
    if marker_id is not None:
        # The stop keeps the marker's place as well as the marker (#1263): the
        # marker may be removed later, and the stop must still stand somewhere.
        marker = await get_marker(db, marker_id)
        if marker is None:
            raise MapError("That marker isn't there.")
        map_id, x, y = marker.map_id, marker.x, marker.y
        marker_audience_kind = marker.audience_kind
    else:
        _check_position(x, y)
        marker_audience_kind = None
    stop = TrailStop(
        party_id=party_id,
        session_id=session_id,
        after_session_number=await _trail_position(db, party_id, session_id),
        marker_id=marker_id,
        marker_audience_kind=marker_audience_kind,
        map_id=map_id,
        x=x,
        y=y,
        days_on_road=days_on_road,
        jumped=jumped,
        created_by=created_by,
        # The time of this call, not the transaction's: stops entered in one
        # transaction would otherwise tie, and their order is the trail's.
        created_at=datetime.now(timezone.utc),
    )
    db.add(stop)
    await db.flush()
    return stop


async def remove_marker(db: AsyncSession, marker: MapMarker) -> None:
    """Delete a marker. The stops that stand at it keep its place (#1263), and
    with it who could see the marker *now*: written here, just before the
    delete, so a marker narrowed or revealed since the stop was made leaves the
    stop no more visible than the marker was."""
    await db.execute(
        update(TrailStop)
        .where(TrailStop.marker_id == marker.id)
        .values(marker_audience_kind=marker.audience_kind)
    )
    await db.delete(marker)
    await db.flush()


async def get_trail_stop(db: AsyncSession, stop_id: uuid.UUID) -> TrailStop | None:
    return await db.get(TrailStop, stop_id)


#: The sessions a stop "between sessions" can come after: the ones played, as
#: the "Where did the party end up?" form lists them.
PLAYED = (SessionStatus.completed, SessionStatus.in_progress)


async def _trail_position(
    db: AsyncSession, party_id: uuid.UUID, session_id: uuid.UUID | None
) -> int | None:
    """``after_session_number`` for a new stop (#1269): its session's number,
    or, between sessions, the number of the last session the party's campaign
    has played. None before the first."""
    if session_id is not None:
        return await db.scalar(select(Session.number).where(Session.id == session_id))
    return await db.scalar(
        select(func.max(Session.number))
        .join(Party, Party.campaign_id == Session.campaign_id)
        .where(Party.id == party_id, Session.status.in_(PLAYED))
    )


def trail_order():
    """The trail's order (#1269): by the session a stop comes after, a
    session's own stops before those made between it and the next, then where
    a GM moved it in that group (#1275), then as they were entered."""
    return (
        TrailStop.after_session_number.asc().nulls_first(),
        TrailStop.session_id.is_(None),
        TrailStop.position.asc().nulls_last(),
        TrailStop.created_at,
        TrailStop.id,
    )


def _group(stop: TrailStop) -> tuple:
    """The stops a stop can move among: its session's own, or those between
    the same two sessions."""
    return (stop.after_session_number, stop.session_id is None)


async def move_trail_stop(
    db: AsyncSession, stop: TrailStop, direction: str
) -> list[TrailStop]:
    """Move *stop* one place earlier or later among its group (#1275), and
    number the whole group so the order holds. A stop does not leave its
    session: that is where the trail puts it."""
    trail = await list_trail(db, stop.party_id)
    group = [s for s in trail if _group(s) == _group(stop)]
    at = next(i for i, s in enumerate(group) if s.id == stop.id)
    to = at - 1 if direction == "earlier" else at + 1
    if not 0 <= to < len(group):
        raise MapError(
            "It's already the first stop of its session."
            if direction == "earlier"
            else "It's already the last stop of its session."
        )
    group[at], group[to] = group[to], group[at]
    for i, s in enumerate(group):
        s.position = i
    await db.flush()
    return group


async def list_trail(db: AsyncSession, party_id: uuid.UUID) -> list[TrailStop]:
    rows = await db.execute(
        select(TrailStop).where(TrailStop.party_id == party_id).order_by(*trail_order())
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
    "get_link",
    "get_trail_stop",
    "list_trashed",
    "purge_trashed",
    "remove_marker",
    "restore",
    "trash",
    "update_atlas",
    "update_map",
    "update_marker",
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
