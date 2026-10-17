"""A campaign's in-world calendar (#126, design C1, C14).

One row per campaign at most. ``definition`` is the calendar in the form
``app.schemas.world_calendar.CalendarDefinition`` validates; ``revision`` is
bumped on every save so an editor can tell it is working from a stale copy.
Choosing a preset copies it in, so a later change to a preset never moves a
date in a campaign that already uses it.
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

#: Where a campaign's calendar came from, besides a preset's own key.
SOURCE_CUSTOM = "custom"
SOURCE_FILE = "file"
SOURCE_COPIED = "copied"


class WorldCalendar(Base):
    __tablename__ = "world_calendars"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    name: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    definition: Mapped[dict] = mapped_column(JSONB, nullable=False)
    revision: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("1")
    )
    #: A preset key, ``custom``, ``file`` or ``copied``.
    source: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'custom'")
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
    updated_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
