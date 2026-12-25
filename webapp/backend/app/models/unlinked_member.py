"""ORM model for campaign members imported from a backup without a linked user account.

When a campaign is restored from an export, member records can't be re-linked to
real user accounts automatically (the export contains display names, not OIDC identities).
These stubs hold the character and role data so nothing is lost; the GM assigns them
to real users from the campaign settings page once those users have logged in.
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, Enum as SAEnum, ForeignKey, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.campaign import MemberRole


class UnlinkedMember(Base):
    """A placeholder campaign member imported from a backup, pending GM assignment."""

    __tablename__ = "unlinked_members"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    display_name: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[MemberRole] = mapped_column(
        SAEnum(MemberRole, name="memberrole"), nullable=False
    )
    character_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    character_pronouns: Mapped[str | None] = mapped_column(Text, nullable=True)
    character_lore_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "lore_entries.id",
            ondelete="SET NULL",
            name="fk_unlinked_members_character_lore_entry_id_lore_entries",
        ),
        nullable=True,
    )
    character_sheet_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    character_sheet_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    character_heard_as: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    """The stub's character's ``heard_as`` aliases, carried through an import (#580).

    Mirrors :attr:`app.models.campaign_character.CampaignCharacter.heard_as`,
    which is where it goes when a GM claims the stub. It has to be held here in
    between because an import does not create characters — it creates these
    stubs — and without somewhere to put the list, a campaign exported and
    imported elsewhere lost every alias and its transcripts quietly went back
    to spelling the character's name the way the ASR mishears it.

    Not nullable and defaulted to ``[]``: a stub from an export that predates
    the field genuinely has no aliases, rather than unmeasured ones.
    """
    # Original joined_at preserved from the export for historical accuracy.
    original_joined_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    campaign: Mapped["Campaign"] = relationship(back_populates="unlinked_members")  # noqa: F821
    lore_entry_owners: Mapped[list["UnlinkedLoreEntryOwner"]] = relationship(  # noqa: F821
        back_populates="unlinked_member", cascade="all, delete-orphan"
    )
