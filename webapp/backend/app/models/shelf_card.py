"""ORM model for the Session Reference Shelf (#235 / #239).

A ``ShelfCard`` is one card on a session's reference shelf — a per-session,
glanceable surface a GM keeps open during live play. A card references either a
GM Workbench ``GenerationResult`` or a wiki ``LoreEntry`` (or, later, a free
``note``), and always carries a self-sufficient ``snapshot`` captured at add
time. The source foreign keys are ``ON DELETE SET NULL`` (not CASCADE) so the
card survives retention pruning of an unpinned ``GenerationResult`` or deletion
of a ``LoreEntry`` — the snapshot keeps it renderable, the FK is a live link
that degrades to null. The card owns its board ``position`` (never
auto-reflowed), any ``tonight_notes``, and the ``Scene`` it is filed in (#689).

Follows the JSONB/UUID conventions in ``models/generation_result.py``.
``card_kind`` is a TEXT column + CHECK (not a PG enum) so a new kind needs no
type migration.
"""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

SHELF_CARD_KIND_GENERATION = "generation"
SHELF_CARD_KIND_LORE = "lore"
SHELF_CARD_KIND_NOTE = "note"
SHELF_CARD_KINDS = (
    SHELF_CARD_KIND_GENERATION,
    SHELF_CARD_KIND_LORE,
    SHELF_CARD_KIND_NOTE,
)


class ShelfCard(Base):
    """One card on a session's reference shelf (#239)."""

    __tablename__ = "shelf_cards"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    card_kind: Mapped[str] = mapped_column(Text, nullable=False)
    # Live links to the source; SET NULL so retention pruning of an unpinned
    # GenerationResult (or deletion of a LoreEntry) never deletes the card.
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
    # Self-sufficient content captured at add time (e.g. {title, summary, kind}).
    snapshot: Mapped[dict] = mapped_column(
        JSONB(astext_type=Text()),
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    # The GM's board placement; never auto-reflowed.
    position: Mapped[dict] = mapped_column(
        JSONB(astext_type=Text()),
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    tonight_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The scene this card is filed in (#689). SET NULL: a scene is only ever
    # soft-deleted by the app, and a card in a deleted scene reads as Unfiled.
    # The old free-text ``scene`` column is still in the database until the
    # page that wrote it goes (lane 5, PR 4b), but it is frozen at migration
    # ``b2c4d6e8f0a1`` and deliberately not mapped, so nothing reads it.
    scene_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("scenes.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # The player-safe layer (#245): what the table may see, as against the rest
    # of the card, which is GM-only. Null means "never authored" — a reveal then
    # falls back to a conservative server-derived default (read-aloud fields
    # only), and refuses rather than guessing if that comes out empty.
    player_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Set when this card was materialized from a carry-forward pin (#254). The
    # card survives the pin (SET NULL) so unpinning/deletion keeps prior cards.
    pin_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("shelf_pins.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # Stamped when this card's tonight-notes were swept into the wiki (PR2).
    notes_harvested_at: Mapped[datetime | None] = mapped_column(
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
        CheckConstraint(
            "card_kind IN ('generation', 'lore', 'note')",
            name="ck_shelf_cards_card_kind",
        ),
        # At most one card per wiki entry per session (#254) — manual adds and
        # carry-forward both respect it. Generated cards (null lore_entry_id)
        # are exempt via the partial predicate.
        Index(
            "uq_shelf_cards_session_lore",
            "session_id",
            "lore_entry_id",
            unique=True,
            postgresql_where=text("lore_entry_id IS NOT NULL"),
        ),
    )
