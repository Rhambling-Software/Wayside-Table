"""ORM models for the party loot ledger and XP / gold tracking (#112).

Three campaign-scoped tables:

* ``LootEntry`` — an item the party has acquired. Soft-deleted (``deleted_at``)
  so a mis-recorded drop can be recovered. Its holder (IS-120) is
  ``holder_kind``: the party's ``pool``, a ``character`` (``holder_character_id``),
  or an ``npc`` or ``place`` (a page, ``holder_entry_id``).
* ``XpAward`` — an XP grant, either to the whole party (``scope=party``) or to a
  single character (``scope=member`` + ``character_id``).
* ``GoldLedgerEntry`` — a signed currency movement (credit or debit).
  ``character_id`` NULL means the party's fund.

**Characters, not players (D198, lane 8 PR 3).** Loot, XP and gold belong to
characters; migration ``8d4e5f6a7b8c`` gave each existing row to the character
its player was playing in that row's session. The old ``holder_user_id`` and
``member_user_id`` stay for one release, written alongside (the player of the
character), so the old ledger page keeps reading; lane 8's clean-up drops
them. ``party_id`` is the party a line, an award or a movement was for; NULL
reads as the campaign's main party. XP and gold are soft-deleted too (D12:
removing one is undone, not confirmed).

Holder / member modelling
-------------------------
``campaign_members`` has a *composite* primary key ``(campaign_id, user_id)``,
so there is no single synthetic member id to reference. A member is uniquely
identified by their user within the campaign, so the holder / recipient is
modelled as a plain nullable FK to ``users.id``; the owning row's
``campaign_id`` scopes it to the campaign. This is the simplest correct
representation and lets us ``SET NULL`` cleanly if the user is removed.
"""

import enum
import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Integer,
    Numeric,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class XpAwardScope(str, enum.Enum):
    """Who an XP award applies to."""

    party = "party"  # Split conceptually across the whole party
    member = "member"  # Granted to one specific member (member_user_id)


class LootEntry(Base):
    """An item the party holds, optionally carried by a specific member."""

    __tablename__ = "loot_entries"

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
        ForeignKey("sessions.id", ondelete="SET NULL"),
        nullable=True,
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    qty: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    est_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    currency: Mapped[str | None] = mapped_column(Text, nullable=True)
    # NULL holder = shared party pool. FK to users.id (member identified by user
    # within the campaign — see module docstring).
    holder_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    # ── Who holds it (IS-120, D198) ──
    holder_kind: Mapped[str] = mapped_column(
        Text, nullable=False, default="pool", server_default="pool"
    )
    holder_character_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaign_characters.id", ondelete="SET NULL"),
        nullable=True,
    )
    holder_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="SET NULL"),
        nullable=True,
    )
    """An NPC's or a place's page."""
    party_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("parties.id", ondelete="SET NULL"),
        nullable=True,
    )
    lore_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="SET NULL"),
        nullable=True,
    )
    """IS-119: the item's own page, once it is notable ("Make it a page")."""
    foundry_item_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    """#1464: the item this line is in its holder's Foundry actor, once known
    (Wayside Table made it, or the GM added Foundry's own to the ledger)."""
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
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
    # Soft delete: non-NULL means the entry is hidden from default listings but
    # kept for recovery.
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        CheckConstraint(
            "holder_kind IN ('pool', 'character', 'npc', 'place')",
            name="ck_loot_entries_holder_kind",
        ),
    )


class XpAward(Base):
    """An XP grant to the whole party or to a single member."""

    __tablename__ = "xp_awards"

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
        ForeignKey("sessions.id", ondelete="SET NULL"),
        nullable=True,
    )
    amount: Mapped[int] = mapped_column(Integer, nullable=False)
    scope: Mapped[XpAwardScope] = mapped_column(
        SAEnum(XpAwardScope, name="xpawardscope"), nullable=False
    )
    # The player of ``character_id``, kept for one release (D198). NULL for
    # party-wide awards.
    member_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    character_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaign_characters.id", ondelete="SET NULL"),
        nullable=True,
    )
    party_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("parties.id", ondelete="SET NULL"),
        nullable=True,
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class GoldLedgerEntry(Base):
    """A signed currency movement (positive = credit, negative = debit)."""

    __tablename__ = "gold_ledger_entries"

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
        ForeignKey("sessions.id", ondelete="SET NULL"),
        nullable=True,
    )
    amount: Mapped[Decimal] = mapped_column(Numeric, nullable=False)
    currency: Mapped[str | None] = mapped_column(Text, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # #1464: a movement Foundry made ("change": coins changed in Foundry;
    # "opening": the coins Foundry had when the character was linked). It
    # records what Foundry already holds, so it is never sent back.
    foundry_origin: Mapped[str | None] = mapped_column(Text, nullable=True)
    # NULL = the party's fund. The player of ``character_id``, kept for one
    # release (D198).
    member_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    character_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaign_characters.id", ondelete="SET NULL"),
        nullable=True,
    )
    party_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("parties.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        CheckConstraint(
            "foundry_origin IS NULL OR foundry_origin IN ('change', 'opening')",
            name="ck_gold_ledger_entries_foundry_origin",
        ),
    )
