"""Session and time-slot business logic."""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import case, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.enqueue import enqueue, off_loop
from app.models.campaign import RECORDING_START_WINDOW_DEFAULT_MINUTES, Campaign
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_attendance import SessionAttendance
from app.models.timeslot import TimeSlot
from app.models.transcript_feedback import TranscriptRating
from app.models.user import User
from app.retention import readable_transcript
from app.schemas.session import (
    RippleMoveItem,
    RippleSameDayItem,
    RipplePreview,
    RippleStopItem,
    SessionCreate,
    SessionResponse,
    SessionUpdate,
    TranscriptFeedbackCounts,
)
from app.models.session_reminder_sent import SessionReminderSent
from app.services import series_service, session_clock, settings_service
from app.services.bot_post_facts import (
    display_name,
    played_facts,
    premise_facts,
    session_facts,
    when_iso,
)
from app.services.series_service import MovePlan
from app.services.session_numbering import allocate_session_number
from app.services.session_label import display_title


# ── Helpers ────────────────────────────────────────────────────────────────────


def _effective_webhook(campaign: Campaign) -> str | None:
    """Return the webhook URL to use: the campaign's own, or none (D67).

    There is no instance-wide fallback any more: a campaign that has not set
    its own webhook gets no Discord post from this path.
    """
    return campaign.discord_webhook_url or None


def slot_order() -> tuple:
    """The order a session's times are read in, and so lettered in. Those made
    together share one ``created_at``, which alone would leave them in any
    order the database likes."""
    return TimeSlot.created_at, TimeSlot.proposed_time, TimeSlot.id


class Posts:
    """What to tell Discord and the calendars once a change is saved (#1629).

    Queued before the commit, a quick worker asked for a session nobody could
    see yet and posted half a poll or none, and a commit that then failed left
    one announced that doesn't exist. So: collected while the change is made,
    sent by ``send`` straight after the commit.
    """

    def __init__(self) -> None:
        self._waiting: list[tuple] = []

    def add(self, task, *args, **kwargs) -> None:
        self._waiting.append((task, args, kwargs))

    async def send(self) -> None:
        waiting, self._waiting = self._waiting, []
        for task, args, kwargs in waiting:
            await enqueue(task, *args, **kwargs)


async def _send_confirmation_notice(
    db: AsyncSession,
    session: Session,
    campaign: Campaign,
    confirmed_time: datetime,
    posts: Posts,
    *,
    actor_id: uuid.UUID | None = None,
) -> None:
    """Add the immediate notification that a session has been confirmed to
    *posts*, which the caller sends after its commit.

    ``actor_id`` is the GM who confirmed, created or moved it by hand; they are
    not told what they just did (#887). Auto-close and the bot's vote-driven
    confirm have no human actor and pass none.

    Always queued when there's a campaign — even with neither a bot guild nor
    a Discord webhook configured — because send_session_confirmed also emails
    per-member calendar invites (issue #189), which are independent of
    Discord configuration. The Discord/bot backends themselves already no-op
    silently when unconfigured (see DiscordNotificationBackend._post /
    EmailNotificationBackend._load_config), so queuing unconditionally is safe.
    """
    from app.tasks.reminder_tasks import send_session_confirmed

    # Beside the Discord post and the calendar invite, never instead of them:
    # the in-app row is the one that reaches a campaign with no guild, which is
    # every campaign whose GM never connected Discord (#655).
    #
    # This is also where the RSVP ask lands. The contract allows a separate
    # ``rsvp_requested`` row here; folding it into this one is the choice made,
    # because "Session is on: Mon 22 Sep, 8:00 PM" and "Are you in? Session,
    # Mon 22 Sep" would be two rows about one moment, and the confirmed row
    # already links to the page the RSVP control is on.
    from app.models.notification import NotificationKind
    from app.services import notification_service

    await notification_service.notify_campaign(
        db,
        kind=NotificationKind.session_confirmed,
        campaign_id=campaign.id,
        subject_type="session",
        subject_id=session.id,
        actor_id=actor_id,
    )

    webhook_url = _effective_webhook(campaign)
    bot_url = await settings_service.get_bot_url(db) or ""
    bot_key = await settings_service.get_bot_api_key(db) or ""
    posts.add(
        send_session_confirmed,
        str(session.id),
        campaign.name,
        display_title(session),
        confirmed_time.astimezone(timezone.utc).isoformat(),
        webhook_url or "",
        guild_id=campaign.guild_id or "",
        notification_channel_id=campaign.notification_channel_id or "",
        campaign_id=str(campaign.id),
        bot_url=bot_url,
        bot_key=bot_key,
        post_extra={
            **session_facts(session, campaign),
            **premise_facts(session, campaign),
        },
    )


def _proposed_facts(session: Session, campaign: Campaign) -> dict:
    """The poll's facts (lane 10, EX-019): the number, and ``closes_at`` when
    the campaign closes votes itself — "Voting closes Thursday"."""
    facts = {**session_facts(session, campaign), **premise_facts(session, campaign)}
    if session.vote_closes_at is not None:
        facts["closes_at"] = session.vote_closes_at.isoformat()
    return facts


async def _announce_vote(
    db: AsyncSession,
    session: Session,
    campaign: Campaign,
    posts: Posts,
    *,
    actor_id: uuid.UUID | None = None,
) -> None:
    """Tell the table a vote is open, and start its clocks.

    The bell row, the Discord poll, and the two times ``poll_votes`` works
    from: when the vote opened (the one nudge for people who haven't voted) and
    when it closes by itself. One place for the three ways a vote opens: a new
    session, a session put back to a vote, and a canceled vote put back. The
    poll goes into *posts*, which the caller sends after its commit.
    """
    # One row, not two (#655). A vote-mode session *is* an open vote from the
    # member's point of view, so ``vote_opened`` — which names the thing to do
    # and counts the options — says everything a separate
    # ``session_scheduled`` row would, and says it better.
    from app.models.notification import NotificationKind
    from app.services import notification_service

    await notification_service.notify_campaign(
        db,
        kind=NotificationKind.vote_opened,
        campaign_id=campaign.id,
        subject_type="session",
        subject_id=session.id,
        actor_id=actor_id,
    )

    session.voting_opened_at = datetime.now(timezone.utc)
    session.vote_closes_at = (
        session.voting_opened_at + timedelta(hours=campaign.vote_auto_close_hours)
        if campaign.vote_auto_close_hours
        else None
    )
    if not campaign.guild_id:
        return

    await db.flush()  # ensure time slots have IDs
    slots_result = await db.execute(
        select(TimeSlot)
        .where(TimeSlot.session_id == session.id)
        .order_by(*slot_order())
    )
    slot_ids = [str(s.id) for s in slots_result.scalars().all()]
    from app.tasks.reminder_tasks import send_session_proposed

    posts.add(
        send_session_proposed,
        str(session.id),
        str(session.campaign_id),
        campaign.name,
        display_title(session),
        campaign.guild_id,
        campaign.notification_channel_id or "",
        slot_ids,
        await settings_service.get_bot_url(db),
        await settings_service.get_bot_api_key(db) or "",
        post_extra=_proposed_facts(session, campaign),
    )


async def _announce_pencilled(
    db: AsyncSession,
    session: Session,
    *,
    actor_id: uuid.UUID | None = None,
) -> None:
    """The bell row for one proposed time: nobody to poll, not yet on (#655)."""
    from app.models.notification import NotificationKind
    from app.services import notification_service

    await notification_service.notify_campaign(
        db,
        kind=NotificationKind.session_scheduled,
        campaign_id=session.campaign_id,
        subject_type="session",
        subject_id=session.id,
        actor_id=actor_id,
    )


# ── Sessions ──────────────────────────────────────────────────────────────────


