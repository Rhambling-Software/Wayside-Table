"""The map (lane 8 PR 6, #734, §3.9): atlases, maps, markers, links and a
party's trail.

* :class:`Atlas` — a chain of maps for one campaign (the Amber Coast → the
  Amberwake → the Drowned Halls), reached from a marker with a
  ``child_map_id`` (the zoom link) and a crumb trail back up through
  ``root_map_id``.
* :class:`Map` — one image, tiled by :mod:`app.tasks.map_tiles` into a
  ``z/x/y`` pyramid served through the private files route
  (:mod:`app.services.files_service`), exactly like a handout's attachment
  (W7): **a map image narrower than the table is a private file, never
  reachable under nginx's public ``/media/`` alias.**
* :class:`MapMarker` — a pin, by kind (place, quest, note, holding, portal,
  danger), optionally naming the page it is about (``lore_entry_id``), a
  holding's organisation (``org_entry_id``) or another map to zoom into
  (``child_map_id``). Carries its own audience: a GM-only marker
  (``audience_kind = 'gm'``) can be "revealed" — widened to a wider audience
  — with an undo that narrows it straight back to ``gm`` (§3.9); this module
  never has to remember what a marker's audience "used to be" for any other
  case, because only a GM-only marker is ever revealed.
* :class:`MapLink` — a travel link between two markers (IS-071), working
  both ways.
* :class:`TrailStop` — one stop on a party's route (IS-077, IS-093).
  ``days_on_road`` is a **count**, never a date (D102, W5).

Atlases and maps are soft-deleted (``deleted_at``/``deleted_by_id``, the wiki
bin's pattern, #408): the row, its markers and its picture stay for the
grace period; every read excludes it, and ``map_service.purge_trashed`` does the
real deletion. A binned atlas hides all its maps.

Every audience column here is lane 7's model
(:mod:`app.services.audience_service`), the same shape as a wiki page's own,
read through :mod:`app.services.map_audience`.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    func,
    text,
)
from sqlalchemy import event
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.audience import AUDIENCE_KINDS, AUDIENCE_TABLE

#: ``atlases.audience_kind`` / ``maps.audience_kind`` / ``map_markers.audience_kind``
#: / ``map_links.audience_kind`` CHECK (the migration spells the same list).
MAP_AUDIENCE_CHECK_SQL = "audience_kind IN ({})".format(
    ", ".join(f"'{k}'" for k in AUDIENCE_KINDS)
)
#: A person row names exactly one user or character.
MAP_PERSON_WHO_CHECK_SQL = "num_nonnulls(user_id, character_id) = 1"

#: A map's tiling job, polled by the page while "Cutting it into tiles" is on
#: screen (§4). ``none`` is a map with no picture: none given yet, or one
#: removed from the campaign's files.
TILE_STATUSES = ("none", "cutting", "ready", "failed")
TILE_STATUS_CHECK_SQL = "tiles_status IN ({})".format(
    ", ".join(f"'{s}'" for s in TILE_STATUSES)
)

#: A marker's kind (IS-070 to IS-080).
MARKER_KINDS = ("place", "quest", "note", "holding", "portal", "danger")
MARKER_KIND_CHECK_SQL = "kind IN ({})".format(", ".join(f"'{k}'" for k in MARKER_KINDS))


class Atlas(Base):
    """A chain of maps for one campaign."""

    __tablename__ = "atlases"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    root_map_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "maps.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_atlases_root_map_id",
        ),
        nullable=True,
    )
    audience_kind: Mapped[str] = mapped_column(
        Text, nullable=False, default=AUDIENCE_TABLE, server_default=AUDIENCE_TABLE
    )
    audience_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    audience_party_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("parties.id", deferrable=True, initially="DEFERRED"),
        nullable=True,
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    deleted_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    audience_people: Mapped[list["AtlasAudiencePerson"]] = relationship(
        cascade="all, delete-orphan", passive_deletes=True
    )

    __table_args__ = (
        CheckConstraint(MAP_AUDIENCE_CHECK_SQL, name="ck_atlases_audience_kind"),
        Index(
            "ix_atlases_campaign_live",
            "campaign_id",
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_atlases_deleted_at",
            "deleted_at",
            postgresql_where=text("deleted_at IS NOT NULL"),
        ),
    )


class AtlasAudiencePerson(Base):
    """One named person or character of an atlas's ``chosen`` audience."""

    __tablename__ = "atlas_audience_people"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    atlas_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("atlases.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=True
    )
    character_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaign_characters.id", ondelete="CASCADE"),
        nullable=True,
    )

    __table_args__ = (
        CheckConstraint(MAP_PERSON_WHO_CHECK_SQL, name="ck_atlas_audience_people_who"),
        Index("ix_atlas_audience_people_atlas_id", "atlas_id"),
        Index("ix_atlas_audience_people_user_id", "user_id"),
        Index("ix_atlas_audience_people_character_id", "character_id"),
    )


