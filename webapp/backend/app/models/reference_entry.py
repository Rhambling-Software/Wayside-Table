"""ORM model for one record inside a content pack (#553).

Every format normalises to this one shape: a creature from a Foundry export, a
spell from a 5etools homebrew file and a house rule typed into a spreadsheet
are the same row with a different ``kind``. What each source called things
survives in ``extra`` and ``source_ref`` so an export can reconstruct it.

``system_id`` is denormalised from the pack on purpose. Search filters by game
system on every query and joins to the pack anyway for its licence and name,
but the ``(system_id, kind)`` index is what keeps "PF2e creatures" from
scanning every record on the instance, and an index cannot span a join.
Packs never change system, so the copy cannot drift.

``search_vector`` is a stored generated column, the same shape the session
summary/transcript search uses (``d4e5f6g7h8i9``), with weights: the name
matters most, traits and the one-line summary next, the body last. It is
generated rather than trigger-maintained so it cannot be out of date, and
``traits`` is cast to text rather than unnested because a generated column's
expression may not contain a subquery — the JSON punctuation tokenises away.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.content_pack import VISIBILITIES, _in_list, utcnow
from app.reference.adapters.base import KINDS

#: The generated ``search_vector`` expression, shared by the model and the
#: migration so the two cannot disagree about what is indexed.
SEARCH_VECTOR_SQL = (
    "setweight(to_tsvector('english'::regconfig, coalesce(name, '')), 'A') || "
    "setweight(to_tsvector('english'::regconfig, coalesce(traits::text, '')), 'B') || "
    "setweight(to_tsvector('english'::regconfig, coalesce(summary, '')), 'B') || "
    "setweight(to_tsvector('english'::regconfig, coalesce(body_md, '')), 'C')"
)


class ReferenceEntry(Base):
    """One creature, spell, item, rule or other thing from a pack."""

    __tablename__ = "reference_entries"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    pack_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("content_packs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    system_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("game_systems.id", ondelete="RESTRICT"),
        nullable=False,
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    slug: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    # Numeric, not int: 5e challenge ratings below 1 are eighths and quarters.
    level: Mapped[float | None] = mapped_column(Numeric, nullable=True)
    traits: Mapped[list] = mapped_column(
        JSONB(astext_type=Text()),
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    summary: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=text("''")
    )
    body_md: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=text("''")
    )
    #: A Quest Board stat envelope ``{"system","schema_version","values"}``, or
    #: NULL when the kind has no schema or the numbers failed validation (in
    #: which case they are kept verbatim in ``extra``).
    stats: Mapped[dict | None] = mapped_column(JSONB(astext_type=Text()), nullable=True)
    #: Structured per kind (lane 11, contract §3.3): an item's price and bulk,
    #: a class's levels, a condition's modifiers… A creature's is a
    #: creature-definition ``data`` document. What an adapter cannot map stays
    #: in ``extra``.
    fields: Mapped[dict] = mapped_column(
        JSONB(astext_type=Text()),
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    extra: Mapped[dict] = mapped_column(
        JSONB(astext_type=Text()),
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    #: The values the rules browser's filters query (#1242), computed from the
    #: system's browse definition by ``app.reference.browse_defs.facets_for``;
    #: ``_v`` is the definition version they came from, so a changed definition
    #: finds its stale rows. Kept apart from ``fields`` because unpacking
    #: ``fields`` (the whole description) for every row was the slow part.
    facets: Mapped[dict] = mapped_column(
        JSONB(astext_type=Text()),
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    visibility: Mapped[str] = mapped_column(
        Text, nullable=False, default="members", server_default=text("'members'")
    )
    source_ref: Mapped[dict] = mapped_column(
        JSONB(astext_type=Text()),
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    licence: Mapped[dict | None] = mapped_column(
        JSONB(astext_type=Text()), nullable=True
    )
    search_vector: Mapped[str | None] = mapped_column(
        TSVECTOR,
        Computed(SEARCH_VECTOR_SQL, persisted=True),
        nullable=True,
    )
    # Python-side defaults for the same reason as ContentPack's — see
    # `app.models.content_pack.utcnow`.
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

    pack: Mapped["ContentPack"] = relationship(  # noqa: F821
        back_populates="entries"
    )

    __table_args__ = (
        UniqueConstraint("pack_id", "kind", "slug", name="uq_reference_entries_slug"),
        CheckConstraint(_in_list("kind", KINDS), name="ck_reference_entries_kind"),
        CheckConstraint(
            _in_list("visibility", VISIBILITIES),
            name="ck_reference_entries_visibility",
        ),
        Index(
            "ix_reference_entries_search_vector",
            "search_vector",
            postgresql_using="gin",
        ),
        Index(
            "ix_reference_entries_facets",
            "facets",
            postgresql_using="gin",
            postgresql_ops={"facets": "jsonb_path_ops"},
        ),
        Index("ix_reference_entries_system_id_kind", "system_id", "kind"),
        Index(
            "ix_reference_entries_name_prefix",
            text("lower(name) text_pattern_ops"),
        ),
    )
