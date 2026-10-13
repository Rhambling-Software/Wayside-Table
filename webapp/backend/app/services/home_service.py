"""Home, in one request (#727, lane 1: HOME-1, HOME-4).

The page draws a card per campaign — what is happening this week, what happened
last time, the recap's first line — and a fold at the foot holding what has
been put away. Assembled from what already existed, that is ``GET
/api/campaigns``, then ``GET /api/campaigns/{id}/next-session`` once per
campaign, then ``GET /api/campaigns/trash/mine``: N+2 requests to draw one
screen, and still no answer to "is it being played right now?" or "is there a
vote open?", because the next-session endpoint only ever speaks about confirmed
sessions.

So Home asks once. The rules this service lives by:

**A fixed number of queries, whatever the number of campaigns.** Six: the
memberships, the member counts, the sessions that could be "this week", the
time-slot counts for the votes among them, the last session played in each, and
the bin. Every one of them is scoped by ``campaign_id IN (…)`` against the
membership set fetched first. Picking *which* session is this week's is done in
Python, because it is a priority between three candidates and not a filter.

**Membership is the whole of the permission.** Nothing here is GM-only and
nothing is owner-only; a person sees the campaigns they are in and nothing
else. The one asymmetry is ``can_restore`` in the bin, which is the owner's
alone — said as a fact so the fold can name who to ask, and enforced (again) by
the endpoint that actually restores.

**Archiving means quiet, not gone** (#479). An archived campaign is in
``archived``, never in ``campaigns``, and no session of it is looked at: a group
that has stopped playing should stop being counted down to.

``this_week_candidates``, ``pick_this_week`` and ``last_played_by_campaign``
are public because the campaign's own This week page asks the same two
questions (#729, lane 3) and must not answer them differently: "which session
is this week's" is a priority between three candidates, not a query, and a card
on Home that says a campaign is voting while the campaign's own page says it is
confirmed is worse than either answer.
"""

import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.campaign import Campaign, CampaignMember
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.timeslot import TimeSlot
from app.models.user import User
from app.retention import trash_purge_at
from app.schemas.home import (
    HomeArchived,
    HomeBinned,
    HomeCampaign,
    HomeLastTime,
    HomeResponse,
    HomeThisWeek,
    HomeVote,
)
from app.services import game_system_service, wiki_links
from app.services.settings_service import get_trash_retention_days

#: How much of the summary the card's recap line is: its first sentence.
#: Longer than this and it stops being a line and starts being the recap, which
#: is a click away on the session's own page.
_RECAP_LINE_MAX_CHARS = 280


def first_sentence(summary: str | None) -> str | None:
    """The first sentence of a session summary, or None.

    Split on the first sentence-ending punctuation followed by a space, which
    is what the drawing's card shows ("The party reached the Amberwake gate
    before dusk."). Deliberately naive: a summary is prose written by an LLM in
    ordinary sentences, and a real sentence tokeniser here would be a
    dependency and a load-time cost for one line of text. A summary that is one
    long sentence is truncated on a word boundary rather than run whole into
    the card.
    """
    if not summary:
        return None
    # Wiki markup comes out first, so the cut below never leaves half a
    # ``[[`` (#1135).
    text = " ".join(wiki_links.plain_text(summary).split())
    if not text:
        return None
    for i, ch in enumerate(text):
        if ch in ".!?" and (i + 1 >= len(text) or text[i + 1] == " "):
            return text[: i + 1]
    if len(text) <= _RECAP_LINE_MAX_CHARS:
        return text
    cut = text[:_RECAP_LINE_MAX_CHARS]
    space = cut.rfind(" ")
    return (cut[:space] if space > 0 else cut).rstrip() + "…"


async def _memberships(db: AsyncSession, user_id: uuid.UUID) -> list[tuple]:
    """Every campaign this person is in, live or archived, with their role.

    Trashed ones are excluded here and fetched separately: they are the bin,
    they carry different fields, and a member who is not the owner sees them
    read-only.
    """
    rows = await db.execute(
        select(Campaign, CampaignMember.role)
        .options(selectinload(Campaign.game_system_ref))
        .join(CampaignMember, CampaignMember.campaign_id == Campaign.id)
        .where(
            CampaignMember.user_id == user_id,
            Campaign.deleted_at.is_(None),
        )
        .order_by(Campaign.created_at.desc())
    )
    return list(rows.all())


