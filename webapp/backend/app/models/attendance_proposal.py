"""ORM model for auto-generated attendance proposals (#114).

When a recorded session is processed, the pipeline proposes attendance from
who was in the voice channel: members with captured audio (``spoke``) and
members who were in-channel but silent (``in_channel_silent``).  Proposals are
a *draft* the GM reviews — they never touch manually-set ``SessionAttendance``
rows.  Discord users with no linked account are surfaced separately on the
session (``attendance_unmatched_speakers``), never as a proposal.
"""

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class AttendanceProposalSource(str, enum.Enum):
    """How a member's attendance was inferred from the recording."""

    spoke = "spoke"  # captured audio for this member
    in_channel_silent = "in_channel_silent"  # in voice channel but no audio


class AttendanceProposal(Base):
    """A proposed (unconfirmed) attendance record for a session member."""

    __tablename__ = "attendance_proposals"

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
    source: Mapped[AttendanceProposalSource] = mapped_column(
        SAEnum(AttendanceProposalSource, name="attendanceproposalsource"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "session_id", "user_id", name="uq_attendance_proposals_session_user"
        ),
    )
