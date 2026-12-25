"""Recording the room from one microphone, and naming its voices (#1541).

``RoomRecordingPart`` is one piece of a recording the browser sent in chunks, in
order (``docs/design/room-recording.md``). ``SessionVoice`` is one speaker the
ASR server separated, which the GM names before the summary is written.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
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

PART_KINDS = ("mic", "file")
VOICE_ASSIGNMENTS = ("member", "guest", "several", "noise")
RECORDING_SOURCES = ("discord", "room")


class RoomRecordingPart(Base):
    """One uploaded piece of a room recording."""

    __tablename__ = "room_recording_parts"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    filename: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_type: Mapped[str] = mapped_column(Text, nullable=False)
    bytes_received: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default=text("0")
    )
    #: A file's whole size, as the browser gave it (#1727). NULL for a
    #: microphone part, and for a part made before this was kept.
    size: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    seconds_received: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    closed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    __table_args__ = (
        UniqueConstraint("session_id", "seq", name="uq_room_recording_parts_seq"),
        CheckConstraint(
            "kind IN (" + ", ".join(f"'{k}'" for k in PART_KINDS) + ")",
            name="ck_room_recording_parts_kind",
        ),
    )


class SessionVoice(Base):
    """One voice the ASR server found in a room recording."""

    __tablename__ = "session_voices"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    label: Mapped[str] = mapped_column(Text, nullable=False)
    seconds: Mapped[float] = mapped_column(Float, nullable=False)
    turns: Mapped[int] = mapped_column(Integer, nullable=False)
    spread: Mapped[float | None] = mapped_column(Float, nullable=True)
    may_be_several: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    clips: Mapped[list] = mapped_column(JSONB, nullable=False)
    assignment: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The lines of a voice named ``noise``, put aside rather than lost, so
    # naming it again brings them back (#1541).
    removed_lines: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    __table_args__ = (
        UniqueConstraint("session_id", "number", name="uq_session_voices_number"),
        CheckConstraint(
            "assignment IS NULL OR assignment IN ("
            + ", ".join(f"'{a}'" for a in VOICE_ASSIGNMENTS)
            + ")",
            name="ck_session_voices_assignment",
        ),
    )
