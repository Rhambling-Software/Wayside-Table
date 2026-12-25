"""A campaign's own wiki settings beyond who may edit (lane 8 PR 2a, CAMP-14).

* :class:`WikiTemplate` — what a new page of one kind starts with (IS-046).
  A kind with no row starts from Wayside Table's own
  (``app.services.wiki_settings_service.DEFAULT_TEMPLATES``).
* :class:`ReputationLevel` — the levels a group's standing with the party is
  counted in, best first (IS-088). A campaign with no rows uses Pathfinder's
  seven.

Who may edit is a column on the campaign, ``campaigns.wiki_edit_mode``.
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class WikiTemplate(Base):
    """One kind's starting text in one campaign.

    ``entry_type`` is a ``loretype`` value, checked in code rather than by a
    CHECK so that a kind added to the enum (lane 8's ``quest``) has a
    template without a migration here. ``text`` is wiki text, blocks and all:
    a player starting a page reads it through the renderer.
    """

    __tablename__ = "wiki_templates"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
    )
    entry_type: Mapped[str] = mapped_column(Text, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint(
            "campaign_id", "entry_type", name="uq_wiki_templates_campaign_type"
        ),
    )


class ReputationLevel(Base):
    """One level of a campaign's reputation scale; ``position`` 1 is best."""

    __tablename__ = "reputation_levels"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        # Deferred, so a reorder can move every level in one transaction.
        UniqueConstraint(
            "campaign_id",
            "position",
            name="uq_reputation_levels_campaign_position",
            deferrable=True,
            initially="DEFERRED",
        ),
    )
