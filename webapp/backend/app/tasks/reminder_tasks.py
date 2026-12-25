"""Reminders and scheduling: votes, attendance, series, and the clock.

The jobs that run on a timetable for sessions that have not been played yet, or
that move a session on when its time comes. What they send goes out through
:mod:`app.tasks.announcement_tasks`.
"""

from datetime import date, datetime, timedelta, timezone
import logging
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.metrics import bot_event_delivery_failed_total
from app.models.campaign import Campaign
from app.models.session_series import SessionSeries
from app.services import campaign_service, wiki_links
from app.services.bot_post_facts import played_facts, rsvp_facts, session_facts
from app.services.bot_pubsub import publish_bot_event, session_url_extra, stamp_event_id
from app.services.session_label import display_title
from app.tasks.announcement_tasks import (
    _BACKENDS,
    _archived_so_stays_quiet,
    _post_bot_notification,
    send_session_completed,
)
from app.tasks.celery_app import celery_app


logger = logging.getLogger(__name__)


_VOTE_NONRESPONDER_DELAY = timedelta(days=3)
# How long after that the nudge may still go out, when the poll was away.
_VOTE_NONRESPONDER_WINDOW = timedelta(days=1)

# Rolling window that materialize_session_series looks ahead by. Occurrences are
# created only up to today + this many days, so the task is cheap and re-runs
# safely as time advances.
SERIES_MATERIALIZE_WINDOW_DAYS = 28

# When a campaign that never chose its reminders sends them: 7 days, 24 hours
# and 1 hour before. Campaign settings shows the same three
# (``DEFAULT_REMINDERS`` in ``CampaignSettingsGeneral.jsx``).
DEFAULT_REMINDER_OFFSETS_MINUTES = [7 * 24 * 60, 24 * 60, 60]

# How long a microphone recording that has gone quiet still counts as running
# (#1726): long enough for a lost connection to come back.
_MIC_STILL_FED = timedelta(minutes=30)


@celery_app.task(
    name="app.tasks.reminder_tasks.poll_votes",
)
def poll_votes() -> None:
    """Close the votes whose time is up, and nudge people who haven't voted.

    Runs every minute via Celery Beat. Both used to be messages held in the
    broker until they came due, so a lost broker lost them for good (#1673).
    They now follow from the session's own row: ``vote_closes_at``, and
    ``voting_opened_at`` with ``vote_reminder_sent_at``.
    """
    import asyncio

    asyncio.run(_poll_votes_async())


async def _poll_votes_async() -> None:
    from sqlalchemy import func, select

    from app.database import task_session
    from app.models.campaign import Campaign
    from app.models.session import SchedulingMode, Session, SessionStatus

    now = datetime.now(timezone.utc)
    open_vote = (
        Session.status == SessionStatus.proposed,
        Session.scheduling_mode == SchedulingMode.vote,
    )
    opened = func.coalesce(Session.voting_opened_at, Session.created_at)
    nudge_from = now - _VOTE_NONRESPONDER_DELAY
    async with task_session() as db:
        overdue = (
            await db.scalars(
                select(Session.id).where(*open_vote, Session.vote_closes_at <= now)
            )
        ).all()
        unanswered = (
            await db.scalars(
                select(Session.id)
                .join(Campaign, Campaign.id == Session.campaign_id)
                .where(
                    *open_vote,
                    Session.vote_reminder_sent_at.is_(None),
                    opened <= nudge_from,
                    opened > nudge_from - _VOTE_NONRESPONDER_WINDOW,
                    Campaign.deleted_at.is_(None),
                    Campaign.is_archived.is_(False),
                    Campaign.guild_id.is_not(None),
                    Campaign.notification_channel_id.is_not(None),
                )
            )
        ).all()

    # Closing first: a vote that has just closed needs no nudge.
    for session_ids, act in (
        (overdue, _auto_close_voting_async),
        (unanswered, _send_vote_nonresponders_reminder_async),
    ):
        for session_id in session_ids:
            try:
                await act(session_id)
            except Exception:
                logger.exception("poll_votes: skipped session=%s", session_id)


async def _auto_close_voting_async(session_id: uuid.UUID) -> None:
    """Close a time vote by confirming the time most people can make.

    Does nothing when the vote isn't due any more: the GM has confirmed or
    canceled the session, or started the vote again.
    """
    from sqlalchemy import func, select

    from app.database import task_session
    from app.models.notification import NotificationKind
    from app.models.session import SchedulingMode, Session, SessionStatus
    from app.models.timeslot import TimeSlot
    from app.models.vote import Availability, Vote
    from app.services import notification_service, session_service

    async with task_session() as db:
        # Locked, so a GM starting the vote again waits for this or is seen by it.
        session = await db.scalar(
            select(Session).where(Session.id == session_id).with_for_update(of=Session)
        )

        # Only act on vote-mode sessions still in proposed state
        if (
            session is None
            or session.status != SessionStatus.proposed
            or session.scheduling_mode != SchedulingMode.vote
        ):
            return
        if session.vote_closes_at is None or session.vote_closes_at > datetime.now(
            timezone.utc
        ):
            return

        # Confirming announces the session, so a campaign in the trash or the
        # archive keeps its vote open instead (#1592). The GM can still pick a
        # time by hand once the campaign is back.
        campaign = await campaign_service.get_live_campaign(db, session.campaign_id)
        if campaign is None or _archived_so_stays_quiet(
            campaign, "auto_close_voting", session.id
        ):
            session.vote_closes_at = None
            await db.commit()
            return

        # Times still to come, earliest first: a tie goes to the earliest.
        slots = (
            await db.scalars(
                select(TimeSlot)
                .where(
                    TimeSlot.session_id == session.id,
                    TimeSlot.proposed_time > datetime.now(timezone.utc),
                )
                .order_by(TimeSlot.proposed_time)
            )
        ).all()

        # One grouped aggregate for all slots (O(1) queries) instead of a vote
        # query per slot (see #96). Score = 2·yes + 1·maybe; assemble in Python.
        scores: dict[uuid.UUID, int] = {slot.id: 0 for slot in slots}
        counts_result = await db.execute(
            select(Vote.time_slot_id, Vote.availability, func.count())
            .where(Vote.time_slot_id.in_(list(scores)))
            .group_by(Vote.time_slot_id, Vote.availability)
        )
        for time_slot_id, availability, count in counts_result.all():
            if availability == Availability.yes:
                scores[time_slot_id] += 2 * count
            elif availability == Availability.maybe:
                scores[time_slot_id] += 1 * count

        # Closed once, whatever comes of it: an undecided vote is the GM's now.
        session.vote_closes_at = None

        best_slot = max(slots, key=lambda slot: scores[slot.id], default=None)
        if best_slot is None or scores[best_slot.id] == 0:
            # Nobody is free: no time is better than another, so the vote stays
            # open and the GMs are told (D405).
            await notification_service.notify_campaign(
                db,
                kind=NotificationKind.vote_undecided,
                campaign_id=session.campaign_id,
                subject_type="session",
                subject_id=session.id,
                gm_only=True,
            )
            await db.commit()
            return

        try:
            await session_service.confirm_session(db, session, best_slot.id)
        except ValueError:
            pass  # Already handled or cancelled concurrently


