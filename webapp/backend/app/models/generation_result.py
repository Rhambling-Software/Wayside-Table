"""ORM model for GM Workbench generation results (#138).

A ``GenerationResult`` persists one GM Workbench tool run — its input ``params``,
the produced ``output``, and an async ``status`` the Workbench UI polls
(``pending`` → ``ready`` / ``failed``). Rows are campaign-scoped and GM-only.
A run is kept by being in a prep sheet or For later (lane 6, D39); anything
else is swept 30 days after it was made (or taken out of a sheet) by a daily
Celery beat task. ``pinned`` is History's retired keep-pin: the sweep still
honours it until the old History panel, the only thing that sets it, goes. ``token_usage`` captures provider usage
for future metering (§6) — it is recorded only, never enforced as a quota here.

Follows the JSONB/UUID conventions in ``models/lore_entry.py``. ``status`` is a
plain TEXT column + a CHECK constraint (not a PG enum) so new statuses can be
added without a type migration — the same pattern ``game_system_schema.py`` uses.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

# Async lifecycle states the Workbench UI polls. Kept as plain strings (TEXT +
# CHECK, not a PG enum) so a new status needs no type migration.
GENERATION_STATUS_PENDING = "pending"
GENERATION_STATUS_READY = "ready"
GENERATION_STATUS_FAILED = "failed"
GENERATION_STATUSES = (
    GENERATION_STATUS_PENDING,
    GENERATION_STATUS_READY,
    GENERATION_STATUS_FAILED,
)


class GenerationResult(Base):
    """A persisted GM Workbench tool run — params, output, and async status (#138)."""

    __tablename__ = "generation_results"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    tool_id: Mapped[str] = mapped_column(Text, nullable=False)
    params: Mapped[dict] = mapped_column(
        JSONB(astext_type=Text()),
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    # none_as_null=True stores a Python None as SQL NULL (not the JSON scalar
    # 'null'), keeping `output IS NULL` clean while the run is still pending.
    output: Mapped[dict | None] = mapped_column(
        JSONB(astext_type=Text(), none_as_null=True),
        nullable=True,
        default=None,
    )
    status: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=GENERATION_STATUS_PENDING,
        server_default=text("'pending'"),
    )
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    pinned: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Provider usage captured for future metering (§6); recorded, never enforced.
    token_usage: Mapped[dict | None] = mapped_column(
        JSONB(astext_type=Text(), none_as_null=True),
        nullable=True,
        default=None,
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # History's Delete is soft, with an undo (lane 6, IS-344); the sweep purges
    # a deleted run a day later. A deleted run is left out of every read.
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'ready', 'failed')",
            name="ck_generation_results_status",
        ),
        Index(
            "ix_generation_results_campaign_tool",
            "campaign_id",
            "tool_id",
        ),
    )
