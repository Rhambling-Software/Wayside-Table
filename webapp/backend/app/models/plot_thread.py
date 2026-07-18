"""ORM model for plot threads — open story hooks tracked by the GM.

A plot thread and a player-facing "quest" are the same row (#115). The GM owns
every thread; ``player_visible`` gates which ones players can see, and
``player_summary`` is the sanitised, player-safe description. ``notes`` remains
GM-private and must never be surfaced to players.
"""

import enum
import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Enum as SAEnum, ForeignKey, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class QuestStatus(str, enum.Enum):
    rumored = "rumored"
    active = "active"
    completed = "completed"
    failed = "failed"
    abandoned = "abandoned"


class PlotThread(Base):
    __tablename__ = "plot_threads"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[QuestStatus] = mapped_column(
        SAEnum(QuestStatus, name="queststatus"),
        nullable=False,
        server_default="active",
    )
    player_visible: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    player_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    introduced_session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="SET NULL"),
        nullable=True,
    )
    resolved_session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="SET NULL"),
        nullable=True,
    )
    linked_lore_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="SET NULL"),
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

    campaign: Mapped["Campaign"] = relationship(back_populates="plot_threads")  # noqa: F821
    introduced_session: Mapped["Session | None"] = relationship(  # noqa: F821
        foreign_keys=[introduced_session_id]
    )
    resolved_session: Mapped["Session | None"] = relationship(  # noqa: F821
        foreign_keys=[resolved_session_id]
    )
