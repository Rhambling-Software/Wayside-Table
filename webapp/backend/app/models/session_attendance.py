"""ORM model for session attendance records.

One row per (session, user) carrying two different facts about the same
person and the same evening, deliberately kept together:

* ``attended`` — did they turn up. Retrospective, owned by the GM (and by the
  recording auto-fill, #114), meaningful once the session is over.
* ``rsvp_status`` — are they coming. Prospective, owned by the player, set
  either from the web RSVP control (#370) or by reacting to the Discord
  ``session_confirmed`` embed.

They are separate columns because they are separate claims: "I intend to be
there" is not evidence that anyone was. NULL ``rsvp_status`` means "has not
answered", which a boolean could not express — that gap is the whole reason
#370 could not simply reuse ``attended``.

A row can therefore exist for the RSVP alone. ``attended_set_at`` says whether
anybody has decided the other half (#1634).
"""

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class RsvpStatus(str, enum.Enum):
    """A member's answer to "are you coming to this session?" (#370)."""

    yes = "yes"
    maybe = "maybe"
    no = "no"


class SessionAttendance(Base):
    """A record of whether a user attended a particular session."""

    __tablename__ = "session_attendance"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    attended: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # When the GM or a recording last decided ``attended``. NULL = nobody has:
    # the row is only an RSVP, and ``attended`` on it says nothing (#1634).
    attended_set_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # NULL = no answer yet. Never derived from ``attended``: a GM marking
    # somebody present after the fact is not that person having RSVPed.
    rsvp_status: Mapped[RsvpStatus | None] = mapped_column(
        SAEnum(RsvpStatus, name="rsvpstatus"), nullable=True
    )
    # When ``rsvp_status`` was last written. ``noted_at`` is the row's creation
    # stamp and stays that, so a row created by the GM's attendance tools and
    # later RSVPed on does not claim the RSVP arrived first.
    rsvp_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    noted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "session_id", "user_id", name="uq_session_attendance_session_user"
        ),
    )

    # ── Relationships ──────────────────────────────────────────────────────────
    session: Mapped["Session"] = relationship(  # noqa: F821
        back_populates="attendance"
    )
    user: Mapped["User"] = relationship(  # noqa: F821
        back_populates="attendance_records"
    )