async def create_session(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    creator: User,
    data: SessionCreate,
) -> Session:
    """Create a session and its initial time slots.

    direct mode  → status=confirmed, confirmed_time set immediately, reminders scheduled.
    tentative    → status=proposed, one slot.
    vote         → status=proposed, 2–5 slots.
    """
    is_direct = data.scheduling_mode == SchedulingMode.direct
    if data.scheduling_mode != SchedulingMode.vote and data.proposed_times:
        check_end_after_start(data.proposed_times[0], data.end_time)

    session = Session(
        campaign_id=campaign_id,
        # Claimed in this transaction, under the campaign row's lock (#760).
        number=await allocate_session_number(db, campaign_id),
        title=data.title,
        description=data.description,
        scheduling_mode=data.scheduling_mode,
        status=SessionStatus.confirmed if is_direct else SessionStatus.proposed,
        confirmed_time=data.proposed_times[0] if is_direct else None,
        end_time=data.end_time,
        created_by=creator.id,
    )
    db.add(session)
    await db.flush()  # populate session.id

    for t in data.proposed_times:
        db.add(TimeSlot(session_id=session.id, proposed_time=t))

    posts = Posts()
    campaign = await db.get(Campaign, campaign_id)
    if campaign:
        if is_direct:
            confirmed_time = session.confirmed_time
            if confirmed_time is not None:
                await _send_confirmation_notice(
                    db, session, campaign, confirmed_time, posts, actor_id=creator.id
                )
            # Reminders are delivered by the poll_session_reminders beat task.
            pass
        elif data.scheduling_mode == SchedulingMode.vote:
            await _announce_vote(db, session, campaign, posts, actor_id=creator.id)
        else:
            await _announce_pencilled(db, session, actor_id=creator.id)

    await db.commit()
    await posts.send()
    return await get_session_with_slots(db, session.id)  # type: ignore[return-value]


async def get_session(
    db: AsyncSession,
    session_id: uuid.UUID,
) -> Session | None:
    """Return a Session by primary key without eagerly loading its time slots."""
    result = await db.execute(select(Session).where(Session.id == session_id))
    return result.scalar_one_or_none()


async def get_campaign_id(
    db: AsyncSession,
    session_id: uuid.UUID,
) -> uuid.UUID | None:
    """Return the campaign a session belongs to, as one scalar select.

    The session-scoped Celery tasks need this and nothing else about the
    session: which campaign's AI providers their work runs against (#128).
    Loading the whole row for one immutable foreign key is a wasteful way to
    ask, and in the lore chunk tasks it would mean loading it twice.
    """
    return await db.scalar(select(Session.campaign_id).where(Session.id == session_id))


async def get_session_with_slots(
    db: AsyncSession,
    session_id: uuid.UUID,
) -> Session | None:
    """Return a Session with time_slots and transcript_feedback eagerly loaded."""
    result = await db.execute(
        select(Session)
        .options(
            selectinload(Session.time_slots),
            selectinload(Session.transcript_feedback),
        )
        .where(Session.id == session_id)
    )
    return result.scalar_one_or_none()


async def build_session_response(
    session: Session,
    is_gm: bool = False,
    at_risk: bool = False,
    audio_permanent_deletion_at: datetime | None = None,
    processing_wait: dict | None = None,
    viewer_id: uuid.UUID | None = None,
    transcript_permanent_deletion_at: datetime | None = None,
) -> SessionResponse:
    """Build a SessionResponse from a Session ORM object.

    - Strips the full transcript for non-GMs.
    - Computes transcript_feedback_counts from the eagerly loaded relationship,
      for GMs only, and ``my_feedback`` — ``viewer_id``'s own answer — for
      anyone (D96). A caller that passes no ``viewer_id`` gets null there.
    - Serialises audio_processing_status as a string value or None.
    - ``at_risk`` is the caller-computed quorum flag (see availability_service);
      it defaults False so callers that don't need it can omit it.
    - ``processing_wait`` is the provider-queue note (#356), passed in for the
      same reason as ``audio_permanent_deletion_at``: it lives in Redis, not on
      the row, and this function has no client. Defaulting it to None keeps the
      list endpoints — which would need one Redis read per session to fill it —
      exactly as they were.
    """
    # The accuracy check (D96): the tally is the GM's, the caller's own answer
    # is everyone's. Both come off the one eagerly loaded relationship.
    feedback = list(session.transcript_feedback or [])
    counts: TranscriptFeedbackCounts | None = None
    if is_gm:
        counts = TranscriptFeedbackCounts(
            accurate=sum(1 for f in feedback if f.rating == TranscriptRating.accurate),
            issues=sum(1 for f in feedback if f.rating == TranscriptRating.issues),
            wrong=sum(1 for f in feedback if f.rating == TranscriptRating.wrong),
        )
    my_feedback = None
    if viewer_id is not None:
        mine = next((f for f in feedback if f.user_id == viewer_id), None)
        if mine is not None:
            my_feedback = TranscriptRating(mine.rating).value

    return SessionResponse(
        id=session.id,
        campaign_id=session.campaign_id,
        number=session.number,
        title=session.title,
        description=session.description,
        scheduling_mode=session.scheduling_mode,
        status=session.status,
        confirmed_time=session.confirmed_time,
        end_time=session.end_time,
        session_notes=session.session_notes,
        world_start=session.world_start,
        world_span_amount=session.world_span_amount,
        world_span_unit=session.world_span_unit,
        world_past_midnight=bool(session.world_past_midnight),
        created_by=session.created_by,
        created_at=session.created_at,
        series_id=session.series_id,
        series_occurrence_date=session.series_occurrence_date,
        time_slots=list(session.time_slots),
        recording_url=session.recording_url,
        # Null while it is in the bin (#680), for a GM as for anyone: a binned
        # transcript is not read, only restored.
        transcript=readable_transcript(session) if is_gm else None,
        # Same gate as transcript, for the same reason (#454): this endpoint is
        # member-readable and beat notes are the GM's plan for the evening.
        beat_notes=session.beat_notes if is_gm else None,
        summary=session.summary,
        canonical_names=session.canonical_names or [],
        transcript_updated_at=session.transcript_updated_at,
        pre_timeline_fix=session.pre_timeline_fix,
        audio_processing_status=(
            session.audio_processing_status.value
            if session.audio_processing_status is not None
            else None
        ),
        audio_processing_error=session.audio_processing_error,
        audio_processing_started_at=session.audio_processing_started_at,
        content_approved_at=session.content_approved_at,
        content_approved_by_id=session.content_approved_by_id,
        # D28: the post-session checklist is the GM's. A player still reads
        # whether each task ran — the status — but not the failure text, which
        # is the GM's housekeeping and can name the provider behind it.
        post_session_tasks=post_session_tasks_for(session.post_session_tasks, is_gm),
        lore_generation_status=(
            session.lore_generation_status.value
            if session.lore_generation_status is not None
            else None
        ),
        # D28 again: why the wiki suggestions failed is the GM's to read.
        # ``audio_processing_error`` stays for everyone — the page tells a
        # player why their session could not be transcribed.
        lore_generation_error=session.lore_generation_error if is_gm else None,
        lore_generation_progress_at=session.lore_generation_progress_at,
        # #118 erasure notices are a transparency notice for every member, and
        # the note text is deliberately anonymous ("Contributions from a former
        # member were removed on ..."). The stored dict also carries the erased
        # member's id, which would undo that anonymity for anyone reading the
        # API directly. Nothing renders it, so it does not leave the server.
        # Since #1491 a note also keeps the member's Discord id and names, for
        # a later run of the recording to leave them out: an allow-list, so
        # nothing but the anonymous words and the date leaves the server.
        erasure_notes=[
            {k: v for k, v in note.items() if k in ("note", "erased_at")}
            for note in (session.erasure_notes or [])
            # One without words removed nothing (#1582).
            if isinstance(note, dict) and note.get("note")
        ],
        transcript_feedback_counts=counts,
        my_feedback=my_feedback,
        updated_at=session.updated_at,
        # Passed in rather than computed here (#402): the deadline depends on
        # the configured trash grace, and this function has no db handle.
        audio_permanent_deletion_at=audio_permanent_deletion_at,
        # The transcript's bin (#680), the GM's alone, as the transcript is.
        transcript_trashed_at=session.transcript_trashed_at if is_gm else None,
        transcript_permanent_deletion_at=(
            transcript_permanent_deletion_at if is_gm else None
        ),
        processing_wait=processing_wait,
        at_risk=at_risk,
        cancel_reason=session.cancel_reason,
        cancelled_at=session.cancelled_at,
        cancelled_by=session.cancelled_by,
        uncancelled_at=session.uncancelled_at,
        recorded_seconds=session.recorded_seconds,
        recording_source=session.recording_source,
        screen_lines_shown_at=session.screen_lines_shown_at,
        voices_named_at=session.voices_named_at,
        audio_deleted_at=session.audio_deleted_at,
        started_at=session.started_at,
        rsvp_nudged_at=session.rsvp_nudged_at if is_gm else None,
    )


