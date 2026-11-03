"""The map in a campaign's export, and back in on import (#991 part 2; export
schema 18).

One section of ``data.json``, ``atlas``, holding five lists: ``atlases``,
``maps``, ``markers``, ``links`` (travel links between markers, which may be
on different maps) and ``trail`` (each party's stops). Before schema 18 no
part of the map travelled at all.

**What goes out.** Every atlas, map, marker and link of the campaign, and
every stop of every party the file carries. Rows name each other by keys the
export gives them; a marker names its page, its organisation's page and the
map it zooms into the same way, a stop its party and its session. Each map's
**original image** travels, under ``media/maps/``. **Tiles do not**: they are
cut again on the new server. An audience goes out by kind; a party other than
the main one goes out as the GMs' (the import has one party to give it), and
the marker loses its "revealed" with it.

**What comes back in** is a new campaign whose only account is the
importer's:

* ``table`` and ``party`` come back as they were; ``mine``, ``chosen``, a
  kind this server does not know, no audience at all and ``gm`` come back
  as **GMs only**.
  Narrowed, never widened. That is so for an atlas, a map, a marker and a
  link alike.
* **A marker that comes back as the GMs' was never revealed**
  (``revealed_at`` is dropped): "revealed" means "widened from GM-only, and
  can be narrowed back", and there is nothing left to narrow. One the table
  or the party kept keeps its mark, so its Undo still works.
* A reference to something the file does not hold is dropped: a marker's
  page, the map it zooms into, a stop's session. A row that cannot exist
  without what it names is left out: a map with no atlas, a marker with no
  map, a link missing an end, a stop with no party or no place. Nothing is
  ever left pointing at a row of another campaign, because every id written
  is one this import made.
* A map's picture is **not checked here**. Decoding one does not fit in the
  backend (``files_service``), so the import copies it to a holding place
  and the worker checks it once the import has committed
  (``app.tasks.map_tiles.restore_imported_maps``), then cuts its tiles. What
  can be told from the file's first bytes is told here, and refuses the
  import: that it is an image at all. A picture with more pixels than the
  worker checks is left out and listed.

``data.json`` is text anyone can edit, so the section is read into a plan and
checked (:func:`plan`) before anything is written: a shape that is not the
one expected, or a name longer than the map's own forms allow, refuses the
import.
"""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.audience import AUDIENCE_GM, AUDIENCE_PARTY, AUDIENCE_TABLE
from app.models.party import Party
from app.models.session import Session
from app.models.map import (
    MARKER_KINDS,
    Atlas,
    Map,
    MapLink,
    MapMarker,
    TrailStop,
)
from app.services import archive_json as J
from app.services import (
    archive_zip,
    files_archive,
    files_service,
    import_bounds,
    map_service,
)

#: Audiences an import keeps as they are; any other becomes GMs only.
KEPT_ON_IMPORT = (AUDIENCE_TABLE, AUDIENCE_PARTY)

#: The most the map's own forms let a GM write (``AtlasIn``, ``MapIn``,
#: ``MarkerIn`` and ``LinkIn`` in ``app.routers.maps``; a test holds them
#: equal). Every map an export carries is within them, so a file past one was
#: made by hand.
NAME_MAX = 200
SCALE_LABEL_MAX = 200
MARKER_LABEL_MAX = 200
MARKER_LINE_MAX = 2000
LINK_NOTE_MAX = 500

#: The most maps one import brings a picture for. Each picture is a task for
#: the worker, which takes them one at a time and cuts a few hundred to a few
#: thousand tiles from each: at half a minute a map, 200 is under two hours.
#: A file made by hand can name tens of thousands (45,000 of them, each
#: naming one 6 KB entry, would have held the worker for days and written
#: tens of millions of tiles). A campaign has a handful of maps, a very
#: large one a few dozen. Past this the maps still come, with their markers;
#: their pictures are left out and listed.
MAX_MAP_PICTURES = 200


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt is not None else None


# ── Export ───────────────────────────────────────────────────────────────────