@celery_app.task(
    name="app.tasks.reminder_tasks.poll_session_reminders",
)
def poll_session_reminders() -> None:
    """Check for due reminders and deliver any that haven't been sent yet.

    Runs every minute via Celery Beat and is the only reminder delivery path.
    Uses the session_reminders_sent table as the idempotency record so reminders
    survive broker/worker restarts and are delivered once per offset. The
    publish comes before the commit, so a commit that fails can send one again.

    For each scheduled session, checks every configured reminder offset. If
    it came due since the poll before this one (``poll_heartbeat``) and no row
    exists in session_reminders_sent for that (session_id, offset_minutes) pair,
    delivers the reminder and inserts the row atomically. After an outage, only
    the nearest of a session's missed reminders is sent (#1638).
    """
    import asyncio

    asyncio.run(_poll_session_reminders_async())


_RECAP_EXCERPT_MAX_CHARS = 1024
_RECAP_MAX_THREADS = 5


def _truncate_recap_excerpt(text: str, limit: int = _RECAP_EXCERPT_MAX_CHARS) -> str:
    """Truncate *text* to at most *limit* chars for a Discord embed field.

    Breaks on the last word boundary under the limit and appends an ellipsis
    marker if anything was cut, so the excerpt never ends mid-word.
    """
    if len(text) <= limit:
        return text
    ellipsis = "…"
    cut = text[: max(0, limit - len(ellipsis))]
    last_space = cut.rfind(" ")
    if last_space > 0:
        cut = cut[:last_space]
    return cut.rstrip() + ellipsis


async def _build_reminder_recap(db, campaign, upcoming_session_id) -> dict:
    """Assemble the "Previously on..." recap block for the FINAL pre-session
    reminder only (#110).

    Returns ``{}`` when there is nothing to show — no session summary cleared
    for Discord exists yet for this campaign. Never logs summary or thread
    text, counts only.

    "Cleared" is ``app.services.discord_summary``'s rule (D96): approved by a
    GM, or already posted to the channel before D96. This used to read the
    audio's status instead — ``trashed`` or ``approved`` — as a stand-in for
    approval, which stopped meaning approval once "bin it once transcribed"
    started trashing audio the moment processing finished: an unreviewed
    summary could open the next session's reminder.

    ``open_threads`` is filtered to table-audience quest pages only (lane 8
    PR 4, #734) — the reminder is posted to the players' Discord channel, so
    a GM-only quest must never be included here.
    """
    from sqlalchemy import select

    from app.models.session import Session
    from app.services import quest_service
    from app.services.discord_summary import summary_cleared_for_discord_sql

    recap: dict = {}

    excerpt_result = await db.execute(
        select(Session)
        .where(
            Session.campaign_id == campaign.id,
            Session.id != upcoming_session_id,
            summary_cleared_for_discord_sql(),
            Session.summary.is_not(None),
            Session.summary != "",
        )
        .order_by(
            Session.confirmed_time.desc().nulls_last(),
            Session.created_at.desc(),
        )
        .limit(1)
    )
    previous_session = excerpt_result.scalars().first()
    if previous_session is not None and previous_session.summary:
        recap["recap_excerpt"] = _truncate_recap_excerpt(
            wiki_links.plain_text(previous_session.summary)
        )

    open_threads = await quest_service.list_open_quest_titles(
        db, campaign.id, limit=_RECAP_MAX_THREADS
    )
    if open_threads:
        recap["open_threads"] = open_threads

    logger.info(
        "reminder_recap: campaign=%s has_excerpt=%s thread_count=%d",
        campaign.id,
        bool(recap.get("recap_excerpt")),
        len(open_threads),
    )

    return recap