def post_session_tasks_for(tasks: dict | None, is_gm: bool) -> dict | None:
    """The post-session checklist as *this* reader may see it (D28).

    A GM gets it whole. Anybody else gets each task's status and when, with
    ``error`` nulled: whether the recap email went is a fact about the
    session, and why it did not is the GM's.
    """
    if is_gm or not tasks:
        return tasks
    return {
        name: ({**entry, "error": None} if isinstance(entry, dict) else entry)
        for name, entry in tasks.items()
    }


async def summary_note(db: AsyncSession, session: Session) -> dict | None:
    """What actually applied to the latest summary (#1187), or None.

    Read from the latest summarisation run, for the note every member sees:

    * ``truncated``: truncation of the prompt was detected on this run.
    * ``parts``: how many windows the transcript was read in, when above one.
      A run that did not record the count (made before it was) counts as read
      in parts only when its stored ``capability_gaps`` include
      ``llm_window_needs_chunking``, and then ``parts`` is None.

    The other capability gaps (front-truncation not detected, schema not
    enforced, provider guessed, and so on) are latent risks, not events on this
    summary. They stay on Admin -> Bot settings and the GM-only run detail, and
    never reach this page. None when there is no summary, no run, or nothing
    applied.
    """
    if not session.summary:
        return None
    from app.models.session_beat import SummarisationRun
    from app.services.capability_service import GAP_WINDOW_NEEDS_CHUNKING

    row = (
        await db.execute(
            select(
                SummarisationRun.windows_read,
                SummarisationRun.prompt_truncated,
                SummarisationRun.capability_gaps,
            )
            .where(SummarisationRun.session_id == session.id)
            .order_by(SummarisationRun.created_at.desc())
            .limit(1)
        )
    ).first()
    if row is None:
        return None
    windows_read, prompt_truncated, gaps = row
    truncated = bool(prompt_truncated)
    if windows_read is not None:
        chunked = windows_read > 1
        parts = windows_read if chunked else None
    else:
        chunked = any(
            isinstance(gap, dict) and gap.get("code") == GAP_WINDOW_NEEDS_CHUNKING
            for gap in gaps or []
        )
        parts = None
    if not truncated and not chunked:
        return None
    return {"truncated": truncated, "parts": parts}


async def deleted_recording_window(db: AsyncSession, session: Session) -> int | None:
    """The "90" in "Deleted on 12 June, after the 90 days this campaign keeps
    recordings" (SESS-3, #730) — or None when that sentence would not be true.

    Only for a recording that is gone (the terminal ``approved`` state), only
    when the campaign's effective policy (capped, as the sweep caps it) keeps
    recordings for a number of days, and not when the recording is known to
    have gone before that window was up: an approval's trash removed it then,
    not the window, and the page would be naming the wrong reason.
    """
    from app.models.session import AudioProcessingStatus
    from app.services.settings_service import (
        AUDIO_RETENTION_RETAIN_DAYS,
        get_effective_retention,
    )

    if session.audio_processing_status != AudioProcessingStatus.approved:
        return None
    campaign = await db.get(Campaign, session.campaign_id)
    policy = await get_effective_retention(db, campaign)
    if policy["audio_mode"] != AUDIO_RETENTION_RETAIN_DAYS:
        return None
    days = policy["audio_days"]
    if not days:
        return None
    gone, anchor = session.audio_deleted_at, session.audio_processed_at
    if gone is not None and anchor is not None and gone - anchor < timedelta(days=days):
        return None
    return int(days)


async def wiki_suggestion_count(db: AsyncSession, session_id: uuid.UUID) -> int:
    """How many suggested wiki updates from this session are waiting (SESS-4).

    The Review tab's "3 suggested wiki updates ready" (#730). The same count
    the bell's "3 wiki suggestions are waiting from Session 13" is drawn from
    (``notification_service``), so the two never disagree: entries the bot
    proposed from this session and nobody has deleted.
    """
    from app.models.lore_entry import LoreEntry

    return int(
        await db.scalar(
            select(func.count())
            .select_from(LoreEntry)
            .where(
                LoreEntry.linked_session_id == session_id,
                LoreEntry.proposed_by_bot.is_(True),
                LoreEntry.deleted_at.is_(None),
            )
        )
        or 0
    )


async def list_campaign_sessions(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    limit: int | None = None,
    offset: int = 0,
) -> list[Session]:
    """Return sessions for a campaign, newest first.  Time slots are not loaded.

    When *limit* is given the query is paginated; ``id`` is used as a stable
    tiebreaker so pages never overlap or shuffle.
    """
    query = (
        select(Session)
        .where(Session.campaign_id == campaign_id)
        .order_by(Session.created_at.desc(), Session.id)
    )
    if limit is not None:
        query = query.limit(limit).offset(offset)
    result = await db.execute(query)
    return list(result.scalars().all())


async def count_campaign_sessions(db: AsyncSession, campaign_id: uuid.UUID) -> int:
    """Return the total number of sessions for a campaign."""
    return int(
        await db.scalar(
            select(func.count())
            .select_from(Session)
            .where(Session.campaign_id == campaign_id)
        )
        or 0
    )


async def count_time_slots(
    db: AsyncSession, session_ids: list[uuid.UUID]
) -> dict[uuid.UUID, int]:
    """How many times each of *session_ids* offers, in one query.

    For lists, which do not load the slots themselves: a vote in a list is
    "3 times", and loading every slot of every session to say so would be the
    N+1 the list exists to avoid. A session with none is simply absent.
    """
    if not session_ids:
        return {}
    rows = await db.execute(
        select(TimeSlot.session_id, func.count().label("n"))
        .where(TimeSlot.session_id.in_(session_ids))
        .group_by(TimeSlot.session_id)
    )
    return {row.session_id: int(row.n) for row in rows}


#: The drawing's words for a vote with too few or too many times (SESS-1/2).
MIN_VOTE_TIMES_MESSAGE = (
    "Offer at least two times. One is not a vote; to set a time, move the "
    "session instead."
)
MAX_VOTE_TIMES_MESSAGE = "A vote can offer at most five times. Remove one first."


class VoteSizeError(ValueError):
    """A vote offered fewer than two times or more than five."""


async def clear_answers(db: AsyncSession, session_id: uuid.UUID) -> int:
    """Forget every "are you in?" answer for a session, keeping attendance.

    For when the question has changed under the answers: the session moved
    (D99), or a pencilled-in time became a vote (D100). ``attended`` stays — it
    is a record of who played, not an answer to anything. Returns how many
    answers were cleared.
    """
    result = await db.execute(
        update(SessionAttendance)
        .where(
            SessionAttendance.session_id == session_id,
            SessionAttendance.rsvp_status.is_not(None),
        )
        .values(rsvp_status=None, rsvp_at=None)
        .execution_options(synchronize_session="fetch")
    )
    return result.rowcount or 0


class EndBeforeStartError(ValueError):
    """An end time at or before the start it belongs to (#1159). The router
    answers 422 for this one; any other ValueError is a 400."""


