"""The four invisible post-session tasks, made visible (#380).

``summary_events.on_session_summary_available`` fans one event out to six
downstream tasks. Two of them report for themselves: transcription writes
``audio_processing_status`` and lore extraction writes
``lore_generation_status``, and both appear on the session page. The other four
— the campaign-storyline rebuild, the journal entry, the next-session title
suggestions and the party-wide recap email — wrote nothing anywhere. A broker
that dropped the enqueue, an LLM that was not configured, an SMTP host that
refused the connection: all of them looked exactly like a task that simply had
not run yet, which is to say like nothing at all.

This module owns every write to ``sessions.post_session_tasks``:

    {"<task>": {"status": ..., "error": str|null, "at": iso8601}}

Two properties worth not breaking:

**The merge is atomic.** The four tasks run concurrently in separate workers.
Read-modify-write on a JSONB column from four processes loses updates, and the
one it loses is somebody's failure. So every write is a single
``post_session_tasks = COALESCE(post_session_tasks,'{}') || :patch`` statement,
which touches only the key it names.

**Absent is not the same as failed.** A session whose fan-out predates this
column has ``NULL`` here, and a task the fan-out did not fire (the recap email
on a summary *edit*, which must never re-send) has no key. Both read as "no
record". Only an explicit ``failed`` means something went wrong.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

# The four tasks this tracks, in the order a GM sees them happen. The two
# self-reporting ones (audio, lore) are deliberately absent: they have their own
# columns and duplicating them here would give the UI two sources for one fact.
CAMPAIGN_STORYLINE = "campaign_storyline"
# Retired (D98): the fan-out no longer queues the journal entry, so nothing
# writes this key now. It stays a known key so the sessions that recorded one
# before the upgrade still read as they did.
JOURNAL_ENTRY = "journal_entry"
TITLE_SUGGESTIONS = "title_suggestions"
RECAP_EMAIL = "recap_email"

TASK_KEYS: tuple[str, ...] = (
    CAMPAIGN_STORYLINE,
    JOURNAL_ENTRY,
    TITLE_SUGGESTIONS,
    RECAP_EMAIL,
)

# Celery task name → key here. The fan-out reports failures by task name, so
# this is the one place the two vocabularies meet. ``send_recap_email`` is not
# in it: since D162 that task is queued by ``sessions.approve_session_content``,
# never by this fan-out, and ``RECAP_EMAIL`` is written by the task's own
# bookkeeping instead — see that router for its own enqueue-failure handling.
CELERY_TASK_KEYS: dict[str, str] = {
    "update_campaign_storyline": CAMPAIGN_STORYLINE,
    "generate_session_title_suggestions": TITLE_SUGGESTIONS,
}

QUEUED = "queued"
RUNNING = "running"
SUCCEEDED = "succeeded"
FAILED = "failed"
SKIPPED = "skipped"

STATUSES = (QUEUED, RUNNING, SUCCEEDED, FAILED, SKIPPED)

# Error/reason strings are for a human reading a checklist, not for a log
# reader; a stack trace's worth of text in a UI row helps nobody.
_MAX_DETAIL_CHARS = 300


def _entry(status: str, detail: str | None, sent: int | None = None) -> dict:
    entry = {
        "status": status,
        "error": detail[:_MAX_DETAIL_CHARS] if detail else None,
        "at": datetime.now(timezone.utc).isoformat(),
    }
    # How many people a message reached — the recap email's "To four people"
    # on the GM's checklist (SESS-4, #730). Only when there is a count to say,
    # so every other task's entry keeps the three keys it always had.
    if sent is not None:
        entry["sent"] = sent
    return entry


async def mark(
    db: AsyncSession,
    session_id: uuid.UUID | str,
    task: str,
    status: str,
    detail: str | None = None,
    *,
    commit: bool = True,
    sent: int | None = None,
) -> None:
    """Record ``task``'s status on ``session_id``, merging into the column.

    Never raises. This is bookkeeping wrapped around work that matters more
    than the bookkeeping — a task must not fail because it could not write down
    that it was running.
    """
    if task not in TASK_KEYS:  # pragma: no cover — programming error
        logger.error("post_session_tasks.mark: unknown task %r", task)
        return
    try:
        await db.execute(
            text(
                "UPDATE sessions "
                "SET post_session_tasks = "
                "  COALESCE(post_session_tasks, '{}'::jsonb) || CAST(:patch AS jsonb) "
                "WHERE id = CAST(:session_id AS uuid)"
            ),
            {
                "patch": json.dumps({task: _entry(status, detail, sent)}),
                "session_id": str(session_id),
            },
        )
        if commit:
            await db.commit()
    except Exception as exc:  # pragma: no cover — defensive
        logger.warning(
            "post_session_tasks: could not record %s=%s for session %s: %s",
            task,
            status,
            session_id,
            type(exc).__name__,
        )


async def recap_email_forecast(
    db: AsyncSession,
    session_id: uuid.UUID | str,
    campaign_id: uuid.UUID | str,
    recap_email_enabled: bool,
) -> tuple[str | None, int | None]:
    """Whether the recap email would be skipped if sent right now, and to how
    many it would go otherwise (D162, #871's checklist row).

    Before a GM approves, ``RECAP_EMAIL`` has no record at all (see the
    module docstring) — the checklist still owes the GM a truthful line
    rather than "no record", so this makes the same checks
    ``reminder_tasks.send_recap_email`` will make for real, read-only. Exactly
    one of the two return values is not ``None``: a reason the send would be
    skipped, or how many people it would reach.
    """
    if not recap_email_enabled:
        return "Recap emails are turned off for this campaign.", None

    from sqlalchemy import select

    from app.models.session_attendance import SessionAttendance
    from app.models.user import User
    from app.services import notification_settings_service

    nobody = "Nobody on the attendance list has opted in to recap emails."

    att_result = await db.execute(
        select(SessionAttendance.user_id)
        .join(User, User.id == SessionAttendance.user_id)
        .where(
            SessionAttendance.session_id == session_id,
            SessionAttendance.attended == True,  # noqa: E712
            User.email.isnot(None),
        )
    )
    attendee_ids = [row[0] for row in att_result]
    if not attendee_ids:
        return nobody, None

    wants = await notification_settings_service.enabled_user_ids(
        db, attendee_ids, "recaps", "email"
    )
    wants = await notification_settings_service.filter_unmuted(db, wants, campaign_id)
    if not wants:
        return nobody, None
    return None, len(wants)


def mark_sync(
    session_id: uuid.UUID | str,
    task: str,
    status: str,
    detail: str | None = None,
    *,
    sent: int | None = None,
) -> None:
    """Sync wrapper opening its own session, for Celery bodies that are not
    already inside one (the recap email's failure path, the storyline task's
    outer handler).

    Mirrors ``reminder_tasks._mark_lore_generation_failed``: swallows
    everything, because a bookkeeping helper that itself raises would destroy
    the very state it exists to record.
    """
    import asyncio

    async def _run() -> None:
        from app.database import task_session

        async with task_session() as db:
            await mark(db, session_id, task, status, detail, sent=sent)

    try:
        asyncio.run(_run())
    except Exception as exc:  # pragma: no cover — defensive
        logger.warning(
            "post_session_tasks: could not record %s=%s for session %s: %s",
            task,
            status,
            session_id,
            type(exc).__name__,
        )


async def record_fanout(
    db: AsyncSession,
    session_id: uuid.UUID | str,
    *,
    first_time: bool,
    failed: set[str],
) -> None:
    """Write the queued/failed marks for one ``on_session_summary_available``.

    ``failed`` is that function's return value — the Celery task names whose
    enqueue the broker refused. Those are marked ``failed`` immediately rather
    than ``queued``: a row claiming work is in flight that nobody will ever
    pick up is the exact failure #413 fixed for lore generation, and it is
    worse here, where there is no retry button to reach for.

    Only tasks this fan-out actually fired are touched. The recap email is no
    longer one of them (D162): it fires from ``sessions.approve_session_content``
    on approval, once, so its key is untouched by every call here and reads
    "no record" until a GM actually approves something.
    """
    from app.services.summary_events import fanout_task_names

    for celery_name in fanout_task_names(first_time=first_time):
        key = CELERY_TASK_KEYS.get(celery_name)
        if key is None:
            continue  # a self-reporting task (lore proposals, clear_wiki_suggestions)
        if celery_name in failed:
            await mark(
                db,
                session_id,
                key,
                FAILED,
                "Could not be queued — the task broker was unreachable.",
                commit=False,
            )
        else:
            await mark(db, session_id, key, QUEUED, commit=False)
    try:
        await db.commit()
    except Exception as exc:  # pragma: no cover — defensive
        logger.warning(
            "post_session_tasks: could not commit fan-out marks for session %s: %s",
            session_id,
            type(exc).__name__,
        )