async def _send_due_reminder(db, session_id, now, window_start, window_end) -> None:
    """Send one session the reminder that is due in the window, if one is.

    Raises only for something wrong with this session or its campaign; the
    poll contains that, so the sessions after it are still reminded (#1654).
    """
    from datetime import timedelta, timezone

    from sqlalchemy.exc import IntegrityError

    from app.models.notification import NotificationKind
    from app.models.session import Session
    from app.models.session_reminder_sent import SessionReminderSent
    from app.services import notification_service, poll_heartbeat
    from app.services.session_service import _effective_webhook

    session = await db.get(Session, session_id)
    if session is None:
        return
    campaign_id = session.campaign_id
    campaign = await campaign_service.get_live_campaign(db, campaign_id)
    if not campaign:
        return
    # Before the SessionReminderSent claim below, not after: an archived
    # campaign must not burn the marker, so a campaign un-archived while
    # a reminder is still inside its window still delivers it.
    if _archived_so_stays_quiet(campaign, "poll_session_reminders", session.id):
        return

    # Null is a campaign that never chose, and has the usual three. An
    # empty list is a GM who removed every one (#1638).
    offsets_minutes: list[int] = (
        DEFAULT_REMINDER_OFFSETS_MINUTES
        if campaign.reminder_offsets_minutes is None
        else campaign.reminder_offsets_minutes
    )
    if not offsets_minutes:
        return
    # The "Previously on..." recap (#110) is attached only to the FINAL
    # (smallest-offset) reminder, so players see it once, right before
    # the session — not on every reminder for the same session.
    final_offset_minutes = min(offsets_minutes)

    webhook_url = _effective_webhook(campaign) if not campaign.guild_id else None

    confirmed_time = (
        session.confirmed_time.replace(tzinfo=timezone.utc)
        if session.confirmed_time.tzinfo is None
        else session.confirmed_time.astimezone(timezone.utc)
    )

    due = sorted(
        offset
        for offset in set(offsets_minutes)
        if window_start <= confirmed_time - timedelta(minutes=offset) <= window_end
    )
    if not due:
        return

    # Claim each due reminder atomically. In savepoints, so a reminder
    # already sent (every poll after the first, inside the window)
    # undoes this insert and nothing else: ``db.rollback()`` here
    # expired every loaded row and the log line below then ended the
    # poll (#1115).
    claimed: list[int] = []
    for offset_minutes in due:
        try:
            async with db.begin_nested():
                db.add(
                    SessionReminderSent(
                        session_id=session_id,
                        offset_minutes=offset_minutes,
                    )
                )
                await db.flush()
        except IntegrityError:
            logger.info(
                "poll_session_reminders: already sent session=%s offset=%d min",
                session_id,
                offset_minutes,
            )
            continue
        claimed.append(offset_minutes)

    # Only the nearest is sent. Two are due at once after an outage, or
    # when they are minutes apart, and the further one then says
    # nothing the nearer one doesn't.
    offset_minutes = due[0]
    passed_over = [offset for offset in claimed if offset != offset_minutes]
    if passed_over:
        logger.info(
            "poll_session_reminders: session=%s offsets %s min not sent, "
            "a nearer reminder is due",
            session_id,
            passed_over,
        )
    if offset_minutes not in claimed:
        await db.commit()
        return

    # On time, the reminder says the time the GM chose. Late, after an
    # outage, it says what is really left.
    late = now - (confirmed_time - timedelta(minutes=offset_minutes))
    if late <= poll_heartbeat.USUAL_LOOK_BACK:
        hours_until = offset_minutes / 60
    else:
        minutes_left = (confirmed_time - now).total_seconds() / 60
        hours_until = max(1, round(minutes_left)) / 60
    session_id_str = str(session.id)
    confirmed_iso = confirmed_time.isoformat()
    title = display_title(session)

    # Only the FINAL (smallest-offset) reminder ever carries a recap,
    # and only when the campaign has opted in. For every other
    # offset this stays {}, so the published payload is unchanged.
    recap: dict = {}
    if offset_minutes == final_offset_minutes and campaign.recap_in_reminder:
        recap = await _build_reminder_recap(db, campaign, session.id)

    try:
        # Every member, by email or DM per their own settings —
        # and by email by default where the campaign has no
        # Discord channel (D153). Beside the channel post, never
        # instead of it. Only the last reminder before the session
        # goes in the bell; the earlier ones are delivered only.
        await notification_service.notify_campaign(
            db,
            kind=NotificationKind.session_reminder,
            campaign_id=campaign.id,
            subject_type="session",
            subject_id=session.id,
            in_bell=offset_minutes == final_offset_minutes,
        )
        if campaign.guild_id:
            # "Who's in" and Where (lane 10, EX-026), read before
            # the publish so a failure to read them is a failure
            # of the reminder's facts, never of the reminder.
            try:
                post_facts = {
                    **session_facts(session, campaign),
                    **await rsvp_facts(db, session.id, campaign.id),
                }
            except Exception as exc:
                logger.warning(
                    "poll_session_reminders: no RSVP line for session=%s: %s",
                    session.id,
                    exc,
                )
                post_facts = session_facts(session, campaign)
            try:
                publish_bot_event(
                    {
                        "event_type": "session_reminder",
                        "session_id": session_id_str,
                        "campaign_id": str(campaign.id),
                        "guild_id": campaign.guild_id,
                        "channel_id": campaign.notification_channel_id or "",
                        "extra": {
                            **post_facts,
                            "confirmed_time": confirmed_iso,
                            "hours_until": hours_until,
                            "campaign_name": campaign.name,
                            **recap,
                            **session_url_extra(session_id_str),
                        },
                    },
                )
            except Exception as exc:
                bot_event_delivery_failed_total.inc()
                logger.warning(
                    "poll_session_reminders: bot notify failed, falling back to webhook "
                    "(session=%s offset=%d min): %s",
                    session.id,
                    offset_minutes,
                    exc,
                )
                if webhook_url is None:
                    webhook_url = _effective_webhook(campaign)
                if webhook_url:
                    for backend in _BACKENDS:
                        backend.send_reminder(
                            campaign_name=campaign.name,
                            session_title=title,
                            confirmed_time=confirmed_time,
                            hours_until=hours_until,
                            webhook_url=webhook_url,
                        )
        elif webhook_url:
            for backend in _BACKENDS:
                backend.send_reminder(
                    campaign_name=campaign.name,
                    session_title=title,
                    confirmed_time=confirmed_time,
                    hours_until=hours_until,
                    webhook_url=webhook_url,
                )

        await db.commit()
        logger.info(
            "poll_session_reminders: delivered session=%s offset=%d min",
            session_id,
            offset_minutes,
        )
    except Exception as exc:
        # The whole transaction, which is this reminder's claim and
        # its notifications and nothing else (every reminder before
        # it was committed or left nothing behind): the claim goes,
        # so the next poll inside the window tries it again.
        await db.rollback()
        logger.error(
            "poll_session_reminders: failed to deliver session=%s offset=%d min: %s",
            session_id,
            offset_minutes,
            exc,
        )


async def _poll_session_reminders_async() -> None:
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import select
    from sqlalchemy.exc import InterfaceError, OperationalError

    from app.database import task_session
    from app.models.session import Session, SessionStatus
    from app.services import poll_heartbeat

    now = datetime.now(timezone.utc)
    # Look ahead 30 seconds to tolerate beat scheduler drift, and back to the
    # last poll, so what came due while the scheduler was away is still sent.
    window_start = await poll_heartbeat.look_back_to(
        poll_heartbeat.SESSION_REMINDERS, now
    )
    window_end = now + timedelta(seconds=30)

    async with task_session() as db:
        # Fetch all scheduled sessions that have a confirmed_time in the
        # future: a reminder is never sent once its session has started,
        # however late the poll is.  in_progress is
        # included because a session rescheduled after it started keeps that
        # status while its confirmed_time moves back into the future.
        result = await db.execute(
            select(Session).where(
                Session.status.in_(
                    (SessionStatus.confirmed, SessionStatus.in_progress)
                ),
                Session.confirmed_time > now,
            )
        )
        # Ids, not the rows: a delivery that fails rolls the transaction back,
        # which expires every row this session has loaded, and reading an
        # expired row's column outside ``await`` raises MissingGreenlet and
        # ends the whole poll (#1115). Each session is read by id as its turn
        # comes: no query while the row is fresh, one after a rollback.
        session_ids = [row.id for row in result.scalars().all()]

        for session_id in session_ids:
            try:
                await _send_due_reminder(db, session_id, now, window_start, window_end)
            except (OperationalError, InterfaceError, OSError):
                # The database, not this session. The poll fails, so the next
                # one looks back to the last that finished.
                raise
            except Exception:
                await db.rollback()
                logger.exception(
                    "poll_session_reminders: skipped session=%s", session_id
                )

    await poll_heartbeat.finished(poll_heartbeat.SESSION_REMINDERS, now)