END_BEFORE_START_MESSAGE = "A session has to end after it starts."


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def check_end_after_start(start: datetime | None, end: datetime | None) -> None:
    """Refuse an end that is not after a known start. No start, no end: nothing
    to compare, so nothing to refuse."""
    if start is None or end is None:
        return
    if _as_utc(end) <= _as_utc(start):
        raise EndBeforeStartError(END_BEFORE_START_MESSAGE)


def _is_pencilled(session: Session) -> bool:
    return (
        session.status == SessionStatus.proposed
        and session.scheduling_mode == SchedulingMode.tentative
    )


async def _current_time(db: AsyncSession, session: Session) -> datetime | None:
    """Where a session stands now: its confirmed time, or a pencilled-in
    session's one slot."""
    if session.confirmed_time is not None:
        return session.confirmed_time
    return await db.scalar(
        select(TimeSlot.proposed_time)
        .where(TimeSlot.session_id == session.id)
        .order_by(TimeSlot.proposed_time)
        .limit(1)
    )


async def plan_move(db: AsyncSession, session: Session, new_time: datetime) -> MovePlan:
    """What moving *session* to *new_time* would do — the one function both the
    move and its preview call (#804), so they cannot disagree.

    A confirmed or in-progress session can be moved, and so can a pencilled-in
    one (D99). A vote is not moved; its times are the vote's.
    """
    if session.status not in (
        SessionStatus.confirmed,
        SessionStatus.in_progress,
    ) and not _is_pencilled(session):
        raise ValueError("Session is not confirmed; use proposed_times to edit slots")
    current = await _current_time(db, session)
    if current is not None and series_service._same_instant(current, new_time):
        # A move to where it already is: nothing moves, nobody is re-asked.
        return MovePlan(
            session=session,
            from_time=current,
            to_time=new_time,
            new_occurrence_date=session.series_occurrence_date,
        )
    return await series_service.plan_series_move(db, session, current, new_time)


def ripple_preview(plan: MovePlan) -> RipplePreview:
    """A ``MovePlan`` as the API says it — the preview's body, and the
    ``ripple`` on a move's response."""
    stop = None
    if plan.stop is not None:
        s = plan.stop.session
        stop = RippleStopItem(
            session_id=s.id,
            number=getattr(s, "number", None),
            title=s.title,
            when=s.confirmed_time,
            reason=plan.stop.reason,
        )
    return RipplePreview(
        session_id=plan.session.id,
        from_=plan.from_time,
        to=plan.to_time,
        moves=[
            RippleMoveItem(
                session_id=m.session.id,
                number=getattr(m.session, "number", None),
                title=m.session.title,
                from_=m.from_time,
                to=m.to_time,
            )
            for m in plan.moves
        ],
        stopped_at=stop,
        same_day=[
            RippleSameDayItem(
                session_id=s.id,
                number=getattr(s, "number", None),
                title=s.title,
                when=s.confirmed_time,
            )
            for s in plan.same_day
        ],
    )


def plan_is_noop(plan: MovePlan) -> bool:
    return plan.from_time is not None and series_service._same_instant(
        plan.from_time, plan.to_time
    )


async def _put_at(
    db: AsyncSession,
    session: Session,
    new_time: datetime,
    new_end: datetime | None,
) -> None:
    """Stand one session at a new time, and ask its people again (D99).

    Its one slot becomes the new time, its sent-reminder records go so the
    poller reminds for the new time, and its answers are cleared: they were
    about the old one. Title, notes and everything else it is stay as they are.

    Moved to a time still to come, it has not been played yet, whatever the
    clock or an early recording said about the old time (#1636): it is
    confirmed again and has no start.
    """
    if session.status != SessionStatus.proposed:
        session.confirmed_time = new_time
        if new_time > datetime.now(timezone.utc):
            if session.status == SessionStatus.in_progress:
                session.status = SessionStatus.confirmed
            session.started_at = None
            session.auto_complete_skipped_at = None
    session.end_time = new_end
    existing = await db.execute(
        select(TimeSlot).where(TimeSlot.session_id == session.id)
    )
    for slot in existing.scalars().all():
        await db.delete(slot)
    db.add(TimeSlot(session_id=session.id, proposed_time=new_time))
    sent = await db.execute(
        select(SessionReminderSent).where(SessionReminderSent.session_id == session.id)
    )
    for row in sent.scalars().all():
        await db.delete(row)
    await clear_answers(db, session.id)
    session.updated_at = datetime.now(timezone.utc)


async def retime_series_sessions(
    db: AsyncSession,
    moves: list[tuple[Session, datetime, datetime | None]],
    campaign: Campaign | None,
    *,
    actor_id: uuid.UUID | None = None,
) -> None:
    """Move each session to its series' new time, and tell everyone (#1635).

    What moving one session by hand does (D99): the answers were about the old
    time, so they are cleared, and the confirmation notice goes out again.
    Commits before it queues, so a worker reads the new times.
    """
    was_playing = any(s.status == SessionStatus.in_progress for s, _, _ in moves)
    for session, new_time, new_end in moves:
        await _put_at(db, session, new_time, new_end)
    await db.commit()
    if was_playing:
        await _play_changed(db, moves[0][0].campaign_id)
    if campaign is None:
        return
    posts = Posts()
    for session, new_time, _ in moves:
        await _send_confirmation_notice(
            db, session, campaign, new_time, posts, actor_id=actor_id
        )
    await db.commit()
    await posts.send()


async def _apply_move(
    db: AsyncSession, plan: MovePlan, end_time: datetime | None
) -> None:
    """Carry out a ``MovePlan``. The caller commits and sends the notices.

    Occurrence dates change in two steps. ``(series_id,
    series_occurrence_date)`` is unique and checked row by row, so a walk where
    each session takes the date the next one is leaving would trip over itself
    part-way through a single flush. Clearing the changing dates first, then
    setting them, never holds two rows on one date.
    """
    changing = [(plan.session, plan.new_occurrence_date)] + [
        (m.session, m.new_occurrence_date) for m in plan.moves
    ]
    changing = [(s, d) for s, d in changing if s.series_occurrence_date != d]
    if changing:
        for s, _ in changing:
            s.series_occurrence_date = None
        await db.flush()
        for s, d in changing:
            s.series_occurrence_date = d

    await _put_at(db, plan.session, plan.to_time, end_time)
    for move in plan.moves:
        await _put_at(db, move.session, move.to_time, move.to_end)


async def update_session(
    db: AsyncSession,
    session: Session,
    data: SessionUpdate,
    *,
    actor_id: uuid.UUID | None = None,
) -> Session:
    """Apply only the provided fields to the session (partial update).

    See ``update_session_with_plan``, which this wraps for callers that do not
    need to know what a move did to the sessions after it.
    """
    updated, _ = await update_session_with_plan(db, session, data, actor_id=actor_id)
    return updated


