"""ORM model for a session's notes: one model, three audiences (D30, D97, D106).

Who can read a note is its ``visibility``, one of three audiences:

``mine``  — **Just me and the GM.** A player's own note: one per (session,
            player). Its author writes it; every GM of the campaign can read it
            (D97: nothing is ever hidden from the GMs). A GM has no ``mine``.
            Keeps no history.
``table`` — **The table.** One per session, which anyone at the table can
            read and edit. ``user_id`` is who created it and ``updated_by_id``
            who changed it last ("Last changed by Marcus on Tuesday").
``gm``    — **GMs only.** One per session, shared by the campaign's GMs, with
            the same two columns.

Every save of a shared note (``table``, ``gm``) is kept as a
:class:`SessionNoteVersion`, written in the same transaction as the save, so any
version can be put back — the history is the kind #808 built for summaries
(:mod:`app.models.text_version`).

Before D97 there were ``private`` and ``public`` notes per person plus a
``sessions.session_notes`` column; migration ``e9a0b1c2d3f4`` folded them into
these three. ``sessions.session_notes`` is now read from the table note (see
:attr:`app.models.session.Session.session_notes`).
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.text_version import SOURCE_PUT_BACK, TextVersionMixin

NOTE_MINE = "mine"
NOTE_TABLE = "table"
NOTE_GM = "gm"

#: The CHECK's list. The migration spells the same values; a test compares them.
NOTE_AUDIENCES = (NOTE_MINE, NOTE_TABLE, NOTE_GM)
#: The audiences with one row per session, and a history.
SHARED_AUDIENCES = (NOTE_TABLE, NOTE_GM)


class SessionNote(Base):
    """One note about one session, for one audience."""

    __tablename__ = "session_notes"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    """A ``mine`` note's author. On a shared note, who created it."""

    content: Mapped[str] = mapped_column(Text, nullable=False)
    visibility: Mapped[str] = mapped_column(Text, nullable=False)
    """The audience: ``mine``, ``table`` or ``gm``."""

    updated_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    """Who saved it last. NULL for a note the upgrade assembled, and once that
    account has gone."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    """The concurrency token (#403). Stamped from the wall clock by every
    writer, never left to ``now()``, which is the transaction's start."""

    __table_args__ = (
        CheckConstraint(
            "visibility IN ("
            + ", ".join(f"'{audience}'" for audience in NOTE_AUDIENCES)
            + ")",
            name="ck_session_notes_visibility",
        ),
        # One "just me and the GM" note per player per session.
        Index(
            "uq_session_notes_mine",
            "session_id",
            "user_id",
            unique=True,
            postgresql_where=text("visibility = 'mine'"),
        ),
        # One table note and one GMs-only note per session, whoever wrote them.
        Index(
            "uq_session_notes_shared",
            "session_id",
            "visibility",
            unique=True,
            postgresql_where=text("visibility IN ('table', 'gm')"),
        ),
    )

    # ── Relationships ──────────────────────────────────────────────────────────
    session: Mapped["Session"] = relationship(  # noqa: F821
        back_populates="notes"
    )
    user: Mapped["User"] = relationship(  # noqa: F821
        back_populates="session_notes", foreign_keys=[user_id]
    )


SOURCE_EDIT = "edit"
SOURCE_LEGACY = "legacy"
SOURCE_MIGRATED = "migrated"
SOURCE_MOVED = "moved"
SOURCE_QUICK_NOTE = "quick_note"

#: The CHECK's list. The migration spells the same values; a test compares them.
#: ``quick_note`` arrived with ``d4e6f8a0b2c3`` (lane 5, #731).
NOTE_VERSION_SOURCES = (
    SOURCE_EDIT,
    SOURCE_PUT_BACK,
    SOURCE_LEGACY,
    SOURCE_MIGRATED,
    SOURCE_MOVED,
    SOURCE_QUICK_NOTE,
)


class SessionNoteVersion(TextVersionMixin, Base):
    """One text a shared note held, and who saved it (D97).

    ``edit`` is a save; ``put_back`` a version shown again; ``moved`` the notes
    of a cancelled session moved into this one (SESS-5); ``legacy`` a text from
    before versions were kept (the old ``sessions.session_notes``, or an
    import); ``migrated`` the text the D97 upgrade assembled; ``quick_note``
    lines added from Table mode's quick note (IS-381), where a run of them by
    one person shares one version rather than writing one per line.
    """

    __tablename__ = "session_note_versions"
    VERSION_PARENT = "note_id"

    note_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("session_notes.id", ondelete="CASCADE"),
        nullable=False,
    )

    __table_args__ = (
        CheckConstraint(
            "source IN ("
            + ", ".join(f"'{source}'" for source in NOTE_VERSION_SOURCES)
            + ")",
            name="ck_session_note_versions_source",
        ),
        Index("ix_session_note_versions_note", "note_id", "created_at"),
    )
