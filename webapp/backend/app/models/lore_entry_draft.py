"""ORM model for in-progress LLM drafts of lore entry edits.

A draft is a scratch area between LLM output and the persisted lore entry.
The GM can review, edit inline, send back to the LLM with feedback, then
approve — at which point the draft is converted into a real edit
(`update_lore_entry`, which snapshots a `LoreEntryVersion`) and deleted.

One GM draft per entry at a time, enforced by a partial unique index on
`lore_entry_id`. A player's suggestion (lane 8 PR 2a, mode ``suggestion``) is
a draft too, one per entry per player, beside it.
"""

import uuid
from datetime import datetime
from enum import Enum

from sqlalchemy import (
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class LoreDraftStatus(str, Enum):
    generating = "generating"
    ready = "ready"
    failed = "failed"


class LoreDraftMode(str, Enum):
    """Which generation flow a draft drives.

    ``rephrase`` and ``merge`` are the original two flows (previously told apart
    implicitly by ``source_proposal_id``). ``expand_backstory`` and
    ``generate_statblock`` are the one-click NPC/creature actions (#130).
    ``convert_stats`` (#145) MAPS an entry's existing free-form data (body +
    loose ``sidebar_fields``) into a schema-validated ``stats`` envelope for GM
    review — it never rewrites the prose or the loose sidebar rows.
    ``promote`` (#247) turns a shelf card's live-play scratch content into a
    clean, well-structured wiki entry body — merging any new material captured
    this session (carried in ``last_directive``) into the entry's existing body.
    """

    rephrase = "rephrase"
    merge = "merge"
    expand_backstory = "expand_backstory"
    generate_statblock = "generate_statblock"
    convert_stats = "convert_stats"
    promote = "promote"
    # A player's edit, where the campaign's players suggest and the GM
    # decides (lane 8 PR 2a, IS-054, ``wiki_edit_mode = 'suggest'``). No LLM
    # runs: it is ``ready`` from the start, and ``suggested_by`` says whose.
    suggestion = "suggestion"


class LoreEntryDraft(Base):
    """An in-progress LLM draft awaiting GM review for a lore entry."""

    __tablename__ = "lore_entry_drafts"
    __table_args__ = (
        # One GM draft per entry (an LLM's rephrase, merge, …), and one
        # pending suggestion per entry per player (lane 8 PR 2a): a player's
        # second suggestion for a page replaces their first.
        Index(
            "uq_lore_entry_drafts_entry_id",
            "lore_entry_id",
            unique=True,
            postgresql_where=text("suggested_by IS NULL"),
        ),
        Index(
            "uq_lore_entry_drafts_suggestion",
            "lore_entry_id",
            "suggested_by",
            unique=True,
            postgresql_where=text("suggested_by IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    lore_entry_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="CASCADE"),
        nullable=False,
    )
    # When set, the draft was created by approving a bot proposal targeting
    # `lore_entry_id`. The proposal's row in `lore_entries` is deleted on
    # approve, mirroring the legacy `approve_lore_proposal` behaviour.
    source_proposal_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="SET NULL"),
        nullable=True,
    )
    status: Mapped[LoreDraftStatus] = mapped_column(
        SAEnum(LoreDraftStatus, name="loredraftstatus"),
        nullable=False,
        server_default=text("'generating'"),
    )
    # Which generation flow produced this draft. Defaults to 'rephrase' so
    # existing rows and the rephrase/merge flows keep working unchanged.
    mode: Mapped[LoreDraftMode] = mapped_column(
        SAEnum(LoreDraftMode, name="loredraftmode"),
        nullable=False,
        server_default=text("'rephrase'"),
    )
    current_title: Mapped[str] = mapped_column(Text, nullable=False)
    current_pronouns: Mapped[str | None] = mapped_column(Text, nullable=True)
    current_body: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("''")
    )
    current_linked_session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Proposed structured stat-block rows staged for review. Only populated by
    # the ``generate_statblock`` mode; null for every other flow. Shape mirrors
    # ``LoreEntry.sidebar_fields``: a list of {label, value, visibility} dicts.
    current_sidebar_fields: Mapped[list[dict] | None] = mapped_column(
        JSONB(astext_type=Text()),
        nullable=True,
    )
    # Proposed structured stat envelope staged for review (#142). Only populated
    # by the ``generate_statblock`` mode when the campaign's linked system has an
    # active schema covering the entry type — the schema-targeted path. Null for
    # every other flow and for the #130 free-form fallback. Shape mirrors
    # ``LoreEntry.stats``: {system, schema_version, values, visibility}.
    current_stats: Mapped[dict | None] = mapped_column(
        JSONB(astext_type=Text()),
        nullable=True,
    )
    # Review-only per-field provenance for the ``convert_stats`` flow (#145): a
    # list of {key, confidence, source} dicts explaining, for each mapped stat,
    # how confident the LLM was and where in the source material it came from.
    # Populated ONLY by the convert_stats mode; exposed on the draft response for
    # the review UI but NEVER persisted to ``LoreEntry.stats`` (which only carries
    # values/visibility). Deleted with the draft on approve/discard.
    current_stats_notes: Mapped[list[dict] | None] = mapped_column(
        JSONB(astext_type=Text()),
        nullable=True,
    )
    iteration_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    last_directive: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    requested_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # ── A player's suggestion (lane 8 PR 2a, IS-054) ─────────────────────────
    # Whose it is. ``current_body`` is then the page **as that player read
    # it**, edited: approving merges it back with wiki_text.merge_edit as
    # them, so every block they couldn't see stays as the page has it *then*.
    # CASCADE: a pending suggestion goes with the account that made it.
    suggested_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
    )
    # The page's ``version_id`` the draft or suggestion was written against, so
    # the review can say the page has changed since, and accepting it doesn't
    # quietly replace that change (#1648). NULL on drafts older than that.
    base_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    # A suggestion's facts and timeline rows, as the player sent them (their
    # visible set; the rest are kept on approve). ``current_sidebar_fields``
    # holds the facts; this the timeline. NULL when the suggestion leaves them.
    current_timeline_events: Mapped[list[dict] | None] = mapped_column(
        JSONB(astext_type=Text()),
        nullable=True,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
