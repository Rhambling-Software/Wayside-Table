"""This week, assembled once (#729, lane 3: CAMP-1).

See ``app.schemas.this_week`` for the shape and for what is deliberately not in
it. This module is how each part is got, and every part comes from somewhere
that already existed:

==================  ======================================================
``session``         ``home_service.this_week_candidates`` +
                    ``pick_this_week`` — the same priority Home's card uses
``session.vote``    the session's ``time_slots``, counted, and the
                    campaign's ``vote_auto_close_hours``, as ``HomeVote``
``roster``          the campaign's members joined to this session's
                    ``session_attendance`` rows — what
                    ``attendance_service.get_session_rsvps`` returns, plus
                    the role and character the drawing prints
``at_risk``         ``availability_service.evaluate_session_at_risk``, the
                    evaluation the at-risk Discord warning is sent on
``last_time``       ``home_service.last_played_by_campaign`` +
                    ``first_sentence``
``gm.prep``         ``sessions.beat_notes``, ``generation_results`` and
                    ``shelf_cards`` for that session
``gm``              ``campaigns.next_session_title_suggestions``, and
                    whether the campaign has any session at all
==================  ======================================================

**An archived campaign has no this week.** No session is looked at, for the
same reason Home skips them (#479): a group that has stopped playing should
stop being counted down to. Its page keeps everything else — the roster, what
was played last — which is what the archived drawing shows.
"""

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.campaign import Campaign, CampaignMember
from app.models.generation_result import GenerationResult
from app.models.session import Session, SessionStatus
from app.models.session_attendance import SessionAttendance
from app.models.shelf_card import ShelfCard
from app.models.timeslot import TimeSlot
from app.schemas.home import HomeLastTime, HomeVote
from app.schemas.this_week import (
    ThisWeekAtRisk,
    ThisWeekGm,
    ThisWeekPrep,
    ThisWeekResponse,
    ThisWeekRsvp,
    ThisWeekSession,
)
from app.services import availability_service, home_service


async def _roster(
    db: AsyncSession, campaign_id: uuid.UUID, session_id: uuid.UUID | None
) -> list[ThisWeekRsvp]:
    """Every member of the campaign, with their answer if they have given one.

    Driven by the membership rather than by the answers, exactly as
    ``attendance_service.get_session_rsvps`` is: a member who has not answered
    has no row to find, and they are the ones the page is trying to show. With
    no session to answer about, everybody's ``status`` is null — the roster is
    still who is at this table.
    """
    members = (
        (
            await db.execute(
                select(CampaignMember)
                .options(selectinload(CampaignMember.user))
                .where(CampaignMember.campaign_id == campaign_id)
                .order_by(CampaignMember.joined_at)
            )
        )
        .scalars()
        .all()
    )

    answers: dict[uuid.UUID, SessionAttendance] = {}
    if session_id is not None:
        rows = (
            await db.execute(
                select(SessionAttendance).where(
                    SessionAttendance.session_id == session_id
                )
            )
        ).scalars()
        answers = {row.user_id: row for row in rows}

    roster: list[ThisWeekRsvp] = []
    for member in members:
        answer = answers.get(member.user_id)
        roster.append(
            ThisWeekRsvp(
                user_id=member.user_id,
                display_name=member.user.effective_display_name,
                pronouns=member.user.pronouns,
                role=member.role,
                character_name=member.character_name,
                character_pronouns=member.character_pronouns,
                status=(
                    answer.rsvp_status.value
                    if answer is not None and answer.rsvp_status
                    else None
                ),
                responded_at=answer.rsvp_at if answer is not None else None,
            )
        )
    return roster