class Map(Base):
    """One map image, tiled for panning and zooming (W7, W9).

    ``image_path`` is ``campaigns/{cid}/maps/{id}/original.<sha12>.<ext>``, relative
    to ``settings.media_root/private`` (**never** bare ``media_root``, which
    nginx's public ``/media/`` also serves), the exact shape
    :mod:`app.services.files_service` already uses for handouts. Tiles live
    alongside it at ``.../tiles/{z}/{x}/{y}.jpg``. Both are read only through
    the private files route (``app.routers.maps.download_map_image`` /
    ``download_map_tile``), which decides on every request whether the caller
    is inside this map's own audience.
    """

    __tablename__ = "maps"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    atlas_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("atlases.id", ondelete="CASCADE"), nullable=False
    )
    parent_marker_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "map_markers.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_maps_parent_marker_id",
        ),
        nullable=True,
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    scale_label: Mapped[str | None] = mapped_column(Text, nullable=True)
    image_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tiles_status: Mapped[str] = mapped_column(
        Text, nullable=False, default="none", server_default="none"
    )
    tiles_failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    # When ``tiles_status`` last changed (#1396). NULL for one from before that.
    tiles_status_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    audience_kind: Mapped[str] = mapped_column(
        Text, nullable=False, default=AUDIENCE_TABLE, server_default=AUDIENCE_TABLE
    )
    audience_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    audience_party_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("parties.id", deferrable=True, initially="DEFERRED"),
        nullable=True,
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    deleted_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    audience_people: Mapped[list["MapAudiencePerson"]] = relationship(
        cascade="all, delete-orphan", passive_deletes=True
    )

    __table_args__ = (
        CheckConstraint(MAP_AUDIENCE_CHECK_SQL, name="ck_maps_audience_kind"),
        CheckConstraint(TILE_STATUS_CHECK_SQL, name="ck_maps_tiles_status"),
        Index("ix_maps_atlas_id", "atlas_id"),
        Index(
            "ix_maps_campaign_live",
            "campaign_id",
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_maps_deleted_at",
            "deleted_at",
            postgresql_where=text("deleted_at IS NOT NULL"),
        ),
    )


class MapAudiencePerson(Base):
    """One named person or character of a map's ``chosen`` audience."""

    __tablename__ = "map_audience_people"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    map_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("maps.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=True
    )
    character_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaign_characters.id", ondelete="CASCADE"),
        nullable=True,
    )

    __table_args__ = (
        CheckConstraint(MAP_PERSON_WHO_CHECK_SQL, name="ck_map_audience_people_who"),
        Index("ix_map_audience_people_map_id", "map_id"),
        Index("ix_map_audience_people_user_id", "user_id"),
        Index("ix_map_audience_people_character_id", "character_id"),
    )


class MapMarker(Base):
    """A pin on a map (IS-070 to IS-080).

    Revealing a GM-only marker (§3.9) widens ``audience_kind`` away from
    ``gm``, and ``revealed_at`` records when; the undo
    (:func:`app.services.map_service.undo_reveal_marker`) narrows it straight
    back to ``gm`` and clears ``revealed_at``. Only a ``gm``-audience marker
    is ever revealed (the drawing's own rule — "GM-only markers wear the GM
    colour, with 'Reveal it…'"), so there is exactly one audience to return
    to and nothing else to remember.
    """

    __tablename__ = "map_markers"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    map_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("maps.id", ondelete="CASCADE"), nullable=False
    )
    x: Mapped[float] = mapped_column(nullable=False)
    y: Mapped[float] = mapped_column(nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    label: Mapped[str] = mapped_column(Text, nullable=False)
    line: Mapped[str | None] = mapped_column(Text, nullable=True)
    lore_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="SET NULL"),
        nullable=True,
    )
    child_map_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("maps.id", ondelete="SET NULL"), nullable=True
    )
    org_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    audience_kind: Mapped[str] = mapped_column(
        Text, nullable=False, default=AUDIENCE_TABLE, server_default=AUDIENCE_TABLE
    )
    audience_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    audience_party_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("parties.id", deferrable=True, initially="DEFERRED"),
        nullable=True,
    )
    revealed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    audience_people: Mapped[list["MapMarkerAudiencePerson"]] = relationship(
        cascade="all, delete-orphan", passive_deletes=True
    )

    __table_args__ = (
        CheckConstraint(MAP_AUDIENCE_CHECK_SQL, name="ck_map_markers_audience_kind"),
        CheckConstraint(MARKER_KIND_CHECK_SQL, name="ck_map_markers_kind"),
        Index("ix_map_markers_map_id", "map_id"),
    )


