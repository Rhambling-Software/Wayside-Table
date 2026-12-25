"""ORM models for standing weekly availability and dated absences.

These power the availability grid on the session-create form and the voting
grid, and feed the session-at-risk warnings. Weekly windows and absences are
stored and interpreted in each user's OWN timezone (``User.timezone``); the
conversion from a session's absolute UTC instant into the user's local
weekday/time (or local date) happens in ``availability_service`` — this is the
correctness core of the feature (see #95 for the same timezone discipline).
"""

import uuid
from datetime import date, time

from sqlalchemy import Date, ForeignKey, Integer, Text, Time
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column


from app.database import Base


class UserWeeklyAvailability(Base):
    """A recurring weekly window during which a user is free to play.

    ``weekday`` uses ``datetime.weekday()`` semantics (0=Monday .. 6=Sunday).
    ``start_time``/``end_time`` are wall-clock times in the user's own timezone.
    An ``end_time`` before the ``start_time`` is on the next day (#1643).
    """

    __tablename__ = "user_weekly_availability"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    weekday: Mapped[int] = mapped_column(Integer, nullable=False)
    start_time: Mapped[time] = mapped_column(Time, nullable=False)
    end_time: Mapped[time] = mapped_column(Time, nullable=False)


class UserAbsence(Base):
    """A dated range during which a user is away (interpreted in their timezone)."""

    __tablename__ = "user_absences"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