@celery_app.task(
    name="app.tasks.reminder_tasks.poll_rsvp_nudges",
)
def poll_rsvp_nudges() -> None:
    """Nudge the people who have not answered, once, a campaign-set time before (D303).

    Runs every minute via Celery Beat. For each confirmed, upcoming session in
    a campaign whose ``rsvp_nudge_minutes`` is set (NULL is off), it sends the
    nudge when ``confirmed_time - rsvp_nudge_minutes`` came due since the poll
    before this one, so a session confirmed after that moment is not nudged
    late. The once-only marker and the 12-hour limit are claimed in
    ``rsvp_nudge_service.send_nudge``; this poll does not touch the scheduled
    reminders.
    """
    import asyncio

    asyncio.run(_poll_rsvp_nudges_async())


async def _poll_rsvp_nudges_async() -> None:
    from sqlalchemy import select

    from app.database import task_session
    from app.models.session import Session, SessionStatus
    from app.services import poll_heartbeat, rsvp_nudge_service

    now = datetime.now(timezone.utc)
    # The reminder poller's window: a little ahead for beat drift, and back to
    # the last poll.
    window_start = await poll_heartbeat.look_back_to(poll_heartbeat.RSVP_NUDGES, now)
    window_end = now + timedelta(seconds=30)

    async with task_session() as db:
        # Ids, and each session read by id as its turn comes (#1115).
        session_ids = [
            row.id
            for row in (
                await db.execute(
                    select(Session).where(
                        Session.status == SessionStatus.confirmed,
                        Session.confirmed_time > now,
                    )
                )
            )
            .scalars()
            .all()
        ]

        for session_id in session_ids:
            session = await db.get(Session, session_id)
            if session is None or session.confirmed_time is None:
                continue
            campaign = await campaign_service.get_live_campaign(db, session.campaign_id)
            if campaign is None or campaign.rsvp_nudge_minutes is None:
                continue
            if _archived_so_stays_quiet(campaign, "poll_rsvp_nudges", session.id):
                continue
            confirmed_time = (
                session.confirmed_time.replace(tzinfo=timezone.utc)
                if session.confirmed_time.tzinfo is None
                else session.confirmed_time.astimezone(timezone.utc)
            )
            eta = confirmed_time - timedelta(minutes=campaign.rsvp_nudge_minutes)
            if not (window_start <= eta <= window_end):
                continue
            try:
                result = await rsvp_nudge_service.send_nudge(
                    db, session, campaign, automatic=True, now=now
                )
            except rsvp_nudge_service.NudgeRefused as exc:
                logger.info(
                    "poll_rsvp_nudges: not sent for session=%s: %s", session_id, exc
                )
                continue
            except Exception as exc:
                await db.rollback()
                logger.error(
                    "poll_rsvp_nudges: failed for session=%s: %s", session_id, exc
                )
                continue
            if result is None:
                logger.info("poll_rsvp_nudges: already sent session=%s", session_id)
            else:
                logger.info(
                    "poll_rsvp_nudges: reminded %d by %s for session=%s",
                    result.reminded,
                    result.via,
                    session_id,
                )

    await poll_heartbeat.finished(poll_heartbeat.RSVP_NUDGES, now)


@celery_app.task(
    name="app.tasks.reminder_tasks.poll_session_at_risk",
)
def poll_session_at_risk() -> None:
    """Warn GMs when a confirmed session's likely attendance is below quorum.

    Runs every 5 minutes via Celery Beat. For each confirmed, upcoming session
    on a campaign with a quorum set, evaluates likely attendance and — if the
    session is at risk and no marker exists for the current (session_id,
    confirmed_time) pair — tells the GMs once and records the marker. A
    reschedule changes confirmed_time, producing a new key that re-arms the
    warning once more.

    "Tells the GMs" is D151 (#736): a ``session_at_risk`` notification in each
    GM's bell, delivered by DM or email per their own settings, and a post in
    the campaign's channel **only** when no GM of the campaign can get it by
    DM. It used to be the channel post alone, which warned the whole table
    about something only a GM can act on and never warned the GM of a campaign
    without Discord — which is why this runs for campaigns with no guild too.
    """
    import asyncio

    asyncio.run(_poll_session_at_risk_async())