async def _member_counts(
    db: AsyncSession, campaign_ids: list[uuid.UUID]
) -> dict[uuid.UUID, int]:
    if not campaign_ids:
        return {}
    rows = await db.execute(
        select(CampaignMember.campaign_id, func.count().label("n"))
        .where(CampaignMember.campaign_id.in_(campaign_ids))
        .group_by(CampaignMember.campaign_id)
    )
    return {row.campaign_id: int(row.n) for row in rows}


async def this_week_candidates(
    db: AsyncSession, campaign_ids: list[uuid.UUID], now: datetime
) -> dict[uuid.UUID, list[Session]]:
    """The three shapes a card's "This week" can take, in one query.

    A session being played, a confirmed session still ahead of us, or a vote
    that is open. Which of them wins is decided in :func:`pick_this_week`.
    """
    if not campaign_ids:
        return {}
    rows = await db.execute(
        select(Session).where(
            Session.campaign_id.in_(campaign_ids),
            or_(
                Session.status == SessionStatus.in_progress,
                (Session.status == SessionStatus.confirmed)
                & Session.confirmed_time.is_not(None)
                & (Session.confirmed_time >= now),
                (Session.status == SessionStatus.proposed)
                & (Session.scheduling_mode == SchedulingMode.vote),
            ),
        )
    )
    by_campaign: dict[uuid.UUID, list[Session]] = defaultdict(list)
    for session in rows.scalars():
        by_campaign[session.campaign_id].append(session)
    return by_campaign


def pick_this_week(sessions: list[Session]) -> Session | None:
    """Being played now, then the next confirmed, then an open vote.

    The order is the drawing's: a table that is sitting down right now is the
    only thing on that card worth reading, and "in 4 days, 22 hours" beside it
    was one of the faults the prototype's render check caught.
    """
    live = [s for s in sessions if s.status == SessionStatus.in_progress]
    if live:
        return min(
            live,
            key=lambda s: (s.confirmed_time is None, s.confirmed_time or s.created_at),
        )
    confirmed = [s for s in sessions if s.status == SessionStatus.confirmed]
    if confirmed:
        return min(confirmed, key=lambda s: s.confirmed_time)
    votes = [s for s in sessions if s.status == SessionStatus.proposed]
    if votes:
        return min(votes, key=lambda s: s.created_at)
    return None


async def _vote_options(
    db: AsyncSession, session_ids: list[uuid.UUID]
) -> dict[uuid.UUID, int]:
    """How many times are on the table, per vote session."""
    if not session_ids:
        return {}
    rows = await db.execute(
        select(TimeSlot.session_id, func.count().label("n"))
        .where(TimeSlot.session_id.in_(session_ids))
        .group_by(TimeSlot.session_id)
    )
    return {row.session_id: int(row.n) for row in rows}


async def last_played_by_campaign(
    db: AsyncSession, campaign_ids: list[uuid.UUID]
) -> dict[uuid.UUID, Session]:
    """The most recent completed session in each campaign, with its summary.

    ``DISTINCT ON`` rather than one query per campaign or every completed
    session ever played pulled into memory. The summary is read ungated, which
    is what ``build_session_response`` already does for every member: the card
    shows a player the first line of a recap whose whole text is one click away
    on the session's own page, and gating one but not the other would be an
    accident rather than a policy.
    """
    if not campaign_ids:
        return {}
    rows = await db.execute(
        select(Session)
        .where(
            Session.campaign_id.in_(campaign_ids),
            Session.status == SessionStatus.completed,
        )
        .distinct(Session.campaign_id)
        .order_by(
            Session.campaign_id,
            Session.confirmed_time.desc().nulls_last(),
            Session.created_at.desc(),
        )
    )
    return {session.campaign_id: session for session in rows.scalars()}


