"""ORM model for campaign wiki / lore entries."""

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum as SAEnum,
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

#: ``lore_entries.audience_kind``'s CHECK (the migration spells the same list).
PAGE_AUDIENCE_CHECK_SQL = "audience_kind IN ({})".format(
    ", ".join(f"'{k}'" for k in AUDIENCE_KINDS)
)
#: A person row names exactly one user or character.
PAGE_PERSON_WHO_CHECK_SQL = "num_nonnulls(user_id, character_id) = 1"


class LoreEntryAudiencePerson(Base):
    """One named person or character of a page's ``chosen`` audience (lane
    8, #734): the ``PeopleTable`` shape lane 7 designed for reuse."""

    __tablename__ = "lore_entry_audience_people"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    lore_entry_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="CASCADE"),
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
            PAGE_PERSON_WHO_CHECK_SQL, name="ck_lore_entry_audience_people_who"
        ),
        Index("ix_lore_entry_audience_people_lore_entry_id", "lore_entry_id"),
        Index("ix_lore_entry_audience_people_user_id", "user_id"),
        Index("ix_lore_entry_audience_people_character_id", "character_id"),
    )


class LoreRelationship(Base):
    """A directed relationship between two lore entries ("Kira" → "Merchant's Guild", label="member of")."""

    __tablename__ = "lore_relationships"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    from_entry_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    to_entry_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    relation_label: Mapped[str] = mapped_column(Text, nullable=False)
    inverse_label: Mapped[str | None] = mapped_column(Text, nullable=True)
    proposed_by_bot: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    bot_proposed_at: Mapped[datetime | None] = mapped_column(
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

    from_entry: Mapped["LoreEntry"] = relationship(
        foreign_keys="LoreRelationship.from_entry_id",
        back_populates="outgoing_relationships",
    )
    to_entry: Mapped["LoreEntry"] = relationship(
        foreign_keys="LoreRelationship.to_entry_id",
        back_populates="incoming_relationships",
    )


class LoreSessionAppearance(Base):
    """Tracks which sessions a lore entry appeared in (many-to-many)."""

    __tablename__ = "lore_session_appearances"

    lore_entry_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="CASCADE"),
        primary_key=True,
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="CASCADE"),
        primary_key=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    lore_entry: Mapped["LoreEntry"] = relationship(back_populates="session_appearances")


class LoreType(str, enum.Enum):
    """Category of a lore entry."""

    player_character = "player_character"
    npc = "npc"
    settlement = "settlement"
    country = "country"
    geography = "geography"
    organization = "organization"
    deity = "deity"
    business = "business"
    historical_event = "historical_event"
    artifact = "artifact"
    creature = "creature"
    concept = "concept"
    document = "document"


class LoreEntryOwnerRole(str, enum.Enum):
    """Owner visibility level for player-character wiki entries."""

    primary = "primary"
    secondary = "secondary"


class LoreEntryOwner(Base):
    """Maps a user to a lore entry ownership role."""

    __tablename__ = "lore_entry_owners"

    lore_entry_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="CASCADE"),
        primary_key=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    owner_role: Mapped[LoreEntryOwnerRole] = mapped_column(
        SAEnum(LoreEntryOwnerRole, name="loreentryownerrole"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    lore_entry: Mapped["LoreEntry"] = relationship(back_populates="owners")


class LoreEntryAlias(Base):
    """A previous or alternate name for a lore entry, optionally bounded by sessions."""

    __tablename__ = "lore_entry_aliases"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    lore_entry_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    alias: Mapped[str] = mapped_column(Text, nullable=False)
    start_session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="SET NULL"),
        nullable=True,
    )
    end_session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    lore_entry: Mapped["LoreEntry"] = relationship(back_populates="aliases")