async def _poll_session_at_risk_async() -> None:
    from datetime import datetime, timezone

    from sqlalchemy import select
    from sqlalchemy.exc import IntegrityError

    from app.database import task_session
    from app.models.notification import NotificationKind
    from app.models.session import Session, SessionStatus
    from app.models.session_at_risk_notified import SessionAtRiskNotified
    from app.services import notification_service, notification_settings_service
    from app.services.availability_service import evaluate_session_at_risk

    now = datetime.now(timezone.utc)

    async with task_session() as db:
        # Ids, and each session read by id as its turn comes, for the reason
        # given in ``_poll_session_reminders_async`` (#1115).
        session_ids = [
            row.id
            for row in (
                await db.execute(
                    select(Session).where(
                        Session.status == SessionStatus.confirmed,
                        Session.confirmed_time > now,
                    )
                )
            )
            .scalars()
            .all()
        ]

        for session_id in session_ids:
            session = await db.get(Session, session_id)
            if session is None:
                continue
            campaign = await campaign_service.get_live_campaign(db, session.campaign_id)
            # Only campaigns with a quorum configured can be at risk. With or
            # without Discord (D151): the GMs' bell is where it lands first.
            if not campaign or campaign.quorum_min_players is None:
                continue
            if _archived_so_stays_quiet(campaign, "poll_session_at_risk", session.id):
                continue

            at_risk, likely_attendance, quorum = await evaluate_session_at_risk(
                db, session
            )
            if not at_risk:
                continue

            confirmed_time = (
                session.confirmed_time.replace(tzinfo=timezone.utc)
                if session.confirmed_time.tzinfo is None
                else session.confirmed_time.astimezone(timezone.utc)
            )

            # Claim the (session_id, confirmed_time) marker atomically — an
            # existing row means this exact time was already warned about.
            # In a savepoint: "already warned" is what every poll after the
            # first finds, and it must undo this insert and nothing else.
            # ``db.rollback()`` here expired every loaded row, and the log
            # line below then ended the poll for every session after (#1115).
            try:
                async with db.begin_nested():
                    db.add(
                        SessionAtRiskNotified(
                            session_id=session_id,
                            confirmed_time=confirmed_time,
                        )
                    )
                    await db.flush()
            except IntegrityError:
                logger.info(
                    "poll_session_at_risk: already warned session=%s time=%s",
                    session_id,
                    confirmed_time.isoformat(),
                )
                continue

            try:
                await notification_service.notify_campaign(
                    db,
                    kind=NotificationKind.session_at_risk,
                    campaign_id=campaign.id,
                    subject_type="session",
                    subject_id=session.id,
                    gm_only=True,
                )
                # The whole table's channel only when no GM can be told
                # privately (D151).
                to_channel = bool(
                    campaign.guild_id
                ) and not await notification_settings_service.gms_reachable_by_dm(
                    db, campaign.id
                )
                if to_channel:
                    publish_bot_event(
                        {
                            "event_type": "session_at_risk",
                            "session_id": str(session.id),
                            "campaign_id": str(campaign.id),
                            "guild_id": campaign.guild_id,
                            "channel_id": campaign.notification_channel_id or "",
                            "extra": {
                                **session_facts(session, campaign),
                                "campaign_name": campaign.name,
                                "confirmed_time": confirmed_time.isoformat(),
                                "likely_attendance": likely_attendance,
                                "quorum": quorum,
                                **session_url_extra(session.id),
                            },
                        },
                    )
                await db.commit()
                logger.info(
                    "poll_session_at_risk: warned session=%s likely=%d quorum=%s "
                    "channel=%s",
                    session_id,
                    likely_attendance,
                    quorum,
                    to_channel,
                )
            except Exception as exc:
                # Roll back the marker so the warning re-arms on the next run.
                # This expires ``session`` and ``campaign``: nothing below
                # reads them, and the next session is read afresh (#1115).
                await db.rollback()
                bot_event_delivery_failed_total.inc()
                logger.error(
                    "poll_session_at_risk: failed to publish session=%s: %s",
                    session_id,
                    exc,
                )


@celery_app.task(
    name="app.tasks.reminder_tasks.close_line_of_the_night_votes",
)
def close_line_of_the_night_votes() -> None:
    """Close the line-of-the-night votes whose window has ended (#1191).

    Runs on a schedule (every 5 minutes via Celery Beat). A session in a
    campaign where the table votes, approved three or more days ago, whose vote
    has not been closed yet, gets ``line_vote_closed_at`` stamped (at the moment
    the window ended) and, if one highlight has strictly the most votes, that
    highlight stored as the line of the night. A tie or no votes stores nothing:
    the GM picks. Idempotent: a closed session is not selected again.
    """
    import asyncio

    asyncio.run(_close_line_of_the_night_votes_async())


async def _close_line_of_the_night_votes_async() -> int:
    from datetime import datetime, timezone

    from sqlalchemy import select

    from app.database import task_session
    from app.models.campaign import Campaign
    from app.models.session import Session
    from app.services import line_of_the_night as lotn

    now = datetime.now(timezone.utc)
    closed = 0
    async with task_session() as db:
        rows = (
            (
                await db.execute(
                    select(Session)
                    .join(Campaign, Campaign.id == Session.campaign_id)
                    .where(
                        Campaign.line_of_the_night_mode == "vote",
                        Campaign.deleted_at.is_(None),
                        Session.content_approved_at.is_not(None),
                        Session.content_approved_at <= now - lotn.VOTE_WINDOW,
                        Session.line_vote_closed_at.is_(None),
                    )
                )
            )
            .scalars()
            .all()
        )
        for session in rows:
            await lotn.finalise(db, session, closed_at=lotn.closes_at(session))
            closed += 1
        await db.commit()
    return closed


@celery_app.task(
    name="app.tasks.reminder_tasks.auto_complete_sessions",
)
def auto_complete_sessions() -> None:
    """Advance session statuses based on the current time.

    Runs on a schedule (every 5 minutes via Celery Beat).

    Transitions:
    - confirmed  → in_progress  when confirmed_time has passed
    - in_progress → completed   when its time is up
                                (``session_clock.time_is_up``) and nothing is
                                still recording it

    A session its GM moved back from completed after its time was up is left
    alone (``auto_complete_skipped_at``, #1636).
    """
    import asyncio

    asyncio.run(_auto_complete_sessions_async())


async def _auto_complete_sessions_async() -> None:
    """Each session on its own (#1636): read again under a lock when its turn
    comes, and committed before the next, so one that fails, or that its GM is
    changing at that moment, holds up nobody else's."""
    from sqlalchemy import select

    from app.database import task_session
    from app.models.session import Session, SessionStatus

    now = datetime.now(timezone.utc)
    recording_now: dict[str, str | None] = {}

    async with task_session() as db:

        async def candidates(*where) -> list:
            return list(
                await db.scalars(
                    select(Session.id)
                    .where(Session.auto_complete_skipped_at.is_(None), *where)
                    .order_by(Session.confirmed_time)
                )
            )

        for step, ids in (
            (
                _start_by_the_clock,
                await candidates(
                    Session.status == SessionStatus.confirmed,
                    Session.confirmed_time < now,
                ),
            ),
            (_complete_by_the_clock, None),
        ):
            if ids is None:  # asked for now, so it includes the ones just started
                ids = await candidates(Session.status == SessionStatus.in_progress)
            for session_id in ids:
                try:
                    await step(db, session_id, now, recording_now)
                except Exception:  # noqa: BLE001 - the others still get their turn
                    logger.exception(
                        "auto_complete_sessions: %s failed session=%s",
                        step.__name__,
                        session_id,
                    )
                    if not db.is_active:
                        await db.rollback()


async def _locked_session(db, session_id):
    """The session as it is now, locked until the next commit."""
    from sqlalchemy import select

    from app.models.session import Session

    return await db.scalar(
        select(Session)
        .where(Session.id == session_id)
        .with_for_update(of=Session)
        .execution_options(populate_existing=True)
    )


