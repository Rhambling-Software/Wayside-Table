"""Pydantic schemas for the per-user calendar feed (issue #107 Phase A)."""

from pydantic import BaseModel


class CalendarFeedResponse(BaseModel):
    """Returned by GET/POST /api/me/calendar-feed.

    ``token`` and ``feed_url`` are both None when the user has never
    generated a feed.
    """

    token: str | None = None
    feed_url: str | None = None
