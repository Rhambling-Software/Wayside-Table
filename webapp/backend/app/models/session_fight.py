"""The fight a session is running (#1553, D398).

``docs/design/turns-and-lines.md`` is the contract. One row per session, only
while a fight runs: ending it deletes the row. ``source`` says who keeps it,
Wayside Table's GM or the connected Foundry world (D398). ``entries`` is a list
of ``{id, name, initiative, hidden, kind, character_id?}`` in turn order.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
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
from app.models.content_pack import _in_list

FIGHT_QUEST_BOARD = "quest_board"
FIGHT_FOUNDRY = "foundry"
FIGHT_SOURCES: tuple[str, ...] = (FIGHT_QUEST_BOARD, FIGHT_FOUNDRY)


class SessionFight(Base):
    __tablename__ = "session_fights"
    __table_args__ = (
        UniqueConstraint("session_id", name="uq_session_fights_session"),
        CheckConstraint(
            _in_list("source", FIGHT_SOURCES), name="ck_session_fights_source"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    source: Mapped[str] = mapped_column(Text, nullable=False)
    foundry_combat_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    round: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    # An entry id, or None before anyone has gone.
    current: Mapped[str | None] = mapped_column(Text, nullable=True)
    entries: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