class MapMarkerAudiencePerson(Base):
    """One named person or character of a marker's ``chosen`` audience."""

    __tablename__ = "map_marker_audience_people"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    marker_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("map_markers.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=True
    )
    character_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaign_characters.id", ondelete="CASCADE"),
        nullable=True,
    )

    __table_args__ = (
        CheckConstraint(
            MAP_PERSON_WHO_CHECK_SQL, name="ck_map_marker_audience_people_who"
        ),
        Index("ix_map_marker_audience_people_marker_id", "marker_id"),
        Index("ix_map_marker_audience_people_user_id", "user_id"),
        Index("ix_map_marker_audience_people_character_id", "character_id"),
    )


class MapLink(Base):
    """A travel link between two markers (IS-071), working both ways."""

    __tablename__ = "map_links"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    from_marker_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("map_markers.id", ondelete="CASCADE"),
        nullable=False,
    )
    to_marker_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("map_markers.id", ondelete="CASCADE"),
        nullable=False,
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    audience_kind: Mapped[str] = mapped_column(
        Text, nullable=False, default=AUDIENCE_TABLE, server_default=AUDIENCE_TABLE
    )

    __table_args__ = (
        CheckConstraint(MAP_AUDIENCE_CHECK_SQL, name="ck_map_links_audience_kind"),
        Index("ix_map_links_from_marker_id", "from_marker_id"),
        Index("ix_map_links_to_marker_id", "to_marker_id"),
    )


class TrailStop(Base):
    """One stop on a party's route (IS-077, IS-093).

    Either ``marker_id`` or ``(map_id, x, y)`` names where the stop is — a
    stop need not sit on an existing marker. ``days_on_road`` is a **count**,
    never a date (D102, W5): "12 days on the road", not a calendar entry.

    A stop made from a marker also stores that marker's ``map_id``/``x``/``y``
    (#1263), so it keeps its place when the marker is removed (the FK is
    SET NULL, and ``ck_trail_stops_where`` needs a place).
    """

    __tablename__ = "trail_stops"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    party_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("parties.id", ondelete="CASCADE"), nullable=False
    )
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="SET NULL"),
        nullable=True,
    )
    marker_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("map_markers.id", ondelete="SET NULL"),
        nullable=True,
    )
    map_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("maps.id", ondelete="SET NULL"), nullable=True
    )
    x: Mapped[float | None] = mapped_column(nullable=True)
    y: Mapped[float | None] = mapped_column(nullable=True)
    marker_audience_kind: Mapped[str | None] = mapped_column(Text, nullable=True)
    """The audience kind of ``marker_id``'s marker, as it was when the stop copied
    its place (and refreshed when the marker is removed). The stop's own place
    outlives the marker, so this is what keeps a stop at a GM-only marker from
    becoming visible to anyone who can see the map once the marker is gone. NULL
    for a stop made from a map and a position."""
    days_on_road: Mapped[int | None] = mapped_column(Integer, nullable=True)
    after_session_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    """Where the stop falls on the trail (#1269): the number of the session it
    comes after. A stop for a session has that session's number; one made
    "between sessions" has the number of the last session played when it was
    entered, and comes after that session's own stops. NULL is before any
    session. A number, not a session id, so the order outlives a deleted
    session. The trail is ordered by this, not by when stops were entered: a
    GM may fill in the earlier sessions after the latest one."""
    position: Mapped[int | None] = mapped_column(Integer, nullable=True)
    """Where a GM moved the stop among those of its session (#1275), or among
    the stops between two sessions. NULL until the group is first reordered,
    and a stop added later (NULL) follows the ones placed."""
    jumped: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    """No line leads to this stop (#1273): the party got here by a portal or
    by magic, not over the ground between it and the last stop. The trail is
    drawn broken before it."""
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "(marker_id IS NOT NULL) OR (map_id IS NOT NULL AND x IS NOT NULL "
            "AND y IS NOT NULL)",
            name="ck_trail_stops_where",
        ),
        Index("ix_trail_stops_party_id", "party_id"),
    )


@event.listens_for(Map.tiles_status, "set")
def _tiles_moved(map_: Map, _value, _old, _initiator) -> None:
    map_.tiles_status_at = datetime.now(timezone.utc)