async def _start_by_the_clock(db, session_id, now, recording_now) -> None:
    from app.models.session import SessionStatus
    from app.services import foundry_play, sheet_rest

    async with db.begin_nested():
        session = await _locked_session(db, session_id)
        if (
            session is None
            or session.status != SessionStatus.confirmed
            or session.auto_complete_skipped_at is not None
            or session.confirmed_time is None
            or session.confirmed_time >= now
        ):
            return
        session.status = SessionStatus.in_progress
        # D116: when it began. The confirmed time, not ``now`` — this runs
        # every five minutes, and the session was due at its time, not at
        # whichever minute the poller happened to notice.
        if session.started_at is None:
            session.started_at = session.confirmed_time
        # D209: hero points come back at the start of the session.
        await sheet_rest.session_started_safely(db, session.campaign_id, session.id)
    await db.commit()
    # The Foundry play record starts and stops capturing with the session
    # (#1382). Best effort: it never raises.
    await foundry_play.nudge(db, session.campaign_id)


async def _complete_by_the_clock(db, session_id, now, recording_now) -> None:
    from app.models.session import SessionStatus
    from app.services import (
        foundry_play,
        session_clock,
        session_feedback_service,
        shelf_service,
        turns_service,
    )

    async with db.begin_nested():
        session = await _locked_session(db, session_id)
        if (
            session is None
            or session.status != SessionStatus.in_progress
            or session.auto_complete_skipped_at is not None
            or not session_clock.time_is_up(session, now)
            or await _still_being_recorded(db, session, now, recording_now)
        ):
            return
        session.status = SessionStatus.completed
        await turns_service.clear(db, session)
        await shelf_service.harvest_notes_on_complete(db, session)
        # The star-and-wish ask, by email or DM to whoever wants it (D161).
        await session_feedback_service.notify_asked(db, session)
    await db.commit()
    await foundry_play.nudge(db, session.campaign_id)
    await _post_played(db, session)


async def _still_being_recorded(db, session, now, recording_now) -> bool:
    """The evening ran past its end: something is recording it still. Stopping
    the recording completes the session.

    A room recording fed from a microphone (#1726; one that went quiet doesn't
    hold it), or the bot's own in Discord (#1636). *recording_now* remembers
    each server's answer for the length of one poll.
    """
    from sqlalchemy import func, select

    from app.models.room_recording import RoomRecordingPart
    from app.services.bot_pubsub import get_cached_recording_status

    fed = await db.scalar(
        select(RoomRecordingPart.id)
        .where(
            RoomRecordingPart.session_id == session.id,
            RoomRecordingPart.kind == "mic",
            RoomRecordingPart.closed_at.is_(None),
            RoomRecordingPart.created_at
            + func.make_interval(
                0, 0, 0, 0, 0, 0, func.coalesce(RoomRecordingPart.seconds_received, 0.0)
            )
            > now - _MIC_STILL_FED,
        )
        .limit(1)
    )
    if fed is not None:
        return True

    campaign = await campaign_service.get_live_campaign(db, session.campaign_id)
    guild_id = campaign.guild_id if campaign else None
    if not guild_id:
        return False
    if guild_id not in recording_now:
        try:
            status = await get_cached_recording_status(guild_id) or {}
        except Exception as exc:  # noqa: BLE001 - Redis down must not stop the clock
            logger.warning(
                "auto_complete_sessions: no recording status guild=%s: %s",
                guild_id,
                exc,
            )
            status = {}
        # A bot test carries no ``session_id``, so it holds nothing.
        recording_now[guild_id] = (
            status.get("session_id") if status.get("active") else None
        )
    return recording_now[guild_id] == str(session.id)


async def _post_played(db, session) -> None:
    """Tell the bot a session was completed by the clock, if there is one."""
    from sqlalchemy import select

    from app.models.session_attendance import SessionAttendance
    from app.models.user import User
    from app.services import session_feedback_service
    from app.services.settings_service import get_bot_api_key, get_bot_url

    campaign = await campaign_service.get_live_campaign(db, session.campaign_id)
    # The status transitions are unconditional — an archived campaign's
    # sessions still complete, they just do it quietly.
    if (
        campaign is None
        or not campaign.guild_id
        or _archived_so_stays_quiet(campaign, "auto_complete_sessions", session.id)
    ):
        return
    att_rows = (
        await db.execute(
            select(SessionAttendance, User)
            .join(User, User.id == SessionAttendance.user_id)
            .where(SessionAttendance.session_id == session.id)
        )
    ).all()
    attended_names = [
        (u.display_name_override or u.display_name) for sa, u in att_rows if sa.attended
    ]
    absent_names = [
        (u.display_name_override or u.display_name)
        for sa, u in att_rows
        if not sa.attended and sa.attended_set_at
    ]

    send_session_completed.delay(
        session_id=str(session.id),
        campaign_id=str(campaign.id),
        campaign_name=campaign.name,
        session_title=display_title(session),
        guild_id=campaign.guild_id,
        notification_channel_id=campaign.notification_channel_id or "",
        bot_url=await get_bot_url(db),
        bot_key=await get_bot_api_key(db) or "",
        attended=attended_names,
        absent=absent_names,
        post_extra={
            **played_facts(session, campaign),
            # One star, one wish, asked in the channel too (#1255).
            **await session_feedback_service.discord_ask(db, session),
        },
    )