def _kind_out(row, main_party: uuid.UUID | None) -> str:
    """A row's audience kind as the export writes it: a party other than the
    main one is the GMs'."""
    kind = row.audience_kind
    party_id = getattr(row, "audience_party_id", None)
    if kind == AUDIENCE_PARTY and party_id is not None and party_id != main_party:
        return AUDIENCE_GM
    return kind


async def export_atlas(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    *,
    lore_key: dict[uuid.UUID, str],
    session_key: dict[uuid.UUID, str],
    party_key: dict[uuid.UUID, str],
    main_party: uuid.UUID | None,
    image_maps: dict[uuid.UUID, uuid.UUID] | None = None,
) -> tuple[dict, list[files_archive.ExportFile]]:
    """``(the "atlas" section, the maps' original images)``. The three
    ``*_key`` maps are the keys the export gave its pages, sessions and
    parties; *lore_key* names the pages in the bin as well, which travel.
    *image_maps* is ``{page id: map id}`` for the pages that show a map as
    their picture (#1279); it goes out as ``page_maps``, ``{page key: map
    key}``, for the maps the file carries."""
    atlases = (
        await db.scalars(
            select(Atlas)
            .where(Atlas.campaign_id == campaign_id, Atlas.deleted_at.is_(None))
            .order_by(Atlas.created_at, Atlas.id)
        )
    ).all()
    atlas_key = {a.id: str(i) for i, a in enumerate(atlases)}
    maps = [
        m
        for m in (
            await db.scalars(
                select(Map)
                .where(Map.campaign_id == campaign_id, Map.deleted_at.is_(None))
                .order_by(Map.created_at, Map.id)
            )
        ).all()
        if m.atlas_id in atlas_key
    ]
    map_key = {m.id: str(i) for i, m in enumerate(maps)}
    # The markers of the maps the file carries, as a join on the campaign and
    # not a list of the maps' ids, which would carry an argument a map; and the
    # same for what hangs off them (#1113).
    marker_ids = (
        select(MapMarker.id)
        .join(Map, Map.id == MapMarker.map_id)
        .join(Atlas, Atlas.id == Map.atlas_id)
        .where(
            Map.campaign_id == campaign_id,
            Atlas.campaign_id == campaign_id,
            # What is in the bin is not exported (#1263): not the atlas, nor
            # its maps, nor the markers on them.
            Map.deleted_at.is_(None),
            Atlas.deleted_at.is_(None),
        )
    )
    markers = (
        (
            await db.scalars(
                select(MapMarker)
                .where(MapMarker.id.in_(marker_ids))
                .order_by(MapMarker.created_at, MapMarker.id)
            )
        ).all()
        if map_key
        else []
    )
    marker_key = {m.id: str(i) for i, m in enumerate(markers)}
    links = (
        (
            await db.scalars(
                select(MapLink)
                .where(
                    MapLink.from_marker_id.in_(marker_ids),
                    MapLink.to_marker_id.in_(marker_ids),
                )
                .order_by(MapLink.id)
            )
        ).all()
        if marker_key
        else []
    )
    stops = (
        (
            await db.scalars(
                select(TrailStop)
                .join(Party, Party.id == TrailStop.party_id)
                .where(Party.campaign_id == campaign_id)
                .order_by(*map_service.trail_order())
            )
        ).all()
        if party_key
        else []
    )

    # A stop's place on the trail is a session number (#1269), and goes out as
    # that session's key.
    session_by_number = (
        dict(
            (
                await db.execute(
                    select(Session.number, Session.id).where(
                        Session.campaign_id == campaign_id
                    )
                )
            ).all()
        )
        if stops
        else {}
    )

    files: list[files_archive.ExportFile] = []
    maps_out: list[dict] = []
    for m in maps:
        row = {
            "key": map_key[m.id],
            "atlas_key": atlas_key[m.atlas_id],
            "name": m.name,
            "scale_label": m.scale_label,
            "audience": {"kind": _kind_out(m, main_party)},
            "parent_marker_key": marker_key.get(m.parent_marker_id),
            "created_at": _iso(m.created_at),
            "image_asset_path": None,
        }
        maps_out.append(row)
        if not m.image_path:
            continue
        source = files_service.absolute_path(campaign_id, m.image_path)
        try:
            size = source.stat().st_size if source.is_file() else None
        except OSError:
            size = None
        if size is None:
            continue  # the image is not on disk: nothing to carry
        arcname = f"{files_archive.MAPS}/{map_key[m.id]}{source.suffix.lower()}"
        row["image_asset_path"] = arcname
        files.append(
            files_archive.ExportFile(
                kind=files_archive.KIND_MAP,
                where=m.name,
                source=source,
                arcname=arcname,
                size=size,
                holder=row,
                path_key="image_asset_path",
                left_out_key="image_left_out",
            )
        )

    def marker_out(k: MapMarker) -> dict:
        kind = _kind_out(k, main_party)
        return {
            "key": marker_key[k.id],
            "map_key": map_key[k.map_id],
            "x": k.x,
            "y": k.y,
            "kind": k.kind,
            "label": k.label,
            "line": k.line,
            "lore_key": lore_key.get(k.lore_entry_id),
            "org_lore_key": lore_key.get(k.org_entry_id),
            "child_map_key": map_key.get(k.child_map_id),
            "audience": {"kind": kind},
            # Only a marker somebody but the GMs can see is a revealed one.
            "revealed_at": _iso(k.revealed_at) if kind != AUDIENCE_GM else None,
            "created_at": _iso(k.created_at),
        }

    section = {
        "page_maps": {
            lore_key[page_id]: map_key[map_id]
            for page_id, map_id in (image_maps or {}).items()
            if page_id in lore_key and map_id in map_key
        },
        "atlases": [
            {
                "key": atlas_key[a.id],
                "name": a.name,
                "audience": {"kind": _kind_out(a, main_party)},
                "root_map_key": map_key.get(a.root_map_id),
                "created_at": _iso(a.created_at),
            }
            for a in atlases
        ],
        "maps": maps_out,
        "markers": [marker_out(k) for k in markers],
        "links": [
            {
                "from_marker_key": marker_key[link.from_marker_id],
                "to_marker_key": marker_key[link.to_marker_id],
                "note": link.note,
                "audience": {"kind": link.audience_kind},
            }
            for link in links
        ],
        "trail": [
            {
                "party_key": party_key[s.party_id],
                "session_key": session_key.get(s.session_id),
                "marker_key": marker_key.get(s.marker_id),
                "map_key": map_key.get(s.map_id),
                "x": s.x,
                "y": s.y,
                "days_on_road": s.days_on_road,
                # Where it falls on the trail (#1269), as the session it comes
                # after: a number may not survive the import, a key does.
                "after_session_key": session_key.get(
                    session_by_number.get(s.after_session_number)
                ),
                "position": s.position,
                "jumped": s.jumped,
                "created_at": _iso(s.created_at),
            }
            for s in stops
            # A stop is where a marker is, or a place on a map. One whose
            # marker and map the file does not hold is nowhere.
            if s.marker_id in marker_key
            or (s.map_id in map_key and s.x is not None and s.y is not None)
        ],
    }
    return section, files


