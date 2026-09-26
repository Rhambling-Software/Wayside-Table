"""ORM model for a session's prep sheet (lane 6, #732, D38–D41).

The sheet is the GM's document for one session: what they want from it, the
beats, the drafted plan, and what they put into it (``PrepItem``). It is made
on the first save, and kept for good (D39): a played session's sheet is a
record, not a draft that expires.

* **The beats are not here.** They stay in ``sessions.beat_notes``, which is a
  named contract (the plan's context, the GM's session response, This week).
  The sheet's endpoint reads and writes them under this sheet's ``version``.
* ``version`` is autosave's conflict token (D40). It moves on every save that
  changes something, including a beats save from the old Prep page, so two
  windows (or two GMs) meet as a conflict instead of overwriting each other.
* ``plan`` is D38's plan, which the GM may edit, so nothing redrafts it on its
  own. ``inputs_changed_at`` is set when ``want`` or the beats change after
  ``plan_drafted_at``: IS-329's "The beats changed at 09:12, after this was
  drafted".
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class PrepSheet(Base):
    """One session's prep sheet (PREP-1)."""

    __tablename__ = "prep_sheets"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    # "What I want from this session" (IS-331). One line is enough.
    want: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The drafted plan (D38): {strong_start, scenes[], secrets[], npcs[],
    # loose_ends[]}. Written by lane 6 PR 1b.
    plan: Mapped[dict | None] = mapped_column(JSONB(astext_type=Text()), nullable=True)
    plan_result_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("generation_results.id", ondelete="SET NULL"),
        nullable=True,
    )
    plan_drafted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    inputs_changed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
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
