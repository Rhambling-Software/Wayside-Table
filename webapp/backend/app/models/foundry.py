"""The Foundry connection: one paired world per campaign, one token per Foundry GM.

Contract: ``docs/design/foundry-connection.md`` (#5, #6). A token is stored as
the sha256 hex of the secret only; the secret itself is shown once, in the
socket's ``paired`` frame, and is never stored or logged.
"""

import secrets
import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class FoundryWorld(Base):
    __tablename__ = "foundry_worlds"
    __table_args__ = (
        UniqueConstraint("campaign_id", name="uq_foundry_worlds_campaign_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
    )
    world_id: Mapped[str] = mapped_column(Text, nullable=False)
    world_title: Mapped[str] = mapped_column(Text, nullable=False)
    system_id: Mapped[str] = mapped_column(Text, nullable=False)
    system_version: Mapped[str] = mapped_column(Text, nullable=False)
    core_version: Mapped[str] = mapped_column(Text, nullable=False)
    module_version: Mapped[str] = mapped_column(Text, nullable=False)
    paired_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    paired_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    last_seen_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    picture_tag: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=lambda: secrets.token_hex(8)
    )
    """In every picture link this pairing is sent, so that the links of one
    that was unpaired stay dead (#1775). None for a world paired before v5.5.0,
    whose links are the ones it was sent."""
    origin: Mapped[str | None] = mapped_column(Text, nullable=True)
    """``https://host[:port]`` as reported when a GM paired the world (#1428):
    the only place a portrait is fetched from. None until (re)paired."""
    local_network_trusted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    """Set by an administrator: this world's recorded origin may resolve to a
    private address when a portrait is fetched. Cleared when the world is paired
    again or its origin changes (#1428)."""
    local_network_trusted_origin: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )
    """The origin the administrator saw when trusting. Trust holds only while
    this equals ``origin``, exactly."""
    local_network_trusted_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    scenes: Mapped[list | None] = mapped_column(
        JSONB(astext_type=Text()), nullable=True
    )
    """The world's maps as the holder's module last reported them (#689, D383):
    ``[{"id", "name"}]``. None until it has; a list (possibly empty) after."""
    active_scene: Mapped[dict | None] = mapped_column(
        JSONB(astext_type=Text()), nullable=True
    )
    """The map Foundry last activated for the players: ``{"id", "name", "at"}``.
    Only read as an offer to a GM's table, never acted on."""
    world_time: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    """Foundry core's world time in seconds (``game.time.worldTime``) as the
    holder's module last reported it (#1382, D387). Read only: Wayside Table never
    writes Foundry's clock."""
    date_label: Mapped[str | None] = mapped_column(Text, nullable=True)
    """The date as the world's own clock writes it (pf2e's World Clock, or core's
    calendar when one is configured), or None when nothing can be read."""
    clock_reported_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class FoundrySessionClock(Base):
    """What Foundry's clock did during one session, and what was done about it
    (#1382, D388, D390). One row per session, made when first needed.

    ``start_world_time`` / ``end_world_time`` are Foundry core world times, in
    seconds, when the session went in progress and when it completed.
    ``span_dismissed_at`` is a GM's "Keep" on the suggested span.
    ``recap_queued_at`` is when "Previously on..." was queued for the world: it
    is set once, so a reconnect never shows it again.
    """

    __tablename__ = "foundry_session_clock"

    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="CASCADE"),
        primary_key=True,
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    start_world_time: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    end_world_time: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    span_dismissed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    recap_queued_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class FoundryToken(Base):
    __tablename__ = "foundry_tokens"
    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_foundry_tokens_token_hash"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    world_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("foundry_worlds.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    token_hash: Mapped[str] = mapped_column(Text, nullable=False)
    foundry_user_id: Mapped[str] = mapped_column(Text, nullable=False)
    foundry_user_name: Mapped[str] = mapped_column(Text, nullable=False)
    paired_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_seen_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class FoundryCommand(Base):
    """What Wayside Table has asked a paired world to do (D335, #9).

    Contract: ``docs/design/foundry-push.md``. The id is also the command id on
    the wire. The payload is a whole document the adapter built on the server.
    ``source_id`` has no foreign key: the source may be deleted while the
    command waits.
    """

    __tablename__ = "foundry_commands"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('create_actor', 'update_actor', "
            "'create_journal', 'update_journal', "
            "'create_character', 'update_character', 'set_play', 'view_scene', "
            "'show_journal')",
            name="ck_foundry_commands_kind",
        ),
        CheckConstraint(
            "source_type IN ('generation_result', 'lore_entry', "
            "'reference_entry', 'character_sheet', 'scene', "
            "'shelf_reveal', 'session_recap')",
            name="ck_foundry_commands_source_type",
        ),
        CheckConstraint(
            "status IN ('queued', 'sent', 'done', 'failed', 'cancelled')",
            name="ck_foundry_commands_status",
        ),
        Index("ix_foundry_commands_campaign_status", "campaign_id", "status"),
        # One command in flight per source: a double click cannot queue twice.
        Index(
            "uq_foundry_commands_active_source",
            "campaign_id",
            "source_type",
            "source_id",
            "source_index",
            unique=True,
            postgresql_where=text("status IN ('queued', 'sent')"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB(astext_type=Text()), nullable=False)
    source_type: Mapped[str] = mapped_column(Text, nullable=False)
    source_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    source_index: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    link_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("foundry_links.id", ondelete="SET NULL"),
        nullable=True,
    )
    label: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="queued", server_default=text("'queued'")
    )
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    done_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    result: Mapped[dict | None] = mapped_column(
        JSONB(astext_type=Text()), nullable=True
    )
    error_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class FoundryLink(Base):
    """Which Foundry document a Wayside Table thing became (#146)."""

    __tablename__ = "foundry_links"
    __table_args__ = (
        CheckConstraint(
            "document_type IN ('Actor', 'JournalEntry')",
            name="ck_foundry_links_doctype",
        ),
        CheckConstraint(
            "source_type IN ('generation_result', 'lore_entry', "
            "'reference_entry', 'character_sheet', "
            "'shelf_reveal', 'session_recap')",
            name="ck_foundry_links_source_type",
        ),
        UniqueConstraint(
            "world_id",
            "source_type",
            "source_id",
            "source_index",
            "document_type",
            name="uq_foundry_links_source",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    world_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("foundry_worlds.id", ondelete="CASCADE"),
        nullable=False,
    )
    source_type: Mapped[str] = mapped_column(Text, nullable=False)
    source_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    source_index: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    document_type: Mapped[str] = mapped_column(
        Text, nullable=False, default="Actor", server_default=text("'Actor'")
    )
    document_id: Mapped[str] = mapped_column(Text, nullable=False)
    last_pushed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_push_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    # A linked character's sheet (#1249, source_type "character_sheet"): the
    # build projection Foundry last reported, the one at the last sync that
    # "Foundry's build differs" is measured against, when play state was last
    # accepted, and the lines of the last send's report.
    foundry_build: Mapped[dict | None] = mapped_column(
        JSONB(astext_type=Text()), nullable=True
    )
    foundry_build_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    foundry_build_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    baseline_build: Mapped[dict | None] = mapped_column(
        JSONB(astext_type=Text()), nullable=True
    )
    baseline_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    play_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    report: Mapped[list] = mapped_column(
        JSONB(astext_type=Text()),
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    # The party ledger and a linked character (#1464, D373/D374): the coins and
    # carried items Foundry last reported, the coin total the ledger expects
    # Foundry to hold, what is waiting to be sent, and the quantity last sent
    # for each ledger item. Shape: ``app/services/foundry_ledger.py``.
    ledger: Mapped[dict | None] = mapped_column(
        JSONB(astext_type=Text()), nullable=True
    )


class FoundrySuggestion(Base):
    """Something Foundry shows that the party ledger doesn't (#1464, D374): an
    item a character picked up, a ledger item Foundry no longer has, or one
    that moved to another character. The GM decides: accepted (the ledger
    changes) or dismissed (remembered, never offered again for that item)."""

    __tablename__ = "foundry_suggestions"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('gained', 'removed', 'moved')",
            name="ck_foundry_suggestions_kind",
        ),
        CheckConstraint(
            "status IN ('pending', 'accepted', 'dismissed')",
            name="ck_foundry_suggestions_status",
        ),
        UniqueConstraint(
            "character_id", "kind", "item_key", name="uq_foundry_suggestions_item"
        ),
        Index("ix_foundry_suggestions_campaign_status", "campaign_id", "status"),
    )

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
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    # What the suggestion is about, stable across reports: the Foundry item's
    # id (gained, moved) or the loot entry's id (removed).
    item_key: Mapped[str] = mapped_column(Text, nullable=False)
    foundry_item_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    loot_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("loot_entries.id", ondelete="CASCADE"),
        nullable=True,
    )
    # For "moved": the character the ledger says holds it.
    from_character_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaign_characters.id", ondelete="CASCADE"),
        nullable=True,
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    qty: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="pending", server_default=text("'pending'")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    decided_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    decided_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )


