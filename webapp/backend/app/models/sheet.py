"""Character sheets and stat blocks on the server (lane 11 PR 3, #737).

Three tables (contract §3.1):

``sheet_definitions``
    A definition document (§3.2) for one (game system, entity kind, version).
    Built-in definitions are data files under ``app/sheets/builtin/`` (D220),
    self-healed into rows by ``sheet_definitions_service.ensure_builtin``; a
    pack may ship a newer version, which wins (the *active* definition for a
    system and kind is the highest active version). Never deleted (D83): a
    sheet keeps the version it was made under.

``character_sheets``
    One sheet, which always belongs to its wiki page (D202) — the page's
    audience gates the whole sheet, and each field's own audience narrows it
    (``field_visibility``). The **source** half (``data``, ``entries``,
    ``overrides``) is versioned; the **hot** half (``resources``: HP,
    conditions, spell slots…) is written at the table without a version
    (IS-414) and bumps ``resources_rev`` for the table's poll. ``level_waiting_*``
    is neither: a milestone campaign's GM saying the next level is the
    player's to take (D255), written with no version and never exported.

``character_sheet_versions``
    Snapshots of the source half *after* a save (never ``resources`` or
    ``rolls_log``). Saves by one author coalesce into one row per ten minutes
    (owner answer L4); creation, restore, level-up and conversion are always
    rows of their own.

TEXT + CHECK rather than PG enums, and Python-side timestamps, as
``app.models.content_pack`` explains.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.content_pack import _in_list, utcnow

#: What a definition describes. ``group`` is reserved (IS-436).
ENTITY_KINDS = ("character", "creature", "group")
DEFINITION_STATUSES = ("draft", "active", "deprecated")
#: ``generated`` = exploded from a legacy ``game_system_schemas`` row (PR 7).
DEFINITION_SOURCES = ("builtin", "pack", "generated")
#: ``creating`` = Start a character, before the page exists (wave B, D202).
SHEET_STATUSES = ("creating", "active")
VERSION_KINDS = (
    "save",
    "creation",
    "level_before",
    "level_up",
    "restore",
    "conversion",
    "import",
    "migration",
    "foundry",
)


def _jsonb(default, server: str, nullable: bool = False):
    return mapped_column(
        JSONB(astext_type=Text()),
        nullable=nullable,
        default=default,
        server_default=text(server),
    )


class SheetDefinition(Base):
    """One version of one system's character or creature definition."""

    __tablename__ = "sheet_definitions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    system_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("game_systems.id", ondelete="RESTRICT"),
        nullable=False,
    )
    entity_kind: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="active", server_default=text("'active'")
    )
    source: Mapped[str] = mapped_column(Text, nullable=False)
    pack_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("content_packs.id", ondelete="SET NULL"),
        nullable=True,
    )
    #: The document's ``sheet.id`` (``pf2e-character``).
    key: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    #: ``{id, name, url, notice}``.
    licence: Mapped[dict | None] = mapped_column(
        JSONB(astext_type=Text(), none_as_null=True), nullable=True
    )
    definition: Mapped[dict] = mapped_column(JSONB(astext_type=Text()), nullable=False)
    #: sha256 of the canonical JSON (``app.sheets.definition_model.digest``).
    digest: Mapped[str] = mapped_column(Text, nullable=False)
    fixtures_report: Mapped[dict] = _jsonb(dict, "'{}'::jsonb")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=utcnow,
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=utcnow,
        onupdate=utcnow,
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint(
            "system_id",
            "entity_kind",
            "version",
            name="uq_sheet_definitions_version",
        ),
        CheckConstraint(
            _in_list("entity_kind", ENTITY_KINDS),
            name="ck_sheet_definitions_entity_kind",
        ),
        CheckConstraint("version >= 1", name="ck_sheet_definitions_version"),
        CheckConstraint(
            _in_list("status", DEFINITION_STATUSES),
            name="ck_sheet_definitions_status",
        ),
        CheckConstraint(
            _in_list("source", DEFINITION_SOURCES),
            name="ck_sheet_definitions_source",
        ),
        Index(
            "ix_sheet_definitions_system_kind_status",
            "system_id",
            "entity_kind",
            "status",
        ),
    )


