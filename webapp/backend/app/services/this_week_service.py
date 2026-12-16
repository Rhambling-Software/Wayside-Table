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
                    ``session_attendance`` rows —
                    ``attendance_service.get_session_rsvps``, which the
                    session page's roster reads too (#730)
``at_risk``         ``availability_service.evaluate_session_at_risk``, the
                    evaluation the at-risk Discord warning is sent on
``last_time``       ``home_service.last_played_by_campaign`` +
                    ``first_sentence``
``gm.prep``         ``sessions.beat_notes``, ``generation_results``, and
                    ``shelf_cards`` for that session, and its prep sheet
                    (``planning_service.sheet_stats``, lane 6)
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

from app.models.campaign import Campaign
from app.models.generation_result import GenerationResult
from app.models.session import Session, SessionStatus
from app.models.timeslot import TimeSlot
from app.schemas.home import HomeLastTime, HomeVote
from app.schemas.this_week import (
    ThisWeekLine,
    ThisWeekOneShot,
    ThisWeekOneShotSession,
    ThisWeekAtRisk,
    ThisWeekGm,
    ThisWeekPrep,
    ThisWeekResponse,
    ThisWeekRsvp,
    ThisWeekSession,
)
from app.services import (
    attendance_service,
    availability_service,
    home_service,
    planning_service,
    rsvp_nudge_service,
)


async def _roster(
    db: AsyncSession, campaign_id: uuid.UUID, session_id: uuid.UUID | None
) -> list[ThisWeekRsvp]:
    """Every member of the campaign, with their answer if they have given one.

    ``attendance_service.get_session_rsvps``, which the session page's roster
    reads too (#730): one builder, so the two pages count the same table the
    same way. Driven by the membership rather than by the answers — a member
    who has not answered has no row to find, and they are the ones the page is
    trying to show. With no session to answer about, everybody's ``status`` is
    null; the roster is still who is at this table.
    """
    entries = await attendance_service.get_session_rsvps(db, session_id, campaign_id)
    return [ThisWeekRsvp.model_validate(entry.model_dump()) for entry in entries]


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
        # Counted as Planning's Sessions ahead counts them (lane 6), so the two
        # pages can't disagree: a card taken off the shelf (D12) is not part
        # of the prep, and a pin riding a shelf nobody has opened yet is.
        stats = (await planning_service.sheet_stats(db, campaign.id, [session]))[
            session.id
        ]
        prep = ThisWeekPrep(
            has_beat_notes=bool((session.beat_notes or "").strip()),
            generation_results=int(generated or 0),
            shelf_cards=stats["shelf_cards"],
            beats=stats["beats"],
            plan_drafted=stats["plan_drafted"],
            has_sheet=stats["has_sheet"],
        )

    any_session = await db.scalar(
        select(Session.id).where(Session.campaign_id == campaign.id).limit(1)
    )
    unanswered = 0
    if session is not None and session.status == SessionStatus.confirmed:
        unanswered = await rsvp_nudge_service.count_unanswered(db, session.id, campaign)
    return ThisWeekGm(
        rsvp_nudged_at=session.rsvp_nudged_at if session is not None else None,
        unanswered_players=unanswered,
        title_suggestions=len(campaign.next_session_title_suggestions or []),
        prep=prep,
        has_any_session=any_session is not None,
    )


async def _one_shot(
    db: AsyncSession, campaign: Campaign, *, scheduled: bool
) -> ThisWeekOneShot | None:
    """How a played one-shot went (#1529, D381), or None.

    Only for a one-shot with nothing scheduled and at least one session
    played. A session's recap, line of the night and highlights appear once the
    GM has approved it: until then its highlights are drafts (D96), and the page
    says the recap is on its way.
    """
    from app.models.session_attendance import SessionAttendance
    from app.models.session_highlight import HighlightKind, SessionHighlight
    from app.services import line_of_the_night as lotn

    if not campaign.is_one_shot or scheduled:
        return None
    played = list(
        (
            await db.execute(
                select(Session)
                .where(
                    Session.campaign_id == campaign.id,
                    Session.status == SessionStatus.completed,
                )
                .order_by(
                    Session.confirmed_time.asc().nulls_last(),
                    Session.created_at.asc(),
                )
            )
        ).scalars()
    )
    if not played:
        return None

    approved_ids = [x.id for x in played if x.content_approved_at is not None]
    by_session: dict[uuid.UUID, list[SessionHighlight]] = {}
    if approved_ids:
        rows = await db.execute(
            select(SessionHighlight)
            .where(
                SessionHighlight.session_id.in_(approved_ids),
                SessionHighlight.approved.is_(True),
            )
            .order_by(
                SessionHighlight.kind,
                SessionHighlight.created_at,
                SessionHighlight.id,
            )
        )
        for h in rows.scalars():
            by_session.setdefault(h.session_id, []).append(h)

    def line(h: SessionHighlight) -> ThisWeekLine:
        return ThisWeekLine(
            kind=h.kind.value,
            speaker=h.speaker if h.kind == HighlightKind.quote else None,
            text=h.text,
            timestamp_ref=h.timestamp_ref,
        )

    sessions: list[ThisWeekOneShotSession] = []
    for x in played:
        approved = x.content_approved_at is not None
        best = None
        others: list[ThisWeekLine] = []
        if approved:
            hs = by_session.get(x.id, [])
            hidden = lotn.state_of(campaign, x) in (lotn.STATE_WAITING, lotn.STATE_OPEN)
            best_id = None if hidden else await lotn.effective_best_id(db, campaign, x)
            best = next((line(h) for h in hs if h.id == best_id), None)
            others = [line(h) for h in hs if h.id != best_id]
        sessions.append(
            ThisWeekOneShotSession(
                session_id=x.id,
                number=x.number,
                title=x.title,
                played_at=x.confirmed_time,
                approved=approved,
                recap_line=(
                    home_service.first_sentence(x.summary) if approved else None
                ),
                has_summary=bool(x.summary),
                line_of_the_night=best,
                highlights=others,
            )
        )

    attended = (
        await db.execute(
            select(SessionAttendance.user_id)
            .where(
                SessionAttendance.session_id.in_([x.id for x in played]),
                SessionAttendance.attended.is_(True),
            )
            .distinct()
        )
    ).scalars()
    played_by = list(attended)
    return ThisWeekOneShot(sessions=sessions, played_by=played_by or None)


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
        one_shot=await _one_shot(db, campaign, scheduled=session is not None),
    )
