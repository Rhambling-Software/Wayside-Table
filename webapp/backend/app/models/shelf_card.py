"""ORM model for the Session Reference Shelf (#235 / #239).

A ``ShelfCard`` is one card on a session's reference shelf — a per-session,
glanceable surface a GM keeps open during live play. A card references a GM
Workbench ``GenerationResult``, a wiki ``LoreEntry`` or a content pack's
``ReferenceEntry`` (a ``rule`` card, lane 5), or is a ``note`` the GM writes by
hand (D119), and always carries a self-sufficient ``snapshot`` captured at add
time. The source foreign keys are ``ON DELETE SET NULL`` (not CASCADE) so the
card survives retention pruning of an unpinned ``GenerationResult``, deletion
of a ``LoreEntry`` or a pack's re-import — the snapshot keeps it renderable,
the FK is a live link that degrades to null. The card owns its board
``position`` (never auto-reflowed), any ``tonight_notes``, and the ``Scene``
it is filed in (#689).

Taking a card off the shelf is a soft delete (``removed_at``, D12): a removed
card is off the shelf everywhere it is read, but still stands for its pin on
this session, so carry-forward never puts it back, and the undo restores it
as it was.

Follows the JSONB/UUID conventions in ``models/generation_result.py``.
``card_kind`` is a TEXT column + CHECK (not a PG enum) so a new kind needs no
type migration.
"""

import uuid
from datetime import datetime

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
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

SHELF_CARD_KIND_GENERATION = "generation"
SHELF_CARD_KIND_LORE = "lore"
SHELF_CARD_KIND_NOTE = "note"
SHELF_CARD_KIND_RULE = "rule"
SHELF_CARD_KINDS = (
    SHELF_CARD_KIND_GENERATION,
    SHELF_CARD_KIND_LORE,
    SHELF_CARD_KIND_NOTE,
    SHELF_CARD_KIND_RULE,
)

#: The CHECK on ``card_kind``, shared by cards, pins and the migration.
SHELF_CARD_KIND_CHECK_SQL = "card_kind IN ('generation', 'lore', 'note', 'rule')"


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
    # A rule card's record (lane 5, IS-177). SET NULL, and indexed because a
    # pack's re-import deletes every one of its records at once.
    reference_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("reference_entries.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # Which of a rule's cards on this shelf this is (D318, #1321): 1 for a
    # first card and for every card that is not a rule's. "Goblin 2" is drawn
    # from it; the stored title is never changed.
    copy_number: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    # Self-sufficient content captured at add time (e.g. {title, summary, kind}).
    snapshot: Mapped[dict] = mapped_column(
        JSONB(astext_type=Text()),
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    # A rules-monster card's own HP and conditions (D207, lane 11): ``{"hp":
    # {"current", "max"}, "conditions": {...}}``. NULL until first written;
    # a wiki page's card reads its sheet's instead.
    resources: Mapped[dict | None] = mapped_column(
        JSONB(astext_type=Text(), none_as_null=True), nullable=True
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
    # It replaced the old free-text ``scene`` column, frozen at migration
    # ``b2c4d6e8f0a1`` and dropped at ``e5f7a9b1c3d4`` once the page that
    # wrote it had gone (lane 5, PR 4b).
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
        ForeignKey("shelf_pins.id", ondelete="SET NULL", name="fk_shelf_cards_pin_id"),
        nullable=True,
        index=True,
    )
    # Stamped when this card's tonight-notes were swept into the wiki (PR2).
    notes_harvested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Taken off the shelf (D12). Null while it is on it.
    removed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Taken off because its pin ended, not by the GM (#1597). Only true while
    # ``removed_at`` is set. Pinning again puts the card back; a card the GM
    # took off stays off.
    off_with_pin: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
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
        CheckConstraint(SHELF_CARD_KIND_CHECK_SQL, name="ck_shelf_cards_card_kind"),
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
        # The same for a pack's record (lane 5): Find's "add, then act" adds
        # what may already be on the shelf. A copy (D318) is a card of its own,
        # so the key carries ``copy_number``.
        Index(
            "uq_shelf_cards_session_reference",
            "session_id",
            "reference_entry_id",
            "copy_number",
            unique=True,
            postgresql_where=text("reference_entry_id IS NOT NULL"),
        ),
    )