class CharacterSheet(Base):
    """A character sheet or a stat block, on its wiki page (D202)."""

    __tablename__ = "character_sheets"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    #: NULL only while ``status='creating'`` (Start a character, wave B).
    lore_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    definition_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sheet_definitions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    system_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("game_systems.id", ondelete="RESTRICT"),
        nullable=False,
    )
    entity_kind: Mapped[str] = mapped_column(Text, nullable=False)
    definition_version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="active", server_default=text("'active'")
    )
    #: Flat map keyed by field path (``"abilities.dex.mod": 4``).
    data: Mapped[dict] = _jsonb(dict, "'{}'::jsonb")
    #: Rows from content (§3.3).
    entries: Mapped[list] = _jsonb(list, "'[]'::jsonb")
    #: The hot half: HP, conditions, slots… never versioned (IS-414).
    resources: Mapped[dict] = _jsonb(dict, "'{}'::jsonb")
    #: ``{path: {value, reason}}`` for ``overridable`` computed fields.
    overrides: Mapped[dict] = _jsonb(dict, "'{}'::jsonb")
    #: ``{path | group id | "*": audience_json}`` (``audience_service``).
    field_visibility: Mapped[dict] = _jsonb(dict, "'{}'::jsonb")
    #: GM locks (IS-407): paths a player may not write.
    locked_paths: Mapped[list] = _jsonb(list, "'[]'::jsonb")
    rolls_log: Mapped[list] = _jsonb(list, "'[]'::jsonb")
    #: Provenance; ``{"legacy": {...}}`` for a converted stat block (D205).
    source_ref: Mapped[dict] = _jsonb(dict, "'{}'::jsonb")
    #: Autosave concurrency: bumps on every versioned save, not on hot writes.
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    #: Bumps on every hot write (the table's poll).
    resources_rev: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    #: A milestone campaign's GM lets the player take the next level (D255,
    #: #1007): the level that is waiting, when the GM said so, and which GM.
    #: Table state, not sheet content — never versioned, never exported. It
    #: counts only while it names the level after the sheet's own, so a level
    #: changed any other way leaves a stale mark meaning nothing.
    level_waiting_to: Mapped[int | None] = mapped_column(Integer, nullable=True)
    level_waiting_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    level_waiting_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=utcnow,
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=utcnow,
        onupdate=utcnow,
        nullable=False,
    )

    __table_args__ = (
        CheckConstraint(
            _in_list("entity_kind", ENTITY_KINDS),
            name="ck_character_sheets_entity_kind",
        ),
        CheckConstraint(
            _in_list("status", SHEET_STATUSES), name="ck_character_sheets_status"
        ),
        CheckConstraint(
            "status = 'creating' OR lore_entry_id IS NOT NULL",
            name="ck_character_sheets_page",
        ),
        Index(
            "uq_character_sheets_lore_entry",
            "lore_entry_id",
            unique=True,
            postgresql_where=text("lore_entry_id IS NOT NULL"),
        ),
    )


class CharacterSheetVersion(Base):
    """The source half of a sheet after one save (or a coalesced run)."""

    __tablename__ = "character_sheet_versions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    sheet_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("character_sheets.id", ondelete="CASCADE"),
        nullable=False,
    )
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=text("''")
    )
    definition_version: Mapped[int] = mapped_column(Integer, nullable=False)
    #: The game system these values were written under (#958): a conversion
    #: changes the sheet's system, and a version of another system's can't be
    #: put back. NULL reads as "the sheet's own system".
    system_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("game_systems.id", ondelete="SET NULL"),
        nullable=True,
    )
    data: Mapped[dict] = mapped_column(JSONB(astext_type=Text()), nullable=False)
    entries: Mapped[list] = mapped_column(JSONB(astext_type=Text()), nullable=False)
    overrides: Mapped[dict] = mapped_column(JSONB(astext_type=Text()), nullable=False)
    field_visibility: Mapped[dict] = mapped_column(
        JSONB(astext_type=Text()), nullable=False
    )
    locked_paths: Mapped[list] = mapped_column(
        JSONB(astext_type=Text()), nullable=False
    )
    author_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=utcnow,
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=utcnow,
        onupdate=utcnow,
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint(
            "sheet_id", "number", name="uq_character_sheet_versions_number"
        ),
        CheckConstraint(
            _in_list("kind", VERSION_KINDS), name="ck_character_sheet_versions_kind"
        ),
        Index(
            "ix_character_sheet_versions_sheet_created",
            "sheet_id",
            text("created_at DESC"),
        ),
    )
