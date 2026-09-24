"""Every text a session's summary has been (IS-379, D51).

``sessions.summary`` stays the one canonical text: Home, the recap line, the
storyline, search and the bot all read it, and none of them change. This table
is its history, **append-only**, and its newest row is the version "Showing".
One row is written, in the same transaction as the write itself, by every
writer of ``sessions.summary`` — see :mod:`app.services.summary_versions`.

Erasing a member does **not** touch these rows (D94, #797): an erasure removes
recordings and transcript lines best-effort and leaves recaps and summaries as
they were written, so the history of those summaries stays too.
"""

import uuid

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.text_version import SOURCE_PUT_BACK, TextVersionMixin

SOURCE_PIPELINE = "pipeline"
SOURCE_REWRITE = "rewrite"
SOURCE_GM_EDIT = "gm_edit"
SOURCE_IMPORT = "import"
SOURCE_LEGACY = "legacy"

#: The CHECK's list. The migration spells the same values; a test compares them.
SUMMARY_VERSION_SOURCES = (
    SOURCE_PIPELINE,
    SOURCE_REWRITE,
    SOURCE_GM_EDIT,
    SOURCE_PUT_BACK,
    SOURCE_IMPORT,
    SOURCE_LEGACY,
)


class SessionSummaryVersion(TextVersionMixin, Base):
    """One text ``sessions.summary`` held, and what put it there."""

    __tablename__ = "session_summary_versions"
    VERSION_PARENT = "session_id"

    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("summarisation_runs.id", ondelete="SET NULL"),
        nullable=True,
    )
    """The run that composed it: a ``pipeline`` or ``rewrite`` row. NULL for a
    hand edit, a put-back, an import and the backfill."""

    correction_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    """How many corrections a ``rewrite`` was composed after — "Rewritten after
    two corrections". NULL on every other source; 0 is a plain regenerate."""

    __table_args__ = (
        CheckConstraint(
            "source IN ("
            + ", ".join(f"'{source}'" for source in SUMMARY_VERSION_SOURCES)
            + ")",
            name="ck_session_summary_versions_source",
        ),
        Index("ix_session_summary_versions_session", "session_id", "created_at"),
    )
