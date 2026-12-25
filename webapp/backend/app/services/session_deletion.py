"""Deleting a session nothing has happened on (D298, #1156).

``DELETE /sessions/{id}`` cancels: it tells the table and leaves the session
under Cancelled. That is right for a session people were told about and wrong
for one that only ever existed as a row, such as a recurring series' next
occurrence nobody has seen or answered. This module is the one place that
decides which is which, and does the removal.

"Empty" is defined in ``not_empty_reason`` and nowhere else; the route and the
``can_delete`` flag on the session response both ask it. It errs on the side of
**not empty**: a session is deletable only when this module can positively say
nothing refers to it and nobody was told about it.

The two parts of that:

* **Nothing refers to it.** Every foreign key that points at ``sessions.id`` is
  read from the schema, so a table added next year counts without anybody
  remembering to list it here. The one exception is the session's own time
  slots (a direct session always has one); a vote on a slot counts.
* **Nobody was told.** A notification row about the session, a reminder or an
  at-risk warning already sent, a cancellation: the table has heard of this
  session, so it is taken back with a cancellation and not by vanishing.
  A post in the campaign's Discord channel counts too (``_posted_to_discord``).
  (``session_reminders_sent`` and ``session_at_risk_notified`` are foreign keys
  to the session, so the first rule already covers them.)
"""

import uuid
from datetime import date

from sqlalchemy import exists, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import Base
from app.models.campaign import Campaign
from app.models.notification import Notification
from app.models.session import Session, SessionStatus
from app.models.session_series import SessionSeriesSkip
from app.models.vote import Vote

#: The one sentence a refusal gives (409). It does not say which reason: every
#: one of them has the same way out, which is to cancel.
NOT_EMPTY = (
    "Something has happened on this session, so it can only be cancelled, "
    "which tells the table."
)

#: Tables that point at a session and do not make it non-empty. Its own time
#: slots only; a vote on one is checked separately.
_OWN_ROWS = frozenset({"time_slots"})

#: Statuses a deletable session can be in. Nothing that was played, being
#: played, or called off.
_DELETABLE_STATUSES = (SessionStatus.proposed, SessionStatus.confirmed)

_references: list[tuple[str, object]] | None = None


def _session_references() -> list[tuple[str, object]]:
    """``(table name, column)`` for every foreign key to ``sessions.id``."""
    global _references
    if _references is None:
        found = []
        for table in Base.metadata.sorted_tables:
            if table.name in _OWN_ROWS:
                continue
            for fk in table.foreign_keys:
                if fk.column.table.name == "sessions" and fk.column.name == "id":
                    found.append((table.name, fk.parent))
        _references = found
    return _references


def _blank(value: str | None) -> bool:
    return value is None or not value.strip()


def _row_reason(session: Session) -> str | None:
    """Why the row itself is not empty, or None."""
    if session.status not in _DELETABLE_STATUSES:
        return "status"
    for name in (
        "started_at",
        "cancelled_at",
        "uncancelled_at",
        "cancelled_by_id",
        "content_approved_at",
        "audio_processing_status",
        "audio_processing_started_at",
        "audio_received_at",
        "audio_processed_at",
        "audio_deleted_at",
        "audio_trashed_at",
        "transcript_updated_at",
        "transcript_trashed_at",
        "recorded_seconds",
        "lore_generation_status",
        "post_session_tasks",
        "summary_recompose_status",
        "summary_discord_message_id",
        "vote_reminder_sent_at",
        "all_voted_notified_at",
        "auto_complete_skipped_at",
    ):
        if getattr(session, name) is not None:
            return name
    for name in (
        "description",
        "beat_notes",
        "recording_url",
        "transcript",
        "summary",
        "audio_file_path",
        "cancel_reason",
    ):
        if not _blank(getattr(session, name)):
            return name
    for name in ("canonical_names", "erasure_notes", "attendance_unmatched_speakers"):
        if getattr(session, name):
            return name
    return None


async def _posted_to_discord(db: AsyncSession, session: Session) -> bool:
    """Whether the campaign's channel was told about it (#1593).

    The post leaves no row of its own, and with no other member no notification
    does either. A poll is posted when voting opens and a session with a set
    time when it is made; one a series made is not posted, nor is a proposed
    time.
    """
    if session.voting_opened_at is None and (
        session.status != SessionStatus.confirmed or session.series_id is not None
    ):
        return False
    row = (
        await db.execute(
            select(Campaign.guild_id, Campaign.discord_webhook_url).where(
                Campaign.id == session.campaign_id
            )
        )
    ).one()
    return any(row)


async def not_empty_reason(db: AsyncSession, session: Session) -> str | None:
    """Why *session* cannot be deleted, or None when it can.

    The reason is a short machine-readable word (a column or table name), for
    tests and the log. What a person is told is ``NOT_EMPTY``.
    """
    reason = _row_reason(session)
    if reason is not None:
        return reason
    if await _posted_to_discord(db, session):
        return "posted"

    refs = _session_references()
    checks = [
        exists(
            select(literal(1)).select_from(col.table).where(col == session.id)
        ).label(f"r{i}")
        for i, (_, col) in enumerate(refs)
    ]
    row = (await db.execute(select(*checks))).one()
    for i, (name, _) in enumerate(refs):
        if row[i]:
            return name

    # A vote on one of its own slots.
    from app.models.timeslot import TimeSlot

    if await db.scalar(
        select(
            exists().where(
                Vote.time_slot_id == TimeSlot.id, TimeSlot.session_id == session.id
            )
        )
    ):
        return "votes"

    # Anything the table was told about it, whatever the kind.
    if await db.scalar(
        select(
            exists().where(
                Notification.subject_type == "session",
                Notification.subject_id == session.id,
            )
        )
    ):
        return "notifications"
    return None


async def can_delete(db: AsyncSession, session: Session) -> bool:
    return await not_empty_reason(db, session) is None


async def delete_empty_session(db: AsyncSession, session: Session) -> None:
    """Remove *session* for good. The caller has checked ``not_empty_reason``.

    Tells nobody: no notification, no email, no bot event. A series session
    leaves its occurrence date behind in ``session_series_skips`` so the next
    hourly run does not make it again. The number is not given back (D86): the
    campaign's counter only goes up, so this leaves a gap.

    Does not commit; the caller does, in the same transaction as its audit row.
    """
    if session.series_id is not None and session.series_occurrence_date is not None:
        await remember_skip(db, session.series_id, session.series_occurrence_date)
    await db.delete(session)
    await db.flush()


async def remember_skip(
    db: AsyncSession, series_id: uuid.UUID, occurrence_date: date
) -> None:
    if await db.get(SessionSeriesSkip, (series_id, occurrence_date)) is None:
        db.add(SessionSeriesSkip(series_id=series_id, occurrence_date=occurrence_date))
        await db.flush()
