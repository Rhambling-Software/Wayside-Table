"""Tracks which reminders have already been delivered for each session.

Used by the poll_session_reminders beat task to ensure each
(session_id, offset_minutes) pair is delivered exactly once,
even across worker/broker restarts.
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, Integer, UniqueConstraint, ForeignKey, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class SessionReminderSent(Base):
    __tablename__ = "session_reminders_sent"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    offset_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    sent_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "session_id", "offset_minutes", name="uq_reminder_sent_session_offset"
        ),
    )