# ── Import ───────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class AtlasPlan:
    key: str | None
    name: str
    audience_kind: str
    root_map_key: str | None
    created_at: datetime | None


@dataclass(frozen=True)
class MapPlan:
    key: str | None
    atlas_key: str | None
    name: str
    scale_label: str | None
    audience_kind: str
    parent_marker_key: str | None
    created_at: datetime | None
    #: The archive entry that holds its picture; None for no picture, or
    #: one that will not be brought, with why in ``image_left_out`` (a
    #: reason of ``files_archive``'s).
    image_asset: str | None
    image_left_out: str | None


@dataclass(frozen=True)
class MarkerPlan:
    key: str | None
    map_key: str | None
    x: float
    y: float
    kind: str
    label: str
    line: str | None
    lore_key: str | None
    org_lore_key: str | None
    child_map_key: str | None
    audience_kind: str
    revealed_at: datetime | None
    created_at: datetime | None


@dataclass(frozen=True)
class LinkPlan:
    from_marker_key: str | None
    to_marker_key: str | None
    note: str | None
    audience_kind: str


@dataclass(frozen=True)
class StopPlan:
    party_key: str | None
    session_key: str | None
    marker_key: str | None
    map_key: str | None
    x: float | None
    y: float | None
    days_on_road: int | None
    created_at: datetime | None
    after_session_key: str | None = None
    position: int | None = None
    jumped: bool = False


