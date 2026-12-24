"""ORM model for an imported content pack (#553).

A pack is a *unit of provenance*: one source file or URL, one licence
declaration, one affirmation by one person, one scope. Everything a host might
later need to act on — who loaded it, when, under what claim, and what it says
its licence is — hangs off this row, which is why disable and remove operate on
a pack rather than on individual records. When a rightsholder writes in (#555),
the answer has to be one action with a known blast radius.

Scope is the visibility boundary:

``instance``
    Loaded by an admin. Every campaign of that game system can search it.
    ``campaign_id`` is NULL, and the pack ``key`` is unique across the instance.

``campaign``
    Loaded by a GM. Visible in that campaign only. ``key`` is unique within the
    campaign, so two campaigns may each hold their own "bestiary".

Both invariants are partial unique indexes rather than one composite unique
constraint, because ``UNIQUE (campaign_id, key)`` does not constrain instance
packs at all — NULLs are distinct in a unique index, so every instance pack
would be unique to Postgres however many times the same key was loaded.

TEXT + CHECK rather than a PG enum for ``scope``, ``status`` and
``default_visibility``, per the house rule: a new status should cost a
migration that alters a constraint, not one that rewrites a type other tables
may reference.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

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

#: Where a pack is visible. See the module docstring.
SCOPES = ("instance", "campaign")

#: A pack's lifecycle. ``importing`` is only ever seen on the asynchronous
#: path, for a pack with no records yet; ``failed`` carries its reason in
#: ``status_detail`` and holds no records, because the import transaction is
#: all-or-nothing. ``disabled`` is an administrator's, and an import never ends
#: it. The changes between them are in :mod:`app.reference.pack_state`.
STATUSES = ("importing", "active", "failed", "disabled")

#: Who may see a record by default. Instance packs default to ``members``
#: (an admin loading a monster manual means everyone to have it); campaign
#: packs default to ``gm`` (a GM's own notes are not a player handout).
VISIBILITIES = ("members", "gm")


def _in_list(column: str, values: tuple[str, ...]) -> str:
    rendered = ", ".join(f"'{value}'" for value in values)
    return f"{column} IN ({rendered})"


def utcnow() -> datetime:
    """The value SQLAlchemy writes for the timestamp columns.

    Python-side rather than relying on the ``server_default``/``onupdate`` SQL
    alone. A server-side default is not fetched back after an INSERT, and a
    server-side ``onupdate`` *expires* the attribute after an UPDATE, so
    reading ``pack.updated_at`` to build the API response would trigger a lazy
    refresh — which in an async session is a ``MissingGreenlet``, not a query.
    The SQL defaults stay in the DDL for rows written outside the ORM.
    """
    return datetime.now(timezone.utc)


class ContentPack(Base):
    """One imported unit of reference content."""

    __tablename__ = "content_packs"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    scope: Mapped[str] = mapped_column(Text, nullable=False)
    campaign_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    # RESTRICT, not CASCADE: a game system with packs loaded against it is not
    # something to delete out from under them silently.
    system_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("game_systems.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    key: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[str | None] = mapped_column(Text, nullable=True)
    publisher: Mapped[str | None] = mapped_column(Text, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    language: Mapped[str] = mapped_column(
        Text, nullable=False, default="en", server_default=text("'en'")
    )
    format: Mapped[str] = mapped_column(Text, nullable=False)
    #: ``{"filename"|"url", "sha256", "bytes"}``. Never the bytes themselves —
    #: Quest Board does not keep a copy of what was uploaded.
    source: Mapped[dict] = mapped_column(
        JSONB(astext_type=Text()),
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    #: The ``Licence`` dataclass as a dict, exactly as the adapter read it.
    licence: Mapped[dict] = mapped_column(
        JSONB(astext_type=Text()),
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    #: ``{"records": n, "by_kind": {...}, "warnings": n}``.
    counts: Mapped[dict] = mapped_column(
        JSONB(astext_type=Text()),
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="active", server_default=text("'active'")
    )
    status_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: ``{"state": "reading"|"failed", "version", "at", "detail"}`` while a newer
    #: file is being read for a pack that is already in use, and after that file
    #: failed. The pack itself keeps its records and status until the new ones
    #: are written (#1740). ``None`` otherwise.
    pending_update: Mapped[dict | None] = mapped_column(
        JSONB(astext_type=Text(), none_as_null=True), nullable=True
    )
    default_visibility: Mapped[str] = mapped_column(
        Text, nullable=False, default="members", server_default=text("'members'")
    )
    #: ``{"version", "accepted_at", "user_id", "text_sha256"}`` — see
    #: :mod:`app.reference.affirmation`.
    affirmation: Mapped[dict] = mapped_column(
        JSONB(astext_type=Text()),
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    imported_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    imported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=utcnow,
        nullable=False,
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
    disabled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # No FK: the admin who disabled a pack may later delete their account, and
    # the record of the action should outlive them — the same reasoning as
    # audit_logs.actor_id.
    disabled_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )

    entries: Mapped[list["ReferenceEntry"]] = relationship(  # noqa: F821
        back_populates="pack",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    __table_args__ = (
        CheckConstraint(_in_list("scope", SCOPES), name="ck_content_packs_scope"),
        CheckConstraint(_in_list("status", STATUSES), name="ck_content_packs_status"),
        CheckConstraint(
            _in_list("default_visibility", VISIBILITIES),
            name="ck_content_packs_default_visibility",
        ),
        CheckConstraint(
            "(scope = 'campaign' AND campaign_id IS NOT NULL) OR "
            "(scope = 'instance' AND campaign_id IS NULL)",
            name="ck_content_packs_scope_campaign",
        ),
        Index(
            "uq_content_packs_instance_key",
            "key",
            unique=True,
            postgresql_where=text("scope = 'instance'"),
        ),
        Index(
            "uq_content_packs_campaign_key",
            "campaign_id",
            "key",
            unique=True,
            postgresql_where=text("scope = 'campaign'"),
        ),
        Index("ix_content_packs_system_id_status", "system_id", "status"),
    )
