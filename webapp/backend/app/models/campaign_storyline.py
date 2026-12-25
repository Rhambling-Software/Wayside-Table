"""ORM model for the campaign storyline — one living narrative per campaign."""

import uuid
from datetime import datetime

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class CampaignStoryline(Base):
    """A living prose narrative that grows one chapter at a time as sessions complete."""

    __tablename__ = "campaign_storylines"
    __table_args__ = (
        UniqueConstraint("campaign_id", name="campaign_storylines_campaign_id_key"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
    )
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_updated_session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="SET NULL"),
        nullable=True,
    )
    generated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Set when a GM edits the body by hand (#400). Its presence is what tells
    # the automatic per-session rebuild to leave this body alone — the
    # distinction between "generated" and "authored" that the rebuild never
    # had. An explicit regenerate rebuilds and clears it.
    manually_edited_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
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

    campaign: Mapped["Campaign"] = relationship(back_populates="storyline")  # noqa: F821
    last_updated_session: Mapped["Session | None"] = relationship(  # noqa: F821
        foreign_keys=[last_updated_session_id]
    )