@dataclass(frozen=True)
class Plan:
    """The file's ``atlas`` section, read and checked, before anything is
    written."""

    atlases: list[AtlasPlan] = field(default_factory=list)
    maps: list[MapPlan] = field(default_factory=list)
    markers: list[MarkerPlan] = field(default_factory=list)
    links: list[LinkPlan] = field(default_factory=list)
    trail: list[StopPlan] = field(default_factory=list)
    #: ``{page key: map key}``: the pages that show a map as their picture.
    page_maps: dict[str, str] = field(default_factory=dict)


def narrowed(audience: Any) -> str:
    """The audience a row comes back with: its own if the table or the main
    party had it, else the GMs'. That includes a row that says nothing, or
    says something this server cannot read: the export writes an audience
    on every row of this section, so one without it was made by hand, and
    what is not said to be the table's is not shown to the table."""
    kind = audience.get("kind") if isinstance(audience, dict) else None
    return kind if kind in KEPT_ON_IMPORT else AUDIENCE_GM


def _at_most(value: str | None, limit: int, what: str) -> str | None:
    if value is not None and len(value) > limit:
        raise J.Refused(f"{what} is longer than {limit} characters.")
    return value


def _name(value: Any, limit: int, what: str) -> str:
    name = J.text(value, what)
    if not name.strip():
        raise J.Refused(f"{what} is empty.")
    _at_most(name, limit, what)
    return name


