"""Session and time-slot business logic."""

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.campaign import Campaign
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_attendance import SessionAttendance
from app.models.timeslot import TimeSlot
from app.models.transcript_feedback import TranscriptRating
from app.models.user import User
from app.schemas.session import (
    SessionCreate,
    SessionResponse,
    SessionUpdate,
    TranscriptFeedbackCounts,
)
from app.models.session_reminder_sent import SessionReminderSent
from app.services import settings_service
from app.services.session_numbering import allocate_session_number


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
    """Queue the immediate notification that a session has been confirmed.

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
    )

    webhook_url = await _effective_webhook(db, campaign)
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

    campaign = await db.get(Campaign, campaign_id)
    if campaign:
        if is_direct:
            confirmed_time = session.confirmed_time
            if confirmed_time is not None:
                await _send_confirmation_notice(db, session, campaign, confirmed_time)
            # Reminders are delivered by the poll_session_reminders beat task.
            pass
        elif data.scheduling_mode == SchedulingMode.vote:
            # One row, not two (#655). A vote-mode session *is* an open vote
            # from the member's point of view, so ``vote_opened`` — which names
            # the thing to do and counts the options — says everything a
            # separate ``session_scheduled`` row would, and says it better.
            # ``session_scheduled`` is what a tentative session gets below,
            # where there is nothing to vote on.
            from app.models.notification import NotificationKind
            from app.services import notification_service

            await notification_service.notify_campaign(
                db,
                kind=NotificationKind.vote_opened,
                campaign_id=campaign_id,
                subject_type="session",
                subject_id=session.id,
                actor_id=creator.id,
            )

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
        else:
            # Tentative: a single proposed time, nobody to poll, not yet on.
            # "A new session" is the whole of what happened (#655).
            from app.models.notification import NotificationKind
            from app.services import notification_service

            await notification_service.notify_campaign(
                db,
                kind=NotificationKind.session_scheduled,
                campaign_id=campaign_id,
                subject_type="session",
                subject_id=session.id,
                actor_id=creator.id,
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
) -> SessionResponse:
    """Build a SessionResponse from a Session ORM object.

    - Strips the full transcript for non-GMs.
    - Computes transcript_feedback_counts from the eagerly loaded relationship.
    - Serialises audio_processing_status as a string value or None.
    - ``at_risk`` is the caller-computed quorum flag (see availability_service);
      it defaults False so callers that don't need it can omit it.
    - ``processing_wait`` is the provider-queue note (#356), passed in for the
      same reason as ``audio_permanent_deletion_at``: it lives in Redis, not on
      the row, and this function has no client. Defaulting it to None keeps the
      list endpoints — which would need one Redis read per session to fill it —
      exactly as they were.
    """
    counts: TranscriptFeedbackCounts | None = None
    if session.transcript_feedback:
        counts = TranscriptFeedbackCounts(
            accurate=sum(
                1
                for f in session.transcript_feedback
                if f.rating == TranscriptRating.accurate
            ),
            issues=sum(
                1
                for f in session.transcript_feedback
                if f.rating == TranscriptRating.issues
            ),
            wrong=sum(
                1
                for f in session.transcript_feedback
                if f.rating == TranscriptRating.wrong
            ),
        )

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
        created_by=session.created_by,
        created_at=session.created_at,
        series_id=session.series_id,
        series_occurrence_date=session.series_occurrence_date,
        time_slots=list(session.time_slots),
        recording_url=session.recording_url,
        transcript=session.transcript if is_gm else None,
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
        post_session_tasks=session.post_session_tasks,
        lore_generation_status=(
            session.lore_generation_status.value
            if session.lore_generation_status is not None
            else None
        ),
        lore_generation_error=session.lore_generation_error,
        lore_generation_progress_at=session.lore_generation_progress_at,
        # #118 erasure notices are a transparency notice for every member, and
        # the note text is deliberately anonymous ("Contributions from a former
        # member were removed on ..."). The stored dict also carries the erased
        # member's id, which would undo that anonymity for anyone reading the
        # API directly. Nothing renders it, so it does not leave the server.
        erasure_notes=[
            {k: v for k, v in note.items() if k != "member_user_id"}
            for note in (session.erasure_notes or [])
            if isinstance(note, dict)
        ],
        transcript_feedback_counts=counts,
        updated_at=session.updated_at,
        # Passed in rather than computed here (#402): the deadline depends on
        # the configured trash grace, and this function has no db handle.
        audio_permanent_deletion_at=audio_permanent_deletion_at,
        processing_wait=processing_wait,
        at_risk=at_risk,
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


async def update_session(
    db: AsyncSession,
    session: Session,
    data: SessionUpdate,
    *,
    actor_id: uuid.UUID | None = None,
) -> Session:
    """Apply only the provided fields to the session (partial update).

    Special handling:
    - proposed_times: replaces all time slots on a non-confirmed session
    - reschedule_time: reschedules a confirmed session to a new time
    - summary: a changed text is recorded as a ``gm_edit`` version, by
      *actor_id* (IS-379)
    """
    updates = data.model_dump(exclude_unset=True)
    # Not a field to apply — the caller's concurrency token, already checked by
    # the router before we got here (#403).
    updates.pop("expected_updated_at", None)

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
            raise ValueError(
                "Session is not confirmed; use proposed_times to edit slots"
            )
        session.confirmed_time = new_time
        # Update or replace the time slot that matches the old confirmed time
        existing = await db.execute(
            select(TimeSlot).where(TimeSlot.session_id == session.id)
        )
        for slot in existing.scalars().all():
            await db.delete(slot)
        db.add(TimeSlot(session_id=session.id, proposed_time=new_time))
        # Clear sent-reminder records so the poller re-fires at the new time.
        sent = await db.execute(
            select(SessionReminderSent).where(
                SessionReminderSent.session_id == session.id
            )
        )
        for row in sent.scalars().all():
            await db.delete(row)
        rescheduled = True

    summary_before = session.summary
    for field, value in updates.items():
        setattr(session, field, value)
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

    if "summary" in updates:
        # Summary changed after the fact (GM hand-edit) — not the initial
        # transcription, so first_time=False skips the once-only recap email
        # and instead fires clear_wiki_suggestions: any bot proposals already
        # extracted from the old summary text are stale and must not survive
        # an edit unreviewed (#610).
        from app.services import post_session_tasks
        from app.services.summary_events import on_session_summary_available

        failed = on_session_summary_available(
            str(session.id), str(session.campaign_id), first_time=False
        )
        # #380 — record what was queued (and what the broker refused) so the
        # session page can say which of the six post-session tasks are in
        # flight instead of showing nothing at all.
        await post_session_tasks.record_fanout(
            db, session.id, first_time=False, failed=failed
        )

    if rescheduled:
        campaign = await db.get(Campaign, session.campaign_id)
        if campaign and session.confirmed_time is not None:
            # Reminders for the new time are delivered by the
            # poll_session_reminders beat task, as on confirmation.
            await _send_confirmation_notice(
                db, session, campaign, session.confirmed_time
            )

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


async def cancel_session(db: AsyncSession, session: Session) -> Session:
    """Mark the session as cancelled."""
    if session.status == SessionStatus.cancelled:
        raise ValueError("Session is already cancelled")
    _revoke_vote_close(session)
    session.status = SessionStatus.cancelled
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

        send_session_cancelled.delay(
            str(session.id),
            str(session.campaign_id),
            campaign.name,
            session.title or "Untitled Session",
            campaign.guild_id or "",
            campaign.notification_channel_id or "",
            bot_url,
            bot_key,
        )
    from app.services import shelf_service

    await shelf_service.prune_shelf_on_cancel(db, session)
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
            if not sa_row.attended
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
    from app.services import shelf_service

    await shelf_service.harvest_notes_on_complete(db, session)
    await db.commit()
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
    """
    if session.status != SessionStatus.completed:
        raise ValueError(
            f"Cannot un-complete a session with status '{session.status.value}'"
        )
    session.status = SessionStatus.confirmed
    await db.commit()
    return await get_session_with_slots(db, session.id)  # type: ignore[return-value]


async def uncancel_session(db: AsyncSession, session: Session) -> Session:
    """Reinstate a cancelled session (GM-initiated).

    The status it returns to is reconstructed from the session itself rather
    than remembered: a session holding a ``confirmed_time`` was confirmed when
    it was cancelled, and one without it was still out for votes. Nothing
    records the prior status, and inventing a column to store it would be a
    migration in service of a guess.

    Two things stay done, for the same reasons as ``uncomplete_session``:

    - The cancellation notice, and the calendar cancellations emailed to
      members (#189). Members will need the new invite that reinstating sends
      on the next confirm.
    - Carry-forward shelf cards pruned on cancel. Only cards that held no notes
      and originated elsewhere are removed, so nothing session-specific was
      lost — but they are not resurrected here, and the GM may need to re-pin.
    """
    if session.status != SessionStatus.cancelled:
        raise ValueError(
            f"Cannot reinstate a session with status '{session.status.value}'"
        )
    session.status = (
        SessionStatus.confirmed
        if session.confirmed_time is not None
        else SessionStatus.proposed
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

    # Revoke any pending auto-close task before confirming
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
        # A fresh slate on an existing session is a vote opening, and the old
        # votes are gone with the old slots, so it goes to everyone (#655).
        from app.models.notification import NotificationKind
        from app.services import notification_service

        await notification_service.notify_campaign(
            db,
            kind=NotificationKind.vote_opened,
            campaign_id=campaign.id,
            subject_type="session",
            subject_id=session.id,
        )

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
