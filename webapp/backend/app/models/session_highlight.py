"""ORM model for the quote board and session highlights (#116).

A ``SessionHighlight`` is a memorable quote or key moment extracted from a
session's diarized transcript by the summarisation LLM (or added manually by the
GM). Rows are **approval-gated**: they are created with ``approved=False`` during
audio processing and only become player-visible when the GM approves the
session's audio.

``campaign_id`` is denormalised (copied from the owning session) so the
campaign-wide "quote board" surface can be queried without a join back through
``sessions``.
"""

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class HighlightKind(str, enum.Enum):
    """What a highlight row represents."""

    quote = "quote"  # A verbatim line lifted from the transcript (has a speaker)
    moment = "moment"  # A free-form key-moment description (no speaker)


class SessionHighlight(Base):
    """A quote or key moment for a session, gated on GM approval."""

    __tablename__ = "session_highlights"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Denormalised from the session for the campaign-wide quote board query.
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    kind: Mapped[HighlightKind] = mapped_column(
        SAEnum(HighlightKind, name="highlightkind"), nullable=False
    )
    # NULL for moments; the attributed speaker name for quotes.
    speaker: Mapped[str | None] = mapped_column(Text, nullable=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    # The originating [HH:MM:SS] transcript marker, when known.
    timestamp_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    approved: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # The GM who last manually added/edited this highlight; NULL for untouched
    # auto-extracted rows.
    edited_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )


class LineOfTheNightVote(Base):
    """One member's vote for a session's line of the night (#1191).

    Unique per ``(session_id, voter_id)``: a member has one vote and changes it
    by replacing the row. ``highlight_id`` cascades, so a re-run of the summary
    (which replaces the highlights) takes the votes cast for them away too.
    """

    __tablename__ = "line_of_the_night_votes"
    __table_args__ = (
        UniqueConstraint(
            "session_id", "voter_id", name="uq_line_of_the_night_votes_session_voter"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    highlight_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("session_highlights.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    voter_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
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