async def _vote(
    db: AsyncSession, campaign: Campaign, session: Session
) -> HomeVote | None:
    """The open vote on this session's time, if it is one.

    ``closes_at`` is worked out the way Home works it out, and carries Home's
    caveat with it: it is when the vote is *due* to close, from the campaign's
    auto-close window, and a vote whose times were re-proposed has a later true
    deadline held in a Celery eta that nothing can read.
    """
    if session.status != SessionStatus.proposed:
        return None
    options = await db.scalar(
        select(func.count())
        .select_from(TimeSlot)
        .where(TimeSlot.session_id == session.id)
    )
    closes_at = None
    if campaign.vote_auto_close_hours:
        closes_at = session.created_at + timedelta(hours=campaign.vote_auto_close_hours)
    return HomeVote(options=int(options or 0), closes_at=closes_at)


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


async def _at_risk(
    db: AsyncSession, campaign: Campaign, session: Session, now: datetime
) -> ThisWeekAtRisk | None:
    """The at-risk warning, on the same evaluation the Discord one is sent on.

    Narrower than the poller in one way and wider in another, both deliberate:
    the same "a confirmed session still ahead of us" filter, but without the
    poller's ``guild_id`` requirement. That gate is about whether a warning can
    be *delivered* to a Discord channel; a session below quorum is below quorum
    whether or not the campaign has a bot, and this page is not Discord.
    """
    if campaign.quorum_min_players is None:
        return None
    if session.status != SessionStatus.confirmed or session.confirmed_time is None:
        return None
    if _utc(session.confirmed_time) <= now:
        return None
    at_risk, likely, quorum = await availability_service.evaluate_session_at_risk(
        db, session
    )
    if not at_risk or quorum is None:
        return None
    return ThisWeekAtRisk(likely_attendance=likely, quorum_min_players=quorum)


async def _gm(
    db: AsyncSession, campaign: Campaign, session: Session | None
) -> ThisWeekGm:
    """What only the GM is shown: the prep sheet, the ideas waiting, the start."""
    prep = None
    if session is not None:
        generated = await db.scalar(
            select(func.count())
            .select_from(GenerationResult)
            .where(GenerationResult.session_id == session.id)
        )
        cards = await db.scalar(
            select(func.count())
            .select_from(ShelfCard)
            .where(ShelfCard.session_id == session.id)
        )
        prep = ThisWeekPrep(
            has_beat_notes=bool((session.beat_notes or "").strip()),
            generation_results=int(generated or 0),
            shelf_cards=int(cards or 0),
        )

    any_session = await db.scalar(
        select(Session.id).where(Session.campaign_id == campaign.id).limit(1)
    )
    return ThisWeekGm(
        title_suggestions=len(campaign.next_session_title_suggestions or []),
        prep=prep,
        has_any_session=any_session is not None,
    )


async def get_this_week(
    db: AsyncSession, campaign: Campaign, *, is_gm: bool
) -> ThisWeekResponse:
    """Everything CAMP-1 draws about *campaign*, in one read."""
    now = datetime.now(timezone.utc)

    session = None
    if not campaign.is_archived:
        candidates = await home_service.this_week_candidates(db, [campaign.id], now)
        session = home_service.pick_this_week(candidates.get(campaign.id, []))

    played = (await home_service.last_played_by_campaign(db, [campaign.id])).get(
        campaign.id
    )

    return ThisWeekResponse(
        session=(
            ThisWeekSession(
                id=session.id,
                number=session.number,
                title=session.title,
                status=session.status.value,
                scheduling_mode=session.scheduling_mode.value,
                confirmed_time=session.confirmed_time,
                end_time=session.end_time,
                timezone=campaign.timezone,
                live=session.status == SessionStatus.in_progress,
                vote=await _vote(db, campaign, session),
            )
            if session is not None
            else None
        ),
        roster=await _roster(
            db, campaign.id, session.id if session is not None else None
        ),
        at_risk=(
            await _at_risk(db, campaign, session, now) if session is not None else None
        ),
        last_time=(
            HomeLastTime(
                session_id=played.id,
                number=played.number,
                title=played.title,
                recap_line=home_service.first_sentence(played.summary),
            )
            if played is not None
            else None
        ),
        gm=await _gm(db, campaign, session) if is_gm else None,
    )
