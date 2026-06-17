"""Session and time-slot business logic."""

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.campaign import Campaign
from app.models.session import AudioProcessingStatus, SchedulingMode, Session, SessionStatus
from app.models.session_attendance import SessionAttendance
from app.models.timeslot import TimeSlot
from app.models.transcript_feedback import TranscriptFeedback, TranscriptRating
from app.models.user import User
from app.schemas.session import (
    SessionCreate,
    SessionResponse,
    SessionUpdate,
    TranscriptFeedbackCounts,
)
from app.models.session_reminder_sent import SessionReminderSent
from app.services import settings_service


# ── Helpers ────────────────────────────────────────────────────────────────────

async def _effective_webhook(db: AsyncSession, campaign: Campaign) -> str | None:
    """Return the webhook URL to use: campaign-level, then admin-configured fallback."""
    return (
        campaign.discord_webhook_url
        or await settings_service.get_discord_webhook_fallback(db)
        or None
    )


async def _send_confirmation_notice(
    db: AsyncSession,
    session: Session,
    campaign: Campaign,
    confirmed_time: datetime,
) -> None:
    """Queue the immediate notification that a session has been confirmed."""
    from app.tasks.reminder_tasks import send_session_confirmed

    webhook_url = await _effective_webhook(db, campaign)
    use_bot = bool(campaign.guild_id)
    if not use_bot and not webhook_url:
        return

    bot_url = await settings_service.get_bot_url(db) or ""
    bot_key = await settings_service.get_bot_api_key(db) or ""
    send_session_confirmed.delay(
        str(session.id),
        campaign.name,
        session.title or "Untitled Session",
        confirmed_time.astimezone(timezone.utc).isoformat(),
        webhook_url or "",
        guild_id=campaign.guild_id or "",
        notification_channel_id=campaign.notification_channel_id or "",
        campaign_id=str(campaign.id),
        bot_url=bot_url,
        bot_key=bot_key,
    )


def _schedule_reminders(
    session: Session,
    campaign: Campaign,
    confirmed_time: datetime,
    webhook_url: str | None,
    bot_url: str = "",
    bot_key: str = "",
) -> list[str]:
    """Schedule Celery tasks and return the list of task IDs.

    Sends an immediate confirmation notice and schedules three timed reminders
    (7 days, 24 hours, 1 hour before the session) — skipping any whose ETA is
    already in the past.
    """
    # Import here to avoid circular imports at module load time
    from app.tasks.reminder_tasks import send_session_confirmed, send_session_reminder

    use_bot = bool(campaign.guild_id)
    if not use_bot and not webhook_url:
        return []

    task_ids: list[str] = []
    session_id = str(session.id)
    campaign_name = campaign.name
    session_title = session.title or "Untitled Session"
    confirmed_iso = confirmed_time.astimezone(timezone.utc).isoformat()

    # Immediate confirmation notification
    send_session_confirmed.delay(
        session_id,
        campaign_name,
        session_title,
        confirmed_iso,
        webhook_url or "",
        guild_id=campaign.guild_id or "",
        notification_channel_id=campaign.notification_channel_id or "",
        campaign_id=str(campaign.id),
        bot_url=bot_url,
        bot_key=bot_key,
    )

    # Timed reminders — use campaign-level offsets if set, otherwise default (7d/24h/1h)
    default_offsets_hours = [7 * 24, 24, 1]
    if campaign.reminder_offsets_minutes:
        reminder_hours_list = [m / 60 for m in campaign.reminder_offsets_minutes]
    else:
        reminder_hours_list = default_offsets_hours

    now = datetime.now(timezone.utc)
    for hours in reminder_hours_list:
        eta = confirmed_time.astimezone(timezone.utc) - timedelta(hours=hours)
        if eta <= now:
            continue  # already past — skip
        task = send_session_reminder.apply_async(
            args=[
                session_id,
                campaign_name,
                session_title,
                confirmed_iso,
                hours,
                webhook_url or "",
            ],
            kwargs={
                "guild_id": campaign.guild_id or "",
                "notification_channel_id": campaign.notification_channel_id or "",
                "campaign_id": str(campaign.id),
                "bot_url": bot_url,
                "bot_key": bot_key,
            },
            eta=eta,
        )
        task_ids.append(task.id)

    return task_ids


def _revoke_reminders(session: Session) -> None:
    """Cancel any pending Celery reminder tasks for the session."""
    if not session.celery_task_ids:
        return
    from app.tasks.celery_app import celery_app as _celery

    for task_id in session.celery_task_ids:
        _celery.control.revoke(task_id, terminate=True)
    session.celery_task_ids = None


