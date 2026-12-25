"""ORM model for party accuracy feedback on AI-generated session transcripts.

Party members say whether the summary looks accurate — "accurate", "minor
issues" or "wrong" — and the GM sees the tally before deciding to approve it.

Since D96 the question is asked in Wayside Table, under the summary
(``PUT/DELETE /api/sessions/{id}/transcript-feedback``), and closes when the
GM approves. It used to be 👍 / ⚠️ / ❌ reactions on a draft the bot posted
to the campaign's channel; the bot's reaction endpoints still write here for
drafts posted before D96 that are still in a channel.

One row per (session, user) — answering again overwrites the previous answer.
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
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class TranscriptRating(str, enum.Enum):
    accurate = "accurate"  # 👍 — looks good
    issues = "issues"  # ⚠️ — minor issues
    wrong = "wrong"  # ❌ — major problems


class TranscriptFeedback(Base):
    """A party member's accuracy rating for a session's AI-generated summary."""

    __tablename__ = "transcript_feedback"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="CASCADE"),
        nullable=False,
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