async def _send_vote_nonresponders_reminder_async(session_id: uuid.UUID) -> bool:
    """Send the default-on three-day nudge to players who have not voted.

    Returns True when a reminder was sent. Returns False for no-op cases such as
    the session being confirmed/cancelled, being too new, or everyone having
    already voted.
    """
    from sqlalchemy import and_, select

    from app.database import task_session
    from app.models.campaign import CampaignMember, MemberRole
    from app.models.platform_link import PlatformLink, PlatformType
    from app.models.session import SchedulingMode, Session, SessionStatus
    from app.models.timeslot import TimeSlot
    from app.models.user import User
    from app.models.vote import Vote
    from app.services import session_clock
    from app.services.settings_service import get_bot_api_key, get_bot_url

    now = datetime.now(timezone.utc)

    async with task_session() as db:
        session = await db.get(Session, session_id)
        if session is None:
            return False
        if session.vote_reminder_sent_at is not None:
            return False
        if (
            session.scheduling_mode != SchedulingMode.vote
            or session.status != SessionStatus.proposed
        ):
            return False

        # From when this vote opened, not when the session was made: a vote
        # started again gives people their three days again (#1636).
        if session_clock.vote_opened_at(session) > now - _VOTE_NONRESPONDER_DELAY:
            return False

        campaign = await campaign_service.get_live_campaign(db, session.campaign_id)
        if campaign is None:
            return False
        # Returns before `vote_reminder_sent_at` is stamped, so un-archiving
        # inside the vote's life leaves the nudge still available to send.
        if _archived_so_stays_quiet(
            campaign, "send_vote_nonresponders_reminder", session.id
        ):
            return False

        voted_user_ids = set(
            (
                await db.execute(
                    select(Vote.user_id)
                    .join(TimeSlot, TimeSlot.id == Vote.time_slot_id)
                    .where(TimeSlot.session_id == session.id)
                    .distinct()
                )
            )
            .scalars()
            .all()
        )

        rows = (
            await db.execute(
                select(CampaignMember, User, PlatformLink)
                .join(User, User.id == CampaignMember.user_id)
                .outerjoin(
                    PlatformLink,
                    and_(
                        PlatformLink.user_id == CampaignMember.user_id,
                        PlatformLink.platform == PlatformType.discord,
                        PlatformLink.verified_at.is_not(None),
                    ),
                )
                .where(
                    CampaignMember.campaign_id == campaign.id,
                    CampaignMember.role == MemberRole.player,
                )
                .order_by(User.display_name)
            )
        ).all()

        nonresponders = [
            (member, user, link)
            for member, user, link in rows
            if member.user_id not in voted_user_ids
        ]
        if not nonresponders:
            session.vote_reminder_sent_at = now
            await db.commit()
            return False

        if not campaign.guild_id or not campaign.notification_channel_id:
            logger.info(
                "Skipping vote non-responder reminder for session %s: campaign is not bot-connected",
                session.id,
            )
            return False

        discord_user_ids = [
            link.platform_user_id
            for _, _, link in nonresponders
            if link is not None and link.platform_user_id
        ]
        unlinked_names = [
            user.effective_display_name
            for _, user, link in nonresponders
            if link is None
        ]
        payload = {
            "event_type": "session_vote_reminder",
            "session_id": str(session.id),
            "campaign_id": str(campaign.id),
            "guild_id": campaign.guild_id,
            "channel_id": campaign.notification_channel_id,
            "extra": {
                # No title: the vote reminder pings, so its line holds no
                # person-written text (#1166 rule 1, #1184).
                **{
                    k: v
                    for k, v in session_facts(session, campaign).items()
                    if k != "title"
                },
                "campaign_name": campaign.name,
                "discord_user_ids": discord_user_ids,
                "unlinked_names": unlinked_names,
                "nonresponder_count": len(nonresponders),
                # Was built inline here and nowhere else (#391); now the same
                # helper every other notification uses.
                **session_url_extra(session.id),
            },
        }
        # Share one event_id across the HTTP fast path and the stream fallback
        # so the bot dedupes any double-delivery.
        stamp_event_id(payload)

        bot_url = await get_bot_url(db)
        bot_key = await get_bot_api_key(db) or ""

        try:
            try:
                if _post_bot_notification(bot_url, bot_key, payload):
                    session.vote_reminder_sent_at = now
                    await db.commit()
                    return True
            except Exception as exc:
                logger.warning(
                    "Bot HTTP notify (session_vote_reminder) failed, falling back to Redis stream: %s",
                    exc,
                )

            publish_bot_event(payload)
        except Exception:
            bot_event_delivery_failed_total.inc()
            await db.rollback()
            raise

        session.vote_reminder_sent_at = now
        await db.commit()
        return True


@celery_app.task(name="app.tasks.reminder_tasks.expire_ownership_offers")
def expire_ownership_offers() -> None:
    """Resolve ownership offers (campaign and server) past their expiry (#1178).

    Runs every five minutes via Celery Beat. Reads no longer do this, so it is
    what records the expiry and notifies the offering owner. Idempotent.
    """
    import asyncio

    asyncio.run(_expire_ownership_offers_async())


async def _expire_ownership_offers_async() -> int:
    from app.database import task_session
    from app.services import ownership_service

    async with task_session() as db:
        n = await ownership_service.expire_due_offers(db)
    if n:
        logger.info("expire_ownership_offers: resolved %d stale offer(s)", n)
    return n


@celery_app.task(
    name="app.tasks.reminder_tasks.materialize_session_series",
)
def materialize_session_series() -> None:
    """Materialize concrete confirmed sessions for active recurring series (#98).

    Runs hourly via Celery Beat. Each active series is expanded over a rolling
    28-day window and its occurrences inserted with ON CONFLICT DO NOTHING, so
    overlapping or re-run executions can never create duplicate sessions for the
    same (series, occurrence date).
    """
    import asyncio

    asyncio.run(_materialize_session_series_async())


