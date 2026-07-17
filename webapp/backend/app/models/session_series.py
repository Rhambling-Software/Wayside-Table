"""ORM model for recurring session series (issue #98).

A SessionSeries is a template that a Celery Beat task (materialize_session_series)
expands into concrete confirmed ``sessions`` rows on a rolling window.  The
series owns the recurrence rule (cadence, weekday, time-of-day, end condition);
each materialised occurrence is an ordinary direct-mode Session that carries a
back-reference (``series_id`` + ``series_occurrence_date``) for idempotency.
"""

import enum
import uuid
from datetime import date, datetime, time

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Integer,
    Text,
    Time,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class SeriesCadence(str, enum.Enum):
    """How often a session series recurs."""

    weekly = "weekly"  # Every 7 days on `weekday`
    biweekly = "biweekly"  # Every 14 days, phase-aligned to the first occurrence
    monthly_by_weekday = "monthly_by_weekday"  # Nth `weekday` of each month


class SessionSeries(Base):
    """A recurrence rule that materialises into concrete confirmed sessions."""

    __tablename__ = "session_series"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    cadence: Mapped[SeriesCadence] = mapped_column(
        SAEnum(SeriesCadence, name="seriescadence"), nullable=False
    )
    # 0=Monday .. 6=Sunday, matching Python's date.weekday().
    weekday: Mapped[int] = mapped_column(Integer, nullable=False)
    # Naive wall-clock time, interpreted in the campaign timezone at materialize.
    time_of_day: Mapped[time] = mapped_column(Time, nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    # End-by date (inclusive). Null with null `count` => open-ended.
    until_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    # End-after-N-occurrences. Null with null `until_date` => open-ended.
    count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Materialised into each occurrence's end_time.
    default_duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    title_template: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
