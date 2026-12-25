"""A player's own notes on a wiki page (lane 8 PR 2b, IS-105, D197).

"Your notes" on a quest or a handout, kept separate from the page's own text:
nobody's edit competes with anyone else's, and taking a handout back leaves
whatever its reader wrote about it exactly as it was ("Anything he wrote about
it stays his"). Per D197 (the same rule as D97): the writer and every GM may
read them ("Just you and Dana"), and they are never AI context — like
Discussions (``tests/test_discussions_no_ai.py``), a test here holds the same
guarantee for these notes.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class LorePersonalNote(Base):
    """One user's private notes on one page."""

    __tablename__ = "lore_personal_notes"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    lore_entry_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    body: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=""
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint(
            "user_id", "lore_entry_id", name="uq_lore_personal_notes_user_entry"
        ),
    )
