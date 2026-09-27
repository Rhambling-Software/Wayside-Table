"""A wiki page's history, as one feed (lane 8 PR 2b, #734, IS-051, D60).

One row per thing that happened to a page: made, saved, deleted, put back,
widened ("revealed"), renamed or merged into another. ``Recent changes``
(``app.services.wiki_feed``) reads this table filtered per reader — nobody
learns that something they cannot see has changed — and the front page's
"Recently revealed or updated" is the same feed, D60's other reader.

Written by :func:`app.services.wiki_feed.record_event`, called from every
lore-entry write path (create, update, delete, restore, reveal, rename,
merge). ``version_id`` names the ``LoreEntryVersion`` an ``updated`` event
made, so the feed can tell whether *this reader's* rendered view actually
changed before showing the line (a version whose only change was inside a
block they can't see is not theirs to see change either).
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

WIKI_EVENT_KINDS: tuple[str, ...] = (
    "created",
    "updated",
    "deleted",
    "restored",
    "revealed",
    "renamed",
    "merged",
)
WIKI_EVENT_KIND_CHECK_SQL = "kind IN ({})".format(
    ", ".join(f"'{k}'" for k in WIKI_EVENT_KINDS)
)


class WikiEvent(Base):
    """One line of a page's history, for Recent changes (IS-051)."""

    __tablename__ = "wiki_events"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    lore_entry_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entry_versions.id", ondelete="SET NULL"),
        nullable=True,
    )
    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(WIKI_EVENT_KIND_CHECK_SQL, name="ck_wiki_events_kind"),
        Index(
            "ix_wiki_events_campaign_created",
            "campaign_id",
            "created_at",
        ),
    )
