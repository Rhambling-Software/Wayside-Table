"""Who sees an atlas, a map, or a marker (lane 8 PR 6, #734, §3.9).

The same model as a wiki page's own (:mod:`app.services.wiki_audience`):
lane 7's audience (``table``, ``party``, ``mine``, ``chosen`` or ``gm``; a GM
is inside every one). **A map narrower than the table is a private file**
(W7): its image and its tiles are served only through
``app.routers.maps``'s private-files routes, which call :func:`may_view_map`
on every request — never through nginx's public ``/media/`` alias, which
never sees a map at all (everything here lives under
``media_root/private/...``, :mod:`app.services.files_service`).

A reader needs to be inside **both** the map's own audience and its atlas's:
an atlas can be narrower than the individual maps chained under it (a
GM-only atlas of prep maps, say), and a map can be narrower than its atlas
too (one map in an otherwise open atlas that a party hasn't found yet). A
marker is read inside its map's audience as well as its own, the same
intersection a wiki page's blocks are read inside the page's.
"""

from __future__ import annotations

from typing import Iterable

from app.models.map import (
    Atlas,
    AtlasAudiencePerson,
    Map,
    MapAudiencePerson,
    MapMarker,
    MapMarkerAudiencePerson,
)
from app.services.audience_service import Audience, PeopleTable, Viewer, audience_of

#: The people tables, for anything that needs :func:`app.services.audience_service.sql_can_see`.
ATLAS_PEOPLE = PeopleTable(model=AtlasAudiencePerson, owner="atlas_id")
MAP_PEOPLE = PeopleTable(model=MapAudiencePerson, owner="map_id")
MARKER_PEOPLE = PeopleTable(model=MapMarkerAudiencePerson, owner="marker_id")


def _audience(row, people: Iterable | None) -> Audience:
    if people is None:
        people = row.__dict__.get("audience_people") or ()
    return audience_of(
        row.audience_kind,
        row.audience_user_id,
        people,
        party_id=row.audience_party_id,
    )


def atlas_audience(atlas: Atlas, people: Iterable | None = None) -> Audience:
    return _audience(atlas, people)


def map_audience(map_: Map, people: Iterable | None = None) -> Audience:
    return _audience(map_, people)


def marker_audience(marker: MapMarker, people: Iterable | None = None) -> Audience:
    return _audience(marker, people)


def may_view_atlas(viewer: Viewer, atlas: Atlas) -> bool:
    if not viewer.is_member:
        return False
    return viewer.can_see(atlas_audience(atlas))


def may_view_map(viewer: Viewer, map_: Map, atlas: Atlas) -> bool:
    """Whether *viewer* may open this map at all — its metadata, its image,
    and every tile. Both this map's own audience and its atlas's, since
    either can be the narrower one (module docstring)."""
    if not viewer.is_member:
        return False
    return viewer.can_see(map_audience(map_), atlas_audience(atlas))


def may_view_marker(viewer: Viewer, marker: MapMarker, map_: Map, atlas: Atlas) -> bool:
    """A marker is read inside its map's audience too — the same
    intersection a wiki page's blocks are read inside the page's."""
    if not may_view_map(viewer, map_, atlas):
        return False
    return viewer.can_see(marker_audience(marker))


__all__ = [
    "ATLAS_PEOPLE",
    "MAP_PEOPLE",
    "MARKER_PEOPLE",
    "atlas_audience",
    "map_audience",
    "marker_audience",
    "may_view_atlas",
    "may_view_map",
    "may_view_marker",
]
