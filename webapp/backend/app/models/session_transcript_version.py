"""Every text a session's transcript has been, the last few of them (#1491).

``sessions.transcript`` stays the one canonical text, exactly as
``sessions.summary`` does beside :mod:`app.models.session_summary_version`.
This table is its recent history: one row per write, written in the same
transaction as the write by :mod:`app.services.transcript_versions`, and the
newest row is the version showing.

Unlike summaries, only the **last five** are kept (Q285): a transcript runs to
about 100 KB, and the history is there to undo a reprocess or an edit, not to
archive every one.

Erasing a member **does** reach these rows (D94, #118): their words are scrubbed
from every stored version, or a version would bring back what was erased. And
the rows go with the transcript when retention removes it.
"""

import uuid

from sqlalchemy import CheckConstraint, ForeignKey, Index
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.text_version import SOURCE_PUT_BACK, TextVersionMixin

SOURCE_PIPELINE = "pipeline"
SOURCE_GM_EDIT = "gm_edit"
SOURCE_IMPORT = "import"
SOURCE_ERASURE = "erasure"
SOURCE_LEGACY = "legacy"

#: The CHECK's list. The migration spells the same values; a test compares them.
TRANSCRIPT_VERSION_SOURCES = (
    SOURCE_PIPELINE,
    SOURCE_GM_EDIT,
    SOURCE_PUT_BACK,
    SOURCE_IMPORT,
    SOURCE_ERASURE,
    SOURCE_LEGACY,
)

#: How many versions of one session's transcript are kept, newest first (Q285).
KEEP_VERSIONS = 5


class SessionTranscriptVersion(TextVersionMixin, Base):
    """One text ``sessions.transcript`` held, and what put it there."""

    __tablename__ = "session_transcript_versions"
    VERSION_PARENT = "session_id"

    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    findings: Mapped[dict | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )
    """What the transcription found besides the words (#1794), for a summary
    written later from this text: ``losses``, ``hallucinations``, ``names`` and
    ``vocabulary_style``, each as the run stores it. Only on a ``pipeline`` row."""

    __table_args__ = (
        CheckConstraint(
            "source IN ("
            + ", ".join(f"'{source}'" for source in TRANSCRIPT_VERSION_SOURCES)
            + ")",
            name="ck_session_transcript_versions_source",
        ),
        Index("ix_session_transcript_versions_session", "session_id", "created_at"),
    )
