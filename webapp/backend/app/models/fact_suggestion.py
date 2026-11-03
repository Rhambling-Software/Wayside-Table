"""A fact a session may have changed, waiting for a GM (#1280, D323-D326).

The worker asks the campaign's LLM, once per page that appeared in a session,
whether any of the facts the page is allowed to carry (D323) changed. A change
is kept only with a quote found in the transcript; its speaker and second are
the matched line's, never the model's. GM-only until decided; never exported
and never on a player's read.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

PENDING = "pending"
USED = "used"
CHANGED = "changed"
REJECTED = "rejected"
#: ``fact_suggestions.status``'s CHECK (the migration spells the same list).
STATUSES = (PENDING, USED, CHANGED, REJECTED)
STATUS_CHECK_SQL = "status IN ({})".format(", ".join(f"'{s}'" for s in STATUSES))


class FactSuggestion(Base):
    __tablename__ = "fact_suggestions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
    )
    lore_entry_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="CASCADE"),
        nullable=False,
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    label: Mapped[str] = mapped_column(Text, nullable=False)
    # What the page held when this was suggested (None: no filled row).
    old_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    # Copies of the transcript, so they follow its life (NULL once it is
    # destroyed, or the speaker is erased; only a decided row keeps living).
    quote: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Both from the matched transcript segment.
    speaker: Mapped[str | None] = mapped_column(Text, nullable=True)
    at_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    # The ``seq`` of the transcript line(s) the quote came from (an erasure's key).
    segment_seqs: Mapped[list | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default=PENDING, server_default=PENDING
    )
    used_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The sidebar row before *Use it* (None: there was none), for Undo.
    previous_row: Mapped[dict | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )
    decided_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    decided_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(STATUS_CHECK_SQL, name="ck_fact_suggestions_status"),
        Index(
            "uq_fact_suggestions_pending",
            "session_id",
            "lore_entry_id",
            func.lower(text("label")),
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
        Index("ix_fact_suggestions_campaign_status", "campaign_id", "status"),
    )
