"""Request and response shapes for the star-and-wish prompt (#727, IS-213)."""

import uuid
from datetime import datetime

from pydantic import BaseModel, Field, model_validator

from app.models.session_feedback import MAX_FEEDBACK_LENGTH


class StarWishPrompt(BaseModel):
    """The one session the signed-in person is being asked about."""

    session_id: uuid.UUID
    session_title: str | None = None
    campaign_id: uuid.UUID
    campaign_name: str
    # The GM the lines are for ("A line each, for Dana"). Null when the
    # campaign has no GM, which #644 allows — the client says "for your GM".
    gm_name: str | None = None
    completed_at: datetime


class StarWishResponse(BaseModel):
    """``GET /api/me/star-wish``. Nothing to ask is the ordinary answer.

    ``prompts`` is every session being asked about — one per campaign, newest
    first (#980). ``prompt`` is the first of them (or null), as it was before a
    person in two campaigns could be asked about both; Home reads ``prompts``.
    """

    prompt: StarWishPrompt | None = None
    prompts: list[StarWishPrompt] = []


class SessionFeedbackCreate(BaseModel):
    """``POST /api/sessions/{id}/feedback``.

    At least one of the two lines has to say something. An empty submission is
    not "Not this time" — that is its own endpoint, and conflating them would
    write a row that reads as an answer nobody gave.
    """

    star: str | None = Field(default=None, max_length=MAX_FEEDBACK_LENGTH)
    wish: str | None = Field(default=None, max_length=MAX_FEEDBACK_LENGTH)
    # "Put my name to it." Defaulting to false is the promise the prompt
    # makes; a client that omits it has not opted in on the person's behalf.
    signed: bool = False

    @model_validator(mode="after")
    def at_least_one_line(self) -> "SessionFeedbackCreate":
        if not (self.star or "").strip() and not (self.wish or "").strip():
            raise ValueError("Say something in at least one of 'star' or 'wish'")
        return self


class SessionFeedbackEntry(BaseModel):
    """One line pair on the GM's read.

    ``signed_by`` is the display name **only** where the person signed, and is
    null otherwise — the prompt promises "without names, unless you put yours
    in", and this field is where that promise is kept. There is deliberately
    no ``user_id`` here: an unsigned line must not be attributable by joining
    this response against the member list.
    """

    star: str | None = None
    wish: str | None = None
    signed_by: str | None = None
    created_at: datetime


class SessionFeedbackListResponse(BaseModel):
    """``GET /api/sessions/{id}/feedback`` — GM only."""

    items: list[SessionFeedbackEntry] = []
    count: int = 0
