"""ORM model for carry-forward shelf pins (#254).

A ``ShelfPin`` is a campaign-level "carry-forward" record: content the GM has
pinned from one session so it rides forward onto every later session's shelf
automatically — and, since lane 6, onto every later prep sheet (D39: a sheet's
item and its shelf card share one pin). The shelves are reached only from
``shelf_start_session`` (P3). It is an **interval over the campaign's session timeline** —
``start_session`` (where it was pinned) with an optional ``end_session`` (where
it was unpinned; null means still carried). Coverage of a given session is
computed live by scheduled-date order, so rescheduling a boundary session moves
the interval naturally.

The pin holds the same content reference as a card (a ``GenerationResult``, a
``LoreEntry`` or a pack's ``ReferenceEntry``, plus a self-sufficient
``snapshot``). Materialized cards link
back via ``ShelfCard.pin_id``. Deleting the origin session removes the pin
(``start_session`` CASCADE); its already-materialized cards survive as plain
one-off cards (``ShelfCard.pin_id`` is SET NULL).
"""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.shelf_card import SHELF_CARD_KIND_CHECK_SQL


class ShelfPin(Base):
    """A carry-forward pin: content that rides forward across sessions (#254)."""

    __tablename__ = "shelf_pins"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    card_kind: Mapped[str] = mapped_column(Text, nullable=False)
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
    # A rule card's record (lane 5), as on the card.
    reference_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("reference_entries.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # Frozen fallback content (generated cards render from this; lore cards
    # render live from the entry and fall back here if it is gone).
    snapshot: Mapped[dict] = mapped_column(
        JSONB(astext_type=Text()),
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    # The scene the carried card is filed in (#689): each card the pin puts on
    # a later shelf arrives there. Follows the GM's latest filing of any of the
    # pin's cards while the pin is open. SET NULL, as on the card.
    scene_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("scenes.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # Interval start: the session the pin was created from. CASCADE — losing the
    # origin session removes the pin (materialized cards survive via SET NULL).
    start_session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Where the pin reaches the shelves (lane 6, D39, P3). A pin always rides
    # the later prep *sheets* from ``start_session``, but the later *shelves*
    # only from here: a pin made at the table sets both to its session; one
    # made on a sheet leaves this null (it is on the sheets only) until the GM
    # puts it on a shelf. SET NULL: losing that session takes the pin off the
    # shelves still to come, never onto earlier ones. See
    # ``shelf_service.shelf_start_id``.
    shelf_start_session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # Interval end: the session it was unpinned from (inclusive). Null while the
    # pin is still carried forward. SET NULL — if the boundary session is deleted
    # the pin reverts to open-ended.
    end_session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="SET NULL"),
        nullable=True,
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
        CheckConstraint(SHELF_CARD_KIND_CHECK_SQL, name="ck_shelf_pins_card_kind"),
    )
