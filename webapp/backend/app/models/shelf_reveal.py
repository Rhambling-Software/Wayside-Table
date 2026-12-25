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

**Handouts (lane 8 PR 5, §3.8, W8).** A reveal is also how a wiki page (a
handout) is shown to some or all of the table, outside a shelf card:
``lore_entry_id`` names the page, ``piece_label`` which piece of it (the torn
letter, IS-098; ``NULL`` is the whole page), and ``audience_kind`` /
``audience_user_id`` / ``audience_party_id`` / the people table
(:class:`ShelfRevealAudiencePerson`) are lane 7's audience model
(``app.services.audience_service``) — the same shape a wiki page's own
audience uses. ``session_id`` is nullable for a handout shown between
sessions, from the wiki. **A handout's own audience, read at request time, is
the union of its live (unrevoked) reveals** — computed by
``app.services.handout_service``, not stored.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.audience import AUDIENCE_KINDS, AUDIENCE_TABLE

# Dispatch surfaces a reveal can be sent to. Kept here (next to the column that
# stores them) so the model, the service registry, and the schema validator all
# agree on the vocabulary.
REVEAL_TARGET_DISCORD = "discord"
REVEAL_TARGET_PLAYERS = "players"
#: The shared screen (#1552): a TV or tablet paired to the session. Offered only
#: while one is paired.
REVEAL_TARGET_SCREEN = "screen"
REVEAL_TARGETS = (
    REVEAL_TARGET_DISCORD,
    REVEAL_TARGET_PLAYERS,
    REVEAL_TARGET_SCREEN,
)
#: Recorded in ``targets`` but never chosen by a client, so not in
#: ``REVEAL_TARGETS`` (#1382, D389): ``foundry`` is a reveal Wayside Table also made
#: a journal of in the world; ``from_foundry`` is one the GM showed in Foundry.
REVEAL_TARGET_FOUNDRY = "foundry"
REVEAL_TARGET_FROM_FOUNDRY = "from_foundry"

#: What a reveal is (lane 11 PR 12, ``11d4e5f6a7b8``): a handout's or a shelf
#: card's showing, or a stat block's (Show the table, D206), which opens
#: nothing else on its page. ``piece_label`` is only the words shown.
REVEAL_KIND_HANDOUT = "handout"
REVEAL_KIND_STAT_BLOCK = "stat_block"
REVEAL_KINDS = (REVEAL_KIND_HANDOUT, REVEAL_KIND_STAT_BLOCK)
REVEAL_KIND_CHECK_SQL = "kind IN ('handout', 'stat_block')"

#: ``shelf_reveals.audience_kind``'s CHECK (the migration spells the same list).
REVEAL_AUDIENCE_CHECK_SQL = "audience_kind IN ({})".format(
    ", ".join(f"'{k}'" for k in AUDIENCE_KINDS)
)
#: A people-table row names exactly one user or character.
REVEAL_PERSON_WHO_CHECK_SQL = "num_nonnulls(user_id, character_id) = 1"


class ShelfReveal(Base):
    """One showing of a shelf card to the players (#245)."""

    __tablename__ = "shelf_reveals"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    # Nullable (lane 8 PR 5, W8): a handout may be shown between sessions.
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    # ── A handout (lane 8 PR 5, §3.8) ──────────────────────────────────────
    lore_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="CASCADE"),
        nullable=True,
    )
    piece_label: Mapped[str | None] = mapped_column(Text, nullable=True)
    kind: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=REVEAL_KIND_HANDOUT,
        server_default=REVEAL_KIND_HANDOUT,
    )
    """``handout`` or ``stat_block`` (lane 11 PR 12): see ``REVEAL_KINDS``."""
    audience_kind: Mapped[str] = mapped_column(
        Text, nullable=False, default=AUDIENCE_TABLE, server_default=AUDIENCE_TABLE
    )
    audience_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    audience_party_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("parties.id", deferrable=True, initially="DEFERRED"),
        nullable=True,
    )
    """``party``: which party (D168). NULL is the campaign's main party."""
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
    # the card back down. NULL for a reveal shown only in Wayside Table.
    discord_message_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    discord_channel_id: Mapped[str | None] = mapped_column(Text, nullable=True)

    audience_people: Mapped[list["ShelfRevealAudiencePerson"]] = relationship(
        cascade="all, delete-orphan", passive_deletes=True
    )

    __table_args__ = (
        # The player view's only query: this session's live reveals, newest
        # first. Partial on revoked_at so taken-down rows stay out of the index.
        Index(
            "ix_shelf_reveals_session_live",
            "session_id",
            "revealed_at",
            postgresql_where=text("revoked_at IS NULL"),
        ),
        # A handout's live reveals (lane 8 PR 5): "the union of every reveal
        # naming this page that hasn't been revoked".
        Index(
            "ix_shelf_reveals_lore_entry_live",
            "lore_entry_id",
            "revealed_at",
            postgresql_where=text("revoked_at IS NULL"),
        ),
        CheckConstraint(
            REVEAL_AUDIENCE_CHECK_SQL, name="ck_shelf_reveals_audience_kind"
        ),
        CheckConstraint(REVEAL_KIND_CHECK_SQL, name="ck_shelf_reveals_kind"),
    )


class ShelfRevealMessage(Base):
    """One Discord message a reveal was posted or DMed as (lane 8, #896).

    A reveal shown as a single channel post (a shelf card, or a handout shown
    to the table or a party) uses the columns above —
    ``discord_message_id`` / ``discord_channel_id`` — because there is only
    ever one. A handout DMed to a ``chosen`` audience is not: it goes to each
    named person's own DM channel, so each gets a row here instead. Taking the
    reveal back walks both — the single pair and this table — so nothing is
    left behind whichever shape the reveal took.
    """

    __tablename__ = "shelf_reveal_messages"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    reveal_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("shelf_reveals.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    channel_id: Mapped[str] = mapped_column(Text, nullable=False)
    message_id: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ShelfRevealAudiencePerson(Base):
    """One named person or character of a reveal's ``chosen`` audience (lane
    8 PR 5): lane 7's ``PeopleTable`` shape."""

    __tablename__ = "shelf_reveal_audience_people"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    reveal_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("shelf_reveals.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
    )
    character_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaign_characters.id", ondelete="CASCADE"),
        nullable=True,
    )

    __table_args__ = (
        CheckConstraint(
            REVEAL_PERSON_WHO_CHECK_SQL, name="ck_shelf_reveal_audience_people_who"
        ),
        Index("ix_shelf_reveal_audience_people_reveal_id", "reveal_id"),
        Index("ix_shelf_reveal_audience_people_user_id", "user_id"),
        Index("ix_shelf_reveal_audience_people_character_id", "character_id"),
    )