class LoreEntry(Base):
    """A wiki-style lore entry attached to a campaign."""

    __tablename__ = "lore_entries"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    entry_type: Mapped[LoreType] = mapped_column(
        SAEnum(LoreType, name="loretype"), nullable=False
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    pronouns: Mapped[str | None] = mapped_column(Text, nullable=True)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    linked_session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    proposed_for_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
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
    # ── Retired (lane 8, #734) ────────────────────────────────────────────────
    # Moved into the body by 8a1b2c3d4e5f: the GM's notes as a ``:::gm`` block
    # at the top, a player's private notes as a ``:::for`` block at the foot
    # (app/services/wiki_text.py). Kept, unread and unwritten, for one release
    # so a downgrade has them, and dropped by lane 8's clean-up migration.
    gm_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    player_private_notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    # ── Who sees the page (lane 8, #593, D166, D167) ──────────────────────────
    # Lane 7's audience model (app/services/audience_service.py): ``table``,
    # ``party``, ``chosen`` (people in lore_entry_audience_people) or ``gm``.
    # A GM is inside every audience. Everything on the page — its blocks,
    # facts and timeline rows — is read inside this audience.
    audience_kind: Mapped[str] = mapped_column(
        Text, nullable=False, default=AUDIENCE_TABLE, server_default=AUDIENCE_TABLE
    )
    audience_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    sidebar_fields: Mapped[list[dict]] = mapped_column(
        JSONB(astext_type=Text()),
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    timeline_events: Mapped[list[dict]] = mapped_column(
        JSONB(astext_type=Text()),
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    # Versioned stat-block envelope (#139): {"system", "schema_version",
    # "values", "visibility"}. Nullable/None means the entry carries no stats.
    stats: Mapped[dict | None] = mapped_column(
        # none_as_null=True so a Python None is stored as SQL NULL (not the JSON
        # scalar 'null'), which keeps `stats IS NULL` queries working (e.g. the
        # convert-stats eligibility queue, #145) and matches "no stat block".
        JSONB(astext_type=Text(), none_as_null=True),
        nullable=True,
        default=None,
    )
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    image_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    proposed_by_bot: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    bot_proposed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # ── Soft delete (#408) ─────────────────────────────────────────────────────
    # Deleting an entry used to be a hard delete, and lore_entry_versions is
    # ON DELETE CASCADE, so the edit history went with it in the same statement.
    # A GM who deleted the wrong entry had nothing to recover from — not the
    # entry, and not the version list they could have rebuilt it from.
    #
    # NULL means live, and every read path has to filter on it itself — there
    # is no helper they funnel through. This comment used to name one
    # (`live_lore_entries`), which has never existed; a reader who trusted it
    # would conclude the filtering was handled centrally, when in fact each
    # query carries its own predicate and missing one is invisible until a
    # trashed entry turns up somewhere it should not. `count_bot_proposals` was
    # missing it for four releases (#524).
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    deleted_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    # ── Relationships ──────────────────────────────────────────────────────────
    # NB the reverse side, `Campaign.lore_entries`, is declared but never read —
    # every access goes through an explicit query instead. That is why it has no
    # `deleted_at` filter on it: adding one would suggest it is a read path that
    # had been audited, when in fact it is simply unused. Anyone who starts
    # reading it must filter trashed entries themselves, or filter it there and
    # delete this note.
    campaign: Mapped["Campaign"] = relationship(back_populates="lore_entries")  # noqa: F821
    session_appearances: Mapped[list["LoreSessionAppearance"]] = relationship(
        back_populates="lore_entry", cascade="all, delete-orphan"
    )
    owners: Mapped[list["LoreEntryOwner"]] = relationship(
        back_populates="lore_entry", cascade="all, delete-orphan"
    )
    aliases: Mapped[list["LoreEntryAlias"]] = relationship(
        back_populates="lore_entry", cascade="all, delete-orphan"
    )
    unlinked_owners: Mapped[list["UnlinkedLoreEntryOwner"]] = relationship(  # noqa: F821
        back_populates="lore_entry", cascade="all, delete-orphan"
    )
    outgoing_relationships: Mapped[list["LoreRelationship"]] = relationship(
        foreign_keys="LoreRelationship.from_entry_id",
        back_populates="from_entry",
        cascade="all, delete-orphan",
    )
    incoming_relationships: Mapped[list["LoreRelationship"]] = relationship(
        foreign_keys="LoreRelationship.to_entry_id",
        back_populates="to_entry",
        cascade="all, delete-orphan",
    )
    audience_people: Mapped[list["LoreEntryAudiencePerson"]] = relationship(
        cascade="all, delete-orphan", passive_deletes=True
    )

    __table_args__ = (
        CheckConstraint(PAGE_AUDIENCE_CHECK_SQL, name="ck_lore_entries_audience_kind"),
    )
