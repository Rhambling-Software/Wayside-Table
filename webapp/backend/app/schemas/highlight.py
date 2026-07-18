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
