"""AuditLog model — records significant admin and security events."""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class AuditLog(Base):
    __tablename__ = "audit_logs"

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
