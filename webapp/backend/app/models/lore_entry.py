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
    Integer,
    Text,
    UniqueConstraint,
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
#: ``lore_relationships.audience_kind``'s CHECK (lane 8 PR 2a).
RELATIONSHIP_AUDIENCE_CHECK_SQL = PAGE_AUDIENCE_CHECK_SQL

#: What a reference (a footnote in the text, IS-042, IS-130 to IS-134) points
#: at: a web address, a Discussions thread or post ("decided in"), a moment in
#: a session's recording, a rules record, or nothing (a footnote of words).
REFERENCE_KINDS: tuple[str, ...] = ("url", "thread", "post", "session", "rule", "note")
REFERENCE_KIND_CHECK_SQL = "kind IN ({})".format(
    ", ".join(f"'{k}'" for k in REFERENCE_KINDS)
)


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
    # ── Who sees it, and when it held (lane 8 PR 2a, IS-085) ──────────────────
    # Lane 7's audience model, like the page's own; read inside both pages'
    # audiences. Every relationship made before this was public, so the
    # default is the table.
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
    # "A client of, until Session 13": the sessions it started and ended in.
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

    from_entry: Mapped["LoreEntry"] = relationship(
        foreign_keys="LoreRelationship.from_entry_id",
        back_populates="outgoing_relationships",
    )
    to_entry: Mapped["LoreEntry"] = relationship(
        foreign_keys="LoreRelationship.to_entry_id",
        back_populates="incoming_relationships",
    )
    audience_people: Mapped[list["LoreRelationshipAudiencePerson"]] = relationship(
        cascade="all, delete-orphan", passive_deletes=True
    )

    __table_args__ = (
        CheckConstraint(
            RELATIONSHIP_AUDIENCE_CHECK_SQL,
            name="ck_lore_relationships_audience_kind",
        ),
    )


class LoreRelationshipAudiencePerson(Base):
    """One named person or character of a relationship's ``chosen`` audience
    (lane 8 PR 2a): lane 7's ``PeopleTable`` shape."""

    __tablename__ = "lore_relationship_audience_people"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    relationship_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_relationships.id", ondelete="CASCADE"),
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
            PAGE_PERSON_WHO_CHECK_SQL,
            name="ck_lore_relationship_audience_people_who",
        ),
        Index(
            "ix_lore_relationship_audience_people_relationship_id", "relationship_id"
        ),
        Index("ix_lore_relationship_audience_people_user_id", "user_id"),
        Index("ix_lore_relationship_audience_people_character_id", "character_id"),
    )


class LoreLink(Base):
    """One ``[[link]]`` in a page's text, as a record (IS-033, lane 8 PR 2a).

    Written on every save of the text, in the same transaction, by
    :func:`app.services.wiki_links.index_page`: they power "Mentioned in",
    previews, Wiki health, the rename rewrite (IS-037) and D72's names.

    ``to_title`` is the target as written, ``to_key`` its normalised form (how
    it is matched), and ``to_entry_id`` the page it resolves to today — NULL
    for a page nobody has written (a dashed link) or a name two pages share
    (the disambiguation page). It is re-resolved whenever a title, an alias or
    a name's target changes (``wiki_links.relink``).

    ``block`` is the opening line of the block the link sits in (``:::gm``,
    ``:::for Ossian Vale``), or NULL in the open text. It is resolved when
    **read**, exactly as the renderer resolves it, so a link inside a GM block
    never makes a page "Mentioned in" for a player.
    """

    __tablename__ = "lore_links"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
    )
    from_entry_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="CASCADE"),
        nullable=False,
    )
    to_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="SET NULL"),
        nullable=True,
    )
    to_title: Mapped[str] = mapped_column(Text, nullable=False)
    to_key: Mapped[str] = mapped_column(Text, nullable=False)
    section: Mapped[str | None] = mapped_column(Text, nullable=True)
    display: Mapped[str | None] = mapped_column(Text, nullable=True)
    embed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    block: Mapped[str | None] = mapped_column(Text, nullable=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (
        Index("ix_lore_links_from_entry_id", "from_entry_id"),
        Index("ix_lore_links_to_entry_id", "to_entry_id"),
        Index("ix_lore_links_campaign_key", "campaign_id", "to_key"),
    )


class LoreReference(Base):
    """One footnote in a page's text, as a record (IS-042, IS-130 to IS-134).

    Written as Markdown footnotes with a typed target, so a reference lives
    and hides with its block::

        [^1]: https://example.org/the-survey
        [^2]: thread:<id>          (or post:<id>: "decided in")
        [^3]: session:<id>@0:42:10
        [^4]: rule:<reference_entry_id>

    Recorded on every save like links. **The server never fetches a URL.**
    A reader gets only the references they may open, numbered for them.
    """

    __tablename__ = "lore_references"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
    )
    lore_entry_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="CASCADE"),
        nullable=False,
    )
    label: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    url: Mapped[str | None] = mapped_column(Text, nullable=True)
    target_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    at_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    block: Mapped[str | None] = mapped_column(Text, nullable=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (
        CheckConstraint(REFERENCE_KIND_CHECK_SQL, name="ck_lore_references_kind"),
        Index("ix_lore_references_lore_entry_id", "lore_entry_id"),
        Index("ix_lore_references_target", "kind", "target_id"),
    )


#: What a page's file may be (lane 8 PR 5, §3.8). No new ``LoreType`` is
#: needed for a handout — it is a ``document`` page with an attachment.
ATTACHMENT_KINDS: tuple[str, ...] = ("image", "pdf", "text")
ATTACHMENT_KIND_CHECK_SQL = "kind IN ({})".format(
    ", ".join(f"'{k}'" for k in ATTACHMENT_KINDS)
)


class LoreAttachment(Base):
    """A file on a page (lane 8 PR 5, §3.8): a handout's PDF, or any other
    campaign document.

    ``path`` is ``campaigns/{cid}/files/{uuid}.{ext}`` (a random name, unlike
    a page's public picture) — relative to ``settings.media_root/private``,
    **not** ``media_root`` itself, which nginx's public ``/media/`` location
    also serves; ``app.services.files_service.absolute_path`` and
    ``internal_redirect_path`` both add the ``private/`` prefix back. It is
    never handed to a client directly: it is read only by
    ``app.services.files_service``, which decides on every request whether
    the caller may have it and answers through nginx's ``internal`` location
    (W7). ``pages`` is a PDF's page count, read at upload time; ``NULL`` for
    anything that isn't paginated.
    """

    __tablename__ = "lore_attachments"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    lore_entry_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    path: Mapped[str] = mapped_column(Text, nullable=False)
    bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    pages: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # The web address a picture was brought in from and when (#1181); NULL for
    # an upload. Shown to GMs and admins only, never to a player.
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    fetched_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        CheckConstraint(ATTACHMENT_KIND_CHECK_SQL, name="ck_lore_attachments_kind"),
    )


