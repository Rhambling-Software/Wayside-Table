"""ORM model for what was put into a prep sheet (lane 6, #732, D39).

An item is a block on a sheet: a tool's result under Generated, a rule or
creature under Rules & bestiary, a wiki article under Wiki (P10). It is kept
for good, like the sheet. Lane 6 PR 1a makes the table; PR 1b writes it.

* ``session_id`` NULL is **For later** (IS-352): kept on Planning for no
  session yet, and moved onto a sheet from there.
* ``kind`` is the source's (as a shelf card's): ``generation``, ``lore``,
  ``rule`` or ``note``, with the matching id. The block renders from
  ``snapshot`` when the source has gone, so a swept run or a deleted entry
  degrades to its last words.
* ``pin_id`` is D39's one pin, shared by the item and its shelf card. A pin
  always rides the later sheets; it rides the later shelves only from its
  shelf start (``ShelfPin.shelf_start_session_id``, P3).
* ``removed_at`` is Remove, with an undo. A removed item no longer keeps its
  run, which then clears from History like any other.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

#: The sheet's sections an item can be in. ``wiki`` is P10's own section.
PREP_ITEM_SECTIONS = ("generated", "rules", "wiki")
PREP_ITEM_SECTION_CHECK_SQL = "section IN ('generated', 'rules', 'wiki')"

#: What an item holds, as a shelf card's ``card_kind``.
PREP_ITEM_KINDS = ("generation", "lore", "rule", "note")
PREP_ITEM_KIND_CHECK_SQL = "kind IN ('generation', 'lore', 'rule', 'note')"


class PrepItem(Base):
    """A block kept in a prep sheet, or For later (D39, IS-352)."""

    __tablename__ = "prep_items"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    section: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    generation_result_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("generation_results.id", ondelete="SET NULL"),
        nullable=True,
    )
    lore_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="SET NULL"),
        nullable=True,
    )
    reference_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("reference_entries.id", ondelete="SET NULL"),
        nullable=True,
    )
    snapshot: Mapped[dict] = mapped_column(
        JSONB(astext_type=Text()),
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    pin_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("shelf_pins.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    sort: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    removed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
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
        CheckConstraint(PREP_ITEM_SECTION_CHECK_SQL, name="ck_prep_items_section"),
        CheckConstraint(PREP_ITEM_KIND_CHECK_SQL, name="ck_prep_items_kind"),
        # The history sweep's question: does a live item keep this run?
        Index(
            "ix_prep_items_live_generation_result",
            "generation_result_id",
            postgresql_where=text("removed_at IS NULL"),
        ),
    )
