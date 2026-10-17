"""Pydantic schemas for the quote board and session highlights (#116)."""

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.models.session_highlight import HighlightKind


class HighlightCreate(BaseModel):
    """GM manual add of a highlight to a session."""

    kind: HighlightKind
    speaker: str | None = Field(default=None, max_length=200)
    text: str = Field(min_length=1, max_length=2000)
    timestamp_ref: str | None = Field(default=None, max_length=20)


class HighlightUpdate(BaseModel):
    """GM edit of an existing highlight. All fields optional."""

    kind: HighlightKind | None = None
    speaker: str | None = Field(default=None, max_length=200)
    text: str | None = Field(default=None, min_length=1, max_length=2000)
    timestamp_ref: str | None = Field(default=None, max_length=20)


class HighlightResponse(BaseModel):
    """Session-scoped highlight row."""

    id: uuid.UUID
    session_id: uuid.UUID
    campaign_id: uuid.UUID
    kind: HighlightKind
    speaker: str | None
    text: str
    timestamp_ref: str | None
    approved: bool
    created_at: datetime
    # The session's line of the night (#1191). Set after validation; false for
    # a player while a vote is yet to close.
    is_best: bool = False

    model_config = {"from_attributes": True}


class CampaignQuoteResponse(BaseModel):
    """A single approved quote on the campaign-wide quote board.

    Includes the originating session's id/title so the UI can link back.
    """

    id: uuid.UUID
    session_id: uuid.UUID
    session_title: str | None
    speaker: str | None
    text: str
    timestamp_ref: str | None
    created_at: datetime
    # True for a session's line of the night (#1191).
    is_best: bool = False


class LineOfTheNightResponse(BaseModel):
    """What one viewer may know about a session's line of the night (#1191).

    ``state``: ``gm`` (the GM picks), ``waiting`` (the table votes, summary not
    approved yet), ``open`` (voting is open), ``closed`` (voting is over).
    ``vote_counts`` and ``total_votes`` are null until it closes, for everyone.
    ``best_highlight_id`` is null while a vote is yet to close.
    ``needs_gm_pick`` is for the GM only: the vote closed with a tie or no
    votes and nothing is chosen.
    """

    mode: str
    state: str
    closes_at: datetime | None
    closed_at: datetime | None
    best_highlight_id: uuid.UUID | None
    my_vote_highlight_id: uuid.UUID | None
    can_vote: bool
    can_pick: bool
    needs_gm_pick: bool
    vote_counts: dict[uuid.UUID, int] | None
    total_votes: int | None


class LineOfTheNightPick(BaseModel):
    """GM sets the line of the night; null clears it."""

    highlight_id: uuid.UUID | None = None


class LineOfTheNightVoteRequest(BaseModel):
    highlight_id: uuid.UUID
