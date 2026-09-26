"""Pydantic schemas for Table rules & safety (CAMP-18, #121, lane 7)."""

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

#: A line or veil is a phrase ("Harm to children", "Spiders, described in
#: detail"), not an essay.
SAFETY_ENTRY_TEXT_MAX = 500
#: A suggestion or concern can say more, but it is not a letter.
SAFETY_SUBMISSION_TEXT_MAX = 2000

EntryKind = Literal["line", "veil"]
SubmissionKind = Literal["line", "veil", "unsure", "concern"]


def _clean(value: str, limit: int, what: str) -> str:
    text = value.strip()
    if not text:
        raise ValueError(f"{what} can't be empty.")
    if len(text) > limit:
        raise ValueError(f"{what} can be at most {limit} characters.")
    return text


class SafetyEntryCreate(BaseModel):
    """Add a line or a veil, at the end of its list unless ``sort`` says so."""

    kind: EntryKind
    text: str
    sort: int | None = Field(default=None, ge=0)

    @field_validator("text")
    @classmethod
    def _text(cls, value: str) -> str:
        return _clean(value, SAFETY_ENTRY_TEXT_MAX, "A line or veil")


class SafetyEntryUpdate(BaseModel):
    """Reword an entry, move it to the other list, or reorder it. ``None``
    leaves a field alone; a change of ``kind`` without ``sort`` puts it at the
    end of its new list."""

    kind: EntryKind | None = None
    text: str | None = None
    sort: int | None = Field(default=None, ge=0)

    @field_validator("text")
    @classmethod
    def _text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _clean(value, SAFETY_ENTRY_TEXT_MAX, "A line or veil")


class SafetyEntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: EntryKind
    text: str
    sort: int
    created_at: datetime
    updated_at: datetime
    # Set on a removed entry: what DELETE returns, for the undo.
    removed_at: datetime | None = None


class SafetySubmissionCreate(BaseModel):
    """Send something to the GMs, anonymously.

    ``session_id`` is only for a concern ("About Session 13"). There is no
    field for who is sending it, and nothing the server stores could hold one.
    """

    kind: SubmissionKind
    text: str
    session_id: uuid.UUID | None = None

    @field_validator("text")
    @classmethod
    def _text(cls, value: str) -> str:
        return _clean(value, SAFETY_SUBMISSION_TEXT_MAX, "What you send")


class SafetySubmissionSent(BaseModel):
    """The whole answer to a submission: that it was sent. Nothing comes back
    that could later tie the row to the person who sent it — not even its id."""

    sent: bool = True


class SafetySessionRef(BaseModel):
    id: uuid.UUID
    number: int | None
    title: str | None


class SafetySubmissionOut(BaseModel):
    """One waiting submission, as a GM sees it: what, which session, which day.
    That is everything there is."""

    id: uuid.UUID
    kind: SubmissionKind
    text: str
    session: SafetySessionRef | None
    submitted_on: date


class SafetySubmissionAccept(BaseModel):
    """Add a waiting submission as a line or a veil. ``text`` is the GM's
    wording (the page pre-fills it); omitted, the submission's own words are
    used."""

    kind: EntryKind
    text: str | None = None

    @field_validator("text")
    @classmethod
    def _text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _clean(value, SAFETY_ENTRY_TEXT_MAX, "A line or veil")


class SafetyOut(BaseModel):
    """The page: the lines and veils for everyone, the queue for a GM."""

    lines: list[SafetyEntryOut]
    veils: list[SafetyEntryOut]
    # Whether the reader may change the lists (a GM of this campaign).
    can_edit: bool
    # The waiting queue, newest day first. ``null`` for a player: a player
    # sees neither the queue nor its size.
    waiting: list[SafetySubmissionOut] | None


class SafetyWaitingCount(BaseModel):
    """Table mode's quiet count (T4): how many, and nothing else."""

    waiting: int