def _place(value: Any, what: str) -> float:
    """A position on a map: a number, and a finite one."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise J.Refused(f"{what} must be a number.")
    try:
        number = float(value)
    except OverflowError:
        raise J.Refused(f"{what} must be a number.") from None
    if not math.isfinite(number):
        raise J.Refused(f"{what} must be a number.")
    return number


def _opt_place(value: Any, what: str) -> float | None:
    return None if value is None else _place(value, what)


def plan(raw: Any, tally: files_archive.Tally | None = None) -> Plan:
    """The file's ``atlas`` as a plan; an empty one for a file with no
    section. Raises :class:`~app.services.archive_json.Refused` for a
    section that is not the map's: a list that is not one of objects, a
    name that is not text or is longer than its form allows, a marker of no
    known kind, a position that is not a number, or a picture's entry that
    another file has already been given (*tally*). Past
    :data:`MAX_MAP_PICTURES`, a map's picture is planned as left out."""
    if raw is None:
        return Plan()
    tally = tally if tally is not None else files_archive.Tally()
    pictures = 0
    what = "The map"
    section = J.obj(raw, f"{what} (atlas)")
    J.check(section, what)

    atlases = [
        AtlasPlan(
            key=J.key(row.get("key")),
            name=_name(row.get("name"), NAME_MAX, "An atlas's name"),
            audience_kind=narrowed(row.get("audience")),
            root_map_key=J.key(row.get("root_map_key")),
            created_at=files_archive.parse_time(row.get("created_at")),
        )
        for row in J.rows(section.get("atlases"), f"{what}: atlases")
    ]

    maps = []
    for row in J.rows(section.get("maps"), f"{what}: maps"):
        name = _name(row.get("name"), NAME_MAX, "A map's name")
        image_asset = J.opt_text(
            row.get("image_asset_path"), f"The picture of map '{name}'"
        )
        image_left_out = None
        if image_asset is not None:
            tally.claim(image_asset)
            pictures += 1
            if pictures > MAX_MAP_PICTURES:
                image_asset = None
                image_left_out = files_archive.REASON_COUNT
        elif row.get("image_left_out"):
            image_left_out = files_archive.exports_reason(row, "image_left_out")
        maps.append(
            MapPlan(
                key=J.key(row.get("key")),
                atlas_key=J.key(row.get("atlas_key")),
                name=name,
                scale_label=_at_most(
                    J.opt_text(row.get("scale_label"), f"The scale of map '{name}'"),
                    SCALE_LABEL_MAX,
                    f"The scale of map '{name}'",
                ),
                audience_kind=narrowed(row.get("audience")),
                parent_marker_key=J.key(row.get("parent_marker_key")),
                created_at=files_archive.parse_time(row.get("created_at")),
                image_asset=image_asset,
                image_left_out=image_left_out,
            )
        )

    markers = []
    for row in J.rows(section.get("markers"), f"{what}: markers"):
        label = J.text(row.get("label"), "A marker's label")
        _at_most(label, MARKER_LABEL_MAX, "A marker's label")
        kind = row.get("kind")
        if kind not in MARKER_KINDS:
            raise J.Refused(f"Invalid kind '{kind}' for the marker '{label}'.")
        audience_kind = narrowed(row.get("audience"))
        markers.append(
            MarkerPlan(
                key=J.key(row.get("key")),
                map_key=J.key(row.get("map_key")),
                x=_place(row.get("x"), f"The position of the marker '{label}'"),
                y=_place(row.get("y"), f"The position of the marker '{label}'"),
                kind=kind,
                label=label,
                line=_at_most(
                    J.opt_text(row.get("line"), f"The line of the marker '{label}'"),
                    MARKER_LINE_MAX,
                    f"The line of the marker '{label}'",
                ),
                lore_key=J.key(row.get("lore_key")),
                org_lore_key=J.key(row.get("org_lore_key")),
                child_map_key=J.key(row.get("child_map_key")),
                audience_kind=audience_kind,
                # A marker that comes back as the GMs' was never revealed,
                # whatever the file says.
                revealed_at=(
                    files_archive.parse_time(row.get("revealed_at"))
                    if audience_kind != AUDIENCE_GM
                    else None
                ),
                created_at=files_archive.parse_time(row.get("created_at")),
            )
        )

    links = [
        LinkPlan(
            from_marker_key=J.key(row.get("from_marker_key")),
            to_marker_key=J.key(row.get("to_marker_key")),
            note=_at_most(
                J.opt_text(row.get("note"), "A link's note"),
                LINK_NOTE_MAX,
                "A link's note",
            ),
            audience_kind=narrowed(row.get("audience")),
        )
        for row in J.rows(section.get("links"), f"{what}: links")
    ]

    trail = []
    for row in J.rows(section.get("trail"), f"{what}: trail"):
        days = row.get("days_on_road")
        if days is not None and J.whole(days, "A trail stop's days on the road") < 0:
            raise J.Refused("A trail stop's days on the road must not be negative.")
        if days is not None and days > 2_000_000_000:
            raise J.Refused("A trail stop's days on the road is too many.")
        trail.append(
            StopPlan(
                party_key=J.key(row.get("party_key")),
                session_key=J.key(row.get("session_key")),
                marker_key=J.key(row.get("marker_key")),
                map_key=J.key(row.get("map_key")),
                x=_opt_place(row.get("x"), "A trail stop's position"),
                y=_opt_place(row.get("y"), "A trail stop's position"),
                days_on_road=days,
                created_at=files_archive.parse_time(row.get("created_at")),
                after_session_key=J.key(row.get("after_session_key")),
                position=_stop_position(row.get("position")),
                jumped=row.get("jumped") is True,
            )
        )

    page_maps: dict[str, str] = {}
    if isinstance(section.get("page_maps"), dict):
        for page_key, map_key in section["page_maps"].items():
            wanted_map = J.key(map_key)
            if isinstance(page_key, str) and wanted_map is not None:
                page_maps[page_key] = wanted_map

    return Plan(
        atlases=atlases,
        maps=maps,
        markers=markers,
        links=links,
        trail=trail,
        page_maps=page_maps,
    )


