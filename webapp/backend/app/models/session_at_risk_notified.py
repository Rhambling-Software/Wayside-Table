"""Tracks which confirmed sessions have already fired an at-risk warning.

Mirrors ``SessionReminderSent``: it is the idempotency record for the
``poll_session_at_risk`` beat task so exactly one ``session_at_risk`` bot event
is sent per session per confirmed time, even across worker/broker restarts.

The dedup key is ``(session_id, confirmed_time)`` — storing the session's
``confirmed_time`` at the moment of notification means a reschedule to a new
time yields a new key and re-arms the warning, while the same time never
notifies twice.
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class SessionAtRiskNotified(Base):
    __tablename__ = "session_at_risk_notified"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    confirmed_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    notified_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "session_id", "confirmed_time", name="uq_at_risk_session_confirmed_time"
        ),
    )