def _schedule_vote_close(session: Session, campaign: Campaign) -> str | None:
    """Schedule the auto-close task for a vote-mode session.

    Returns the Celery task ID, or None if auto-close is not configured.
    """
    if not campaign.vote_auto_close_hours:
        return None

    from app.tasks.reminder_tasks import auto_close_voting

    now = datetime.now(timezone.utc)
    eta = now + timedelta(hours=campaign.vote_auto_close_hours)
    task = auto_close_voting.apply_async(args=[str(session.id)], eta=eta)
    return task.id


def _schedule_vote_nonresponder_reminder(session: Session) -> None:
    """Schedule the default-on one-time nudge for vote-mode non-responders."""
    from app.tasks.reminder_tasks import send_vote_nonresponders_reminder

    eta = datetime.now(timezone.utc) + timedelta(days=3)
    send_vote_nonresponders_reminder.apply_async(args=[str(session.id)], eta=eta)


def _revoke_vote_close(session: Session) -> None:
    """Cancel the pending vote auto-close task if one was scheduled."""
    if not session.vote_close_task_id:
        return
    from app.tasks.celery_app import celery_app as _celery

    _celery.control.revoke(session.vote_close_task_id, terminate=True)
    session.vote_close_task_id = None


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

    session = Session(
        campaign_id=campaign_id,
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

    campaign = await db.get(Campaign, campaign_id)
    if campaign:
        if is_direct:
            confirmed_time = session.confirmed_time
            if confirmed_time is not None:
                await _send_confirmation_notice(db, session, campaign, confirmed_time)
            # Reminders are delivered by the poll_session_reminders beat task.
            pass
        elif data.scheduling_mode == SchedulingMode.vote:
            bot_url = await settings_service.get_bot_url(db)
            bot_key = await settings_service.get_bot_api_key(db) or ""
            # Vote mode: schedule auto-close if configured
            task_id = _schedule_vote_close(session, campaign)
            if task_id:
                session.vote_close_task_id = task_id
            _schedule_vote_nonresponder_reminder(session)
            # Notify bot of proposed session if Discord routing is configured
            if campaign.guild_id:
                await db.flush()  # ensure time slots have IDs
                slots_result = await db.execute(
                    select(TimeSlot)
                    .where(TimeSlot.session_id == session.id)
                    .order_by(TimeSlot.created_at)
                )
                slot_ids = [str(s.id) for s in slots_result.scalars().all()]
                from app.tasks.reminder_tasks import send_session_proposed
                send_session_proposed.delay(
                    str(session.id),
                    str(campaign_id),
                    campaign.name,
                    session.title or "Untitled Session",
                    campaign.guild_id,
                    campaign.notification_channel_id or "",
                    slot_ids,
                    bot_url,
                    bot_key,
                )

    await db.commit()
    return await get_session_with_slots(db, session.id)  # type: ignore[return-value]


async def get_session(
    db: AsyncSession,
    session_id: uuid.UUID,
) -> Session | None:
    """Return a Session by primary key without eagerly loading its time slots."""
    result = await db.execute(select(Session).where(Session.id == session_id))
    return result.scalar_one_or_none()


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
) -> SessionResponse:
    """Build a SessionResponse from a Session ORM object.

    - Strips the full transcript for non-GMs.
    - Computes transcript_feedback_counts from the eagerly loaded relationship.
    - Serialises audio_processing_status as a string value or None.
    """
    counts: TranscriptFeedbackCounts | None = None
    if session.transcript_feedback:
        counts = TranscriptFeedbackCounts(
            accurate=sum(
                1 for f in session.transcript_feedback
                if f.rating == TranscriptRating.accurate
            ),
            issues=sum(
                1 for f in session.transcript_feedback
                if f.rating == TranscriptRating.issues
            ),
            wrong=sum(
                1 for f in session.transcript_feedback
                if f.rating == TranscriptRating.wrong
            ),
        )

    return SessionResponse(
        id=session.id,
        campaign_id=session.campaign_id,
        title=session.title,
        description=session.description,
        scheduling_mode=session.scheduling_mode,
        status=session.status,
        confirmed_time=session.confirmed_time,
        end_time=session.end_time,
        session_notes=session.session_notes,
        created_by=session.created_by,
        created_at=session.created_at,
        time_slots=list(session.time_slots),
        recording_url=session.recording_url,
        transcript=session.transcript if is_gm else None,
        summary=session.summary,
        canonical_names=session.canonical_names or [],
        transcript_updated_at=session.transcript_updated_at,
        audio_processing_status=(
            session.audio_processing_status.value
            if session.audio_processing_status is not None
            else None
        ),
        audio_processing_error=session.audio_processing_error,
        transcript_feedback_counts=counts,
    )