async def update_session_with_plan(
    db: AsyncSession,
    session: Session,
    data: SessionUpdate,
    *,
    actor_id: uuid.UUID | None = None,
) -> tuple[Session, MovePlan | None]:
    """Apply only the provided fields to the session (partial update).

    Special handling:
    - proposed_times: sets the slots of a session that is not confirmed. Slots
      whose time is still offered are kept, with their votes, so offering one
      more time keeps every answer already given (D100). A pencilled-in session
      whose one time changes has been moved, and its soft answers are cleared
      (D99).
    - reschedule_time: moves a confirmed, in-progress or pencilled-in session,
      re-asks everyone, and in a series moves the sessions after it where they
      would collide (D99, #804). Returns the plan it carried out; None when
      nothing moved.
    - session_notes: saves the table note (D97), versioned, by *actor_id*
    - summary: a changed text is recorded as a ``gm_edit`` version, by
      *actor_id* (IS-379)
    - transcript: likewise, as a transcript version (#1491)
    """
    updates = data.model_dump(exclude_unset=True)
    # Not a field to apply — the caller's concurrency token, already checked by
    # the router before we got here (#403).
    updates.pop("expected_updated_at", None)
    # Nothing is written through the transcript's bin (#680). A GM reads a
    # binned transcript as null, so a form that sends that null back must not
    # turn "in the bin" into "gone"; the router has already refused new words.
    if session.transcript_trashed_at is not None:
        updates.pop("transcript", None)

    # In the story (#126): checked against the campaign's calendar, and the
    # sort numbers worked out, before anything else is written, so a date the
    # calendar refuses leaves the rest of the request unapplied. Only what the
    # request set is here (``exclude_unset``), so an explicit null clears.
    world = {k: updates.pop(k) for k in list(updates) if k.startswith("world_")}
    if world:
        from app.services import world_calendar_service

        defn = await world_calendar_service.get_definition(db, session.campaign_id)
        world_calendar_service.apply_session_dates(session, defn, world)

    # An end that is not after the start is refused before anything is written
    # (#1159). The start is the one this same request leaves the session with:
    # the move's target, the new single slot, or where it stands now. A vote
    # has no single start, so it is not checked. An end carried across a move
    # keeps its length and needs no check.
    if "end_time" in updates and updates["end_time"] is not None:
        if "reschedule_time" in updates:
            new_start = updates["reschedule_time"]
        elif session.confirmed_time is not None:
            new_start = session.confirmed_time
        elif updates.get("proposed_times") is not None:
            slots = updates["proposed_times"]
            new_start = slots[0] if len(slots) == 1 else None
        elif _is_pencilled(session):
            new_start = await _current_time(db, session)
        else:
            new_start = None
        check_end_after_start(new_start, updates["end_time"])

    # Handle proposed_times — the slots a vote or a pencilled-in session offers
    if "proposed_times" in updates:
        if session.status == SessionStatus.confirmed:
            raise ValueError("Use reschedule_time to change a confirmed session's time")
        proposed_times = updates.pop("proposed_times")
        existing = list(
            (
                await db.execute(
                    select(TimeSlot).where(TimeSlot.session_id == session.id)
                )
            )
            .scalars()
            .all()
        )
        wanted = list(proposed_times)
        if (
            _is_pencilled(session)
            and session.end_time is not None
            and "end_time" not in updates
            and len(existing) == 1
            and len(wanted) == 1
            and not series_service._same_instant(existing[0].proposed_time, wanted[0])
        ):
            # Its one time moved, so its end moves with it: left where it was it
            # would sit before the new start (#1159).
            updates["end_time"] = session.end_time + (
                wanted[0] - existing[0].proposed_time
            )
        kept = False
        for slot in existing:
            match = next(
                (
                    t
                    for t in wanted
                    if series_service._same_instant(slot.proposed_time, t)
                ),
                None,
            )
            if match is None:
                await db.delete(slot)
            else:
                wanted.remove(match)
                kept = True
        for t in wanted:
            db.add(TimeSlot(session_id=session.id, proposed_time=t))
        if _is_pencilled(session) and existing and not kept:
            # Its one time is a different time now: the soft answers were about
            # the old one (D99).
            await clear_answers(db, session.id)

    was_playing = session.status == SessionStatus.in_progress

    # Handle reschedule_time — move the session, and the series after it
    plan: MovePlan | None = None
    if "reschedule_time" in updates:
        new_time = updates.pop("reschedule_time")
        plan = await plan_move(db, session, new_time)
        if plan_is_noop(plan):
            plan = None
        else:
            if "end_time" in updates:
                end_time = updates.pop("end_time")
            elif session.end_time is not None and plan.from_time is not None:
                # Keep its length: an end time left where it was would now be
                # before the start (or hours after it).
                end_time = session.end_time + (plan.to_time - plan.from_time)
            else:
                end_time = session.end_time
            await _apply_move(db, plan, end_time)

    if "session_notes" in updates:
        # The old page's "Session notes" is the table note now (D97): the same
        # save as the notes panel's, versioned, with who. Not a column any
        # more, so it cannot be set like the fields below.
        from app.models.session_note import NOTE_TABLE
        from app.services import session_note_service

        await session_note_service.save(
            db,
            session,
            NOTE_TABLE,
            updates.pop("session_notes") or "",
            actor_id=actor_id or session.created_by,
            commit=False,
        )

    summary_before = session.summary
    transcript_before = session.transcript
    for field, value in updates.items():
        setattr(session, field, value)
    if "transcript" in updates and (updates["transcript"] or "") != (
        transcript_before or ""
    ):
        # So is the transcript's (#1491), the last five of them, on the same
        # rule: only when the words changed.
        from app.models.session_transcript_version import (
            SOURCE_GM_EDIT as TRANSCRIPT_SOURCE_GM_EDIT,
        )
        from app.services import transcript_versions

        await transcript_versions.record(
            db, session, source=TRANSCRIPT_SOURCE_GM_EDIT, created_by_id=actor_id
        )
    if "summary" in updates and (updates["summary"] or "") != (summary_before or ""):
        # A hand edit is a version too (D51, IS-379) — the one a regenerate
        # used to make unrecoverable. Only when the words changed: saving the
        # form with the summary untouched is not an edit of it.
        from app.models.session_summary_version import SOURCE_GM_EDIT
        from app.services import summary_versions

        summary_versions.record(
            db, session, source=SOURCE_GM_EDIT, created_by_id=actor_id
        )
    # Stamp the concurrency token from the wall clock rather than leaving it to
    # the column's `onupdate=func.now()` (#403). Postgres `now()` is
    # *transaction* start time, so two writes inside one transaction get
    # identical timestamps and the token stops distinguishing them — the same
    # trap migration d5e6f7a8b0c1 hit with `created_at`. `upsert_note` already
    # stamps explicitly for this reason.
    session.updated_at = datetime.now(timezone.utc)
    await db.commit()
    if was_playing and session.status != SessionStatus.in_progress:
        await _play_changed(db, session.campaign_id)

    if "summary" in updates:
        # Summary changed after the fact (GM hand-edit) — not the initial
        # transcription, so first_time=False skips the once-only recap email
        # and instead fires clear_wiki_suggestions: any bot proposals already
        # extracted from the old summary text are stale and must not survive
        # an edit unreviewed (#610).
        from app.services import post_session_tasks
        from app.services.summary_events import on_session_summary_available

        failed = await off_loop(
            on_session_summary_available,
            str(session.id),
            str(session.campaign_id),
            first_time=False,
        )
        # #380 — record what was queued (and what the broker refused) so the
        # session page can say which of the six post-session tasks are in
        # flight instead of showing nothing at all.
        await post_session_tasks.record_fanout(
            db, session.id, first_time=False, failed=failed
        )

    if plan is not None:
        campaign = await db.get(Campaign, session.campaign_id)
        if campaign:
            # Everyone is asked again about the new time (D99), with the notice
            # a confirmation sends — for this session and for each one the walk
            # moved. Reminders for the new times are delivered by the
            # poll_session_reminders beat task, as on confirmation. A
            # pencilled-in session has no time to announce; its answers are
            # cleared and Needs you asks again.
            posts = Posts()
            for moved in [session] + [m.session for m in plan.moves]:
                if moved.confirmed_time is not None:
                    await _send_confirmation_notice(
                        db,
                        moved,
                        campaign,
                        moved.confirmed_time,
                        posts,
                        actor_id=actor_id,
                    )
            await db.commit()
            await posts.send()

    refreshed = await get_session_with_slots(db, session.id)
    return refreshed, plan  # type: ignore[return-value]


def upsert_canonical_name(
    session: Session,
    *,
    category: str,
    prompt: str | None,
    selected_name: str,
    options: list | None = None,
) -> list[dict]:
    """Insert or replace a canonical name entry for a session."""
    normalized_category = category.strip().lower()
    normalized_prompt = (prompt or "").strip()
    normalized_name = selected_name.strip()
    serialized_options: list = []
    for opt in options or []:
        if hasattr(opt, "model_dump"):
            serialized_options.append(opt.model_dump())
        elif isinstance(opt, dict):
            serialized_options.append(opt)
        elif isinstance(opt, str) and opt.strip():
            serialized_options.append({"name": opt.strip(), "description": ""})
    updated_at = datetime.now(timezone.utc).isoformat()

    entry = {
        "category": normalized_category,
        "prompt": normalized_prompt,
        "selected_name": normalized_name,
        "options": serialized_options,
        "updated_at": updated_at,
    }

    current = list(session.canonical_names or [])
    replaced = False
    for index, existing in enumerate(current):
        if (
            isinstance(existing, dict)
            and existing.get("category") == normalized_category
            and (existing.get("prompt") or "").strip().lower()
            == normalized_prompt.lower()
        ):
            current[index] = entry
            replaced = True
            break

    if not replaced:
        current.append(entry)

    session.canonical_names = current
    return current


