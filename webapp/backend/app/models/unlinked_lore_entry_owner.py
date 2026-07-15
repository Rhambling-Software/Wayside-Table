"""Imported lore-entry ownership assignments for unlinked member stubs."""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, Enum as SAEnum, ForeignKey, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.lore_entry import LoreEntryOwnerRole


class UnlinkedLoreEntryOwner(Base):
    """Maps an imported lore entry to an imported member stub ownership role."""

    __tablename__ = "unlinked_lore_entry_owners"

    lore_entry_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="CASCADE"),
        primary_key=True,
    )
    unlinked_member_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("unlinked_members.id", ondelete="CASCADE"),
        primary_key=True,
    )
    owner_role: Mapped[LoreEntryOwnerRole] = mapped_column(
        SAEnum(LoreEntryOwnerRole, name="loreentryownerrole"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    lore_entry: Mapped["LoreEntry"] = relationship(back_populates="unlinked_owners")  # noqa: F821
    unlinked_member: Mapped["UnlinkedMember"] = relationship(  # noqa: F821
        back_populates="lore_entry_owners"
    )