async def _materialize_one_series(
    db: AsyncSession,
    series: SessionSeries,
    campaign: Campaign,
    reached: tuple[datetime | None, date | None],
    now: datetime,
) -> int:
    """Create the sessions one series is missing; return how many were made.

    *reached* is how far the series has got: its latest session's time and its
    latest occurrence date.
    """
    from sqlalchemy import select, text
    from sqlalchemy.dialects.postgresql import insert as pg_insert

    from app.models.campaign import CampaignMember, MemberRole
    from app.models.session import SchedulingMode, Session, SessionStatus
    from app.models.session_series import SessionSeriesSkip
    from app.services.series_service import (
        compute_occurrence_times,
        iter_series_occurrences,
        local_day,
        materialize_floor,
    )
    from app.services.session_numbering import allocate_session_number

    # sessions.created_by is NOT NULL, but series.created_by is SET NULL
    # when the creator deletes their account. Rather than let the group's
    # recurring game silently stop, fall back to a current GM of the
    # campaign; only skip if the campaign somehow has no GM at all.
    creator_id = series.created_by
    if creator_id is None:
        creator_id = (
            await db.execute(
                select(CampaignMember.user_id)
                .where(
                    CampaignMember.campaign_id == series.campaign_id,
                    CampaignMember.role == MemberRole.gm,
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if creator_id is None:
            logger.warning(
                "materialize_session_series: skipping series=%s "
                "(creator deleted and campaign has no GM)",
                series.id,
            )
            return 0
    tz_name = campaign.timezone
    # Today where the campaign plays. By the server's UTC date an evening game
    # in New York lost that evening's session once midnight had passed in
    # London (#1637).
    today = local_day(now, tz_name)
    window_end = today + timedelta(days=SERIES_MATERIALIZE_WINDOW_DAYS)
    # Rolling window: never materialize before today or the series start.
    window_start = max(series.start_date, today)
    floor = materialize_floor(series, tz_name, *reached)
    # What this series has already made in the window. Asked first
    # because an occurrence now takes a number from the campaign's
    # counter (#760), and letting ON CONFLICT discover the duplicate
    # would burn one per existing occurrence on every hourly run.
    existing = set(
        (
            await db.execute(
                select(Session.series_occurrence_date).where(
                    Session.series_id == series.id,
                    Session.series_occurrence_date >= window_start,
                )
            )
        ).scalars()
    )

    # Dates the series must not fill: ones a GM deleted outright
    # (D298), and days one of its own sessions already stands on
    # because it was moved there (D299). The session standing there
    # *is* that day's occurrence, whatever occurrence date it holds; a
    # second one beside it is the duplicate #1156 was filed over. A
    # cancelled session does not hold its day.
    skipped_dates = set(
        (
            await db.execute(
                select(SessionSeriesSkip.occurrence_date).where(
                    SessionSeriesSkip.series_id == series.id
                )
            )
        ).scalars()
    )
    standing_days = {
        local_day(when, tz_name)
        for when in (
            await db.execute(
                select(Session.confirmed_time).where(
                    Session.series_id == series.id,
                    Session.confirmed_time.is_not(None),
                    Session.status != SessionStatus.cancelled,
                )
            )
        ).scalars()
    }

    inserted = 0
    for _ordinal, occ_date in iter_series_occurrences(series, window_end):
        if occ_date < window_start or occ_date in existing:
            continue
        if occ_date in skipped_dates or occ_date in standing_days:
            continue
        if floor is not None and datetime.combine(occ_date, series.time_of_day) < floor:
            continue
        confirmed, end = compute_occurrence_times(
            occ_date,
            series.time_of_day,
            tz_name,
            series.default_duration_minutes,
        )
        # A Core INSERT, so the ORM's numbering hook never sees it: the
        # number is claimed here. ON CONFLICT DO NOTHING still guards a
        # concurrent run that inserts the same occurrence between the
        # check above and this statement; that race throws away the
        # number just claimed, which D86 allows — the sequence may have
        # gaps, it may never repeat or move.
        number = await allocate_session_number(db, series.campaign_id)
        stmt = (
            pg_insert(Session)
            .values(
                campaign_id=series.campaign_id,
                number=number,
                series_id=series.id,
                series_occurrence_date=occ_date,
                status=SessionStatus.confirmed,
                scheduling_mode=SchedulingMode.direct,
                confirmed_time=confirmed,
                end_time=end,
                title=series.title_template,
                created_by=creator_id,
            )
            .on_conflict_do_nothing(
                index_elements=["series_id", "series_occurrence_date"],
                index_where=text("series_id IS NOT NULL"),
            )
        )
        result = await db.execute(stmt)
        inserted += result.rowcount or 0
    return inserted


async def _materialize_session_series_async() -> None:
    from sqlalchemy import func, select

    from app.database import task_session
    from app.models.campaign import Campaign
    from app.models.session import Session
    from app.models.session_series import SessionSeries

    now = datetime.now(timezone.utc)

    async with task_session() as db:
        # Joined to the campaign rather than selecting series alone, because
        # this is the root of #479: an archived campaign with an active series
        # kept minting confirmed sessions 28 days out, every hour, and the
        # reminder poller then correctly reminded everybody about them. The
        # series is not deactivated — un-archiving resumes materialisation from
        # the current window with nothing to backfill, because the window is
        # rolling and ON CONFLICT DO NOTHING makes a re-run free.
        #
        # The campaign is filtered in Python, not in the WHERE clause, so the
        # skip can be counted and logged; an operator asking why a group's
        # recurring game stopped appearing gets an answer from the task's own
        # log rather than from reading this function.
        rows = (
            await db.execute(
                select(SessionSeries, Campaign)
                .join(Campaign, Campaign.id == SessionSeries.campaign_id)
                .where(SessionSeries.active.is_(True))
            )
        ).all()

        # How far each series has got (#804): its latest session's time and
        # its latest occurrence date, in one grouped read. A new occurrence
        # must sit at least half an interval past that, so a date a move
        # vacated — behind sessions the walk pushed on — is never filled in
        # again. See ``series_service.materialize_floor``.
        reached = {
            row.series_id: (row.latest_time, row.latest_occurrence)
            for row in await db.execute(
                select(
                    Session.series_id,
                    func.max(Session.confirmed_time).label("latest_time"),
                    func.max(Session.series_occurrence_date).label("latest_occurrence"),
                )
                .where(Session.series_id.in_([s.id for s, _ in rows]))
                .group_by(Session.series_id)
            )
        }

        inserted = 0
        skipped = 0
        failed = 0
        # Ids, and each row read by id as its turn comes: a savepoint that is
        # rolled back can expire the rows behind it (#1115).
        for series_id, campaign_id in [(s.id, c.id) for s, c in rows]:
            series = await db.get(SessionSeries, series_id)
            campaign = await db.get(Campaign, campaign_id)
            if series is None or campaign is None:
                continue
            # Trashed as well as archived: a campaign on its way to permanent
            # deletion (#405) has even less business growing new sessions, and
            # the previous code would have materialised into it happily — the
            # `get_live_campaign` call below it only ever fed the timezone.
            if campaign.deleted_at is not None or campaign.is_archived:
                skipped += 1
                continue
            # Each in its own savepoint: one series that cannot be worked out
            # used to end the run, and no campaign's games were made (#1637).
            try:
                async with db.begin_nested():
                    inserted += await _materialize_one_series(
                        db,
                        series,
                        campaign,
                        reached.get(series_id, (None, None)),
                        now,
                    )
            except Exception:
                failed += 1
                logger.exception(
                    "materialize_session_series: series=%s could not be made",
                    series_id,
                )

        await db.commit()
        logger.info(
            "materialize_session_series: inserted %d occurrence(s) across %d series",
            inserted,
            len(rows) - skipped - failed,
        )
        if skipped:
            logger.info(
                "materialize_session_series: skipped %d active series in archived "
                "or trashed campaigns",
                skipped,
            )
