"""ORM model for lore entry version snapshots."""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class LoreEntryVersion(Base):
    """A snapshot of a lore entry's content saved before each edit."""

    __tablename__ = "lore_entry_versions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    lore_entry_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    entry_type: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    pronouns: Mapped[str | None] = mapped_column(Text, nullable=True)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    gm_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    player_private_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    sidebar_fields: Mapped[list[dict]] = mapped_column(
        JSONB(astext_type=Text()),
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    timeline_events: Mapped[list[dict]] = mapped_column(
        JSONB(astext_type=Text()),
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    # Snapshot of the entry's stat-block envelope at edit time (#139); nullable,
    # mirrors LoreEntry.stats.
    stats: Mapped[dict | None] = mapped_column(
        # none_as_null=True so a Python None is stored as SQL NULL (not the JSON
        # scalar 'null') — consistent with LoreEntry.stats and keeps IS NULL
        # queries correct (#145).
        JSONB(astext_type=Text(), none_as_null=True),
        nullable=True,
        default=None,
    )
    # Who could read the page then, stored as a fact's audience is (#1644). NULL
    # on versions from before it was recorded (``app.services.wiki_history``).
    audience: Mapped[dict | None] = mapped_column(
        JSONB(astext_type=Text(), none_as_null=True), nullable=True, default=None
    )
    edited_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