async def list_campaign_sessions(
    db: AsyncSession,
    campaign_id: uuid.UUID,
) -> list[Session]:
    """Return all sessions for a campaign, newest first.  Time slots are not loaded."""
    result = await db.execute(
        select(Session)
        .where(Session.campaign_id == campaign_id)
        .order_by(Session.created_at.desc())
    )
    return list(result.scalars().all())


async def update_session(
    db: AsyncSession,
    session: Session,
    data: SessionUpdate,
) -> Session:
    """Apply only the provided fields to the session (partial update).

    Special handling:
    - proposed_times: replaces all time slots on a non-confirmed session
    - reschedule_time: reschedules a confirmed session to a new time
    """
    updates = data.model_dump(exclude_unset=True)

    # Handle proposed_times — replace all existing slots
    if "proposed_times" in updates:
        if session.status == SessionStatus.confirmed:
            raise ValueError("Use reschedule_time to change a confirmed session's time")
        proposed_times = updates.pop("proposed_times")
        # Delete existing slots
        existing = await db.execute(
            select(TimeSlot).where(TimeSlot.session_id == session.id)
        )
        for slot in existing.scalars().all():
            await db.delete(slot)
        # Insert new slots
        for t in proposed_times:
            db.add(TimeSlot(session_id=session.id, proposed_time=t))

    # Handle reschedule_time — move a confirmed session
    rescheduled = False
    if "reschedule_time" in updates:
        new_time = updates.pop("reschedule_time")
        if session.status not in (SessionStatus.confirmed, SessionStatus.in_progress):
            raise ValueError("Session is not confirmed; use proposed_times to edit slots")
        session.confirmed_time = new_time
        # Update or replace the time slot that matches the old confirmed time
        existing = await db.execute(
            select(TimeSlot).where(TimeSlot.session_id == session.id)
        )
        for slot in existing.scalars().all():
            await db.delete(slot)
        db.add(TimeSlot(session_id=session.id, proposed_time=new_time))
        # Clear sent-reminder records so the poller re-fires at the new time.
        from app.models.session_reminder_sent import SessionReminderSent
        sent = await db.execute(
            select(SessionReminderSent).where(SessionReminderSent.session_id == session.id)
        )
        for row in sent.scalars().all():
            await db.delete(row)
        # Revoke old reminder tasks before committing.
        _revoke_reminders(session)
        rescheduled = True

    for field, value in updates.items():
        setattr(session, field, value)
    await db.commit()

    if "summary" in updates:
        from app.tasks.reminder_tasks import update_campaign_storyline
        update_campaign_storyline.delay(str(session.id))

    if rescheduled:
        from app.models.campaign import Campaign
        campaign = await db.get(Campaign, session.campaign_id)
        if campaign:
            webhook_url = await _effective_webhook(db, campaign)
            bot_url = await settings_service.get_bot_url(db) or ""
            bot_key = await settings_service.get_bot_api_key(db) or ""
            task_ids = _schedule_reminders(
                session,
                campaign,
                session.confirmed_time,
                webhook_url,
                bot_url=bot_url,
                bot_key=bot_key,
            )
            if task_ids:
                session.celery_task_ids = task_ids
                await db.commit()

    return await get_session_with_slots(db, session.id)  # type: ignore[return-value]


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
    for opt in (options or []):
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
            and (existing.get("prompt") or "").strip().lower() == normalized_prompt.lower()
        ):
            current[index] = entry
            replaced = True
            break

    if not replaced:
        current.append(entry)

    session.canonical_names = current
    return current


async def cancel_session(db: AsyncSession, session: Session) -> Session:
    """Mark the session as cancelled."""
    if session.status == SessionStatus.cancelled:
        raise ValueError("Session is already cancelled")
    _revoke_reminders(session)
    _revoke_vote_close(session)
    session.status = SessionStatus.cancelled
    campaign = await db.get(Campaign, session.campaign_id)
    if campaign and campaign.guild_id:
        bot_url = await settings_service.get_bot_url(db)
        bot_key = await settings_service.get_bot_api_key(db) or ""
        from app.tasks.reminder_tasks import send_session_cancelled
        send_session_cancelled.delay(
            str(session.id),
            str(session.campaign_id),
            campaign.name,
            session.title or "Untitled Session",
            campaign.guild_id,
            campaign.notification_channel_id or "",
            bot_url,
            bot_key,
        )
    await db.commit()
    return await get_session_with_slots(db, session.id)  # type: ignore[return-value]


