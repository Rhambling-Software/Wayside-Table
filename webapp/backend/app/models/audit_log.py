"""AuditLog model — records significant admin and security events."""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, Index, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_campaign_id_created_at", "campaign_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=text("now()"),
        nullable=False,
        index=True,
    )
    # Who performed the action — None for system/bot actions.
    actor_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True, index=True)
    # Short machine-readable event identifier, e.g. "admin.role.grant".
    event: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    # Human-readable summary.
    description: Mapped[str] = mapped_column(Text, nullable=False)
    # Arbitrary JSON context (IDs, before/after values, IP address, etc.).
    context: Mapped[dict | None] = mapped_column(
        JSONB(astext_type=Text()), nullable=True
    )
    # Campaign this event is scoped to, where applicable (None = global/system event).
    # No FK — campaigns can be hard-deleted and the log entry should survive that.
    campaign_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True, index=True)
    # Type of the affected entity, e.g. "campaign"/"user"/"session"/"member".
    target_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    # ID of the affected entity, stored as text (not a FK) so it can reference
    # an already-deleted row.
    target_id: Mapped[str | None] = mapped_column(Text, nullable=True)
