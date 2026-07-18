"""ORM models for the party loot ledger and XP / gold tracking (#112).

Three campaign-scoped tables:

* ``LootEntry`` — an item the party has acquired. Soft-deleted (``deleted_at``)
  so a mis-recorded drop can be recovered. A "holder" is the member currently
  carrying the item; ``holder_user_id`` NULL means the shared party pool.
* ``XpAward`` — an XP grant, either to the whole party (``scope=party``) or to a
  single member (``scope=member`` + ``member_user_id``).
* ``GoldLedgerEntry`` — a signed currency movement (credit or debit).
  ``member_user_id`` NULL means the shared party fund.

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
    # Required when scope == member (enforced in the schema layer). NULL for
    # party-wide awards.
    member_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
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
    # NULL member = shared party fund.
    member_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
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
