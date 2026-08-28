"""Characters a player runs in a campaign (#330).

`CampaignMember` carried exactly one character, inline: `character_name`,
`character_pronouns`, `character_lore_entry_id`, `character_sheet_url`,
`character_sheet_notes`. One column each meant one character each, and a player
running two — a main and a familiar, a party of two, a character who dies in
session 12 and is replaced — had every line they spoke attributed to whichever
single name the row happened to hold.

These rows are now the source of truth. `CampaignMember` keeps the same five
attribute names as read-only properties derived from the *active* character, so
the two dozen places that read `member.character_name` did not have to change and
cannot drift from what the table says. Writes go through
`campaign_character_service`.

Two things this table deliberately does not do:

* **It does not resolve who spoke a given line.** Nothing can, from audio: one
  Discord account carries every character that account's owner runs. What the
  table buys is honesty — the speaker legend can name all of a member's
  characters and the beat validator can accept any of them as that speaker's
  actor, instead of the pipeline silently insisting on one.
* **It does not version itself over time.** "Which character was active for
  session 9" is a `SessionCharacterOverride` row, not a validity interval on the
  character. An interval would make every past session's attribution a function
  of dates that get rescheduled; an explicit override is a fact a GM stated.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class CampaignCharacter(Base):
    """One character belonging to one campaign membership."""

    __tablename__ = "campaign_characters"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    # Denormalised from the composite FK below so the table can be queried by
    # campaign alone (the speaker resolver does exactly that) without joining
    # back through campaign_members.
    campaign_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)

    name: Mapped[str] = mapped_column(Text, nullable=False)
    pronouns: Mapped[str | None] = mapped_column(Text, nullable=True)
    lore_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="SET NULL"),
        nullable=True,
    )
    sheet_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    sheet_notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="true"
    )
    """The character this member is currently playing.

    At most one per membership, enforced by a partial unique index rather than
    by application code — "exactly one active" is the invariant every read path
    depends on, and a race between two tabs would otherwise leave a member with
    two actives and an arbitrary winner in the transcript.
    """

    position: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    member: Mapped["CampaignMember"] = relationship(  # noqa: F821
        back_populates="characters"
    )

    __table_args__ = (
        # A character cannot outlive the membership it belongs to.
        ForeignKeyConstraint(
            ["campaign_id", "user_id"],
            ["campaign_members.campaign_id", "campaign_members.user_id"],
            ondelete="CASCADE",
        ),
        Index("ix_campaign_characters_campaign_user", "campaign_id", "user_id"),
        Index("ix_campaign_characters_campaign", "campaign_id"),
        Index(
            "uq_campaign_characters_one_active",
            "campaign_id",
            "user_id",
            unique=True,
            postgresql_where=text("is_active"),
        ),
    )


class SessionCharacterOverride(Base):
    """Which character a member was running for one specific session (#330).

    Without this, editing a member's character to reflect a mid-campaign swap
    rewrites the past: re-running attribution over session 5's audio — which
    #421 and #397 both make possible — would label it with the character the
    player is running *now*. The override pins what was true then.

    Absent a row, the member's active character applies. That is the common
    case and costs nothing to store.
    """

    __tablename__ = "session_character_overrides"

    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="CASCADE"),
        primary_key=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    character_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaign_characters.id", ondelete="CASCADE"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    character: Mapped["CampaignCharacter"] = relationship()
