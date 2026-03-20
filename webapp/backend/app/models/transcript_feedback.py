"""ORM model for party accuracy feedback on AI-generated session transcripts.

After the bot posts a session_summarised embed, party members react with
👍 / ⚠️ / ❌ to indicate whether the summary looks accurate.  Those reactions
are stored here so the GM can see them before deciding to approve the audio.

One row per (session, user) — reacting again overwrites the previous vote.
"""

import enum
import uuid
from datetime import datetime

from sqlalchemy import DateTime, Enum as SAEnum, ForeignKey, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class TranscriptRating(str, enum.Enum):
    accurate = "accurate"   # 👍 — looks good
    issues = "issues"       # ⚠️ — minor issues
    wrong = "wrong"         # ❌ — major problems


class TranscriptFeedback(Base):
    """A party member's accuracy rating for a session's AI-generated summary."""

    __tablename__ = "transcript_feedback"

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
    rating: Mapped[TranscriptRating] = mapped_column(
        SAEnum(TranscriptRating, name="transcriptrating"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "session_id", "user_id", name="uq_transcript_feedback_session_user"
        ),
    )

    # ── Relationships ──────────────────────────────────────────────────────────
    session: Mapped["Session"] = relationship(  # noqa: F821
        back_populates="transcript_feedback"
    )
    user: Mapped["User"] = relationship(  # noqa: F821
        back_populates="transcript_feedback"
    )
