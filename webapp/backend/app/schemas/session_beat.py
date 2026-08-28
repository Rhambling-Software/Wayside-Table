"""Schemas for the verified events behind a summary (#332, #333, #424).

Read-only. Beats are produced by the pipeline and validated in code; nothing a
client sends should be able to change what a run recorded, because the value of
these rows is precisely that they are what the machine actually did.
"""

import uuid
from datetime import datetime

from pydantic import BaseModel


class BeatEvidenceLine(BaseModel):
    """One transcript line a beat cited, resolved for display."""

    seconds: int
    timestamp: str
    """The `HH:MM:SS` form, so a client does not reimplement the formatting."""

    speaker: str | None = None
    text: str | None = None
    """Null when the cited line is not in the current transcript.

    A GM edit can remove a line a beat cited, and erasure redacts spoken text
    while keeping the timeline. Resolving to null rather than omitting the entry
    keeps the citation visible as a citation — "this beat pointed here, and
    here is now empty" is information, where a silently shorter list is not.
    """


class SessionBeatResponse(BaseModel):
    """One extracted event and the code validator's verdict on it."""

    id: uuid.UUID
    t_start: float
    t_end: float
    range_label: str
    actors: list[str]
    kind: str
    summary: str
    narrated: bool
    """The GM described this rather than a player performing it on-mic."""

    verified: bool
    problems: list[str]
    """Why validation rejected it, in the validator's own words.

    Empty when verified. Carried to the client rather than reduced to a boolean
    because "'Kira' did not speak any cited line" tells a GM something
    actionable and `verified: false` does not.
    """

    evidence: list[BeatEvidenceLine]

    model_config = {"from_attributes": True}


class SummarisationRunResponse(BaseModel):
    """One summarisation of a session, with the events it produced."""

    id: uuid.UUID
    created_at: datetime
    model: str | None
    beats_extracted: int
    beats_valid: int
    extraction_passes: int
    """How many passes the adaptive loop needed (#423). A run that took four is
    a run where the model was struggling."""

    truncated: bool
    """The model ran out of output budget mid-summary (#338).

    True means the prose stops early — it is not a signal that the *events* are
    incomplete, which is what `beats_extracted` and `beats_valid` speak to. A
    client should say so plainly rather than casting doubt on the whole run.
    """

    speaker_legend: list | None
    beats: list[SessionBeatResponse]

    model_config = {"from_attributes": True}
