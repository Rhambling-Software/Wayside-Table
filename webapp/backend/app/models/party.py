"""The party, and what belongs to it (lane 8 PR 3, #734; IS-107 to IS-122,
IS-088, IS-206, IS-218 to IS-221; D168, D198).

* :class:`Party` — a campaign's parties. Every campaign has one **main**
  party ("The party"), made by migration ``8d4e5f6a7b8c`` or the first time a
  campaign needs one (``party_service.ensure_main_party``); a campaign may
  add more (the Lowmoor Irregulars and the Tuesday Watch). D168: "the party"
  always names one party, and an audience that names none means the main one.
* :class:`PartyMember` — membership **over time**: a character (or a page: a
  companion, a hireling, a mount, a vehicle) joined at a session and, once it
  has, left at one, with why. A row with ``left_at`` NULL is a current member;
  a character is a current member of at most one party.
* :class:`LootCustody` — "Who has had it" (IS-121): found, given, taken,
  sold, lost, each with a session.
* :class:`ReputationChange` — where the party stands with an organisation
  (IS-088, IS-116). The current level is the latest change.
* :class:`DowntimeEntry` — what a character did between sessions (IS-218 to
  IS-221), logged by the player and approved by the GM.

The loot ledger, XP and gold stay in :mod:`app.models.loot`; D198 gives them
to characters.
"""

from __future__ import annotations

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
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

#: What a member is to the party (IS-111).
MEMBER_ROLES = ("member", "companion", "hireling", "mount", "vehicle")
#: How a member came to be in it (the drawing's ``in``).
JOIN_REASONS = ("joined", "swapped")
#: Why a member left it (IS-108; the move dialog's "Why").
LEAVE_REASONS = ("left", "retired", "died", "captured", "swapped")
#: Who can hold an item (IS-120).
HOLDER_POOL = "pool"
HOLDER_CHARACTER = "character"
HOLDER_NPC = "npc"
HOLDER_PLACE = "place"
HOLDER_KINDS = (HOLDER_POOL, HOLDER_CHARACTER, HOLDER_NPC, HOLDER_PLACE)
#: What happened to an item (IS-121).
CUSTODY_EVENTS = ("found", "given", "taken", "sold", "lost")
#: A downtime entry's state (IS-220).
DOWNTIME_PENDING = "pending"
DOWNTIME_APPROVED = "approved"
DOWNTIME_STATUSES = (DOWNTIME_PENDING, DOWNTIME_APPROVED)
#: The kinds a reputation change may be shown to. A change names no people,
#: so ``chosen`` and ``mine`` are not among them.
REPUTATION_AUDIENCES = ("table", "party", "gm")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class Party(Base):
    """One party of one campaign."""

    __tablename__ = "parties"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    lore_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="SET NULL"),
        nullable=True,
    )
    """The party's own wiki page, if it has one."""
    home_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="SET NULL"),
        nullable=True,
    )
    """Its home base (IS-112): a page."""
    is_main: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    """The first party: what "the party" means when no party is named."""
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        Index("ix_parties_campaign_id", "campaign_id"),
        Index(
            "uq_parties_one_main",
            "campaign_id",
            unique=True,
            postgresql_where=text("is_main"),
        ),
    )


class PartyMember(Base):
    """One span of one member in one party."""

    __tablename__ = "party_members"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    party_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("parties.id", ondelete="CASCADE"),
        nullable=False,
    )
    character_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaign_characters.id", ondelete="CASCADE"),
        nullable=True,
    )
    lore_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="CASCADE"),
        nullable=True,
    )
    """A member who is a page, not a player's character: Pike, Garrow."""
    role: Mapped[str] = mapped_column(
        Text, nullable=False, default="member", server_default="member"
    )
    joined_session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="SET NULL"),
        nullable=True,
    )
    joined_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    joined_reason: Mapped[str] = mapped_column(
        Text, nullable=False, default="joined", server_default="joined"
    )
    left_session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="SET NULL"),
        nullable=True,
    )
    left_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    """NULL while a current member. This, not ``left_session_id``, is what
    says someone has left: a player can leave between sessions."""
    left_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    place_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="SET NULL"),
        nullable=True,
    )
    """Where it happened ("Amberwake", "Nobody's Bridge")."""
    of_character_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaign_characters.id", ondelete="SET NULL"),
        nullable=True,
    )
    """A companion's character: "Pike, Wren Halloway's"."""
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "num_nonnulls(character_id, lore_entry_id) = 1",
            name="ck_party_members_who",
        ),
        CheckConstraint(_in("role", MEMBER_ROLES), name="ck_party_members_role"),
        CheckConstraint(
            _in("joined_reason", JOIN_REASONS), name="ck_party_members_joined_reason"
        ),
        CheckConstraint(
            "left_reason IS NULL OR " + _in("left_reason", LEAVE_REASONS),
            name="ck_party_members_left_reason",
        ),
        Index("ix_party_members_party_id", "party_id"),
        Index("ix_party_members_character_id", "character_id"),
        Index("ix_party_members_lore_entry_id", "lore_entry_id"),
        # A character is in one party at a time; so is a page.
        Index(
            "uq_party_members_current_character",
            "character_id",
            unique=True,
            postgresql_where=text("left_at IS NULL AND character_id IS NOT NULL"),
        ),
        Index(
            "uq_party_members_current_entry",
            "lore_entry_id",
            unique=True,
            postgresql_where=text("left_at IS NULL AND lore_entry_id IS NOT NULL"),
        ),
    )


