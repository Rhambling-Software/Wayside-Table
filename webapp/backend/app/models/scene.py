"""ORM model for a campaign's scenes (#689, D33, lane 5).

A scene is how a GM files the cards on a session's shelf: "The coast road",
"Sallow Reach ferry". Until lane 5 it was a free-text tag on each card
(``shelf_cards.scene``), so a scene could not exist without a card in it, could
not be renamed in one place, and was re-typed on every session. Now it is a
row of its own, **per campaign**, so the same scene files cards across
sessions, can be made empty in prep ("Kettlebridge — made in prep"), renamed
once, and deleted with an undo.

* ``name`` is stored cleaned (surrounding space trimmed, inner runs of
  whitespace collapsed to one space). Two live scenes of a campaign can't share
  a name, ignoring case and spacing (D114) — the partial unique index below,
  whose expression is :func:`app.services.scene_service.name_key`'s in SQL.
* ``sort`` is the order of the scene bar.
* ``deleted_at`` is a soft delete (IS-318). A card filed in a deleted scene
  keeps pointing at it and reads as Unfiled, so the undo gives every card its
  filing back. A deleted scene doesn't hold its name: a new scene may take it.
* ``session_id`` is the session the scene was made for, from that session's
  prep sheet (lane 6, IS-349).

* ``foundry_scene_id`` / ``foundry_scene_name`` pair the scene with a Foundry
  Scene document (#689, D383): the id, and its name as last seen. A map pairs
  with at most one live scene of a campaign (the partial unique index below).
  The pairing is the server's, not the campaign's content, so it is not
  exported: a copy pairs anew, as a Foundry connection does.
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, Text, func, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

#: The SQL a scene name is compared by (D114): case, surrounding space and
#: inner runs of whitespace all ignored. The unique index and the migration's
#: merge both use it, so the two can't disagree about "the same name".
SCENE_NAME_KEY_SQL = r"lower(btrim(regexp_replace(name, '\s+', ' ', 'g')))"


class Scene(Base):
    """One scene of a campaign, which shelf cards are filed in (#689)."""

    __tablename__ = "scenes"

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
    sort: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # The session it was made for, from a prep sheet's Shelf section (lane 6,
    # IS-349: "Made for Session 14 · empty"). Null for a scene made anywhere
    # else. It says where the scene began, not where its cards are.
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    foundry_scene_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    foundry_scene_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    __table_args__ = (
        Index(
            "uq_scenes_campaign_name",
            "campaign_id",
            text(SCENE_NAME_KEY_SQL),
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "uq_scenes_campaign_foundry_scene",
            "campaign_id",
            "foundry_scene_id",
            unique=True,
            postgresql_where=text(
                "foundry_scene_id IS NOT NULL AND deleted_at IS NULL"
            ),
        ),
    )