async def _hold(db: AsyncSession, session: Session) -> None:
    """Lock the session until the commit and read again what decides its next
    status, so of two people changing it at once the second sees what the first
    did (#1643)."""
    await db.refresh(
        session,
        attribute_names=[
            "status",
            "scheduling_mode",
            "confirmed_time",
            "end_time",
            "started_at",
            "vote_closes_at",
        ],
        with_for_update=True,
    )


async def cancel_session(
    db: AsyncSession,
    session: Session,
    by: User | None = None,
    reason: str | None = None,
) -> Session:
    """Mark the session as cancelled, saying why when the GM did (D101).

    Records the reason, when and by whom. Cancelling a session that was
    cancelled once before and put back overwrites that earlier record: the page
    has one "Why", the latest. The reason goes to the people told — the email
    and the bot's ``session_cancelled`` event (an additive ``reason``).
    """
    await _hold(db, session)
    if session.status == SessionStatus.cancelled:
        raise ValueError("Session is already cancelled")
    if session.status == SessionStatus.completed:
        # Everyone would be told that a game they played is off (#1643).
        raise ValueError("This session has been played, so it can’t be canceled.")
    reason = (reason or "").strip() or None
    session.vote_closes_at = None
    session.status = SessionStatus.cancelled
    session.cancel_reason = reason
    session.cancelled_at = datetime.now(timezone.utc)
    session.canceller = by
    session.cancelled_by_id = by.id if by is not None else None
    session.uncancelled_at = None
    # A cancelled session happened nowhere in the story (#126, C9).
    from app.services import turns_service, world_calendar_service

    world_calendar_service.clear_session_dates(session)
    await turns_service.clear(db, session)
    posts = Posts()
    campaign = await db.get(Campaign, session.campaign_id)
    if campaign:
        # In-app alongside the Discord post and the iTIP cancellation (#655).
        from app.models.notification import NotificationKind
        from app.services import notification_service

        await notification_service.notify_campaign(
            db,
            kind=NotificationKind.session_cancelled,
            campaign_id=campaign.id,
            subject_type="session",
            subject_id=session.id,
        )
        # Always queued (not just when bot-connected) — send_session_cancelled
        # also emails per-member calendar cancellations (issue #189), which
        # must fire regardless of Discord configuration. The task itself only
        # publishes the bot event when guild_id is set.
        bot_url = await settings_service.get_bot_url(db)
        bot_key = await settings_service.get_bot_api_key(db) or ""
        from app.tasks.reminder_tasks import send_session_cancelled

        posts.add(
            send_session_cancelled,
            str(session.id),
            str(session.campaign_id),
            campaign.name,
            display_title(session),
            campaign.guild_id or "",
            campaign.notification_channel_id or "",
            bot_url,
            bot_key,
            reason=reason or "",
            webhook_url=_effective_webhook(campaign) or "",
            post_extra={
                **session_facts(session, campaign),
                **(
                    {"cancelled_by": display_name(by)}
                    if display_name(by) is not None
                    else {}
                ),
                **(
                    {"confirmed_time": when_iso(session.confirmed_time)}
                    if session.confirmed_time is not None
                    else {}
                ),
            },
        )
    from app.services import shelf_service

    await shelf_service.prune_shelf_on_cancel(db, session)
    await db.commit()
    await posts.send()
    await _play_changed(db, session.campaign_id)
    return await get_session_with_slots(db, session.id)  # type: ignore[return-value]


#: D10 on the server (#731): the 409 for starting a recording on a session that
#: is neither confirmed nor being played.
RECORDING_NEEDS_A_PLAYABLE_SESSION = (
    "Recording is only for a session that is confirmed or being played."
)

#: Where a recording may start (D10).
RECORDABLE_STATUSES = (SessionStatus.confirmed, SessionStatus.in_progress)


@dataclass(frozen=True)
class RecordingRefusal:
    """Why a recording may not start yet (D10, D123): the 409's body.

    ``detail`` is the sentence a GM reads — on the web page, or in Discord,
    where the bot shows it as it is. ``starts_at`` and ``opens_at`` are the
    same moments as ISO times, for a page that wants to count down or say them
    in the reader's own zone; null when the session has no start time.
    """

    detail: str
    starts_at: datetime | None = None
    opens_at: datetime | None = None

    def body(self) -> dict:
        return {
            "detail": self.detail,
            "starts_at": self.starts_at.isoformat() if self.starts_at else None,
            "opens_at": self.opens_at.isoformat() if self.opens_at else None,
        }


def _session_name(session: Session) -> str:
    """ "Session 14" (D86), or the title for a session somehow without one."""
    if session.number is not None:
        return f"Session {session.number}"
    return session.title or "This session"


def _moment(moment: datetime, zone, now: datetime) -> str:
    """ "7:00 PM CDT", with the day as well when it is not today there: "7:00
    PM CDT on Fri 3 Oct". The bell's own clock and day (``notification_
    service``), so the product says a time one way; the zone's abbreviation
    because this sentence may be read in Discord by someone elsewhere (D17)."""
    from app.services.notification_service import _clock, _day

    local = moment.astimezone(zone)
    said = _clock(moment, zone)
    if local.date() != now.astimezone(zone).date():
        said = f"{said} on {_day(moment, zone)}"
    return said


def recording_refusal(
    session: Session, campaign: Campaign | None, now: datetime
) -> RecordingRefusal | None:
    """Whether a recording of *session* may start at *now*, and if not, why.

    * **D10** — only a confirmed session, or one being played.
    * **D123** — a confirmed one only from ``recording_start_window_minutes``
      before its confirmed time (default 30); from exactly that minute on, it
      may. A session being played can always record. A confirmed session with
      no confirmed time cannot be in any window, so it is refused too.

    The one check both ways in use — the web page's Start and Discord's
    ``/record start`` — so they cannot say different things.
    """
    if session.status not in RECORDABLE_STATUSES:
        return RecordingRefusal(RECORDING_NEEDS_A_PLAYABLE_SESSION)
    if session.status == SessionStatus.in_progress:
        return None
    name = _session_name(session)
    if session.confirmed_time is None:
        return RecordingRefusal(
            f"{name} has no start time yet, so recording has not opened. "
            "Set its time first."
        )
    minutes = (
        campaign.recording_start_window_minutes
        if campaign is not None
        else RECORDING_START_WINDOW_DEFAULT_MINUTES
    )
    starts = session.confirmed_time
    if starts.tzinfo is None:
        starts = starts.replace(tzinfo=timezone.utc)
    opens = starts - timedelta(minutes=minutes)
    if now >= opens:
        return None
    from app.services.notification_service import _zone

    zone = _zone(campaign.timezone if campaign is not None else None)
    return RecordingRefusal(
        f"{name} starts at {_moment(starts, zone, now)}. "
        f"Recording opens at {_moment(opens, zone, now)}.",
        starts_at=starts,
        opens_at=opens,
    )


async def _play_changed(db: AsyncSession, campaign_id: uuid.UUID) -> None:
    """A session of the campaign started or stopped being played: tell its
    Foundry link, if it has one, so the play record starts or stops capturing
    (#1382). Call after the commit. Never raises."""
    from app.services import foundry_play

    await foundry_play.nudge(db, campaign_id)


