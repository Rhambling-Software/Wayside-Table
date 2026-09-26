"""What is waiting on the signed-in user, across all their campaigns (#368)."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

AttentionKind = Literal[
    "in_progress",
    "vote",
    "rsvp",
    "approve_transcript",
    "wiki_suggestions",
    # Discussions (IS-152, lane 7). "A question for you" / "A question for the
    # party" carry the thread's title; the GM's two are counted per campaign.
    "question_for_you",
    "question_for_party",
    "rumours_to_decide",
    "questions_waiting",
]


class AttentionItem(BaseModel):
    """One thing the user could act on.

    ``title`` is the *subject* — a session's title, or the campaign's name for
    an item that is not about one session — not a rendered sentence. The label
    for each kind lives in the frontend's vocabulary module, which is where the
    project keeps one name per concept; composing the sentence server-side
    would put a second copy of those names out of its reach.
    """

    kind: AttentionKind
    campaign_id: uuid.UUID
    campaign_name: str
    session_id: uuid.UUID | None = None
    # "Session 14" (#760, D86), for an item about one session; null for one
    # that is about the campaign. Not ``number``: ``count`` below is the other
    # number an item can carry, and the two must not be mistaken.
    session_number: int | None = None
    title: str
    # A client-side route, not an absolute URL: the caller is the SPA, and an
    # absolute URL would bake APP_URL into every row of a response the browser
    # is going to navigate within.
    href: str
    # Only set where a number is the point (how many wiki suggestions wait).
    count: int | None = None
    # When the thing is, where that means something: the session time, the
    # earliest proposed slot, the moment a transcript landed.
    when: datetime | None = None
    # The campaign's IANA zone, so a client renders `when` in the zone the
    # table agreed on rather than the reader's own — the same rule Home's
    # campaign cards already follow (`GET /api/me/home`'s `this_week.timezone`).
    # Unset when the campaign has none; the client falls back the same way the
    # card does.
    timezone: str | None = None


class AttentionResponse(BaseModel):
    """Always this shape. An empty ``items`` is the ordinary case."""

    items: list[AttentionItem] = Field(default_factory=list)