async def write(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    wanted: Plan,
    *,
    importing_user_id: uuid.UUID,
    page_id_by_key: dict[str, uuid.UUID],
    session_by_key: dict,
    party_by_key: dict,
) -> list[tuple[Map, MapPlan]]:
    """Add the file's map to the caller's transaction. The pages, sessions
    and parties are already written. Returns each map written with its plan,
    for the pictures.

    Every id here is new, and every reference is looked up among the rows
    this import made: one that finds nothing is dropped, or takes its row
    with it where the row cannot exist without it (module docstring).
    """
    now = datetime.now(timezone.utc)

    def first(by_key: dict, key: str | None, row) -> None:
        # The first row to claim a key keeps it.
        if key is not None:
            by_key.setdefault(key, row)

    # Atlases, then maps, then markers, each flushed before what points at
    # it; the two pointers that close a circle (an atlas's first map, a
    # map's parent marker) are set last.
    atlas_by_key: dict[str, Atlas] = {}
    atlas_rows: list[tuple[Atlas, AtlasPlan]] = []
    for index, a in enumerate(wanted.atlases):
        atlas = Atlas(
            id=uuid.uuid4(),
            campaign_id=campaign_id,
            name=a.name,
            audience_kind=a.audience_kind,
            created_by=importing_user_id,
            created_at=files_archive.made_at(a.created_at, now, index),
            audience_people=[],
        )
        db.add(atlas)
        first(atlas_by_key, a.key, atlas)
        atlas_rows.append((atlas, a))
    await db.flush()

    map_by_key: dict[str, Map] = {}
    map_rows: list[tuple[Map, MapPlan]] = []
    for index, m in enumerate(wanted.maps):
        atlas = atlas_by_key.get(m.atlas_key) if m.atlas_key is not None else None
        if atlas is None:
            continue
        map_ = Map(
            id=uuid.uuid4(),
            campaign_id=campaign_id,
            atlas_id=atlas.id,
            name=m.name,
            scale_label=m.scale_label,
            audience_kind=m.audience_kind,
            tiles_status="none",
            created_by=importing_user_id,
            created_at=files_archive.made_at(m.created_at, now, index),
            audience_people=[],
        )
        db.add(map_)
        first(map_by_key, m.key, map_)
        map_rows.append((map_, m))
    await db.flush()

    def map_for(key: str | None) -> Map | None:
        return map_by_key.get(key) if key is not None else None

    # Rows are written as they come, a few thousand at a time (#1105), and a
    # marker is kept here by its id alone: what points at it needs no more,
    # and a hundred thousand of them held whole is what the count is for.
    written = import_bounds.Written(db)
    marker_by_key: dict[str, uuid.UUID] = {}
    for index, k in enumerate(wanted.markers):
        on = map_for(k.map_key)
        if on is None:
            continue
        child = map_for(k.child_map_key)
        marker = MapMarker(
            id=uuid.uuid4(),
            map_id=on.id,
            x=k.x,
            y=k.y,
            kind=k.kind,
            label=k.label,
            line=k.line,
            lore_entry_id=page_id_by_key.get(k.lore_key or ""),
            org_entry_id=page_id_by_key.get(k.org_lore_key or ""),
            child_map_id=child.id if child is not None else None,
            audience_kind=k.audience_kind,
            revealed_at=(
                min(k.revealed_at, now)
                if k.revealed_at is not None and k.audience_kind != AUDIENCE_GM
                else None
            ),
            created_by=importing_user_id,
            created_at=files_archive.made_at(k.created_at, now, index),
            audience_people=[],
        )
        db.add(marker)
        first(marker_by_key, k.key, marker.id)
        await written.more()
    await db.flush()

    def marker_for(key: str | None) -> uuid.UUID | None:
        """The id of the marker the file calls *key*, if it was written."""
        return marker_by_key.get(key) if key is not None else None

    for atlas, a in atlas_rows:
        root = map_for(a.root_map_key)
        # An atlas's first map is one of its own.
        if root is not None and root.atlas_id == atlas.id:
            atlas.root_map_id = root.id
    for map_, m in map_rows:
        parent = marker_for(m.parent_marker_key)
        if parent is not None:
            map_.parent_marker_id = parent

    for link in wanted.links:
        start = marker_for(link.from_marker_key)
        end = marker_for(link.to_marker_key)
        if start is None or end is None:
            continue
        db.add(
            MapLink(
                id=uuid.uuid4(),
                from_marker_id=start,
                to_marker_id=end,
                note=link.note,
                audience_kind=link.audience_kind,
            )
        )
        await written.more()

    for index, s in enumerate(wanted.trail):
        party = party_by_key.get(s.party_key) if s.party_key is not None else None
        if party is None:
            continue
        marker = marker_for(s.marker_key)
        on = map_for(s.map_key)
        placed = on is not None and s.x is not None and s.y is not None
        if marker is None and not placed:
            continue
        session = (
            session_by_key.get(s.session_key) if s.session_key is not None else None
        )
        db.add(
            TrailStop(
                id=uuid.uuid4(),
                party_id=party.id,
                session_id=session.id if session is not None else None,
                after_session_number=_imported_position(s, session, session_by_key),
                position=s.position,
                jumped=s.jumped,
                marker_id=marker,
                map_id=on.id if on is not None else None,
                x=s.x if placed else None,
                y=s.y if placed else None,
                days_on_road=s.days_on_road,
                created_by=importing_user_id,
                created_at=files_archive.made_at(s.created_at, now, index),
            )
        )
        await written.more()
    await db.flush()
    return map_rows