async def complete_session(
    db: AsyncSession,
    session: Session,
) -> Session:
    """Mark a confirmed or in_progress session as completed (GM-initiated).

    Also fires the session_completed notification to the bot if applicable.
    """
    if session.status not in (SessionStatus.confirmed, SessionStatus.in_progress):
        raise ValueError(
            f"Cannot complete a session with status '{session.status.value}'"
        )
    session.status = SessionStatus.completed
    campaign = await db.get(Campaign, session.campaign_id)
    if campaign and campaign.guild_id:
        bot_url = await settings_service.get_bot_url(db)
        bot_key = await settings_service.get_bot_api_key(db) or ""
        from app.tasks.reminder_tasks import send_session_completed

        att_rows = (await db.execute(
            select(SessionAttendance, User)
            .join(User, User.id == SessionAttendance.user_id)
            .where(SessionAttendance.session_id == session.id)
        )).all()
        attended_names = [
            (u.display_name_override or u.display_name)
            for sa_row, u in att_rows if sa_row.attended
        ]
        absent_names = [
            (u.display_name_override or u.display_name)
            for sa_row, u in att_rows if not sa_row.attended
        ]
        send_session_completed.delay(
            session_id=str(session.id),
            campaign_id=str(campaign.id),
            campaign_name=campaign.name,
            session_title=session.title or "",
            guild_id=campaign.guild_id,
            notification_channel_id=campaign.notification_channel_id or "",
            bot_url=bot_url,
            bot_key=bot_key,
            attended=attended_names,
            absent=absent_names,
        )
    await db.commit()
    return await get_session_with_slots(db, session.id)  # type: ignore[return-value]


async def confirm_session(
    db: AsyncSession,
    session: Session,
    time_slot_id: uuid.UUID | None,
) -> Session:
    """Confirm a proposed session, setting confirmed_time from the chosen slot."""
    if session.status != SessionStatus.proposed:
        raise ValueError(f"Cannot confirm a session with status '{session.status.value}'")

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

    # Revoke any existing reminder/auto-close tasks before confirming
    _revoke_reminders(session)
    _revoke_vote_close(session)

    session.status = SessionStatus.confirmed
    session.confirmed_time = confirmed_time
    await db.flush()

    campaign = await db.get(Campaign, session.campaign_id)
    if campaign:
        await _send_confirmation_notice(db, session, campaign, confirmed_time)

    # Reminders are delivered by the poll_session_reminders beat task.
    await db.commit()
    return await get_session_with_slots(db, session.id)  # type: ignore[return-value]


async def reopen_session_for_voting(
    db: AsyncSession,
    session: Session,
    proposed_times: list[datetime],
) -> Session:
    """Move a confirmed/in-progress session back to a fresh vote.

    Used when a previously-scheduled session falls through and the GM wants
    the group to vote on a new time rather than the GM picking one directly.
    Replaces the time slots, switches scheduling_mode to vote, and re-runs
    the same proposal flow as creating a new vote-mode session.
    """
    if session.status not in (SessionStatus.confirmed, SessionStatus.in_progress):
        raise ValueError(
            f"Cannot reopen a session with status '{session.status.value}' for voting"
        )

    _revoke_reminders(session)
    _revoke_vote_close(session)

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
    session.status = SessionStatus.proposed
    session.confirmed_time = None
    await db.flush()

    campaign = await db.get(Campaign, session.campaign_id)
    if campaign:
        bot_url = await settings_service.get_bot_url(db)
        bot_key = await settings_service.get_bot_api_key(db) or ""
        task_id = _schedule_vote_close(session, campaign)
        if task_id:
            session.vote_close_task_id = task_id
        _schedule_vote_nonresponder_reminder(session)
        if campaign.guild_id:
            slots_result = await db.execute(
                select(TimeSlot)
                .where(TimeSlot.session_id == session.id)
                .order_by(TimeSlot.created_at)
            )
            slot_ids = [str(s.id) for s in slots_result.scalars().all()]
            from app.tasks.reminder_tasks import send_session_proposed
            send_session_proposed.delay(
                str(session.id),
                str(session.campaign_id),
                campaign.name,
                session.title or "Untitled Session",
                campaign.guild_id,
                campaign.notification_channel_id or "",
                slot_ids,
                bot_url,
                bot_key,
            )

    await db.commit()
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
