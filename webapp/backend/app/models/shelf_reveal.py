"""ORM model for shelf reveals — "reveal to table" (#245).

A ``ShelfReveal`` is one act of showing a shelf card to the players. It is a
durable row rather than a flag on the card, for three reasons:

* **What the table saw is frozen.** ``title`` and ``player_text`` are copied at
  reveal time, so later GM edits to the card never retroactively rewrite a
  handout the players have already read.
* **A card can be revealed more than once** — a re-read of a description, an
  updated notice — and each showing is its own row.
* **The reveal outlives the card.** ``shelf_card_id`` is ``ON DELETE SET NULL``
  so discarding a card in the end-of-session sweep (#247) doesn't erase the
  record of what the table was shown.

``targets`` records which surfaces the reveal was dispatched to. The dispatch
registry lives in ``services/shelf_service.py``; adding a surface (a Foundry
scene, a second screen) is an entry there plus a new value here — no schema
change and no migration.

``revoked_at`` takes a reveal back down without deleting the history of it
having been shown.
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

# Dispatch surfaces a reveal can be sent to. Kept here (next to the column that
# stores them) so the model, the service registry, and the schema validator all
# agree on the vocabulary.
REVEAL_TARGET_DISCORD = "discord"
REVEAL_TARGET_PLAYERS = "players"
REVEAL_TARGETS = (REVEAL_TARGET_DISCORD, REVEAL_TARGET_PLAYERS)


class ShelfReveal(Base):
    """One showing of a shelf card to the players (#245)."""

    __tablename__ = "shelf_reveals"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # The card this came from, kept as a live link for provenance. SET NULL so a
    # discarded card leaves the reveal standing.
    shelf_card_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("shelf_cards.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Frozen at reveal time — never re-read from the card.
    title: Mapped[str] = mapped_column(Text, nullable=False)
    player_text: Mapped[str] = mapped_column(Text, nullable=False)
    # List of surface names from REVEAL_TARGETS.
    targets: Mapped[list] = mapped_column(
        JSONB(astext_type=Text()),
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    revealed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    revealed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # Set when the GM takes the reveal back down; the row stays as history.
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # The bot's own post, if this reveal went to Discord (O10, lane 10 PR 4b).
    # Set by ``POST /api/bot/reveals/{id}/message`` right after the bot posts
    # the embed, so ``revoke_reveal`` knows what to delete when the GM takes
    # the card back down. NULL for a reveal shown only in Quest Board.
    discord_message_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    discord_channel_id: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        # The player view's only query: this session's live reveals, newest
        # first. Partial on revoked_at so taken-down rows stay out of the index.
        Index(
            "ix_shelf_reveals_session_live",
            "session_id",
            "revealed_at",
            postgresql_where=text("revoked_at IS NULL"),
        ),
    )