def _stop_position(value: Any) -> int | None:
    """A stop's place among its session's (#1275): a whole number from 0, or
    nothing."""
    if value is None:
        return None
    if J.whole(value, "A trail stop's position in its session") < 0:
        raise J.Refused("A trail stop's position in its session must not be negative.")
    if value > 1_000_000:
        raise J.Refused("A trail stop's position in its session is too large.")
    return value


def _imported_position(stop: StopPlan, session, session_by_key: dict) -> int | None:
    """An imported stop's ``after_session_number`` (#1269): its session's new
    number, or the one of the session the file says it comes after. A file
    written before #1269 does not say, and a stop between sessions then comes
    after the last session played before it was entered, as the migration
    placed the stops already on a server."""
    if session is not None:
        return session.number
    after = (
        session_by_key.get(stop.after_session_key)
        if stop.after_session_key is not None
        else None
    )
    if after is not None:
        return after.number
    if stop.after_session_key is not None or stop.created_at is None:
        return None
    played = [
        x.number
        for x in set(session_by_key.values())
        if x.status in map_service.PLAYED
        and x.confirmed_time is not None
        and x.confirmed_time <= stop.created_at
    ]
    return max(played, default=None)


class _Disk:
    """The file a map's picture is copied to, remembering an error the disk
    gave: a full one, most likely."""

    def __init__(self, out) -> None:
        self._out = out
        self.error: OSError | None = None

    def write(self, chunk: bytes) -> int:
        try:
            return self._out.write(chunk)
        except OSError as exc:
            self.error = exc
            raise


def receive_map_image(
    archive: archive_zip.Archive,
    asset: str,
    campaign_id: uuid.UUID,
    map_id: uuid.UUID,
) -> None:
    """Copy entry *asset* to where the worker will check it as this map's
    picture, 64 KB at a time and never held whole, within the cap a map's
    upload has. Blocking: for ``archive_zip.off_loop``.

    Then what the file's first bytes can say is asked: that it is an image
    type an upload takes, and that it has no more pixels than the worker
    checks. Raises ``archive_zip.Refused`` or ``files_service.AttachmentError``
    (``MapTooLarge`` for the pixels); on any of them the copy is removed.
    """
    dest = files_service.imported_map_path(campaign_id, map_id)
    dest.parent.mkdir(parents=True, exist_ok=True)
    # The archive's reader takes any OSError while it reads to mean a damaged
    # entry. One raised by the write is the disk's, not the entry's, and is
    # kept so that it is the one that leaves.
    try:
        with open(dest, "wb") as out:
            disk = _Disk(out)
            try:
                archive.copy_to(asset, disk, settings.map_max_upload_bytes)
            except archive_zip.Refused:
                if disk.error is not None:
                    raise disk.error from None
                raise
        files_service.map_picture_size(dest)
    except BaseException:
        dest.unlink(missing_ok=True)
        try:
            dest.parent.rmdir()
        except OSError:
            pass
        raise