class LoreNameTarget(Base):
    """D72: which page a bare name opens, when a GM has chosen one.

    Without a row, a name two pages share opens the disambiguation page.
    """

    __tablename__ = "lore_name_targets"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    name_key: Mapped[str] = mapped_column(Text, nullable=False)
    lore_entry_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="CASCADE"),
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint(
            "campaign_id", "name_key", name="uq_lore_name_targets_campaign_name"
        ),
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
        index=True,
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
    quest = "quest"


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
        index=True,
    )
    owner_role: Mapped[LoreEntryOwnerRole] = mapped_column(
        SAEnum(LoreEntryOwnerRole, name="loreentryownerrole"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    lore_entry: Mapped["LoreEntry"] = relationship(back_populates="owners")


ALIAS_KIND = "alias"
FORMER_KIND = "former"


class LoreEntryAlias(Base):
    """A previous or alternate name for a lore entry, optionally bounded by sessions.

    ``kind`` is ``alias`` (another name for the same thing: linked, searched,
    offered) or ``former`` (#1377: a name the thing was called before, which
    matters to the story but is controlled). A former name with no
    ``audience`` is the GMs' only; it is never rewritten in text, never
    autolinked and never offered. ``audience`` is the same wire shape a page
    fact's audience uses (``wiki_audience.item_audience``).
    """

    __tablename__ = "lore_entry_aliases"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('alias', 'former')", name="ck_lore_entry_aliases_kind"
        ),
    )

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
    kind: Mapped[str] = mapped_column(
        Text, nullable=False, default=ALIAS_KIND, server_default=ALIAS_KIND
    )
    audience: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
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
    # ── Unidentified (lane 8 PR 3, IS-122) ───────────────────────────────────
    # An item the party hasn't named: a player reads ``player_title`` ("A
    # tarnished silver ring") wherever the page's title would be, and never
    # ``title``, until a GM identifies it (``identified_at``). A page with no
    # ``player_title`` is never unidentified. ``wiki_audience.title_for`` is
    # the one reader.
    player_title: Mapped[str | None] = mapped_column(Text, nullable=True)
    identified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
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
        ForeignKey(
            "lore_entries.id",
            ondelete="SET NULL",
            name="fk_lore_entries_proposed_for_entry_id",
        ),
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
    audience_party_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        # parties.lore_entry_id points back here: the one cycle, added after.
        ForeignKey(
            "parties.id",
            use_alter=True,
            name="fk_lore_entries_audience_party_id",
            deferrable=True,
            initially="DEFERRED",
        ),
        nullable=True,
    )
    """``party``: which party (D168). NULL is the campaign's main party."""
    # ── One Save (lane 8 PR 2a, IS-049) ──────────────────────────────────────
    # A new id every time the page's content changes (whatever
    # ``update_lore_entry`` snapshots into History). A writer sends the one
    # they started from as ``base_version_id``; a mismatch is a 409 with the
    # page as it now stands, so two people editing see both and choose.
    version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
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
    # Where the page's own picture came from, and who set it when (#1181).
    image_source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    image_fetched_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    image_added_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    image_added_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # ── The page's infobox (#1279, D319, D321) ────────────────────────────────
    # The line under the picture or the map; a map shown as the picture
    # (``maps.id``, SET NULL: a purged map leaves the page without one); and
    # the suggested fact labels a GM removed (compared case-insensitively),
    # never offered again. Known values are computed on read, never stored.
    image_caption: Mapped[str | None] = mapped_column(Text, nullable=True)
    image_map_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("maps.id", ondelete="SET NULL"), nullable=True
    )
    facts_dismissed: Mapped[list[str]] = mapped_column(
        JSONB(astext_type=Text()),
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    proposed_by_bot: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    bot_proposed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # ── "Make it ours" (lane 8 PR 5, IS-068, IS-123) ──────────────────────────
    # The rules-pack entry ("Marsh viper") this page was made from, so the page
    # can say "Based on Marsh viper" and a later look at the pack's entry can
    # still find the campaign's own page for it. SET NULL: removing the pack
    # loses the provenance note, not the page it made.
    source_reference_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("reference_entries.id", ondelete="SET NULL"),
        nullable=True,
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
        Index(
            "ix_lore_entries_campaign_live",
            "campaign_id",
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_lore_entries_deleted_at",
            "deleted_at",
            postgresql_where=text("deleted_at IS NOT NULL"),
        ),
        CheckConstraint(PAGE_AUDIENCE_CHECK_SQL, name="ck_lore_entries_audience_kind"),
    )