class FoundryActor(Base):
    """The latest snapshot of one world's player characters (#7, #8).

    Contract: ``docs/design/foundry-members.md``. A snapshot replaces the world's
    rows. ``owners`` holds Foundry user *names*, never ids; ``values`` holds
    only what the campaign's adapter asked for.
    """

    __tablename__ = "foundry_actors"
    __table_args__ = (
        UniqueConstraint(
            "world_id", "document_id", name="uq_foundry_actors_world_document"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    world_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("foundry_worlds.id", ondelete="CASCADE"),
        nullable=False,
    )
    document_id: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    owners: Mapped[list] = mapped_column(
        JSONB(astext_type=Text()),
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    values: Mapped[dict] = mapped_column(
        JSONB(astext_type=Text()),
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    owner_ids: Mapped[list] = mapped_column(
        JSONB(astext_type=Text()),
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    """The Foundry user ids (plain ids) of the non-GM owners, in step with
    ``owners``: how an owner is tied to the member whose character this is (D368)."""
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class FoundryUser(Base):
    """The latest snapshot of one world's users, and who each is (#1427, D368).

    ``member_user_id`` is the member the Foundry user is linked to: found by
    ownership of a linked character (``auto``), by a GM user's name (``auto``),
    or chosen by a GM (``gm``, which a snapshot never overrides). It is read
    only while that user is still a member of the campaign.
    """

    __tablename__ = "foundry_users"
    __table_args__ = (
        UniqueConstraint("world_id", "user_id", name="uq_foundry_users_world_user"),
        CheckConstraint(
            "link_source IN ('auto', 'gm')", name="ck_foundry_users_link_source"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    world_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("foundry_worlds.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    is_gm: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    member_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    link_source: Mapped[str | None] = mapped_column(Text, nullable=True)
    erasure_member_user_ids: Mapped[list] = mapped_column(
        JSONB(astext_type=Text()),
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    """Members whose characters this user owns, ambiguous or not (user ids as
    text). Used only to find a member's chat for erasure; attribution and
    whisper access never read it (D368)."""
    whisper_access: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    """May this link open a whisper? True for a GM's link, and for an automatic
    one found through a character a GM linked. A link resting on names alone
    stays False: it can erase and attribute, never grant reading (D368)."""
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


#: The kinds a play event may have (docs/design/foundry-play-record.md, "Data").
PLAY_KINDS = (
    "roll",
    "attack",
    "damage",
    "save",
    "skill",
    "spell",
    "initiative",
    "combat_start",
    "combat_end",
    "round",
    "turn",
    "chat",
    "bookmark",
)


class FoundryEvent(Base):
    """One thing that happened in Foundry while a session was played (#1382).

    Contract: ``docs/design/foundry-play-record.md``. Compact facts only, never
    chat HTML. ``source_id`` is Foundry's own id (plus a suffix for sub-events),
    unique per session, so a re-sent event is a no-op. ``audience`` ``gm`` is
    what Foundry showed only to the GMs.
    """

    __tablename__ = "foundry_events"
    __table_args__ = (
        CheckConstraint(
            "kind IN (" + ", ".join(f"'{k}'" for k in PLAY_KINDS) + ")",
            name="ck_foundry_events_kind",
        ),
        CheckConstraint(
            "audience IN ('public', 'gm')", name="ck_foundry_events_audience"
        ),
        UniqueConstraint(
            "session_id", "source_id", name="uq_foundry_events_session_source"
        ),
        Index("ix_foundry_events_session_at", "session_id", "at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    world_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("foundry_worlds.id", ondelete="SET NULL"),
        nullable=True,
    )
    source_id: Mapped[str] = mapped_column(Text, nullable=False)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    audience: Mapped[str] = mapped_column(Text, nullable=False)
    actor_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The speaking actor's Foundry id, kept on chat events only: it ties a typed
    # line to a member's linked character, so erasing the member can find it.
    actor_document_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True, index=False
    )
    # The Foundry user who typed or rolled it (a plain id), resolved to a member
    # through ``foundry_users`` when read or erased, never frozen here (D368).
    author_user_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Who they were AT INGEST, from the links valid when the event arrived (D368):
    # a later ownership change or relink must not move an old line to another
    # person. ``author_member_id`` is the author's member; ``party_member_ids``
    # (a whisper only) the author's and recipients' members whose links may open
    # a whisper. SQL NULL, never a JSON null, when there are none.
    author_member_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    party_member_ids: Mapped[list | None] = mapped_column(
        JSONB(astext_type=Text(), none_as_null=True), nullable=True
    )
    user_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    data: Mapped[dict] = mapped_column(
        JSONB(astext_type=Text()),
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    # The public form of an event that names a creature the players can't see
    # (D366). ``public_summary`` null means the event names no hidden creature
    # and players read ``summary``/``actor_name``/``data`` as they are.
    public_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    public_actor_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    public_data: Mapped[dict | None] = mapped_column(
        JSONB(astext_type=Text()), nullable=True
    )
