"""ORM model for versioned game-system stat schemas (#139).

A ``GameSystemSchema`` is a versioned description of the structured stat fields
a ``GameSystem`` supports for each applicable lore ``entry_type`` (v1 covers
``npc`` and ``creature``). The ``definition`` JSON drives both server-side
validation (``app.services.game_system_service.validate_stats_values``) and the
frontend stat-block editor (#140).

Rows for the built-in systems are seeded by migration with the schema JSON files
under ``app/game_systems/<key>/schema_v1.json``; the test harness (which builds
tables via ``create_all`` and never runs migrations) self-heals the same rows
through ``game_system_service.ensure_builtin_schemas`` — the same pattern #133
uses for ``ensure_builtin_systems``.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class GameSystemSchema(Base):
    """A versioned stat-field schema for a game system (#139)."""

    __tablename__ = "game_system_schemas"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    system_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("game_systems.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    # TEXT + CHECK constraint (not a PG enum) so new statuses can be added
    # without a type migration. Values: draft / active / deprecated.
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="active", server_default=text("'active'")
    )
    definition: Mapped[dict] = mapped_column(
        JSONB(astext_type=Text()), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "system_id", "version", name="uq_game_system_schema_version"
        ),
        CheckConstraint(
            "status IN ('draft', 'active', 'deprecated')",
            name="ck_game_system_schema_status",
        ),
    )
