"""ORM model for the game system registry (#133).

A ``GameSystem`` is a TTRPG ruleset (D&D 5e, Pathfinder 2e, ...) that a
``Campaign`` may optionally link to via ``Campaign.game_system_id``. Linking a
campaign to a system is intended to power later, more system-aware features
(LLM prompt hints, Foundry VTT import) without parsing the free-text
``Campaign.game_system`` column. Linking never overwrites that column — see
``app.services.game_system_service.resolve_effective_system_name``.

A handful of built-in systems (D&D 5e, Pathfinder 2e, a system-agnostic
"Generic" fallback) are seeded by migration with fixed ids
(``app.services.game_system_service.BUILTIN_SYSTEMS``). ``is_builtin=False``
rows are reserved for a future admin-managed custom-system phase.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class GameSystem(Base):
    """A tabletop RPG ruleset campaigns can link to."""

    __tablename__ = "game_systems"
    __table_args__ = (UniqueConstraint("key", name="uq_game_systems_key"),)

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    # Stable machine identifier (e.g. "dnd5e") — used by the seed migration and
    # the test harness's self-healing seed to look rows up idempotently.
    key: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    short_name: Mapped[str] = mapped_column(Text, nullable=False)
    publisher: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Alternate spellings/abbreviations a later fuzzy-match phase can use to
    # suggest a system from a campaign's free-text game_system value.
    aliases: Mapped[list[str]] = mapped_column(
        JSONB(astext_type=Text()),
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    # Short LLM context blurb about this system's conventions (classes/levels,
    # ability scores, AC/HP, difficulty rating, etc.) for later prompt-building
    # phases. Not consumed by this issue.
    prompt_hint: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Foundry VTT system module id (e.g. "dnd5e"), for a later import phase.
    foundry_system_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_builtin: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    # The content pack whose ``system.json`` introduced this system (lane 11,
    # pack format v2): only that pack may update it. NULL for built-ins and for
    # systems made by hand. ``use_alter``: content_packs points back at
    # game_systems, so the table order has a cycle.
    created_by_pack_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "content_packs.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_game_systems_created_by_pack",
        ),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    campaigns: Mapped[list["Campaign"]] = relationship(  # noqa: F821
        back_populates="game_system_ref"
    )
