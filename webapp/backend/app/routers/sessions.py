"""Session API routes.

Campaign-scoped:  POST/GET /api/campaigns/{campaign_id}/sessions
Session-scoped:   GET/PATCH/DELETE/POST /api/sessions/{session_id}[/confirm]
"""

import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel
from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.enqueue import enqueue
from app.auth.dependencies import (
    get_current_user,
    get_session_for_gm,
    get_session_for_member,
    require_campaign_member,
    require_gm,
)
from app.concurrency import require_unmodified_since
from app.retention import (
    permanent_deletion_at,
    readable_transcript,
    transcript_in_bin,
    transcript_permanent_deletion_at,
    transcript_window_catches,
)
from app.database import get_db
from app.limiter import limiter
from app.pagination import Pagination, pagination
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.session import (
    AudioProcessingStatus,
    LoreGenerationStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.session_attendance import RsvpStatus
from app.models.session_note import NOTE_GM, NOTE_MINE, NOTE_TABLE, SessionNote
from app.models.foundry import FoundryEvent
from app.models.user import User
from app.schemas.play import PlayEventResponse
from app.schemas.campaign import SessionCharacterOverrideUpdate, SessionCharacterPin
from app.schemas.session_beat import (
    RecomposeRequest,
    SessionEventLogResponse,
    SummarisationRunResponse,
    SummaryRecomposeStatusResponse,
)
from app.schemas.session_feedback import (
    SessionFeedbackCreate,
    SessionFeedbackListResponse,
)
from app.schemas.transcript_qa import SpeakerTranscriptStats
from app.schemas.session import (
    SummaryNote,
    ApplyAttendanceProposalsResponse,
    AttendanceEntry,
    AttendanceProposalEntry,
    AttendanceProposalsResponse,
    AttendanceUpsert,
    CancelRequest,
    CanonicalNameSelectRequest,
    ConfirmRequest,
    NameGenerationRequest,
    NameGenerationResponse,
    RecapEmailForecast,
    ReopenForVotingRequest,
    RipplePreview,
    RsvpEntry,
    RsvpUpsert,
    SessionAtRisk,
    SessionCreate,
    SessionListItem,
    SessionNoteResponse,
    SessionNoteUpsert,
    SessionResponse,
    SessionUpdate,
    TranscriptFeedbackMine,
    TranscriptFeedbackUpsert,
)
from app.models.lore_entry import LoreType
from app.services import (
    attendance_service,
    audit_service,
    availability_service,
    calendar_service,
    campaign_service,
    foundry_clock,
    foundry_play,
    lore_service,
    loot_service,
    pending_corrections_service,
    post_session_tasks as pst,
    provider_slots,
    rsvp_nudge_service,
    session_beat_service,
    session_feedback_service,
    session_deletion,
    session_note_service,
    session_service,
    settings_service,
    summary_recompose_service,
    transcript_qa_service,
    wiki_links,
    world_calendar_service,
)
from app.schemas.loot import GoldResponse, LootResponse, XpResponse
from app.schemas.visible_link import VisibleLink
from app.schemas.highlight import (
    HighlightCreate,
    HighlightResponse,
    HighlightUpdate,
    LineOfTheNightPick,
    LineOfTheNightResponse,
    LineOfTheNightVoteRequest,
)

router = APIRouter()


# How long a lore run may go without reporting progress before a GM may
# supersede it (#416). Generous enough to sit well clear of a slow multi-pass
# extraction on a local model, and short enough that a GM is not staring at a
# spinner for the rest of the evening. The pipeline stamps
# ``lore_generation_progress_at`` at every phase change, so a long *healthy*
# run keeps resetting this rather than ageing into it.
LORE_GENERATION_STALE_AFTER = timedelta(minutes=30)

# The three states that mean "a run is in flight". Kept next to the threshold
# because the guard and the UI's hide rule have to agree on the same set.
LORE_GENERATION_IN_PROGRESS = frozenset(
    {
        LoreGenerationStatus.pending,
        LoreGenerationStatus.extracting,
        LoreGenerationStatus.matching,
    }
)


# ── Campaign-scoped: list + create ────────────────────────────────────────────


@router.get("/campaigns/{campaign_id}/sessions", response_model=list[SessionListItem])
async def list_sessions(
    campaign_id: uuid.UUID,
    response: Response,
    page: Pagination = Depends(pagination),
    _: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[SessionListItem]:
    """List sessions for a campaign, newest first (members only, paginated)."""
    total = await session_service.count_campaign_sessions(db, campaign_id)
    response.headers["X-Total-Count"] = str(total)
    sessions = await session_service.list_campaign_sessions(
        db, campaign_id, limit=page.limit, offset=page.offset
    )
    # Only a vote is described by its count, so only votes are counted.
    slots = await session_service.count_time_slots(
        db, [s.id for s in sessions if s.scheduling_mode == SchedulingMode.vote]
    )
    items = [SessionListItem.from_session(s, slots.get(s.id, 0)) for s in sessions]
    # The second line of a played session's row: where it was in the story (#126).
    ranges = await world_calendar_service.list_ranges(db, campaign_id, sessions)
    for item in items:
        item.world_range = ranges.get(item.id)
    return items


@router.post(
    "/campaigns/{campaign_id}/sessions",
    response_model=SessionResponse,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("30/minute")
async def create_session(
    request: Request,
    campaign_id: uuid.UUID,
    data: SessionCreate,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SessionResponse:
    """Create a new session (GM only).

    Scheduling mode controls how many proposed_times are accepted:
    - vote:      2–5 proposed times; players vote before GM confirms.
    - direct:    exactly 1 time; session is confirmed immediately.
    - tentative: exactly 1 time; session stays proposed until GM confirms.
    """
    try:
        return await session_service.create_session(db, campaign_id, current_user, data)
    except session_service.EndBeforeStartError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        )


# ── Session-scoped: detail, update, cancel, confirm ───────────────────────────


@router.get("/sessions/{session_id}", response_model=SessionResponse)
async def get_session(
    session_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    _: Session = Depends(get_session_for_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SessionResponse:
    session = await session_service.get_session_with_slots(db, session_id)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that session. Check the link and try again.",
        )
    # The reader's role in the campaign: GM-only fields are stripped for anyone
    # else (transcript visibility gating), and the page draws from it (#730).
    role = await db.scalar(
        select(CampaignMember.role).where(
            CampaignMember.campaign_id == session.campaign_id,
            CampaignMember.user_id == current_user.id,
        )
    )
    is_gm = role == MemberRole.gm
    # Dashboard at-risk flag: only meaningful for confirmed sessions; the service
    # returns False when the campaign has no quorum configured.
    at_risk = False
    at_risk_detail = None
    if session.status == SessionStatus.confirmed:
        at_risk, likely, quorum = await availability_service.evaluate_session_at_risk(
            db, session
        )
        # The numbers the page words it with ("below the four you set"), from
        # the one evaluation, so the flag and the sentence cannot disagree.
        if at_risk and quorum is not None:
            at_risk_detail = SessionAtRisk(
                likely_attendance=likely, quorum_min_players=quorum
            )
    # The countdown before retention removes the recording for good (#402).
    # Same helper the admin list and the warning task use, so the GM is not
    # shown a different deadline from the one the sweep enforces.
    bin_days = await settings_service.get_audio_trash_retention_days(db)
    deletion_at = permanent_deletion_at(session, bin_days)
    # The same for a transcript in the bin (#680): one grace, one arithmetic.
    transcript_deletion_at = transcript_permanent_deletion_at(session, bin_days)
    # "Queued behind other sessions" rather than an unexplained spinner (#356).
    # One Redis GET, and read_session_wait swallows its own failures — a Redis
    # hiccup costs the note, never the page.
    processing_wait = None
    if session.audio_processing_status == AudioProcessingStatus.processing:
        processing_wait = await provider_slots.read_session_wait(str(session.id))
    response = await session_service.build_session_response(
        session,
        is_gm=is_gm,
        at_risk=at_risk,
        audio_permanent_deletion_at=deletion_at,
        processing_wait=processing_wait,
        viewer_id=current_user.id,
        transcript_permanent_deletion_at=transcript_deletion_at,
    )
    # Facts about the reader and the campaign rather than the session, so they
    # are set here, on the page's own read, and nowhere else (#730): the zone
    # D17's reconciling line is drawn from, and which drawing the reader gets.
    where = (
        await db.execute(
            select(
                Campaign.timezone,
                Campaign.guild_id,
                Campaign.notification_channel_id,
                Campaign.recap_email_enabled,
            ).where(Campaign.id == session.campaign_id)
        )
    ).one()
    response.campaign_timezone = where.timezone
    response.my_role = role.value if role is not None else None
    await world_calendar_service.fill_session_response(
        db, response, session, is_gm=is_gm
    )
    await foundry_clock.fill_session_response(db, response, session, is_gm=is_gm)
    response.at_risk_detail = at_risk_detail
    # After the session (SESS-3): what the summary was written without, which
    # every member reads, and the window behind a deleted recording.
    note = await session_service.summary_note(db, session)
    response.summary_note = SummaryNote(**note) if note else None
    response.summary_links = [
        VisibleLink(**row)
        for row in await wiki_links.visible_links_for_user(
            db, session.campaign_id, current_user.id, session.summary
        )
    ]
    response.audio_retention_days = await session_service.deleted_recording_window(
        db, session
    )
    # The GM's Review tab (SESS-4): what approving will do, said in its real
    # numbers (D95) — whether the audio goes to the bin and for how long,
    # whether the summary is posted to Discord — and how many suggested wiki
    # updates are waiting from it. The GM's alone, like the tab.
    if is_gm:
        response.can_delete = await session_deletion.can_delete(db, session)
        # Approving only bins the audio under trash_after_approval (#834): a
        # retain_days / retain_indefinitely campaign is untouched by approval,
        # so telling the GM a bin number here would be a fact about a bin they
        # are not about to open.
        from app.services.settings_service import AUDIO_RETENTION_TRASH_AFTER_APPROVAL

        review_policy = await settings_service.get_effective_retention(
            db, await db.get(Campaign, session.campaign_id)
        )
        if (
            session.audio_processing_status == AudioProcessingStatus.ready
            and review_policy["audio_mode"] == AUDIO_RETENTION_TRASH_AFTER_APPROVAL
        ):
            response.audio_bin_days = bin_days
        response.posts_to_discord = bool(
            where.guild_id and where.notification_channel_id
        )
        response.wiki_suggestion_count = await session_service.wiki_suggestion_count(
            db, session.id
        )
        from app.services import fact_suggestions

        response.fact_suggestions_waiting = (
            await fact_suggestions.pending_count_for_session(db, session.id)
        )
        # The recap email's pre-approval read (D162, #871): once it has a
        # record — queued the moment a GM approves — that record is the
        # truth and the checklist row reads it instead (see
        # ``post_session_tasks_for``), so this only fires while there is none.
        if not (session.post_session_tasks or {}).get(pst.RECAP_EMAIL):
            skip_reason, recipient_count = await pst.recap_email_forecast(
                db, session.id, session.campaign_id, where.recap_email_enabled
            )
            response.recap_email_forecast = RecapEmailForecast(
                skip_reason=skip_reason, recipient_count=recipient_count
            )
    return response


@router.patch("/sessions/{session_id}", response_model=SessionResponse)
async def update_session(
    session_id: uuid.UUID,
    data: SessionUpdate,
    session: Session = Depends(get_session_for_gm),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SessionResponse:
    # #403 — a full-field update, so two GMs editing the same summary (or a GM
    # editing while process_audio finishes) used to resolve to whoever
    # committed last, with the other edit gone and unreported.
    require_unmodified_since(
        session.updated_at, data.expected_updated_at, what="session"
    )
    # A transcript in the bin is not edited (#680): the GM was shown none, so
    # words sent here would replace ones they could not read. A null is what
    # they were shown, and the service leaves the stored words alone for it.
    if transcript_in_bin(session) and data.transcript is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This transcript is in the trash. Restore it before you change it.",
        )
    try:
        updated, plan = await session_service.update_session_with_plan(
            db, session, data, actor_id=current_user.id
        )
    except session_service.EndBeforeStartError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    response = await session_service.build_session_response(updated, is_gm=True)
    await world_calendar_service.fill_session_response(
        db, response, updated, is_gm=True
    )
    response.summary_links = [
        VisibleLink(**row)
        for row in await wiki_links.visible_links_for_user(
            db, updated.campaign_id, current_user.id, updated.summary
        )
    ]
    if plan is not None:
        # What else the move took with it, and where it stopped (#804).
        response.ripple = session_service.ripple_preview(plan)
    return response


@router.get("/sessions/{session_id}/reschedule-preview", response_model=RipplePreview)
async def reschedule_preview(
    session_id: uuid.UUID,
    to: datetime = Query(..., description="The time the session would move to"),
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> RipplePreview:
    """What moving this session to *to* would do, before the GM saves (GM only).

    The later series sessions that would move with it, and where the walk
    would stop without moving one, and why (#804). The same
    ``session_service.plan_move`` the move itself calls, so what this says is
    what the move does. Nothing is written.
    """
    if to.tzinfo is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The time needs a timezone offset.",
        )
    try:
        plan = await session_service.plan_move(db, session, to)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return session_service.ripple_preview(plan)


async def _cancel(
    db: AsyncSession, session: Session, user: User, reason: str | None
) -> Session:
    try:
        return await session_service.cancel_session(db, session, by=user, reason=reason)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def cancel_session(
    session_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """Cancel a session (GM only), without a reason.

    The same operation as ``POST /sessions/{id}/cancel`` with no body, kept for
    the clients that already call it.
    """
    await _cancel(db, session, current_user, None)


@router.post("/sessions/{session_id}/delete", status_code=status.HTTP_204_NO_CONTENT)
async def delete_empty_session(
    session_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """Delete a session nothing has happened on (GM only; D298, #1156).

    ``DELETE /sessions/{id}`` cancels and tells the table; this removes a
    session that was never announced, answered or used, and tells nobody. A
    session that is not empty is refused with a 409: it can only be cancelled.
    Audited. A series session is not made again by the series.
    """
    if await session_deletion.not_empty_reason(db, session) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=session_deletion.NOT_EMPTY
        )
    await audit_service.log_event(
        db,
        event="session.deleted",
        description=(
            f"Session {session.number} ({session_id}) deleted while empty"
            + (" and left out of its series" if session.series_id else "")
        ),
        actor_id=current_user.id,
        campaign_id=session.campaign_id,
        target_type="session",
        target_id=str(session_id),
    )
    await session_deletion.delete_empty_session(db, session)
    await db.commit()


@router.post("/sessions/{session_id}/cancel", response_model=SessionResponse)
async def cancel_session_with_reason(
    session_id: uuid.UUID,
    body: CancelRequest | None = None,
    session: Session = Depends(get_session_for_gm),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SessionResponse:
    """Cancel a session (GM only), optionally saying why (D101).

    Records the reason, when and by whom, and tells everyone as ``DELETE``
    does — the reason goes into the cancellation email and the bot's
    ``session_cancelled`` event. Returns the cancelled session.
    """
    cancelled = await _cancel(
        db, session, current_user, body.reason if body is not None else None
    )
    return await session_service.build_session_response(cancelled, is_gm=True)


@router.post("/sessions/{session_id}/confirm", response_model=SessionResponse)
async def confirm_session(
    session_id: uuid.UUID,
    body: ConfirmRequest,
    session: Session = Depends(get_session_for_gm),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SessionResponse:
    """Confirm a proposed session (GM only).

    For vote mode: supply the winning time_slot_id.
    For tentative mode: omit time_slot_id (the single slot is used automatically).
    """
    try:
        return await session_service.confirm_session(
            db, session, body.time_slot_id, actor_id=current_user.id
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.post("/sessions/{session_id}/reopen-for-voting", response_model=SessionResponse)
async def reopen_session_for_voting(
    session_id: uuid.UUID,
    body: ReopenForVotingRequest,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SessionResponse:
    """Put a session to a fresh vote (GM only).

    Back to voting from confirmed or in progress, "Let the table vote instead"
    from pencilled in (D100), and "Start the vote again" on an open vote
    (Q-19). Replaces the time slots (deleting their votes), clears every
    answer, switches the session to a proposed vote and tells everyone.

    Two to five times: otherwise a 422 in the drawing's words.
    """
    try:
        return await session_service.reopen_session_for_voting(
            db, session, body.proposed_times
        )
    except session_service.VoteSizeError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.post("/sessions/{session_id}/complete", response_model=SessionResponse)
async def complete_session(
    session_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SessionResponse:
    """Mark a confirmed or in-progress session as completed (GM only)."""
    try:
        return await session_service.complete_session(db, session)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.post("/sessions/{session_id}/uncomplete", response_model=SessionResponse)
async def uncomplete_session(
    session_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SessionResponse:
    """Move a completed session back to confirmed (GM only) — undoes a mis-click.

    Audited, because it rewrites a state players and Discord have already seen.
    See ``session_service.uncomplete_session`` for what deliberately stays done.
    """
    try:
        await audit_service.log_event(
            db,
            event="session.uncompleted",
            description=(
                f"Session {session.title or 'Untitled'} ({session_id}) moved back "
                "to confirmed from completed"
            ),
            actor_id=current_user.id,
            campaign_id=session.campaign_id,
            target_type="session",
            target_id=str(session_id),
        )
        return await session_service.uncomplete_session(db, session)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))


@router.post("/sessions/{session_id}/uncancel", response_model=SessionResponse)
async def uncancel_session(
    session_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SessionResponse:
    """Reinstate a cancelled session (GM only).

    Returns to ``confirmed`` when the session still holds a confirmed time, and
    to ``proposed`` when it does not. Audited for the same reason as
    un-completing.
    """
    try:
        await audit_service.log_event(
            db,
            event="session.uncancelled",
            description=(
                f"Session {session.title or 'Untitled'} ({session_id}) reinstated "
                "from cancelled"
            ),
            actor_id=current_user.id,
            campaign_id=session.campaign_id,
            target_type="session",
            target_id=str(session_id),
        )
        return await session_service.uncancel_session(db, session)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))


class RemindUnansweredResponse(BaseModel):
    """How many people the reminder went to, how, and when (D302)."""

    reminded: int
    via: Literal["discord", "email", "app"]
    at: datetime


@router.post(
    "/sessions/{session_id}/remind-unanswered",
    response_model=RemindUnansweredResponse,
)
async def remind_unanswered(
    session_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> RemindUnansweredResponse:
    """Remind the people who have not answered "Are you in?" (GM only, D302).

    One post in the campaign's channel naming only them, or an email to each
    where the campaign has no Discord. Once per session per 12 hours, shared
    with the automatic nudge (D303); a second press inside that is a 409 that
    says when it can go again. Audited.
    """
    campaign = await campaign_service.get_live_campaign(db, session.campaign_id)
    actor_id = current_user.id
    campaign_id = session.campaign_id
    try:
        result = await rsvp_nudge_service.send_nudge(
            db, session, campaign, automatic=False
        )
    except rsvp_nudge_service.NudgeRefused as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)
    noun = "person" if result.reminded == 1 else "people"
    await audit_service.log_event(
        db,
        event="session.rsvp_nudged",
        description=(
            f"Reminded {result.reminded} {noun} who had not answered session "
            f"{session_id} ({result.via})"
        ),
        actor_id=actor_id,
        campaign_id=campaign_id,
        target_type="session",
        target_id=str(session_id),
    )
    return RemindUnansweredResponse(
        reminded=result.reminded, via=result.via, at=result.at
    )


@router.post(
    "/sessions/{session_id}/lore-proposals/generate",
    status_code=status.HTTP_202_ACCEPTED,
)
async def generate_lore_proposals(
    session_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Queue async lore proposal generation for a session (GM only).

    Returns 202 immediately; the frontend polls lore_generation_status on the
    session to know when proposals are ready.

    409 while a run is genuinely in flight — all three in-progress states, not
    just ``pending``. The guard used to name only ``pending``, so a call made
    during ``extracting`` or ``matching`` fell straight through and queued a
    *second* extraction over the same transcript: duplicate proposals and a
    doubled token bill. Nothing exploited it because the UI hid the button for
    every in-progress state, which is exactly the rule #416 asks us to relax —
    so the guard had to be closed before relaxing it, not after.

    Past ``LORE_GENERATION_STALE_AFTER`` with no sign of life, the run is taken
    as lost and superseded. That threshold is what makes a stuck run reachable
    again without waiting out the watchdog's hourly sweep (#398).
    """
    from datetime import datetime, timezone

    from app.models.session import LoreGenerationStatus
    from app.tasks.reminder_tasks import generate_lore_proposals as lore_task

    # A transcript in the bin is not there to analyse (#680).
    if not (session.summary or readable_transcript(session)):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This session doesn't have a summary or transcript to analyze yet.",
        )

    if session.lore_generation_status in LORE_GENERATION_IN_PROGRESS:
        progress = session.lore_generation_progress_at
        if progress is not None and progress.tzinfo is None:
            progress = progress.replace(tzinfo=timezone.utc)
        # A run predating this column reports no progress at all. Treat that as
        # "still running" rather than "stuck": refusing costs a GM one more
        # click, while guessing the other way silently pays for a second
        # extraction. The watchdog still frees it either way.
        fresh = (
            progress is None
            or datetime.now(timezone.utc) - progress < LORE_GENERATION_STALE_AFTER
        )
        if fresh:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Quest Board is already generating lore for this session.",
            )

    session.lore_generation_status = LoreGenerationStatus.pending
    session.lore_generation_error = None
    session.lore_generation_progress_at = datetime.now(timezone.utc)
    await db.commit()

    # #413 — the broker is deliberately configured to fail fast (2s timeouts,
    # no retry), so an unreachable broker is a routine event, not an edge case.
    # Left unhandled it commits `pending` and queues nothing: the session shows
    # "queued…" with no work behind it, and the guard above then treats that
    # ghost as a live run.
    #
    # The status is written before the enqueue on purpose. Reversing the order,
    # as the issue suggests, races the worker: the task does not require
    # `pending` on pickup, so a fast worker can set `extracting` before the
    # commit lands and have it overwritten. Marking `failed` on the way out is
    # the same repair without the race, and it is immediate rather than waiting
    # on the staleness threshold (#416) or the watchdog (#398).
    try:
        await enqueue(lore_task, str(session_id))
    except Exception as exc:
        session.lore_generation_status = LoreGenerationStatus.failed
        session.lore_generation_error = (
            "Could not queue lore generation — the task broker was unreachable. "
            "Nothing was lost; run it again."
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Quest Board couldn't start lore generation. Nothing was lost. Try again in a few minutes."
            ),
        ) from exc

    return {"detail": "Lore generation queued."}


@router.post(
    "/sessions/{session_id}/name-options/generate",
    response_model=NameGenerationResponse,
)
async def generate_name_options(
    session_id: uuid.UUID,
    data: NameGenerationRequest,
    session: Session = Depends(get_session_for_gm),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> NameGenerationResponse:
    """A set of names for this sheet's campaign (GM only, #1257).

    Thin wrapper over the ``names`` tool, which draws from the built-in
    generator: no model is called, so it works in a campaign with no AI. The set
    is a recorded ``names`` run, attributed to this session.
    """
    from pydantic import ValidationError

    from app.models.generation_result import GENERATION_STATUS_READY
    from app.services import generation_result_service, generation_service

    tool = generation_service.get_tool("names")
    try:
        params = tool.input_model(**data.model_dump()).model_dump()
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="; ".join(
                f"{'.'.join(str(i) for i in e.get('loc', ()))}: {e.get('msg', 'invalid')}"
                for e in exc.errors()
            ),
        )
    campaign = await generation_service.load_campaign(db, session.campaign_id)
    row = await generation_result_service.run_and_record(
        db,
        campaign=campaign,
        tool=tool,
        params=params,
        llm_cfg=None,
        session_id=session_id,
        created_by=current_user.id,
    )
    if row.status != GENERATION_STATUS_READY:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=row.error or "Name generation failed.",
        )

    return NameGenerationResponse(
        options=(row.output or {}).get("options", []), result_id=row.id
    )


@router.post("/sessions/{session_id}/canonical-names", response_model=SessionResponse)
async def select_canonical_name(
    session_id: uuid.UUID,
    data: CanonicalNameSelectRequest,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SessionResponse:
    """Persist a canonical name choice (GM only).

    It used to re-summarise the session as a side effect (#401): picking a name
    for a tavern replaced the whole summary with a fresh LLM generation,
    discarding whatever the GM had corrected by hand and reintroducing the very
    mistakes they had just fixed. Nothing in the UI suggested that naming
    something would rewrite the recap, and there was no snapshot to recover.

    That rewrite bought nothing. The picked name lands in
    ``session.canonical_names``, which every later generation already reads, so
    the name is applied going forward without touching prose a GM has approved.
    A GM who does want the new name folded into the existing summary can
    re-run the summary deliberately, where they can see what changed.
    """
    session_service.upsert_canonical_name(
        session,
        category=data.category,
        prompt=data.prompt,
        selected_name=data.selected_name,
        options=data.options,
    )

    # Auto-create a lore entry for the selected name.
    try:
        lore_type = LoreType(data.category.strip().lower())
    except ValueError:
        lore_type = LoreType.concept
    await lore_service.create_lore_entry(
        db,
        campaign_id=session.campaign_id,
        creator_id=session.created_by,
        entry_type=lore_type,
        title=data.selected_name,
        body=data.selected_description or "",
        linked_session_id=session.id,
    )

    await db.commit()
    refreshed = await session_service.get_session_with_slots(db, session.id)
    if refreshed is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that session. Check the link and try again.",
        )
    return await session_service.build_session_response(refreshed, is_gm=True)


# ── The old page's notes (before D97) ─────────────────────────────────────────
#
# The old session page speaks "private" and "public". Until lane 4's pages
# replace it, these two map them onto D97's audiences (``routers/
# session_notes.py`` is the new API):
#
#   a player's private → their "just me and the GM" note (``mine``)
#   a GM's private     → the GMs' note (``gm``) — a GM has no ``mine``
#   a GM's public      → the table note (``table``)
#   a player's public  → downgraded to private, as it always was


def _legacy_audience(visibility: str, *, gm: bool) -> str:
    if visibility == "public" and gm:
        return NOTE_TABLE
    return NOTE_GM if gm else NOTE_MINE


def _legacy_response(note: SessionNote) -> SessionNoteResponse:
    return SessionNoteResponse(
        id=note.id,
        session_id=note.session_id,
        user_id=note.user_id,
        content=note.content,
        visibility="public" if note.visibility == NOTE_TABLE else "private",
        created_at=note.created_at,
        updated_at=note.updated_at,
    )


def _is_party(row: FoundryEvent, me: uuid.UUID) -> bool:
    """Fails closed: a GM-only event is a non-GM's only when it is a whisper (a
    non-empty list of party members, never a blind or GM-only roll) naming this
    reader. The list was stamped when the event arrived; no current link is
    read, so a later relink or ownership change moves nothing (D368)."""
    parties = row.party_member_ids
    if row.audience != "gm" or not isinstance(parties, list) or not parties:
        return False
    return str(me) in {str(p) for p in parties}


@router.get("/sessions/{session_id}/play", response_model=list[PlayEventResponse])
async def get_session_play(
    session_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session_for_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[PlayEventResponse]:
    """What Foundry recorded while the session was played, in time order (#1382).

    Everyone in the campaign sees what Foundry showed everyone; GMs also see
    what it showed only them (D360). An event that names a creature the
    players can't see reads "a creature" to a player and the real name to a GM
    (D366). An empty list means no Foundry play was
    recorded. ``offset_s`` counts from the recording's t0, else the session's
    start, and is null when neither is set.
    """
    gm = await session_note_service.is_gm(db, session.campaign_id, current_user.id)
    query = select(FoundryEvent).where(FoundryEvent.session_id == session.id)
    if not gm:
        # What Foundry showed everyone, and the whispers whose stored parties
        # include this reader (D368). A whisper whose people were not known when
        # it arrived, and a blind roll, stay with the GMs.
        query = query.where(
            or_(
                FoundryEvent.audience == "public",
                FoundryEvent.party_member_ids.is_not(None),
            )
        )
    rows = (
        (await db.execute(query.order_by(FoundryEvent.at, FoundryEvent.source_id)))
        .scalars()
        .all()
    )
    if not gm:
        rows = [
            r for r in rows if r.audience == "public" or _is_party(r, current_user.id)
        ]
    out = []
    for row in rows:
        # A creature the players can't see is "a creature" to them (D366).
        if gm:
            summary, actor_name = row.summary, row.actor_name
            data = row.data if isinstance(row.data, dict) else {}
        else:
            summary, actor_name, data = foundry_play.public_view(row)
        out.append(
            PlayEventResponse(
                id=row.id,
                kind=row.kind,
                at=row.at,
                offset_s=foundry_play.timeline_offset(row.at, session),
                actor_name=actor_name,
                user_name=row.user_name,
                summary=summary,
                data=data,
                audience=row.audience,
            )
        )
    return out


@router.get("/sessions/{session_id}/my-notes", response_model=list[SessionNoteResponse])
async def get_my_notes(
    session_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session_for_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[SessionNoteResponse]:
    """The reader's notes as the old page knows them: private, and for a GM
    public. See the mapping above."""
    gm = await session_note_service.is_gm(db, session.campaign_id, current_user.id)
    audiences = [_legacy_audience("private", gm=gm)]
    if gm:
        audiences.append(NOTE_TABLE)
    notes = []
    for audience in audiences:
        note = await session_note_service.get_note(
            db, session.id, audience, current_user.id
        )
        if note is not None:
            notes.append(_legacy_response(note))
    return notes


@router.put("/sessions/{session_id}/my-note", response_model=SessionNoteResponse)
async def upsert_my_note(
    session_id: uuid.UUID,
    data: SessionNoteUpsert,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session_for_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SessionNoteResponse:
    """Replace one of the reader's notes, as the old page names them.

    A player's ``public`` is saved as private, as it always was. A save of
    the table's or the GMs' note is kept as a version, with who (D97).
    """
    gm = await session_note_service.is_gm(db, session.campaign_id, current_user.id)
    audience = _legacy_audience(data.visibility, gm=gm)

    # #403 — this is a full replacement, and the Discord `/note` command
    # appends to the same row. Without the check, a page loaded before the
    # session and saved after it erases everything typed from a phone in
    # between. `expected_updated_at` is absent on a first write (there is no
    # row yet) and on clients that never sent one — the old contract, kept.
    existing = await session_note_service.get_note(
        db, session.id, audience, current_user.id
    )
    require_unmodified_since(
        existing.updated_at if existing else None,
        data.expected_updated_at,
        what="note",
    )
    try:
        note = await session_note_service.save(
            db, session, audience, data.content, actor_id=current_user.id
        )
    except session_note_service.NoteConflict as exc:
        # Two first saves of one shared note at once: the other one won.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Someone changed this note after you opened it. Reload to see the current version before you save."
            ),
        ) from exc
    return _legacy_response(note)


# ── One star, one wish (#727, IS-213) ──────────────────────────────────────────
#
# The prompt lives on Home and is fetched from `GET /api/me/star-wish`; these
# three are what it does next. Note what is deliberately absent: there is no
# PATCH and no DELETE. A star and a wish are a first reaction on the day after,
# not a document — editing one a week later would make it something else — and
# a row cannot be withdrawn here because withdrawing it would put the prompt
# back, which is the one thing IS-216 forbids. The way a person removes what
# they wrote is to delete their account, which deletes these rows outright
# rather than anonymising them to the tombstone — see
# `account_deletion_service.delete_user_account`.


@router.post(
    "/sessions/{session_id}/feedback",
    status_code=status.HTTP_201_CREATED,
)
async def create_session_feedback(
    data: SessionFeedbackCreate,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session_for_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Answer this session's star-and-wish prompt. Members only, once each.

    `409` once the session is outside the 36-hour window ("That session is no
    longer asking.") and `409` on a second submission — including one after
    "Not this time", because that was an answer to the prompt too. `422` if
    both lines are empty: an empty submission is not a refusal, and there is a
    separate endpoint that is.
    """
    try:
        await session_feedback_service.record(db, session, current_user, data)
    except session_feedback_service.WindowClosed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="That session is no longer asking.",
        )
    except session_feedback_service.AlreadyAnswered:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You've already answered this one.",
        )
    return {"ok": True}


@router.post(
    "/sessions/{session_id}/feedback/dismiss",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def dismiss_session_feedback(
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session_for_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """Not this time — the row that stops the asking. Idempotent.

    Stored rather than forgotten on purpose: no row and a declined prompt would
    otherwise look identical, and the prompt would be back on the next page
    load. Deliberately not gated on the window either — saying no is never an
    error, even a second late.
    """
    await session_feedback_service.dismiss(db, session, current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/sessions/{session_id}/feedback",
    response_model=SessionFeedbackListResponse,
)
async def list_session_feedback(
    session_id: uuid.UUID,
    _: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SessionFeedbackListResponse:
    """What the table said about this session. GM of the campaign only.

    `signed_by` is a name **only** where the person signed, and null otherwise
    — "without names, unless you put yours in" is a promise the prompt makes,
    so it is kept here rather than left to the client. Dismissals are not
    listed: a refusal is feedback about the prompt, not about the session.
    """
    return await session_feedback_service.list_for_gm(db, session_id)


# ── Does this look right? (D96) ────────────────────────────────────────────────
#
# The table's accuracy check on a summary. It used to be 👍 / ⚠️ / ❌ reactions
# on a draft the bot posted to the campaign's channel the moment processing
# finished; since D96 nothing reaches Discord until the GM approves, so the
# question is asked here, under the summary, and the GM reads the tally
# (`transcript_feedback_counts` on the session) while reviewing it.
#
# Its own path rather than `/feedback`, which is the star-and-wish prompt's
# (#727): a `DELETE /feedback` there would read as withdrawing a star, which
# that prompt deliberately never allows. Same table and the same one row per
# (session, member) as the bot's reaction endpoints, which stay for drafts
# posted before D96 — so a reaction and an answer here overwrite each other.


def _require_open_accuracy_check(session: Session) -> None:
    """409 unless the session has a summary that nobody has approved yet.

    Before there is a summary there is nothing to rate; once the GM has
    approved it the question has been answered for the table, and a late
    answer would change a tally nobody is going to read again.
    """
    if not session.summary:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This session has no summary to rate yet.",
        )
    if session.content_approved_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The GM has already approved this summary.",
        )


@router.put(
    "/sessions/{session_id}/transcript-feedback",
    response_model=TranscriptFeedbackMine,
)
async def set_my_transcript_feedback(
    data: TranscriptFeedbackUpsert,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session_for_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> TranscriptFeedbackMine:
    """Answer "Does this look right?" for this session's summary. Any member.

    Replaces the caller's earlier answer, if any — one per member. `409` while
    there is no summary, and once the GM has approved it.
    """
    from datetime import datetime, timezone

    from sqlalchemy.dialects.postgresql import insert as pg_insert

    from app.models.transcript_feedback import TranscriptFeedback, TranscriptRating

    _require_open_accuracy_check(session)
    rating = TranscriptRating(data.rating)
    # One statement rather than read-then-write: a double click is two
    # requests, and the unique (session, user) constraint would turn the
    # loser of that race into a 500.
    await db.execute(
        pg_insert(TranscriptFeedback)
        .values(
            id=uuid.uuid4(),
            session_id=session.id,
            user_id=current_user.id,
            rating=rating,
        )
        .on_conflict_do_update(
            constraint="uq_transcript_feedback_session_user",
            set_={"rating": rating, "created_at": datetime.now(timezone.utc)},
        )
    )
    await db.commit()
    return TranscriptFeedbackMine(rating=rating.value)


@router.delete(
    "/sessions/{session_id}/transcript-feedback",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def clear_my_transcript_feedback(
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session_for_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """Take back the caller's answer. Idempotent while the question is open.

    `409` on the same terms as answering: once the summary is approved the
    tally is what the GM approved against, and it stays that way.
    """
    from app.models.transcript_feedback import TranscriptFeedback

    _require_open_accuracy_check(session)
    await db.execute(
        delete(TranscriptFeedback).where(
            TranscriptFeedback.session_id == session.id,
            TranscriptFeedback.user_id == current_user.id,
        )
    )
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ── Attendance ─────────────────────────────────────────────────────────────────


@router.get(
    "/sessions/{session_id}/attendance",
    response_model=list[AttendanceEntry],
)
async def get_attendance(
    session_id: uuid.UUID,
    session: Session = Depends(get_session_for_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[AttendanceEntry]:
    """Return attendance status for all campaign members (any member can view)."""
    return await attendance_service.get_session_attendance(
        db, session_id, session.campaign_id
    )


@router.put(
    "/sessions/{session_id}/attendance/{user_id}",
    response_model=AttendanceEntry,
)
async def set_attendance(
    session_id: uuid.UUID,
    user_id: uuid.UUID,
    data: AttendanceUpsert,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> AttendanceEntry:
    """Mark a member as attended or not attended (GM only).

    In v2.0 the Discord recording bot will call this same endpoint to
    auto-set attendance when it detects users joining a voice channel.
    """
    from app.models.campaign import CampaignMember
    from sqlalchemy import select

    # Verify the target user is a campaign member
    member = await db.scalar(
        select(CampaignMember).where(
            CampaignMember.campaign_id == session.campaign_id,
            CampaignMember.user_id == user_id,
        )
    )
    if not member:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="That person isn't a member of this campaign.",
        )

    record = await attendance_service.upsert_attendance(
        db, session_id, user_id, data.attended
    )

    # Fetch display name for response
    from app.models.user import User as UserModel
    from sqlalchemy import select as sel

    u = await db.scalar(sel(UserModel).where(UserModel.id == user_id))
    return AttendanceEntry(
        user_id=user_id,
        display_name=u.effective_display_name if u else str(user_id),
        attended=record.attended,
    )


# ── RSVP (#370) ────────────────────────────────────────────────────────────────
#
# The GM's ``/attendance`` endpoints above stay exactly as they are: they are
# the retrospective record ("who turned up"), gated to the GM, and used on
# completed sessions. These two are the prospective one ("who is coming"), open
# to every member for themselves, and they write the same row — the same row a
# ✅/❌ reaction on the Discord session_confirmed embed writes.
#
# Nothing is published to Discord when a web RSVP changes: the bot path
# (`PUT /api/bot/sessions/{id}/attendance/{discord_id}`) publishes no event
# either, so there is no existing notification to mirror and inventing one is
# out of scope for #370.


def _rsvp_is_open(session: Session) -> bool:
    """Whether a session is at a point where RSVPing means anything.

    A confirmed session has a time to answer about. A tentative one is the
    other case the GM is explicitly asking the party about — it stays
    ``proposed`` until somebody says whether the evening is happening, so
    "would you come?" is the question it exists to ask.

    Vote-mode proposed sessions are excluded: the time-slot vote *is* their
    RSVP, and offering both would ask the same person the same question twice
    with two different answers stored.
    """
    if session.status == SessionStatus.confirmed:
        return True
    return (
        session.scheduling_mode == SchedulingMode.tentative
        and session.status == SessionStatus.proposed
    )


@router.get(
    "/sessions/{session_id}/rsvps",
    response_model=list[RsvpEntry],
)
async def get_rsvps(
    session_id: uuid.UUID,
    session: Session = Depends(get_session_for_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[RsvpEntry]:
    """Return the RSVP roster for every campaign member (any member can view).

    Readable whatever the session's status — who said they were coming stays
    worth reading afterwards — while :func:`_rsvp_is_open` gates only writes.
    """
    return await attendance_service.get_session_rsvps(
        db, session_id, session.campaign_id
    )


@router.put(
    "/sessions/{session_id}/rsvp",
    response_model=RsvpEntry,
)
@limiter.limit("60/minute")
async def set_my_rsvp(
    request: Request,
    session_id: uuid.UUID,
    data: RsvpUpsert,
    session: Session = Depends(get_session_for_member),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> RsvpEntry:
    """Set the signed-in member's own RSVP for this session.

    Members only, and only for themselves — there is no ``{user_id}`` in the
    path, so no member can answer on another's behalf.
    """
    if not _rsvp_is_open(session):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="RSVPs are open only on confirmed or tentative sessions.",
        )

    record = await attendance_service.upsert_rsvp(
        db, session_id, current_user.id, RsvpStatus(data.status)
    )
    return RsvpEntry(
        user_id=current_user.id,
        display_name=current_user.effective_display_name,
        status=record.rsvp_status.value if record.rsvp_status else None,
        responded_at=record.rsvp_at,
    )


# ── Attendance proposals (auto-fill review, #114) ──────────────────────────────


@router.get(
    "/sessions/{session_id}/attendance-proposals",
    response_model=AttendanceProposalsResponse,
)
async def get_attendance_proposals(
    session_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> AttendanceProposalsResponse:
    """Return the current auto-generated attendance proposals (GM only).

    ``proposals`` are draft attendance rows the pipeline inferred from the
    recording; ``unmatched_speakers`` are captured speaker display names whose
    Discord account resolved to no verified member (surfaced for manual action,
    never auto-applied). Empty lists when nothing was proposed.
    """
    from app.models.attendance_proposal import AttendanceProposal

    rows = await db.execute(
        select(AttendanceProposal).where(AttendanceProposal.session_id == session_id)
    )
    proposals = list(rows.scalars().all())

    name_map: dict[uuid.UUID, str] = {}
    if proposals:
        user_ids = [p.user_id for p in proposals]
        users_rows = await db.execute(select(User).where(User.id.in_(user_ids)))
        name_map = {u.id: u.effective_display_name for u in users_rows.scalars().all()}

    entries = [
        AttendanceProposalEntry(
            user_id=p.user_id,
            display_name=name_map.get(p.user_id, str(p.user_id)),
            source=p.source.value,
        )
        for p in proposals
    ]
    return AttendanceProposalsResponse(
        proposals=entries,
        unmatched_speakers=session.attendance_unmatched_speakers or [],
    )


@router.post(
    "/sessions/{session_id}/attendance-proposals/apply",
    response_model=ApplyAttendanceProposalsResponse,
)
async def apply_attendance_proposals(
    session_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> ApplyAttendanceProposalsResponse:
    """Apply all current proposals as attendance rows (GM only).

    Only inserts attendance for members with NO existing SessionAttendance row —
    a manually-set row always wins (THE INVARIANT), enforced by
    ``bulk_insert_attendance_absent``. After applying, the session's proposals
    are deleted because they have been actioned; the ``unmatched_speakers`` list
    is left intact for separate manual handling.
    """
    from app.models.attendance_proposal import AttendanceProposal

    rows = await db.execute(
        select(AttendanceProposal.user_id).where(
            AttendanceProposal.session_id == session_id
        )
    )
    user_ids = list(rows.scalars().all())

    applied, skipped = await attendance_service.bulk_insert_attendance_absent(
        db, session_id, user_ids, attended=True
    )

    # Proposals have been actioned — remove them so a re-open of the review UI
    # shows a clean slate.
    await db.execute(
        delete(AttendanceProposal).where(AttendanceProposal.session_id == session_id)
    )
    await db.commit()
    return ApplyAttendanceProposalsResponse(applied=applied, skipped_existing=skipped)


@router.delete(
    "/sessions/{session_id}/attendance-proposals",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def dismiss_attendance_proposals(
    session_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """Discard all proposals and the unmatched-speaker banner (GM only)."""
    from app.models.attendance_proposal import AttendanceProposal

    await db.execute(
        delete(AttendanceProposal).where(AttendanceProposal.session_id == session_id)
    )
    session.attendance_unmatched_speakers = None
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ── Content approval — GM actions ─────────────────────────────────────────────


@router.post("/sessions/{session_id}/approve", status_code=status.HTTP_200_OK)
async def approve_session_content(
    session_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """GM signs off on the session's transcript/summary content.

    This is a publication event, independent of where the audio file
    physically is (see ``Session.content_approved_at`` /
    ``AudioProcessingStatus``): it publishes the session's highlights to
    players and posts the approved summary to Discord — the first time the
    summary goes there at all (D96). It closes the table's accuracy check,
    too: ``PUT /sessions/{id}/transcript-feedback`` answers 409 from here
    on. It does NOT fire the
    summary-availability fan-out (journal/title/storyline/etc.) — those already
    ran when the summary was first generated or last edited; see
    ``app.services.summary_events``.

    It DOES start wiki-suggestion generation (#610), on the theory that
    approval is the moment a GM has decided the summary is trustworthy enough
    to act on — waiting for them to separately notice the "Suggest wiki
    updates" button just delays the same extraction. Only when nothing has
    run for this session yet (``lore_generation_status is None``): an
    approve → withdraw → re-approve cycle with no content change in between
    must not pay for a second extraction over the same transcript, and a
    non-null status already means either a run is in flight or one has
    already produced (or failed to produce) suggestions a fresh queue would
    stomp on. Mirrors what the manual
    ``POST /sessions/{id}/lore-proposals/generate`` endpoint does before
    queueing, except a broker failure here is logged rather than raised —
    approval must succeed even if wiki suggestions can't be queued.

    It ALSO fires the recap email (D162, O15, lane 10 PR 3, #736), once. It
    used to go out the moment a summary was first written
    (``summary_events.on_session_summary_available``), before anyone had
    looked at it — earlier, since D96, than the summary reaches Discord at
    all. It now fires here instead, guarded the same way lore generation is:
    a session whose ``post_session_tasks`` already holds a ``recap_email``
    entry — from this flow, or from an older build's on-first-transcription
    one — is never re-queued, so an approve → withdraw → re-approve cycle
    does not re-mail the whole party.
    """
    from datetime import datetime, timezone
    from app.models.session import AudioProcessingStatus

    if not session.summary:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Session has no summary to approve.",
        )
    if session.content_approved_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A GM already approved this session.",
        )

    session.content_approved_at = datetime.now(timezone.utc)
    session.content_approved_by_id = current_user.id
    # Voting for the line of the night opens on approval (#1191): a fresh
    # window each time, so a re-approval after a withdrawal is open again.
    session.line_vote_closed_at = None

    # Approval gate for session highlights (#116): approving the content
    # publishes the session's extracted quotes/moments to players in a
    # single UPDATE.
    from sqlalchemy import update as _update
    from app.models.session_highlight import SessionHighlight

    await db.execute(
        _update(SessionHighlight)
        .where(SessionHighlight.session_id == session_id)
        .values(approved=True)
    )

    # Audio-retention side effect (#834, A1): only bin the audio here under
    # the mode that actually means "bin on approval" — trash_after_approval.
    # Under retain_days / retain_indefinitely, approval must change nothing:
    # "Keep for N days" keeps it N days from transcription whether or not
    # anyone approves, and "Keep it" keeps it until somebody removes it. Before
    # #834 this ran under *every* mode whenever the status was still 'ready',
    # which made "Keep it" mean "until approved" — exactly the bug #834 fixes.
    # Still conditional on 'ready': a failed run reprocessed and re-approved,
    # or a recording the nightly sweep already trashed, must not be re-stamped
    # — re-stamping audio_trashed_at here would silently extend the grace.
    from app.services.settings_service import (
        AUDIO_RETENTION_TRASH_AFTER_APPROVAL,
        get_effective_retention,
    )

    approval_campaign = await db.get(Campaign, session.campaign_id)
    effective_policy = await get_effective_retention(db, approval_campaign)
    if (
        session.audio_processing_status == AudioProcessingStatus.ready
        and effective_policy["audio_mode"] == AUDIO_RETENTION_TRASH_AFTER_APPROVAL
    ):
        session.audio_processing_status = AudioProcessingStatus.trashed
        session.audio_trashed_at = datetime.now(timezone.utc)
        session.audio_trashed_by_id = current_user.id

    # Snapshot fields needed for the bot notify before commit clears lazy state.
    summary_msg_id = session.summary_discord_message_id
    session_summary = session.summary
    campaign_id = session.campaign_id
    # "The summary · Session 14", "Approved by Dana." (lane 10, EX-035).
    from app.services.bot_post_facts import display_name, session_facts

    post_facts = session_facts(session, approval_campaign)
    approver = display_name(current_user)
    if approver:
        post_facts["approved_by"] = approver
    # "In the story: 3–5 Mirtul, 1492 DR" (#126, Q186 a). Additive: left out
    # when the session has no dates, and an older bot ignores the key. The
    # text is the GM's own calendar's names; the bot treats it as such.
    story = await world_calendar_service.range_label(db, session)
    if story:
        post_facts["world_range"] = story

    await db.commit()

    # Wiki-suggestion generation (#610): approving is the moment a GM has
    # decided the summary is trustworthy, so it is also the moment to start
    # lore extraction — see this endpoint's docstring for why this only
    # fires when nothing has run for this session yet.
    if session.lore_generation_status is None and (
        session.summary or readable_transcript(session)
    ):
        from app.models.session import LoreGenerationStatus
        from app.tasks.reminder_tasks import generate_lore_proposals as lore_task

        session.lore_generation_status = LoreGenerationStatus.pending
        session.lore_generation_error = None
        session.lore_generation_progress_at = datetime.now(timezone.utc)
        await db.commit()

        try:
            await enqueue(lore_task, str(session_id))
        except Exception as exc:
            # Unlike the manual endpoint below, a broker hiccup here must not
            # fail the approval — approving is the action the GM actually
            # asked for; wiki suggestions are a bonus that the "Suggest wiki
            # updates" button can retry, which is why lore_generation_status
            # is reset to failed here rather than left claiming a run that
            # will never start.
            session.lore_generation_status = LoreGenerationStatus.failed
            session.lore_generation_error = (
                "Could not queue lore generation — the task broker was "
                'unreachable. Use "Suggest wiki updates" on this page to '
                "try again."
            )
            await db.commit()
            import logging

            logging.getLogger(__name__).warning(
                "Failed to queue lore generation on approval (session=%s): %s",
                session_id,
                exc,
            )

    # The recap email (D162, O15, lane 10 PR 3, #736) — see this endpoint's
    # docstring. Guarded the same shape as lore generation just above: a
    # session that already has a ``recap_email`` record, whatever it says,
    # is never re-queued.
    if not (session.post_session_tasks or {}).get(pst.RECAP_EMAIL):
        from app.tasks.reminder_tasks import send_recap_email

        await pst.mark(db, session_id, pst.RECAP_EMAIL, pst.QUEUED)
        try:
            await enqueue(send_recap_email, str(session_id))
        except Exception as exc:
            # A broker hiccup here must not fail the approval either — same
            # reasoning as lore generation above, and the same shape: recorded
            # as failed rather than left claiming a send that will never run.
            await pst.mark(
                db,
                session_id,
                pst.RECAP_EMAIL,
                pst.FAILED,
                "Could not be queued — the task broker was unreachable.",
            )
            import logging

            logging.getLogger(__name__).warning(
                "Failed to queue the recap email on approval (session=%s): %s",
                session_id,
                exc,
            )

    # Ask the bot to post the approved summary to the campaign's channel.
    # Since D96 this is the first and only time a summary reaches Discord:
    # process_audio posts nothing. A session processed before D96 may still
    # have a draft in the channel, and its stored message id travels with the
    # event, so the bot deletes that draft before posting — exactly as it
    # always has. Without an id the bot just posts: its handler already skips
    # the delete when `summary_discord_message_id` is null
    # (`_handle_summary_approved`, `if old_message_id:`), which is why this
    # event needed no bot change.
    from app.services.bot_pubsub import publish_bot_event_async, session_url_extra

    campaign = await db.get(Campaign, campaign_id)
    if campaign and campaign.guild_id and campaign.notification_channel_id:
        # Additive: when highlights_in_discord is on, include the top approved
        # quote so the bot can add a "Quote of the session" field. Absent/null
        # otherwise, so the embed is unchanged for campaigns with the flag off.
        top_quote = None
        if campaign.highlights_in_discord:
            from app.models.session_highlight import HighlightKind, SessionHighlight

            # The line of the night, when the GM has chosen a quote (#1191):
            # a re-approval of a session whose line was picked. Additive: the
            # bot labels the field "Line of the night" when ``is_best`` is set.
            quote_row = None
            is_best = False
            if session.best_highlight_id is not None:
                quote_row = await db.scalar(
                    select(SessionHighlight).where(
                        SessionHighlight.id == session.best_highlight_id,
                        SessionHighlight.kind == HighlightKind.quote,
                    )
                )
                is_best = quote_row is not None
            if quote_row is None:
                quote_row = await db.scalar(
                    select(SessionHighlight)
                    .where(
                        SessionHighlight.session_id == session_id,
                        SessionHighlight.kind == HighlightKind.quote,
                        SessionHighlight.approved.is_(True),
                    )
                    .order_by(SessionHighlight.created_at, SessionHighlight.id)
                    .limit(1)
                )
            if quote_row is not None:
                top_quote = {"speaker": quote_row.speaker, "text": quote_row.text}
                if is_best:
                    top_quote["is_best"] = True
        try:
            await publish_bot_event_async(
                {
                    "event_type": "session_summary_approved",
                    "session_id": str(session_id),
                    "guild_id": campaign.guild_id,
                    "channel_id": campaign.notification_channel_id,
                    "extra": {
                        # Additive (lane 10): number and approved_by.
                        **post_facts,
                        "campaign_name": campaign.name,
                        "summary": wiki_links.plain_text(session_summary),
                        "summary_discord_message_id": summary_msg_id,
                        "top_quote": top_quote,
                        **session_url_extra(session_id),
                    },
                },
            )
        except Exception as exc:
            import logging

            logging.getLogger(__name__).warning(
                "Failed to notify bot of session_summary_approved (session=%s): %s",
                session_id,
                exc,
            )

    return {"detail": "Session content approved."}


@router.post("/sessions/{session_id}/unapprove", status_code=status.HTTP_200_OK)
async def unapprove_session_content(
    session_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Withdraw a content approval so the summary can be corrected (#416).

    Approval was one-way, and approving is what reposts the summary to Discord.
    A GM who approved and then spotted an error in the summary had no way to
    get the corrected text into the channel — editing it changed the app and
    nothing else, permanently. Withdrawing and approving again is that path.

    Symmetric with approval in the two things approval publishes: the sign-off
    stamp and the highlights shown to players. It deliberately does **not**
    touch the audio's retention state. Approval may have moved the file to
    trash, and the grace window runs from that moment by design (#427); pulling
    it back out here would let an approve/unapprove cycle extend a bounded
    retention window indefinitely, which is the behaviour that window exists to
    prevent. The audio is recoverable from trash on its own terms.

    Nothing already delivered to Discord is recalled — approving again reposts,
    which is what the GM wants and all that is actually possible.
    """
    if session.content_approved_at is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A GM hasn't approved this session yet.",
        )

    from sqlalchemy import update as _update
    from app.models.session_highlight import SessionHighlight

    session.content_approved_at = None
    session.content_approved_by_id = None
    # A vote that was decided is undone with the approval (#1191): the table
    # votes again when the summary is approved again. Votes already cast stay.
    # A line the GM picked in GM mode stays where it is.
    from app.models.campaign import Campaign as _Campaign

    _campaign = await db.get(_Campaign, session.campaign_id)
    if _campaign is not None and _campaign.line_of_the_night_mode == "vote":
        session.best_highlight_id = None
    session.line_vote_closed_at = None

    # Highlights go back to being GM-only drafts, mirroring the approve path.
    await db.execute(
        _update(SessionHighlight)
        .where(SessionHighlight.session_id == session_id)
        .values(approved=False)
    )

    await audit_service.log_event(
        db,
        event="session.content_unapproved",
        description=(
            f"Content approval withdrawn for session "
            f"{session.title or 'Untitled'} ({session_id})"
        ),
        actor_id=current_user.id,
        campaign_id=session.campaign_id,
        target_type="session",
        target_id=str(session_id),
    )
    await db.commit()
    return {"detail": "Session content approval withdrawn."}


@router.post("/sessions/{session_id}/audio/approve", status_code=status.HTTP_200_OK)
async def approve_audio(
    session_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Deprecated: use POST /sessions/{id}/approve instead.

    Kept as a thin shim so existing clients/bookmarks keep working. Approving
    content is no longer gated on audio state — the old
    ``audio_processing_status != ready`` 409 guard was the bug that made
    approval unreachable on a default (trash-after-processing) install.
    """
    return await approve_session_content(
        session_id, session=session, current_user=current_user, db=db
    )


@router.post(
    "/sessions/{session_id}/transcript/restore", status_code=status.HTTP_200_OK
)
async def restore_transcript(
    session_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Take a session's transcript back out of the bin (GM only, #680).

    The retention sweep puts an expired transcript in the bin instead of
    destroying it, and destroys it only once the bin's grace has passed. Until
    then this brings it back exactly as it was — the words never left the row
    or ``transcript_segments``, so there is nothing to rebuild: the text, the
    structured lines, search and the citations into it all work again at once.

    The campaign's GMs, not an administrator as for trashed audio: the window
    that binned it is the campaign's own setting, which a GM sets, so the GM
    who shortened it can also take a transcript back.

    **A restore does not change the window.** If the campaign still keeps
    transcripts for less time than this one is old, the next nightly sweep
    puts it back in the bin with a fresh grace — the same as restoring trashed
    audio under a day window. ``returns_to_bin`` says whether that is so, so
    the page can say it; lengthening the window is what keeps a transcript.

    409 when the transcript is not in the bin.
    """
    if not transcript_in_bin(session):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This session's transcript isn't in the trash.",
        )

    session.transcript_trashed_at = None
    # Re-warn if it goes back to the bin, as restored audio is (#402).
    session.transcript_deletion_warned_at = None

    policy = await settings_service.get_effective_retention(
        db, await db.get(Campaign, session.campaign_id)
    )
    returns_to_bin = transcript_window_catches(
        session, policy, datetime.now(timezone.utc)
    )

    await audit_service.log_event(
        db,
        event="session.transcript_restored",
        description="Transcript restored from the bin",
        actor_id=current_user.id,
        campaign_id=session.campaign_id,
        target_type="session",
        target_id=str(session_id),
    )
    await db.commit()
    return {
        "detail": "The transcript was restored.",
        "returns_to_bin": returns_to_bin,
    }


# ── Session highlights / quote board (#116) ───────────────────────────────────


async def _visible_best_id(db: AsyncSession, session: Session) -> uuid.UUID | None:
    """The session's line of the night as members may see it (#1191).

    None while a vote is yet to close (nobody sees a winner early, the GM
    included) and for a summary not approved yet. Reads the one stored column,
    or works a closed vote's winner out without writing (a GET never writes).
    """
    from app.services import line_of_the_night as lotn

    campaign = await db.get(Campaign, session.campaign_id)
    if campaign is None or lotn.hidden_while_voting(campaign, session):
        return None
    return await lotn.effective_best_id(db, campaign, session)


@router.get(
    "/sessions/{session_id}/highlights",
    response_model=list[HighlightResponse],
)
async def list_session_highlights(
    session_id: uuid.UUID,
    session: Session = Depends(get_session_for_member),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[HighlightResponse]:
    """List a session's highlights.

    Visibility gate: the GM sees every row (including unapproved drafts); any
    other campaign member sees only ``approved=True`` rows.
    """
    from app.models.session_highlight import SessionHighlight

    role = await db.scalar(
        select(CampaignMember.role).where(
            CampaignMember.campaign_id == session.campaign_id,
            CampaignMember.user_id == current_user.id,
        )
    )
    is_gm = role == MemberRole.gm

    query = select(SessionHighlight).where(SessionHighlight.session_id == session_id)
    if not is_gm:
        query = query.where(SessionHighlight.approved.is_(True))
    query = query.order_by(
        SessionHighlight.kind, SessionHighlight.created_at, SessionHighlight.id
    )
    rows = await db.scalars(query)
    best_id = await _visible_best_id(db, session)
    out = []
    for r in rows:
        item = HighlightResponse.model_validate(r)
        item.is_best = best_id is not None and r.id == best_id
        out.append(item)
    return out


@router.post(
    "/sessions/{session_id}/highlights",
    response_model=HighlightResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_session_highlight(
    session_id: uuid.UUID,
    data: HighlightCreate,
    session: Session = Depends(get_session_for_gm),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> HighlightResponse:
    """GM manually adds a highlight to a session."""
    from app.models.session_highlight import SessionHighlight

    highlight = SessionHighlight(
        session_id=session.id,
        campaign_id=session.campaign_id,
        kind=data.kind,
        speaker=data.speaker,
        text=data.text,
        timestamp_ref=data.timestamp_ref,
        approved=False,
        edited_by_id=current_user.id,
    )
    db.add(highlight)
    await db.commit()
    await db.refresh(highlight)
    return HighlightResponse.model_validate(highlight)


@router.patch(
    "/sessions/{session_id}/highlights/{highlight_id}",
    response_model=HighlightResponse,
)
async def update_session_highlight(
    session_id: uuid.UUID,
    highlight_id: uuid.UUID,
    data: HighlightUpdate,
    session: Session = Depends(get_session_for_gm),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> HighlightResponse:
    """GM edits an existing highlight's text/speaker/kind/timestamp_ref."""
    from app.models.session_highlight import SessionHighlight

    highlight = await db.scalar(
        select(SessionHighlight).where(
            SessionHighlight.id == highlight_id,
            SessionHighlight.session_id == session_id,
        )
    )
    if highlight is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that highlight. Check the link and try again.",
        )
    if data.kind is not None:
        highlight.kind = data.kind
    if data.speaker is not None:
        highlight.speaker = data.speaker
    if data.text is not None:
        highlight.text = data.text
    if data.timestamp_ref is not None:
        highlight.timestamp_ref = data.timestamp_ref
    highlight.edited_by_id = current_user.id
    await db.commit()
    await db.refresh(highlight)
    return HighlightResponse.model_validate(highlight)


@router.delete(
    "/sessions/{session_id}/highlights/{highlight_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_session_highlight(
    session_id: uuid.UUID,
    highlight_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """GM deletes a highlight."""
    from app.models.session_highlight import SessionHighlight

    highlight = await db.scalar(
        select(SessionHighlight).where(
            SessionHighlight.id == highlight_id,
            SessionHighlight.session_id == session_id,
        )
    )
    if highlight is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that highlight. Check the link and try again.",
        )
    await db.delete(highlight)
    await db.commit()


# ── The line of the night (#1191) ─────────────────────────────────────────────


async def _is_gm_of(db: AsyncSession, session: Session, user: User) -> bool:
    role = await db.scalar(
        select(CampaignMember.role).where(
            CampaignMember.campaign_id == session.campaign_id,
            CampaignMember.user_id == user.id,
        )
    )
    return role == MemberRole.gm


async def _approved_highlight_or_error(
    db: AsyncSession,
    session_id: uuid.UUID,
    highlight_id: uuid.UUID,
    *,
    allow_draft: bool = False,
):
    """The session's highlight *highlight_id*, approved unless *allow_draft*.

    A GM who picks the line of the night themselves may pick a draft before
    approving (#1530), so the Discord post that approval sends carries it.
    """
    from app.models.session_highlight import SessionHighlight

    highlight = await db.scalar(
        select(SessionHighlight).where(
            SessionHighlight.id == highlight_id,
            SessionHighlight.session_id == session_id,
        )
    )
    if highlight is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that highlight. Check the link and try again.",
        )
    if not highlight.approved and not allow_draft:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only an approved highlight can be the line of the night.",
        )
    return highlight


@router.get(
    "/sessions/{session_id}/line-of-the-night",
    response_model=LineOfTheNightResponse,
)
async def get_line_of_the_night(
    session_id: uuid.UUID,
    session: Session = Depends(get_session_for_member),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> LineOfTheNightResponse:
    """What the caller may know about the session's line of the night.

    Counts are null until voting closes, for everyone. A winner is shown only
    once the vote is closed; a tie or no votes leaves nothing chosen and
    ``needs_gm_pick`` true for the GM. Never writes: a closed vote's winner is
    worked out here and stored by the sweep.
    """
    from app.models.session_highlight import LineOfTheNightVote
    from app.services import line_of_the_night as lotn

    campaign = await db.get(Campaign, session.campaign_id)
    is_gm = await _is_gm_of(db, session, current_user)
    state = lotn.state_of(campaign, session)
    closed = state == lotn.STATE_CLOSED
    hidden = state in (lotn.STATE_WAITING, lotn.STATE_OPEN)

    best_id = None if hidden else await lotn.effective_best_id(db, campaign, session)
    # A GM's pick before approval is a draft like the highlight it names
    # (#1530): players learn it when the summary is approved, not before.
    if best_id is not None and not is_gm and session.content_approved_at is None:
        best_id = None
    counts = await lotn.tally(db, session_id) if closed else None
    my_vote = await db.scalar(
        select(LineOfTheNightVote.highlight_id).where(
            LineOfTheNightVote.session_id == session_id,
            LineOfTheNightVote.voter_id == current_user.id,
        )
    )
    can_pick = is_gm and state in (lotn.STATE_GM, lotn.STATE_CLOSED)
    return LineOfTheNightResponse(
        mode=campaign.line_of_the_night_mode,
        state=state,
        closes_at=lotn.closes_at(session) if state != lotn.STATE_GM else None,
        closed_at=session.line_vote_closed_at,
        best_highlight_id=best_id,
        my_vote_highlight_id=my_vote if state == lotn.STATE_OPEN else None,
        can_vote=state == lotn.STATE_OPEN,
        can_pick=can_pick,
        needs_gm_pick=bool(is_gm and closed and best_id is None),
        vote_counts=counts,
        total_votes=sum(counts.values()) if counts is not None else None,
    )


@router.put(
    "/sessions/{session_id}/line-of-the-night",
    response_model=LineOfTheNightResponse,
)
async def set_line_of_the_night(
    session_id: uuid.UUID,
    data: LineOfTheNightPick,
    session: Session = Depends(get_session_for_gm),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> LineOfTheNightResponse:
    """GM marks one approved highlight as the line of the night, or clears it.

    Choosing another moves it. In a campaign where the table votes, the GM
    picks only once voting has closed (a tie or no votes falls to the GM).
    """
    from app.services import line_of_the_night as lotn

    campaign = await db.get(Campaign, session.campaign_id)
    state = lotn.state_of(campaign, session)
    if state in (lotn.STATE_WAITING, lotn.STATE_OPEN):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The table is voting for the line of the night.",
        )
    if data.highlight_id is None:
        session.best_highlight_id = None
    else:
        # In a campaign where the GM picks, a draft may be picked before the
        # summary is approved (#1530): approval publishes it with the rest, and
        # the Discord post it sends names it as the line of the night. A vote's
        # winner is only ever chosen from what the table could see.
        await _approved_highlight_or_error(
            db, session_id, data.highlight_id, allow_draft=state == lotn.STATE_GM
        )
        session.best_highlight_id = data.highlight_id
    await db.commit()
    await db.refresh(session)
    return await get_line_of_the_night(
        session_id, session=session, current_user=current_user, db=db
    )


@router.put(
    "/sessions/{session_id}/line-of-the-night/vote",
    response_model=LineOfTheNightResponse,
)
async def vote_line_of_the_night(
    session_id: uuid.UUID,
    data: LineOfTheNightVoteRequest,
    session: Session = Depends(get_session_for_member),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> LineOfTheNightResponse:
    """Cast or change the caller's vote. Every member votes, GMs included."""
    from sqlalchemy.dialects.postgresql import insert as pg_insert

    from app.models.session_highlight import LineOfTheNightVote
    from app.services import line_of_the_night as lotn

    campaign = await db.get(Campaign, session.campaign_id)
    if lotn.state_of(campaign, session) != lotn.STATE_OPEN:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Voting for the line of the night isn't open.",
        )
    await _approved_highlight_or_error(db, session_id, data.highlight_id)
    stmt = pg_insert(LineOfTheNightVote).values(
        id=uuid.uuid4(),
        session_id=session_id,
        highlight_id=data.highlight_id,
        voter_id=current_user.id,
    )
    await db.execute(
        stmt.on_conflict_do_update(
            constraint="uq_line_of_the_night_votes_session_voter",
            set_={
                "highlight_id": data.highlight_id,
                "updated_at": datetime.now(timezone.utc),
            },
        )
    )
    await db.commit()
    return await get_line_of_the_night(
        session_id, session=session, current_user=current_user, db=db
    )


@router.delete(
    "/sessions/{session_id}/line-of-the-night/vote",
    response_model=LineOfTheNightResponse,
)
async def withdraw_line_of_the_night_vote(
    session_id: uuid.UUID,
    session: Session = Depends(get_session_for_member),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> LineOfTheNightResponse:
    """Take the caller's vote back while voting is open."""
    from app.models.session_highlight import LineOfTheNightVote
    from app.services import line_of_the_night as lotn

    campaign = await db.get(Campaign, session.campaign_id)
    if lotn.state_of(campaign, session) != lotn.STATE_OPEN:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Voting for the line of the night isn't open.",
        )
    await db.execute(
        delete(LineOfTheNightVote).where(
            LineOfTheNightVote.session_id == session_id,
            LineOfTheNightVote.voter_id == current_user.id,
        )
    )
    await db.commit()
    return await get_line_of_the_night(
        session_id, session=session, current_user=current_user, db=db
    )


@router.post(
    "/sessions/{session_id}/line-of-the-night/close",
    response_model=LineOfTheNightResponse,
)
async def close_line_of_the_night_vote(
    session_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> LineOfTheNightResponse:
    """GM closes voting early. The winner is stored; a tie or no votes is the GM's call."""
    from app.services import line_of_the_night as lotn

    campaign = await db.get(Campaign, session.campaign_id)
    if lotn.state_of(campaign, session) != lotn.STATE_OPEN:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Voting for the line of the night isn't open.",
        )
    await lotn.finalise(db, session, closed_at=datetime.now(timezone.utc))
    await db.commit()
    await db.refresh(session)
    return await get_line_of_the_night(
        session_id, session=session, current_user=current_user, db=db
    )


@router.post("/sessions/{session_id}/audio/retry", status_code=status.HTTP_202_ACCEPTED)
async def retry_audio(
    session_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Re-queue the audio processing task for a failed session (GM or admin).

    Requires audio_processing_status = 'failed' and audio_file_path to be set.
    """
    from app.models.session import AudioProcessingStatus

    if session.audio_processing_status != AudioProcessingStatus.failed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Quest Board retries only audio that failed to process. This session's audio is {session.audio_processing_status}."
            ),
        )
    if not session.audio_file_path:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Quest Board has no audio file for this session, so it can't retry.",
        )
    from app.services.audio_path_service import validate_audio_path

    try:
        audio_path = validate_audio_path(
            session.audio_file_path,
            require_exists=True,
            require_directory=True,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"This session's stored audio path isn't valid, so Quest Board can't retry. Details: {exc}",
        )

    from datetime import datetime, timezone

    session.audio_processing_status = AudioProcessingStatus.processing
    session.audio_processing_started_at = datetime.now(timezone.utc)
    session.audio_processing_error = None
    session.audio_file_path = str(audio_path)
    await db.commit()

    # guild_id / channel_id are not stored on the session; the task will
    # notify the bot using the campaign's default notification_channel_id.
    campaign = await db.get(Campaign, session.campaign_id)
    guild_id = campaign.guild_id or "" if campaign else ""
    channel_id = campaign.notification_channel_id or "" if campaign else ""

    from app.services.audio_service import derive_session_duration
    from app.tasks.reminder_tasks import process_audio

    # Recovered from the tracks rather than passed as 0, so the duration
    # invariants actually run on a retry — see derive_session_duration (#421).
    duration_seconds = derive_session_duration(audio_path)
    if not duration_seconds:
        import logging

        logging.getLogger(__name__).warning(
            "retry_audio: could not size session %s from its audio; the track "
            "and transcript coverage guards will not run for this reprocess",
            session_id,
        )

    await enqueue(
        process_audio,
        str(session_id),
        str(audio_path),
        guild_id,
        channel_id,
        duration_seconds,
        # Reprocessing is the whole point of this endpoint, so replacing
        # existing content is deliberate here (#397).
        True,
    )
    return {"detail": "Audio processing re-queued."}


class ProcessAgainResponse(BaseModel):
    """``GET /sessions/{id}/audio/reprocess`` — whether Process again is open."""

    allowed: bool
    reason: str | None = None
    """Why not, in a sentence the GM reads; null when allowed."""
    estimate_minutes: int | None = None
    """About how long it takes, rounded up to five minutes; null when unknown."""


@router.get("/sessions/{session_id}/audio/reprocess")
async def process_again_state(
    session_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> ProcessAgainResponse:
    """Whether this session's recording can be processed again (GM only, #1491).

    The same rule the POST applies (``reprocess_service.refusal``), so the
    action is offered only when it would be taken, and a refusal says why.
    The files on disk are checked by the POST, not here.
    """
    from app.services import reprocess_service

    reason = reprocess_service.refusal(session)
    return ProcessAgainResponse(
        allowed=reason is None,
        reason=reason,
        estimate_minutes=await reprocess_service.estimate_minutes(db, session),
    )


@router.post(
    "/sessions/{session_id}/audio/reprocess", status_code=status.HTTP_202_ACCEPTED
)
async def reprocess_audio(
    session_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Process this session's recording again (GM only, #1491).

    The current transcript and summary are kept as versions the GM can put
    back. ``409`` with the reason when the audio is gone (deleted, in the bin
    or never stored), the session is approved, it is already processing, or
    the transcript is in the bin. Administrators use
    ``POST /admin/sessions/{id}/audio/reprocess``.
    """
    from app.services import reprocess_service

    try:
        await reprocess_service.start(
            db,
            session,
            actor_id=current_user.id,
            event="session.audio.reprocess_queued",
            description="Recording queued to be processed again by a GM",
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    return {"detail": "Audio processing re-queued."}


# ── Calendar / ICS download ────────────────────────────────────────────────────


@router.get("/sessions/{session_id}/calendar.ics")
async def download_ics(
    session_id: uuid.UUID,
    session: Session = Depends(get_session_for_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """Download a .ics calendar file for a session that has a scheduled time.

    Eligibility is "has a ``confirmed_time``", not "is in the confirmed
    status" (#389). The session page offers this next to its Google Calendar
    link, and that link is offered on the same condition; gating the two
    differently meant a completed or in-progress session showed a download
    that answered 400. It also matches the subscribable feed, which carries
    in-progress, completed and cancelled sessions (see
    ``calendar_service.FEED_STATUSES``) — and a cancelled session's VEVENT
    carries ``STATUS:CANCELLED``, which is how a calendar client is told to
    drop an event it already has.

    A session with no scheduled time is a 400, not a 404: the session exists,
    there is simply nothing to put in a calendar yet.
    """
    if session.confirmed_time is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You can download a session to your calendar once it has a time.",
        )
    campaign = await db.get(Campaign, session.campaign_id)
    campaign_name = campaign.name if campaign else "Campaign"
    ics = calendar_service.build_single_session_ics(session, campaign_name)
    safe_title = (session.title or "session").replace(" ", "_").replace("/", "-")[:40]
    return Response(
        content=ics,
        media_type="text/calendar",
        headers={"Content-Disposition": f'attachment; filename="{safe_title}.ics"'},
    )


# ── Recording dashboard live status proxy ──────────────────────────────────────


@router.get("/sessions/{session_id}/record/live")
async def session_record_live(
    session_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Proxy the bot's live recording state for this session's guild.

    Returns ``{"active": false}`` when the bot is unreachable or no recording
    is in progress.  Only accessible by GMs of the campaign.

    The bot's payload is passed through with two keys added by the backend
    (lane 5, #731; see :mod:`app.services.recording_presence`):

    * ``here`` — ``{players_present, players_total}``, while *this* session is
      being recorded and at least one player has a linked Discord account.
    * ``other`` — ``{number, title, campaign_name, owner_name}``, while the bot
      is recording a different session in the same Discord server.
    """
    from app.services.settings_service import get_bot_api_key, get_bot_url
    from app.services.bot_pubsub import get_cached_recording_status

    bot_url = await get_bot_url(db)
    bot_key = await get_bot_api_key(db) or ""

    campaign = await db.get(Campaign, session.campaign_id)
    if not campaign or not campaign.guild_id:
        return {"active": False}

    try:
        cached = await get_cached_recording_status(campaign.guild_id)
    except Exception:
        cached = None
    if cached is not None:
        return await _with_presence(db, session, cached)

    if not bot_url:
        return {"active": False}

    fetched = None
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(
                f"{bot_url.rstrip('/')}/record/status",
                params={"guild_id": campaign.guild_id},
                headers={"X-Bot-Key": bot_key},
            )
        if resp.status_code == 200:
            fetched = resp.json()
    except Exception:
        pass
    if fetched is not None:
        return await _with_presence(db, session, fetched)

    return {"active": False}


async def _with_presence(db: AsyncSession, session: Session, payload) -> dict:
    """The bot's status with ``here`` and ``other`` added where they apply."""
    from app.services import recording_presence

    if not isinstance(payload, dict) or not payload.get("active"):
        return payload
    if recording_presence.is_other_session(payload, session.id):
        out = dict(payload)
        out["other"] = await recording_presence.describe_other(db, payload)
        return out
    roster = await recording_presence.load_roster(db, session.campaign_id)
    return recording_presence.enrich(payload, session.id, roster)


@router.get("/sessions/{session_id}/record/stream")
async def session_record_stream(
    session_id: uuid.UUID,
    request: Request,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> StreamingResponse:
    """Stream live recording updates for this session's guild via SSE.

    Each event is the bot's payload with ``here`` and ``other`` added as
    ``GET …/record/live`` adds them (lane 5, #731).
    """
    from app.services import recording_presence
    from app.services.bot_pubsub import (
        get_cached_recording_status,
        subscribe_recording_status,
    )

    # Auth + campaign membership are already resolved by get_session_for_gm, which
    # shares this request's pooled DB session. Read what the stream needs (the
    # guild_id, and the players with their Discord links for "here") up front,
    # then release the pooled connection *before* entering the long-lived SSE
    # loop — otherwise a handful of open streams would each pin a connection for
    # their whole lifetime and exhaust the pool (see #96). A player who links
    # Discord mid-session is counted from the page's next reconnect.
    campaign = await db.get(Campaign, session.campaign_id)
    guild_id = campaign.guild_id if campaign else None
    roster = (
        await recording_presence.load_roster(db, session.campaign_id)
        if guild_id
        else None
    )
    this_session_id = session.id
    await db.close()

    if not guild_id:

        async def empty_stream():
            yield 'event: recording\ndata: {"active": false}\n\n'

        return StreamingResponse(
            empty_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    # The other session's description, looked up once per change of the
    # session the bot is recording rather than on every two-second tick.
    other_seen: dict[str, dict] = {}

    async def shaped(payload) -> dict:
        if not isinstance(payload, dict) or not payload.get("active"):
            return payload
        if recording_presence.is_other_session(payload, this_session_id):
            # A test of the bot (D124) has no session id; keyed by its own,
            # so one test's "Dana is testing" is not kept for the next one's.
            key = str(payload.get("session_id") or f"test:{payload.get('test_id')}")
            if key not in other_seen:
                other_seen.clear()
                try:
                    other_seen[key] = await recording_presence.describe_other_detached(
                        payload
                    )
                except Exception:
                    # A lookup that failed is not a reason to end the stream;
                    # the bot's own title is still worth saying.
                    other_seen[key] = recording_presence.bare_other(payload)
            return {**payload, "other": other_seen[key]}
        return recording_presence.enrich(payload, this_session_id, roster)

    async def event_stream():
        try:
            cached = await get_cached_recording_status(guild_id)
        except Exception:
            cached = None

        if cached is not None:
            yield f"event: recording\ndata: {json.dumps(await shaped(cached))}\n\n"

        async for payload in subscribe_recording_status(guild_id):
            if await request.is_disconnected():
                break
            yield f"event: recording\ndata: {json.dumps(await shaped(payload))}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# What the GM is told when a bot older than #839 refuses a start with no
# channel: it can announce only in the campaign's channel, and there is none.
NO_CHANNEL_FOR_AN_OLDER_BOT = (
    "The recording wasn't started: this campaign has no Discord channel to "
    "announce it in, and this version of Quest Board's bot can't announce it "
    "anywhere else. Set the campaign's Discord channel, or update the bot."
)


@router.post("/sessions/{session_id}/record/start", status_code=status.HTTP_200_OK)
async def session_record_start(
    session_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Tell the bot to start recording the session's voice channel (GM only).

    The bot finds the most-populated voice channel in the guild and joins it.
    Returns the bot's ``{"started": true, "voice_channel": "..."}`` on success,
    with ``session: {status, started_at}`` added.

    * **D10**: a 409 unless the session is confirmed or being played. There is
      no test recording on a proposed session any more (SE-045 went with D10).
    * **D123**: a confirmed session only from the campaign's
      ``recording_start_window_minutes`` before its confirmed time; earlier is a
      409 saying when recording opens, with ``starts_at`` and ``opens_at`` as
      ISO times beside ``detail``. Both checks are
      ``session_service.recording_refusal``, shared with Discord's path.
    * **D116**: a successful start makes a confirmed session ``in_progress``,
      stamped ``started_at`` now. Only on success — a start the bot refused
      leaves the session as it was.
    """
    from app.services.settings_service import get_bot_api_key, get_bot_url

    campaign = await db.get(Campaign, session.campaign_id)
    refusal = session_service.recording_refusal(
        session, campaign, datetime.now(timezone.utc)
    )
    if refusal is not None:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT, content=refusal.body()
        )

    bot_url = await get_bot_url(db)
    bot_key = await get_bot_api_key(db) or ""

    if not campaign or not campaign.guild_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This campaign isn't connected to a Discord server. A GM connects it in Settings → Discord.",
        )
    if not bot_url:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No bot URL is set. An admin sets it in Admin → Bot Settings.",
        )

    # The campaign's channel, only if it has one (#839). This used to send "0"
    # for none, which the bot looked up, did not find, and then recorded with
    # no announcement. The bot now announces before it records — here, or in
    # the voice channel's chat — and when it can do neither it records anyway
    # and says so: ``announced_in`` comes back null and the GM is told to tell
    # the table (D171).
    payload = {"session_id": str(session_id), "guild_id": campaign.guild_id}
    # Soft chimes in the voice channel (#1502); a cue, never a consent gate.
    payload["chime"] = bool(campaign.recording_chime)
    if campaign.notification_channel_id:
        payload["channel_id"] = campaign.notification_channel_id
    # "Dana has started recording in …" (lane 10, EX-010). The bot's internal
    # HTTP, not the /api/bot contract; an older bot ignores the key.
    from app.services.bot_post_facts import display_name

    starter = display_name(current_user)
    if starter:
        payload["started_by"] = starter

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{bot_url.rstrip('/')}/record/start",
                json=payload,
                headers={"X-Bot-Key": bot_key},
            )
        if resp.status_code == 200:
            started = resp.json()
        else:
            detail = resp.json().get("detail", "Bot returned an error.")
            if resp.status_code == 400 and "channel_id" not in payload:
                # A bot from before #839 cannot read a start with no channel.
                # Its refusal is right (it would have recorded unannounced);
                # its "Invalid … channel_id" is not words for a GM.
                detail = NO_CHANNEL_FOR_AN_OLDER_BOT
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Quest Board couldn't reach the bot. Check that the bot is running. Details: {exc}",
        ) from exc

    # The bot is recording: the session is being played (D116).
    now_state = await session_service.start_by_recording(db, session_id)
    result = dict(started) if isinstance(started, dict) else {"started": True}
    if now_state is not None:
        result["session"] = {
            "status": now_state[0].value,
            "started_at": now_state[1].isoformat() if now_state[1] else None,
        }
    return result


@router.post("/sessions/{session_id}/record/stop", status_code=status.HTTP_200_OK)
async def session_record_stop(
    session_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Tell the bot to stop the active recording (GM only)."""
    from app.services.settings_service import get_bot_api_key, get_bot_url

    bot_url = await get_bot_url(db)
    bot_key = await get_bot_api_key(db) or ""

    campaign = await db.get(Campaign, session.campaign_id)
    if not campaign or not campaign.guild_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This campaign isn't connected to a Discord server. A GM connects it in Settings → Discord.",
        )
    if not bot_url:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No bot URL is set. An admin sets it in Admin → Bot Settings.",
        )

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{bot_url.rstrip('/')}/record/stop",
                json={"guild_id": campaign.guild_id},
                headers={"X-Bot-Key": bot_key},
            )
        if resp.status_code == 200:
            return resp.json()
        detail = resp.json().get("detail", "Bot returned an error.")
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Quest Board couldn't reach the bot. Check that the bot is running. Details: {exc}",
        ) from exc


# ── Session-scoped ledger views (#112) ─────────────────────────────────────────
# Read-only lists of the loot / XP / gold recorded for a specific session, for
# the session detail page. Any campaign member may read.


@router.get("/sessions/{session_id}/loot", response_model=list[LootResponse])
async def list_session_loot(
    session: Session = Depends(get_session_for_member),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[LootResponse]:
    entries = await loot_service.list_loot(
        db, session.campaign_id, session_id=session.id
    )
    # Read for the reader (lane 8 PR 3): a holder or a page they can't see
    # is nobody.
    views = await loot_service.loot_views(
        db, session.campaign_id, current_user.id, entries
    )
    return [LootResponse.model_validate(v) for v in views]


@router.get("/sessions/{session_id}/xp", response_model=list[XpResponse])
async def list_session_xp(
    session: Session = Depends(get_session_for_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[XpResponse]:
    awards = await loot_service.list_xp(db, session.campaign_id, session_id=session.id)
    return [XpResponse.model_validate(a) for a in awards]


@router.get("/sessions/{session_id}/gold", response_model=list[GoldResponse])
async def list_session_gold(
    session: Session = Depends(get_session_for_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[GoldResponse]:
    entries = await loot_service.list_gold(
        db, session.campaign_id, session_id=session.id
    )
    return [GoldResponse.model_validate(e) for e in entries]


@router.get(
    "/sessions/{session_id}/character-overrides",
    response_model=list[SessionCharacterPin],
)
async def list_session_character_overrides(
    session_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[SessionCharacterPin]:
    """Who each member played at this session, and who they could have (GM only).

    The read the pin below never had (#730, IS-236 to IS-238): one entry per
    member with a character in this campaign — the character this session
    attributes to them (its pin, or else their active character), whether that
    is a pin, and every character they could be pinned to. The Review page
    offers a choice only to a member with more than one.

    GM only, like the write: which character a session is attributed to is the
    GM's to set, and nothing here is news to a player.
    """
    from app.services import campaign_character_service

    rows = await campaign_character_service.session_character_pins(
        db, session.id, session.campaign_id
    )
    return [SessionCharacterPin(**row) for row in rows]


@router.put(
    "/sessions/{session_id}/character-overrides/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def set_session_character_override(
    session_id: uuid.UUID,
    user_id: uuid.UUID,
    data: SessionCharacterOverrideUpdate,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """Pin (or clear) which character a member was running for this session (#330).

    GM only. A null ``character_id`` clears the override, returning the session
    to whatever that member's active character is.

    This is what stops a mid-campaign character swap from rewriting the past:
    without it, reprocessing an old recording relabels it with the character the
    player runs now.
    """
    from app.services import campaign_character_service

    try:
        await campaign_character_service.set_session_override(
            db,
            session_id,
            user_id,
            data.character_id,
            campaign_id=session.campaign_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    await db.commit()


# ── The events behind a summary (#332, #333, #424) ───────────────────────────


@router.get(
    "/sessions/{session_id}/summarisation-runs",
    response_model=list[SummarisationRunResponse],
)
async def list_summarisation_runs(
    session_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[SummarisationRunResponse]:
    """Every summarisation of this session, newest first, with its beats.

    GM-only. A beat that failed validation carries the reason it failed, and
    that reason can quote transcript content — including a line another member
    has since had erased — so this is not player-visible.

    Sessions summarised before beats were persisted return an empty list rather
    than an error: nothing was recorded for them and nothing can be, since a
    plausible re-derivation would produce rows that look authoritative and are
    not. A client should read empty as "no record", not as "no events".
    """
    runs = await session_beat_service.list_runs(db, session.id)
    # Citations resolve against a transcript that can be read: one in the
    # bin resolves none of them until it is restored (#680).
    transcript = readable_transcript(session)
    return [session_beat_service.to_response(run, transcript) for run in runs]


@router.get(
    "/sessions/{session_id}/summarisation-runs/latest",
    response_model=SummarisationRunResponse,
)
async def get_latest_summarisation_run(
    session_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SummarisationRunResponse:
    """The run behind the summary currently on the session.

    The common case — "what is this summary made of" — without a client having
    to fetch every historical run to answer it.
    """
    run = await session_beat_service.latest_run(db, session.id)
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                "Quest Board has no summarization run for this session. Sessions summarized before Quest Board kept these records have none."
            ),
        )
    return session_beat_service.to_response(run, readable_transcript(session))


@router.get(
    "/sessions/{session_id}/event-log",
    response_model=SessionEventLogResponse,
)
async def get_session_event_log(
    session_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session_for_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SessionEventLogResponse:
    """Every verified event of this session's latest summarisation (#568).

    The complete, timestamped counterpart to ``sessions.summary``. The summary is
    composed from at most 36 events (#600) so that "3-7 paragraphs" and "represent
    every event" stop contradicting each other; this endpoint carries all of them, so
    nothing a session produced is only ever in a prose paragraph that had room
    for it.

    **Member-readable, exactly like the summary it sits under.**
    ``build_session_response`` returns ``summary`` to every campaign member
    ungated — unlike ``transcript`` and ``beat_notes``, which it nulls for
    non-GMs, and unlike ``content_approved_at``, which gates nothing on the read
    path — so this mirrors that and uses ``get_session_for_member``. It is
    deliberately *not* ``get_session_for_gm`` like ``summarisation-runs``: that
    endpoint is GM-only because it surfaces unverified beats, whose reasons quote
    transcript lines, along with the run's internals. This surfaces neither. The
    log is the same events the summary is made of, in a shape a person can scan,
    and a rule that showed a player the prose about an event but not the line
    saying when it happened would be an accident rather than a policy.

    Verified events only, and that is the whole of the difference in audience.

    Returns ``events: []`` rather than 404 for a session with no summarisation
    run — one recorded before beats were persisted, or one whose every beat
    failed validation. "No log" is a fact about the session, not an error, and a
    client that has to catch a rejection to learn it ends up unable to tell it
    from a request that went wrong.

    **After a GM's corrections (#424) the audience matters once more.** A
    player gets the corrected text of a rewritten event and never a struck one;
    a GM gets struck events marked as such and the original wording of
    rewritten ones, so what they changed stays visible to the person who
    changed it. Same endpoint, same authorisation — only what is rendered
    differs, decided by role here rather than by a second route.
    """
    is_gm = bool(
        await db.scalar(
            select(CampaignMember).where(
                CampaignMember.campaign_id == session.campaign_id,
                CampaignMember.user_id == current_user.id,
                CampaignMember.role == MemberRole.gm,
            )
        )
    )
    return await session_beat_service.latest_event_log(db, session.id, is_gm=is_gm)


# ── Correcting the events and composing again (#424) ─────────────────────────


@router.post(
    "/sessions/{session_id}/summarisation-runs/{run_id}/recompose",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=SummaryRecomposeStatusResponse,
)
async def recompose_summary(
    session_id: uuid.UUID,
    run_id: uuid.UUID,
    body: RecomposeRequest,
    session: Session = Depends(get_session_for_gm),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SummaryRecomposeStatusResponse:
    """Correct a run's events and compose the summary again from them (GM only).

    Returns 202 at once; a Celery task does the compose, and
    ``GET /sessions/{id}/summary-recompose`` says when it has finished. The
    run named here is never changed — the job writes a new run from a copy of
    its beats, and the summary it replaces is kept on that run.

    409 while another recompose is genuinely in flight. Past
    ``RECOMPOSE_STALE_AFTER`` a pending job is taken as lost and may be
    superseded; the old worker, if it ever finishes, sees it was superseded and
    discards its result.

    **Approval does not block this, deliberately.** It mirrors a hand edit: a GM
    may edit an approved summary through ``PATCH /sessions/{id}`` without
    withdrawing approval (#416 — withdrawing is what gets the corrected text
    reposted to Discord, not what unlocks editing). A regenerate is another way
    to replace the same text, so refusing it where the text box is allowed
    would be a rule about the button rather than about the summary.
    """
    from app.tasks.reminder_tasks import recompose_session_summary as recompose_task

    run = await session_beat_service.get_run(db, session.id, run_id)
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="That summarization run doesn't belong to this session.",
        )
    if summary_recompose_service.is_in_flight(session):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Quest Board is already regenerating this session's summary.",
        )

    pending_ids: list[str] | None = None
    if body.use_pending:
        # The saved corrections (D31) rather than a list in the body. Refused
        # when they were made against a summary other than this run's, or one
        # the session no longer shows — composing from them would undo a
        # reprocess or another GM's regenerate without anyone choosing to.
        if body.corrections:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=("Send the corrections or ask for the saved ones, not both."),
            )
        rows = await pending_corrections_service.load(db, session.id)
        if not rows:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="There are no saved corrections to apply.",
            )
        base_run_id = rows[0].base_run_id
        if base_run_id != run.id or base_run_id != (
            await session_beat_service.latest_run_id(db, session.id)
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=pending_corrections_service.STALE_DETAIL,
            )
        corrections = pending_corrections_service.as_corrections(rows)
        pending_ids = [str(row.id) for row in rows]
    else:
        corrections = [
            summary_recompose_service.Correction.from_payload(item)
            for item in body.corrections
        ]
    try:
        # Validated here, against the run, so a bad request is refused now
        # rather than queued and failed. The task applies them again.
        summary_recompose_service.apply_corrections(list(run.beats), corrections)
    except summary_recompose_service.CorrectionError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc

    # Which run the job expects still to be newest when it finishes; anything
    # newer means the session was summarised again meanwhile.
    expected_latest = await session_beat_service.latest_run_id(db, session.id)
    requested_at = summary_recompose_service.mark_pending(session)
    await audit_service.log_event(
        db,
        event="session.summary_recompose_requested",
        # Counts only: the corrections are session content.
        description=(
            f"Summary regenerate requested for session "
            f"{session.title or 'Untitled'} ({session_id}) with "
            f"{len(corrections)} correction(s)"
        ),
        actor_id=current_user.id,
        campaign_id=session.campaign_id,
        target_type="session",
        target_id=str(session_id),
    )
    await db.commit()

    # Status written before the enqueue, and repaired if the enqueue fails —
    # the lore generator's order, for its reason (#413): the other order races
    # the worker.
    try:
        await enqueue(
            recompose_task,
            str(session.id),
            str(run.id),
            [correction.as_payload() for correction in corrections],
            str(current_user.id),
            requested_at.isoformat(),
            str(expected_latest) if expected_latest else None,
            # Deleted by the task on success only (D31); None for a list sent
            # in the body, which leaves any saved corrections alone.
            pending_ids,
        )
    except Exception as exc:
        summary_recompose_service.mark_failed(
            session,
            "Could not queue the regenerate — the task broker was unreachable. "
            "Nothing was changed; try again.",
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Quest Board couldn't start regenerating the summary. Nothing changed. Try again in a few minutes."
            ),
        ) from exc

    return SummaryRecomposeStatusResponse(
        **summary_recompose_service.status_payload(session)
    )


@router.get(
    "/sessions/{session_id}/summary-recompose",
    response_model=SummaryRecomposeStatusResponse,
)
async def get_summary_recompose_status(
    session_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
) -> SummaryRecomposeStatusResponse:
    """Where this session's summary recompose job is (GM only, #424).

    Its own endpoint rather than fields on ``SessionResponse`` (where the lore
    run's status lives) because the job is GM-only and its error can quote a
    provider's reply, while ``SessionResponse`` is read by every member. The
    page polls this while ``status`` is ``pending``.
    """
    return SummaryRecomposeStatusResponse(
        **summary_recompose_service.status_payload(session)
    )


@router.post(
    "/sessions/{session_id}/summarisation-runs/{run_id}/restore-previous-summary",
    status_code=status.HTTP_200_OK,
)
async def restore_previous_summary(
    session_id: uuid.UUID,
    run_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Put back the summary a recompose replaced (GM only, #424).

    The way back that #401 asks every replacement of a GM's text to have. The
    run is not changed. Same approval rule as the recompose itself: none.

    404 when *run_id* kept no earlier summary — every pipeline run, and any
    other session's run. 409 while a recompose is in flight, which would
    otherwise overwrite what this restores moments later.
    """
    run = await session_beat_service.get_run(db, session.id, run_id)
    if run is None or run.previous_summary is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="There's no earlier summary to restore for this run.",
        )
    if summary_recompose_service.is_in_flight(session):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Quest Board is regenerating the summary. Wait for it to finish, then restore the earlier one."
            ),
        )
    await audit_service.log_event(
        db,
        event="session.summary_restored",
        description=(
            f"Summary from before a regenerate restored for session "
            f"{session.title or 'Untitled'} ({session_id})"
        ),
        actor_id=current_user.id,
        campaign_id=session.campaign_id,
        target_type="session",
        target_id=str(session_id),
    )
    await summary_recompose_service.restore_previous_summary(
        db, session, run, actor_id=current_user.id
    )
    return {"detail": "The summary from before was restored."}


@router.get(
    "/sessions/{session_id}/transcript-qa/speakers",
    response_model=list[SpeakerTranscriptStats],
)
async def get_speaker_transcript_stats(
    session_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[SpeakerTranscriptStats]:
    """Per-speaker transcript stats for this session's persisted rows (#335).

    GM-only, for the same reason ``summarisation-runs`` is: this can surface
    the content of a speaker's transcribed lines indirectly (e.g. via segment
    count next to a suspiciously short spoken duration for a track known to
    have talked a lot).

    Answers "how much did each speaker's transcript contain", not "was this
    track transcribed at all when it had speech" — see
    ``transcript_qa_service``'s module docstring for why those are different
    questions. Returns an empty list for a session with no ``transcript_segments``
    rows, including every session recorded before #335 (rows were
    deliberately not backfilled).
    """
    # Nothing about a transcript in the bin, not even its shape (#680): the
    # rows are still there, and come back with it on a restore.
    if transcript_in_bin(session):
        return []
    return await transcript_qa_service.get_speaker_transcript_stats(db, session.id)