class LootCustody(Base):
    """One thing that happened to an item: a ledger line or an item's page."""

    __tablename__ = "loot_custody"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
    )
    loot_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("loot_entries.id", ondelete="CASCADE"),
        nullable=True,
    )
    lore_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="CASCADE"),
        nullable=True,
    )
    event: Mapped[str] = mapped_column(Text, nullable=False)
    from_kind: Mapped[str | None] = mapped_column(Text, nullable=True)
    from_character_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaign_characters.id", ondelete="SET NULL"),
        nullable=True,
    )
    from_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="SET NULL"),
        nullable=True,
    )
    to_kind: Mapped[str | None] = mapped_column(Text, nullable=True)
    to_character_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaign_characters.id", ondelete="SET NULL"),
        nullable=True,
    )
    to_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="SET NULL"),
        nullable=True,
    )
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="SET NULL"),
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

    __table_args__ = (
        CheckConstraint(
            "num_nonnulls(loot_entry_id, lore_entry_id) = 1",
            name="ck_loot_custody_what",
        ),
        CheckConstraint(_in("event", CUSTODY_EVENTS), name="ck_loot_custody_event"),
        CheckConstraint(
            "from_kind IS NULL OR " + _in("from_kind", HOLDER_KINDS),
            name="ck_loot_custody_from_kind",
        ),
        CheckConstraint(
            "to_kind IS NULL OR " + _in("to_kind", HOLDER_KINDS),
            name="ck_loot_custody_to_kind",
        ),
        Index("ix_loot_custody_loot_entry_id", "loot_entry_id"),
        Index("ix_loot_custody_lore_entry_id", "lore_entry_id"),
    )


class ReputationChange(Base):
    """A party's standing with an organisation changed, at a session."""

    __tablename__ = "reputation_changes"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
    )
    party_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("parties.id", ondelete="CASCADE"),
        nullable=False,
    )
    org_entry_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="CASCADE"),
        nullable=False,
    )
    level_position: Mapped[int] = mapped_column(Integer, nullable=False)
    """1 is the best of the campaign's levels (``reputation_levels``)."""
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="SET NULL"),
        nullable=True,
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    audience_kind: Mapped[str] = mapped_column(
        Text, nullable=False, default="table", server_default="table"
    )
    audience_party_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("parties.id", deferrable=True, initially="DEFERRED"),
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
        CheckConstraint("level_position >= 1", name="ck_reputation_changes_level"),
        CheckConstraint(
            _in("audience_kind", REPUTATION_AUDIENCES),
            name="ck_reputation_changes_audience_kind",
        ),
        Index("ix_reputation_changes_campaign_id", "campaign_id"),
        Index("ix_reputation_changes_party_org", "party_id", "org_entry_id"),
    )


class DowntimeEntry(Base):
    """What one character did between sessions."""

    __tablename__ = "downtime_entries"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
    )
    character_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaign_characters.id", ondelete="CASCADE"),
        nullable=False,
    )
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="SET NULL"),
        nullable=True,
    )
    """The session it follows: the downtime is between this one and the next."""
    activity: Mapped[str] = mapped_column(Text, nullable=False)
    days: Mapped[int] = mapped_column(Integer, nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default=DOWNTIME_PENDING, server_default=DOWNTIME_PENDING
    )
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    approved_at: Mapped[datetime | None] = mapped_column(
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
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        CheckConstraint("days >= 0", name="ck_downtime_entries_days"),
        CheckConstraint(
            _in("status", DOWNTIME_STATUSES), name="ck_downtime_entries_status"
        ),
        Index("ix_downtime_entries_campaign_id", "campaign_id"),
        Index("ix_downtime_entries_character_id", "character_id"),
    )
