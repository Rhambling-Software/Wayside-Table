"""Corrections a GM has made and not yet regenerated from (D31).

The batch model stays — a GM strikes, rewrites, relabels and emphasises, then
regenerates once — but "pending" no longer means "in this browser tab". These
rows are that pending set, kept on the server so a reload, a second device or
a second GM of the campaign sees the same list.

**Per session, not per GM.** Every GM of the campaign shares one set, and each
row says who made it (``created_by``). The server knows people, not devices,
so the page can say "Made this morning", never "Made on your phone".

**Against one run.** Every row names ``base_run_id``, the run the corrections
were made against — the session's latest when the first one was made. A newer
run (a reprocess, another GM's regenerate) makes the set *stale*: its beat ids
belong to a summary the session no longer shows. The rows are kept, so the GM
can see what they were, and the server refuses to add to them.

The five actions and the combination rules are
``summary_recompose_service.apply_corrections``'s; nothing here re-implements
them.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.schemas.session_beat import MAX_REWRITE_CHARS

#: The five ``BeatCorrection`` actions. The migration spells the same list.
PENDING_CORRECTION_ACTIONS = (
    "strike",
    "rewrite",
    "relabel",
    "emphasise",
    "unemphasise",
)


class SessionPendingCorrection(Base):
    """One correction to one beat, waiting for the next regenerate."""

    __tablename__ = "session_pending_corrections"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    base_run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("summarisation_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    beat_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("session_beats.id", ondelete="CASCADE"),
        nullable=False,
    )
    action: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    """The corrected text, on a ``rewrite`` only."""

    kind: Mapped[str | None] = mapped_column(Text, nullable=True)
    """The new kind, on a ``relabel`` only."""

    actors: Mapped[list[str] | None] = mapped_column(ARRAY(Text), nullable=True)
    """Who was involved, on a ``rewrite`` that also sets the people (#1190).

    NULL leaves the event's people as they were; an empty list is a choice, the
    event with nobody. Stored here, with the reworded sentence, so the change is
    recorded like a reword: who made it, and when.
    """

    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=text("clock_timestamp()"),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=text("clock_timestamp()"),
        nullable=False,
    )

    # The timestamps are the server's; RETURNING them on INSERT means a row
    # just saved can be read back in the same request without a lazy load.
    __mapper_args__ = {"eager_defaults": True}

    __table_args__ = (
        CheckConstraint(
            "action IN ("
            + ", ".join(f"'{action}'" for action in PENDING_CORRECTION_ACTIONS)
            + ")",
            name="ck_session_pending_corrections_action",
        ),
        CheckConstraint(
            f"summary IS NULL OR char_length(summary) <= {MAX_REWRITE_CHARS}",
            name="ck_session_pending_corrections_summary_length",
        ),
        UniqueConstraint(
            "session_id",
            "beat_id",
            "action",
            name="uq_session_pending_corrections_beat_action",
        ),
        Index("ix_session_pending_corrections_session", "session_id"),
    )
