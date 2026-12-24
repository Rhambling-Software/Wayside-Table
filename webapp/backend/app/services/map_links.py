"""Which of the pages, maps and markers a map row names its reader may open
(#1698).

An atlas names its first map, a map the marker it opens from, and a marker a
page, a holding and a map it zooms to. Each of those has an audience of its own,
which can be narrower than the row's: a marker for the whole table may stand
for a page only the GMs may read. The label is what the table was shown; the id
says there is something behind it. So a reader who is not a GM gets an id only
for what they could open, and null for the rest. A GM gets every id as stored,
one in the bin included, so that a link can still be repaired.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.map import Atlas, Map, MapMarker
from app.services import handout_service, map_audience, wiki_audience
from app.services.audience_service import Viewer


@dataclass(frozen=True)
class Links:
    """What one reader may be told of. ``everything`` is a GM's."""

    everything: bool = False
    pages: frozenset[uuid.UUID] = field(default_factory=frozenset)
    maps: frozenset[uuid.UUID] = field(default_factory=frozenset)
    markers: frozenset[uuid.UUID] = field(default_factory=frozenset)

    def page(self, id_: uuid.UUID | None) -> uuid.UUID | None:
        return id_ if self.everything or id_ in self.pages else None

    def map(self, id_: uuid.UUID | None) -> uuid.UUID | None:
        return id_ if self.everything or id_ in self.maps else None

    def marker(self, id_: uuid.UUID | None) -> uuid.UUID | None:
        return id_ if self.everything or id_ in self.markers else None


#: For the routes only a GM may call.
GM = Links(everything=True)


async def for_reader(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    viewer: Viewer,
    *,
    atlases: Iterable[Atlas] = (),
    maps: Iterable[Map] = (),
    markers: Iterable[MapMarker] = (),
) -> Links:
    """What *viewer* may be told these rows link to, in at most a handful of
    queries however many rows there are."""
    if viewer.is_gm:
        return GM
    markers = list(markers)
    return Links(
        pages=await _pages(
            db,
            campaign_id,
            viewer,
            _ids(markers, "lore_entry_id") | _ids(markers, "org_entry_id"),
        ),
        maps=await _maps(
            db,
            campaign_id,
            viewer,
            _ids(atlases, "root_map_id") | _ids(markers, "child_map_id"),
        ),
        markers=await _markers(db, campaign_id, viewer, _ids(maps, "parent_marker_id")),
    )


def _ids(rows: Iterable, column: str) -> set[uuid.UUID]:
    return {id_ for row in rows if (id_ := getattr(row, column)) is not None}


async def _pages(db, campaign_id, viewer, ids) -> frozenset[uuid.UUID]:
    if not ids:
        return frozenset()
    seen = await wiki_audience.visible_page_ids(db, viewer, ids)
    if ids - seen:
        # A handout shown to this reader opens its page too (#916).
        shown = await handout_service.list_revealed_to(db, campaign_id, viewer)
        seen |= ids & {entry.id for _reveal, entry in shown}
    return frozenset(seen)


async def _maps(db, campaign_id, viewer, ids) -> frozenset[uuid.UUID]:
    if not ids:
        return frozenset()
    rows = await db.execute(
        select(Map, Atlas)
        .join(Atlas, Atlas.id == Map.atlas_id)
        .options(selectinload(Map.audience_people), selectinload(Atlas.audience_people))
        .where(
            Map.id.in_(ids),
            Map.campaign_id == campaign_id,
            Map.deleted_at.is_(None),
            Atlas.deleted_at.is_(None),
        )
    )
    return frozenset(
        m.id for m, atlas in rows.all() if map_audience.may_view_map(viewer, m, atlas)
    )


async def _markers(db, campaign_id, viewer, ids) -> frozenset[uuid.UUID]:
    if not ids:
        return frozenset()
    rows = await db.execute(
        select(MapMarker, Map, Atlas)
        .join(Map, Map.id == MapMarker.map_id)
        .join(Atlas, Atlas.id == Map.atlas_id)
        .options(
            selectinload(MapMarker.audience_people),
            selectinload(Map.audience_people),
            selectinload(Atlas.audience_people),
        )
        .where(
            MapMarker.id.in_(ids),
            Map.campaign_id == campaign_id,
            Map.deleted_at.is_(None),
            Atlas.deleted_at.is_(None),
        )
    )
    return frozenset(
        marker.id
        for marker, m, atlas in rows.all()
        if map_audience.may_view_marker(viewer, marker, m, atlas)
    )