async def _bin(db: AsyncSession, user_id: uuid.UUID) -> list[HomeBinned]:
    """Trashed campaigns this person was a member of, newest deletion first."""
    retention_days = await get_trash_retention_days(db)
    rows = await db.execute(
        select(Campaign, User.display_name)
        .join(CampaignMember, CampaignMember.campaign_id == Campaign.id)
        .outerjoin(User, User.id == Campaign.owner_id)
        .where(
            CampaignMember.user_id == user_id,
            Campaign.deleted_at.is_not(None),
        )
        .order_by(Campaign.deleted_at.desc())
    )
    return [
        HomeBinned(
            id=campaign.id,
            name=campaign.name,
            deleted_at=campaign.deleted_at,
            purge_at=trash_purge_at(campaign.deleted_at, retention_days),
            can_restore=campaign.owner_id == user_id,
            owner_name=owner_name,
        )
        for campaign, owner_name in rows.all()
    ]


def _this_week_for(
    session: Session | None,
    campaign: Campaign,
    options: dict[uuid.UUID, int],
) -> HomeThisWeek | None:
    if session is None:
        return None
    vote = None
    if session.status == SessionStatus.proposed:
        closes_at = None
        if campaign.vote_auto_close_hours:
            closes_at = session.created_at + timedelta(
                hours=campaign.vote_auto_close_hours
            )
        vote = HomeVote(options=options.get(session.id, 0), closes_at=closes_at)
    return HomeThisWeek(
        session_id=session.id,
        number=session.number,
        title=session.title,
        status=session.status.value,
        confirmed_time=session.confirmed_time,
        timezone=campaign.timezone,
        live=session.status == SessionStatus.in_progress,
        vote=vote,
    )


async def get_home(db: AsyncSession, user_id: uuid.UUID) -> HomeResponse:
    """Everything Home draws for ``user_id``, in one read."""
    memberships = await _memberships(db, user_id)
    binned = await _bin(db, user_id)
    if not memberships:
        return HomeResponse(campaigns=[], archived=[], bin=binned)

    all_ids = [campaign.id for campaign, _ in memberships]
    live_ids = [campaign.id for campaign, _ in memberships if not campaign.is_archived]
    counts = await _member_counts(db, all_ids)

    now = datetime.now(timezone.utc)
    candidates = await this_week_candidates(db, live_ids, now)
    this_week = {cid: pick_this_week(rows) for cid, rows in candidates.items()}
    options = await _vote_options(
        db,
        [
            s.id
            for s in this_week.values()
            if s is not None and s.status == SessionStatus.proposed
        ],
    )
    last_played = await last_played_by_campaign(db, live_ids)

    campaigns: list[HomeCampaign] = []
    archived: list[HomeArchived] = []
    for campaign, role in memberships:
        name = game_system_service.resolve_effective_system_name(campaign)
        if campaign.is_archived:
            archived.append(
                HomeArchived(
                    id=campaign.id,
                    name=campaign.name,
                    game_system=name,
                    member_count=counts.get(campaign.id, 0),
                    my_role=role,
                    archived_at=campaign.archived_at,
                    can_unarchive=campaign.owner_id == user_id,
                )
            )
            continue
        played = last_played.get(campaign.id)
        campaigns.append(
            HomeCampaign(
                id=campaign.id,
                name=campaign.name,
                game_system=name,
                rules_linked=getattr(campaign, "game_system_ref", None) is not None,
                member_count=counts.get(campaign.id, 0),
                my_role=role,
                is_one_shot=campaign.is_one_shot,
                created_at=campaign.created_at,
                this_week=_this_week_for(this_week.get(campaign.id), campaign, options),
                last_time=(
                    HomeLastTime(
                        session_id=played.id,
                        number=played.number,
                        title=played.title,
                        recap_line=first_sentence(played.summary),
                    )
                    if played is not None
                    else None
                ),
            )
        )

    return HomeResponse(campaigns=campaigns, archived=archived, bin=binned)
