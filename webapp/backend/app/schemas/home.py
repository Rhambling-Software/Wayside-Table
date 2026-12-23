"""What Home draws, in one response (#727, lane 1: HOME-1, HOME-4).

Home is a campaign card per campaign, each saying what is happening this week
and what happened last time, then a fold at the foot holding what has been put
away. Built out of the endpoints that already existed, that is one request for
the list, one per campaign for its next session, one for the trash — and the
next-session call could not say "being played now" or "voting on a time" at
all, because it only ever answered with a confirmed session.

So this is a read model, shaped to the drawing rather than to the tables.
Nothing here is writable and nothing here is new state: every field is a fact
some other endpoint already tells, assembled once.
"""

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.models.campaign import MemberRole


class HomeVote(BaseModel):
    """An open vote on a time, as the card says it: "4 options"."""

    options: int
    # When the vote is *due* to close, from the campaign's auto-close window
    # (``vote_auto_close_hours``) measured from when this vote opened. Null when
    # the campaign does not auto-close at all, which is the default, and once
    # that time has passed with nobody free: the vote then waits for the GM
    # (D405).
    #
    # Still an estimate: the real deadline is a Celery eta, set from the hours
    # the campaign had when the vote opened, and changing them doesn't move it.
    # The card does not draw it; it is here so the session pages (lane 4) have
    # the same answer to work from rather than inventing a second one.
    closes_at: datetime | None = None


class HomeThisWeek(BaseModel):
    """The one session the card leads with, if there is one.

    Which one is a priority, not a query: a session being played now beats the
    next confirmed one, which beats an open vote. A campaign with none of the
    three says "Nothing scheduled yet" and this is null.
    """

    session_id: uuid.UUID
    # "Session 14" (#760, D86) — what the card's This week line leads with.
    number: int | None = None
    title: str | None = None
    status: str
    confirmed_time: datetime | None = None
    # The campaign's time zone, not the reader's: "Mon 22 Sep, 8:00 PM CDT" is
    # the table's night, and a player travelling should still see the time the
    # group agreed. Null when the campaign has not set one.
    timezone: str | None = None
    live: bool = False
    vote: HomeVote | None = None


class HomeLastTime(BaseModel):
    """The most recent session that has been played, and its recap's first line."""

    session_id: uuid.UUID
    number: int | None = None
    title: str | None = None
    # The first sentence of the session summary — J6's recap line on the card.
    # Null when the session has no summary yet, which the card reads as "No
    # recap yet" rather than hiding the row.
    recap_line: str | None = None


class HomeCampaign(BaseModel):
    """One active campaign, as a card."""

    id: uuid.UUID
    name: str
    # The resolved display name (the linked registry system's short name, else
    # the free-text column) — the same string `GET /api/campaigns` returns.
    game_system: str | None = None
    # The "Rules linked" chip: this campaign's game is a registry match, so
    # stat blocks and look-ups know it.
    rules_linked: bool = False
    member_count: int
    my_role: MemberRole
    is_one_shot: bool = False
    created_at: datetime
    this_week: HomeThisWeek | None = None
    last_time: HomeLastTime | None = None


class HomeArchived(BaseModel):
    """An archived campaign, in the fold. Dimmed, and with no countdown."""

    id: uuid.UUID
    name: str
    game_system: str | None = None
    member_count: int
    my_role: MemberRole
    archived_at: datetime | None = None
    # Un-archiving is the owner's (#644), so Un-archive is drawn only for them
    # — D36: a target appears only when it can work, rather than being a button
    # that can only answer 403. An instance admin may also un-archive, and is
    # not counted here: that is Admin's door, not a member's card.
    can_unarchive: bool = False


class HomeBinned(BaseModel):
    """A campaign in the bin, in the fold.

    Listed to every member who was in it, not only to its owner: a player whose
    campaign vanished is owed the reason and the name of the person who can
    bring it back. Only the owner gets Restore, which is what ``can_restore``
    says — and the endpoint behind it enforces the same thing.
    """

    id: uuid.UUID
    name: str
    deleted_at: datetime | None = None
    # When the grace period ends, from the same function the purge itself uses.
    # Null when it cannot be worked out, which the fold reads as "waiting for
    # the next clear-out".
    purge_at: datetime | None = None
    can_restore: bool = False
    owner_name: str | None = None


class HomeResponse(BaseModel):
    """``GET /api/me/home``. Three lists, any of which may be empty."""

    campaigns: list[HomeCampaign] = Field(default_factory=list)
    archived: list[HomeArchived] = Field(default_factory=list)
    bin: list[HomeBinned] = Field(default_factory=list)
