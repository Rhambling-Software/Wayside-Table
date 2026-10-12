"""Schemas for a session's notes: one model, three audiences (D30, D97).

``GET /sessions/{id}/notes`` and ``PUT /sessions/{id}/notes/{audience}``, and
the history of a shared note. The old page's ``/my-notes`` and ``/my-note`` keep
their own shapes, in :mod:`app.schemas.session`.
"""

import enum
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.text_version import PersonRef, TextVersionListItem
from app.schemas.visible_link import VisibleLink

#: As the old note editor was bounded.
MAX_NOTE_CHARS = 50000


class NoteAudience(str, enum.Enum):
    """Who can read a note (D97).

    ``mine`` is "Just me and the GM", a player's own; ``table`` is "The
    table", one per session that anyone at the table edits; ``gm`` is "GMs
    only", one per session.
    """

    mine = "mine"
    table = "table"
    gm = "gm"


class NoteOut(BaseModel):
    """One note as a reader sees it."""

    content: str
    updated_at: datetime
    """The concurrency token: send it back as ``expected_updated_at``."""

    updated_by: PersonRef | None = None
    """Who saved it last — "Last changed by Marcus on Tuesday". Null for a
    note the upgrade assembled from older notes, and once that account has
    gone."""


class PlayerNoteOut(BaseModel):
    """A player's "just me and the GM" note, as a GM reads it (D97, D106)."""

    user: PersonRef
    content: str
    updated_at: datetime


class SessionNotesResponse(BaseModel):
    """``GET /sessions/{id}/notes``.

    ``mine`` and ``table`` are always present, null when there is no note.
    ``gm`` and ``players`` are present only for a GM: the GMs' note, and every
    player's ``mine`` that has something in it, by name.
    """

    mine: NoteOut | None
    table: NoteOut | None
    gm: NoteOut | None = None
    players: list[PlayerNoteOut] | None = None
    # The wiki links in the players' notes that THIS reader (a GM) may open
    # (D296, #1135).
    links: list[VisibleLink] = Field(default_factory=list)


class NotePut(BaseModel):
    """``PUT /sessions/{id}/notes/{audience}``."""

    content: str = Field(max_length=MAX_NOTE_CHARS)
    """The whole note. Empty clears it."""

    expected_updated_at: datetime | None
    """Required, and may be null: the ``updated_at`` the page loaded, or null
    for "there was no note". Anything else is a 409 carrying the note as it is
    now, so a table note two people edit at once never loses either."""

    source: Literal["edit", "moved"] = "edit"
    """``moved`` when this is the Sessions list's "Move these notes" (SESS-5),
    so the history says the text came from another session."""


#: A quick note is one line jotted at the table, not a document.
MAX_QUICK_NOTE_CHARS = 2000


class QuickNoteIn(BaseModel):
    """``POST /sessions/{id}/notes/quick`` (IS-381)."""

    text: str = Field(max_length=MAX_QUICK_NOTE_CHARS)
    """The line. Line breaks and runs of spaces become single spaces, so the
    note stays one line per quick note; blank is a 422."""


class QuickNoteOut(BaseModel):
    """What a quick note became."""

    line: str
    """The line as it was added, stamp included: ``[1:12:40] Tomás wants a
    word``."""

    stamped_at_seconds: int | None
    """Seconds into this session's recording, or null when it was not being
    recorded (and the line has no stamp)."""

    audience: NoteAudience
    """Where it went: ``gm`` for a GM (D112), ``mine`` for a player."""

    note: NoteOut
    """The whole note now. Its lines are the aside's running log."""


class NoteConflictResponse(BaseModel):
    """The 409 body: what to say, and the note as someone else left it."""

    detail: str
    current: NoteOut | None


class NoteVersionItem(TextVersionListItem):
    """One version of a shared note, with its whole text.

    ``source`` is ``edit``, ``put_back``, ``moved`` (the notes of a cancelled
    session moved in), ``legacy`` (a text from before versions were kept),
    ``migrated`` (what the D97 upgrade assembled from older notes) or
    ``quick_note`` (lines from Table mode's quick note, a run by one person
    kept as one version).
    """

    text: str


class NotePutBackRequest(BaseModel):
    """``POST .../notes/{audience}/versions/{version_id}/put-back``."""

    expected_updated_at: datetime


class NotePutBackResponse(BaseModel):
    changed: bool
    """False when the version already read as the note does: nothing was
    written."""

    version: NoteVersionItem | None = None
    """The new ``put_back`` version, now showing; null when nothing changed."""

    note: NoteOut