async def start_by_recording(
    db: AsyncSession, session_id: uuid.UUID
) -> tuple[SessionStatus, datetime | None] | None:
    """Starting the recording starts the session (D116, #731).

    A confirmed session becomes ``in_progress``, stamped ``started_at`` now; a
    session already in progress keeps the start it has. One a GM had moved back
    from completed starts afresh, so the clock counts from this recording and
    not from the evening that was already over (#1636). One conditional
    ``UPDATE``, so a session cancelled or completed while the bot was being
    asked is never pulled back into play. Commits.

    Returns the session's status and start afterwards, or None if it is gone.
    """
    now = datetime.now(timezone.utc)
    await db.execute(
        update(Session)
        .where(Session.id == session_id, Session.status == SessionStatus.confirmed)
        .values(
            status=SessionStatus.in_progress,
            started_at=case(
                (Session.auto_complete_skipped_at.is_not(None), now),
                else_=func.coalesce(Session.started_at, now),
            ),
            auto_complete_skipped_at=None,
        )
        # "fetch": a Session already loaded in this unit of work (the request's
        # own, from ``get_session_for_gm``) is brought up to date too.
        .execution_options(synchronize_session="fetch")
    )
    await db.commit()
    row = (
        await db.execute(
            select(Session.status, Session.started_at, Session.campaign_id).where(
                Session.id == session_id
            )
        )
    ).first()
    if row is None:
        return None
    if row[0] == SessionStatus.in_progress:
        # D209: hero points come back when a session starts being played
        # (once per session; a second Start changes nothing).
        from app.services import sheet_rest

        await sheet_rest.session_started_safely(db, row[2], session_id)
        await db.commit()
        await _play_changed(db, row[2])
    return (row[0], row[1])


async def complete_session(
    db: AsyncSession,
    session: Session,
) -> Session:
    """Mark a confirmed or in_progress session as completed (GM-initiated).

    Also fires the session_completed notification to the bot if applicable.
    """
    await _hold(db, session)
    if session.status not in (SessionStatus.confirmed, SessionStatus.in_progress):
        raise ValueError(
            f"Cannot complete a session with status '{session.status.value}'"
        )
    session.status = SessionStatus.completed
    from app.services import session_feedback_service, shelf_service, turns_service

    await turns_service.clear(db, session)
    posts = Posts()
    campaign = await db.get(Campaign, session.campaign_id)
    if campaign and campaign.guild_id:
        bot_url = await settings_service.get_bot_url(db)
        bot_key = await settings_service.get_bot_api_key(db) or ""
        from app.tasks.reminder_tasks import send_session_completed

        att_rows = (
            await db.execute(
                select(SessionAttendance, User)
                .join(User, User.id == SessionAttendance.user_id)
                .where(SessionAttendance.session_id == session.id)
            )
        ).all()
        attended_names = [
            (u.display_name_override or u.display_name)
            for sa_row, u in att_rows
            if sa_row.attended
        ]
        absent_names = [
            (u.display_name_override or u.display_name)
            for sa_row, u in att_rows
            if not sa_row.attended and sa_row.attended_set_at
        ]
        posts.add(
            send_session_completed,
            session_id=str(session.id),
            campaign_id=str(campaign.id),
            campaign_name=campaign.name,
            session_title=display_title(session),
            guild_id=campaign.guild_id,
            notification_channel_id=campaign.notification_channel_id or "",
            bot_url=bot_url,
            bot_key=bot_key,
            attended=attended_names,
            absent=absent_names,
            post_extra={
                **played_facts(session, campaign),
                # One star, one wish, asked in the channel too (#1255).
                **await session_feedback_service.discord_ask(db, session),
            },
        )

    await shelf_service.harvest_notes_on_complete(db, session)
    # One star, one wish: by email or DM to the players who asked for it
    # (D161, #736). Never the bell — Home asks.
    await session_feedback_service.notify_asked(db, session)
    await db.commit()
    await posts.send()
    await _play_changed(db, session.campaign_id)
    return await get_session_with_slots(db, session.id)  # type: ignore[return-value]


# ── Undoing a terminal transition (#416) ──────────────────────────────────────
#
# "Mark completed" and "Cancel" sat one click away from each other in the
# campaign view and neither could be taken back. A mis-click fired the Discord
# fan-out and left the session in a state no endpoint could leave, so the only
# repair was an UPDATE against the database — the exact class of
# manual-intervention stuck state this milestone exists to remove.
#
# What these deliberately do NOT do is pretend the side effects never happened.
# A message already delivered to Discord cannot be recalled, and gm_notes
# harvested from the shelf are now edited canon that a GM may have built on.
# Both are left alone and named in the docstrings, because a reversal that
# silently rewrote them would be a worse surprise than one that doesn't.


async def uncomplete_session(db: AsyncSession, session: Session) -> Session:
    """Move a completed session back to confirmed (GM-initiated).

    Recovers a mis-clicked "Mark completed". Two things stay done:

    - The completion notice already sent to Discord. Completing again posts a
      second one; that is honest, and better than a silent divergence between
      the channel and the app.
    - Notes harvested from the shelf into ``LoreEntry.gm_notes``. Those are
      plain text a GM may have since edited, so there is no safe automatic
      unmerge. ``harvest_notes_on_complete`` is idempotent per card, so
      completing again will not append them twice.

    When its time is already up, the clock would complete it again within five
    minutes, so it is marked for the poller to leave alone (#1636).
    """
    await _hold(db, session)
    if session.status != SessionStatus.completed:
        raise ValueError(
            f"Cannot un-complete a session with status '{session.status.value}'"
        )
    session.status = SessionStatus.confirmed
    now = datetime.now(timezone.utc)
    session.auto_complete_skipped_at = (
        now if session_clock.time_is_up(session, now) else None
    )
    await db.commit()
    return await get_session_with_slots(db, session.id)  # type: ignore[return-value]


async def uncancel_session(
    db: AsyncSession,
    session: Session,
    *,
    actor_id: uuid.UUID | None = None,
) -> Session:
    """Reinstate a cancelled session (GM-initiated).

    The status it returns to is reconstructed from the session itself rather
    than remembered: a session holding a ``confirmed_time`` was confirmed when
    it was cancelled, and one without it was still out for votes. Nothing
    records the prior status, and inventing a column to store it would be a
    migration in service of a guess.

    Everyone was told it was off, so everyone but ``actor_id`` is told it is
    back (#1635), the way they were told the first time: a confirmed session
    sends its confirmation notice again, with a fresh calendar invite, and a
    vote opens again with its clocks restarted and its votes kept. A session
    whose times have all passed tells nobody: there is nothing to turn up to.

    One thing stays done, for the same reasons as ``uncomplete_session``:

    - Carry-forward shelf cards pruned on cancel. Only cards that held no notes
      and originated elsewhere are removed, so nothing session-specific was
      lost — but they are not resurrected here, and the GM may need to re-pin.

    And one thing is kept on purpose: the cancellation itself (D101). "Why it
    was called off stays in its history", so the reason, ``cancelled_at`` and
    ``cancelled_by_id`` are left as they were, and ``uncancelled_at`` says the
    cancellation was undone.
    """
    await _hold(db, session)
    if session.status != SessionStatus.cancelled:
        raise ValueError(
            f"Cannot reinstate a session with status '{session.status.value}'"
        )
    session.status = (
        SessionStatus.confirmed
        if session.confirmed_time is not None
        else SessionStatus.proposed
    )
    now = datetime.now(timezone.utc)
    session.uncancelled_at = now
    # Also the invite's SEQUENCE: it has to be later than the cancellation's
    # for a calendar to put the event back.
    session.updated_at = now
    # Committed before anything is queued, so a worker that picks the notice
    # up at once doesn't read a session that is still canceled.
    await db.commit()

    posts = Posts()
    campaign = await db.get(Campaign, session.campaign_id)
    if campaign:
        if session.confirmed_time is not None:
            if session.confirmed_time > now:
                await _send_confirmation_notice(
                    db,
                    session,
                    campaign,
                    session.confirmed_time,
                    posts,
                    actor_id=actor_id,
                )
        else:
            ahead = await db.scalar(
                select(TimeSlot.id)
                .where(TimeSlot.session_id == session.id, TimeSlot.proposed_time > now)
                .limit(1)
            )
            if ahead is not None and session.scheduling_mode == SchedulingMode.vote:
                await _announce_vote(db, session, campaign, posts, actor_id=actor_id)
            elif ahead is not None:
                await _announce_pencilled(db, session, actor_id=actor_id)
        await db.commit()
        await posts.send()
    return await get_session_with_slots(db, session.id)  # type: ignore[return-value]


async def confirm_session(
    db: AsyncSession,
    session: Session,
    time_slot_id: uuid.UUID | None,
    *,
    actor_id: uuid.UUID | None = None,
) -> Session:
    """Confirm a proposed session, setting confirmed_time from the chosen slot.

    ``actor_id`` is the GM confirming by hand; auto-close passes none.
    """
    await _hold(db, session)
    if session.status != SessionStatus.proposed:
        raise ValueError(
            f"Cannot confirm a session with status '{session.status.value}'"
        )

    if time_slot_id is not None:
        result = await db.execute(
            select(TimeSlot).where(
                TimeSlot.id == time_slot_id,
                TimeSlot.session_id == session.id,
            )
        )
        slot = result.scalar_one_or_none()
        if slot is None:
            raise ValueError("Time slot not found for this session")
        confirmed_time = slot.proposed_time
    else:
        # vote mode must specify a slot; tentative auto-uses the single slot
        if session.scheduling_mode == SchedulingMode.vote:
            raise ValueError("Vote-mode sessions require a time_slot_id to confirm")
        result = await db.execute(
            select(TimeSlot).where(TimeSlot.session_id == session.id)
        )
        slots = result.scalars().all()
        if not slots:
            raise ValueError("No time slots found for this session")
        confirmed_time = slots[0].proposed_time

    session.vote_closes_at = None

    session.status = SessionStatus.confirmed
    session.confirmed_time = confirmed_time
    await db.flush()

    posts = Posts()
    campaign = await db.get(Campaign, session.campaign_id)
    if campaign:
        await _send_confirmation_notice(
            db, session, campaign, confirmed_time, posts, actor_id=actor_id
        )

    # Reminders are delivered by the poll_session_reminders beat task.
    await db.commit()
    await posts.send()
    return await get_session_with_slots(db, session.id)  # type: ignore[return-value]


async def reopen_session_for_voting(
    db: AsyncSession,
    session: Session,
    proposed_times: list[datetime],
) -> Session:
    """Put a session to a fresh vote.

    Three ways in, one flow:

    - **Back to voting** — a confirmed or in-progress session whose time fell
      through.
    - **Let the table vote instead** — a pencilled-in session (D100).
    - **Start the vote again** — a vote already open (Q-19). Before this it was
      a ``PATCH proposed_times``, which sent no ``vote_opened`` and left the
      auto-close and the reminder on the old vote's clock.

    Every way replaces the time slots — which deletes the votes on them, since
    a vote cascades with its slot — clears every "are you in?" answer (the vote
    replaces them; left in place they would carry over to whatever time the
    vote picks), switches the session to a proposed vote, and re-runs the flow
    a new vote-mode session gets: ``vote_opened`` to everyone, the auto-close,
    the non-responder reminder, and the Discord post. Two to five times; the
    router says so in the drawing's words.
    """
    await _hold(db, session)
    reopenable = session.status in (
        SessionStatus.confirmed,
        SessionStatus.in_progress,
    ) or (
        session.status == SessionStatus.proposed
        and session.scheduling_mode in (SchedulingMode.tentative, SchedulingMode.vote)
    )
    if not reopenable:
        raise ValueError(
            f"Cannot reopen a session with status '{session.status.value}' for voting"
        )
    if not 2 <= len(proposed_times) <= 5:
        raise VoteSizeError(
            MIN_VOTE_TIMES_MESSAGE
            if len(proposed_times) < 2
            else MAX_VOTE_TIMES_MESSAGE
        )

    session.vote_closes_at = None
    await clear_answers(db, session.id)
    # A fresh vote gets its nudge afresh.
    session.vote_reminder_sent_at = None
    session.all_voted_notified_at = None

    # Clear sent-reminder records so the poller treats this as a fresh session.
    sent = await db.execute(
        select(SessionReminderSent).where(SessionReminderSent.session_id == session.id)
    )
    for row in sent.scalars().all():
        await db.delete(row)

    # Replace the existing time slots with the new candidates.
    existing = await db.execute(
        select(TimeSlot).where(TimeSlot.session_id == session.id)
    )
    for slot in existing.scalars().all():
        await db.delete(slot)
    for t in proposed_times:
        db.add(TimeSlot(session_id=session.id, proposed_time=t))

    session.scheduling_mode = SchedulingMode.vote
    was_playing = session.status == SessionStatus.in_progress
    session.status = SessionStatus.proposed
    was_at, was_until = session.confirmed_time, session.end_time
    session.confirmed_time = None
    # Back to a vote means it has not been played after all (D116): a start
    # stamped by an early recording must not outlive the time it was for.
    session.started_at = None
    session.auto_complete_skipped_at = None
    await db.flush()

    posts = Posts()
    campaign = await db.get(Campaign, session.campaign_id)
    if campaign:
        # A fresh slate on an existing session is a vote opening, and the old
        # votes are gone with the old slots, so it goes to everyone (#655).
        await _announce_vote(db, session, campaign, posts)
        if was_at is not None:
            # The old time is no longer happening, so it comes out of the
            # calendars it was put in (#1635). Not ``send_session_cancelled``:
            # the session isn't canceled, and the poll above says the rest.
            from app.tasks.reminder_tasks import withdraw_calendar_invites

            posts.add(
                withdraw_calendar_invites,
                str(session.id),
                was_at.astimezone(timezone.utc).isoformat(),
                was_until.astimezone(timezone.utc).isoformat() if was_until else "",
            )

    await db.commit()
    await posts.send()
    if was_playing:
        await _play_changed(db, session.campaign_id)
    return await get_session_with_slots(db, session.id)  # type: ignore[return-value]


# ── Time slots ────────────────────────────────────────────────────────────────


async def get_next_confirmed_session(
    db: AsyncSession,
    campaign_id: uuid.UUID,
) -> Session | None:
    """Return the next upcoming confirmed session for a campaign, or None."""
    now = datetime.now(timezone.utc)
    result = await db.execute(
        select(Session)
        .where(
            Session.campaign_id == campaign_id,
            Session.status == SessionStatus.confirmed,
            Session.confirmed_time > now,
        )
        .order_by(Session.confirmed_time)
        .limit(1)
    )
    return result.scalar_one_or_none()


async def add_timeslot(
    db: AsyncSession,
    session: Session,
    proposed_time: datetime,
) -> TimeSlot:
    if session.status != SessionStatus.proposed:
        raise ValueError("Cannot add time slots to a non-proposed session")
    if session.scheduling_mode != SchedulingMode.vote:
        raise ValueError("Time slots can only be added to vote-mode sessions")

    current_count = await db.scalar(
        select(func.count()).where(TimeSlot.session_id == session.id)
    )
    if (current_count or 0) >= 5:
        raise ValueError("Vote-mode sessions support at most 5 time slots")

    slot = TimeSlot(session_id=session.id, proposed_time=proposed_time)
    db.add(slot)
    await db.commit()
    await db.refresh(slot)
    return slot


async def remove_timeslot(
    db: AsyncSession,
    session: Session,
    slot_id: uuid.UUID,
) -> None:
    if session.status != SessionStatus.proposed:
        raise ValueError("Cannot remove time slots from a non-proposed session")

    result = await db.execute(
        select(TimeSlot).where(
            TimeSlot.id == slot_id,
            TimeSlot.session_id == session.id,
        )
    )
    slot = result.scalar_one_or_none()
    if slot is None:
        raise ValueError("Time slot not found")

    await db.delete(slot)
    await db.commit()
