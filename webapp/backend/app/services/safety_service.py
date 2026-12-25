"""Table rules & safety (CAMP-18, #121, lane 7): the lists, and the queue.

See ``app.models.safety`` for the shape and why a submission has no sender.
This module is where the owner's answers to the lane's questions live, each in
one place so a different answer is a small change:

* **T3 — how anonymous.** :func:`submission_day` is the only thing that dates
  a submission, and it gives a day. Keeping a moment instead would be this
  function and the column. (The access-log half of T3 is
  ``app.logging_config.UNLOGGED_PATHS`` and ``webapp/frontend/nginx.conf``.)
* **T4 — what a GM sees when a flag arrives.** :func:`tell_the_gms` runs as the
  submission is written, so the bell and :func:`waiting_count` (Table mode's
  quiet count) know straight away. Holding the notice back until the session
  ends would be a condition here and in ``waiting_count``.
* **T11 — does a submission expire.** Nothing here, or anywhere, deletes one
  except :func:`accept_submission` and :func:`dismiss_submission`.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.notification import Notification, NotificationKind
from app.models.safety import SafetyEntry, SafetySubmission
from app.models.session import Session
from app.schemas.safety import SAFETY_ENTRY_TEXT_MAX
from app.services import notification_service
from app.time_zones import zone_named


class EntryTooLong(ValueError):
    """A submission's own words are too long to become a line or veil."""


# ── The lists ────────────────────────────────────────────────────────────────


async def list_entries(db: AsyncSession, campaign_id: uuid.UUID) -> list[SafetyEntry]:
    """The campaign's standing lines and veils, each list in its order."""
    rows = await db.execute(
        select(SafetyEntry)
        .where(
            SafetyEntry.campaign_id == campaign_id,
            SafetyEntry.removed_at.is_(None),
        )
        .order_by(SafetyEntry.kind, SafetyEntry.sort, SafetyEntry.created_at)
    )
    return list(rows.scalars().all())


async def get_entry(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    *,
    include_removed: bool = False,
) -> SafetyEntry | None:
    query = select(SafetyEntry).where(
        SafetyEntry.id == entry_id, SafetyEntry.campaign_id == campaign_id
    )
    if not include_removed:
        query = query.where(SafetyEntry.removed_at.is_(None))
    return await db.scalar(query)


async def _end_of(db: AsyncSession, campaign_id: uuid.UUID, kind: str) -> int:
    """The sort that puts an entry last in its list."""
    last = await db.scalar(
        select(func.max(SafetyEntry.sort)).where(
            SafetyEntry.campaign_id == campaign_id,
            SafetyEntry.kind == kind,
            SafetyEntry.removed_at.is_(None),
        )
    )
    return 0 if last is None else last + 1


async def add_entry(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    *,
    kind: str,
    text: str,
    created_by: uuid.UUID,
    sort: int | None = None,
) -> SafetyEntry:
    entry = SafetyEntry(
        campaign_id=campaign_id,
        kind=kind,
        text=text,
        sort=sort if sort is not None else await _end_of(db, campaign_id, kind),
        created_by=created_by,
    )
    db.add(entry)
    await db.flush()
    return entry


async def update_entry(
    db: AsyncSession,
    entry: SafetyEntry,
    *,
    kind: str | None = None,
    text: str | None = None,
    sort: int | None = None,
) -> SafetyEntry:
    if kind is not None and kind != entry.kind:
        entry.kind = kind
        if sort is None:
            sort = await _end_of(db, entry.campaign_id, kind)
    if text is not None:
        entry.text = text
    if sort is not None:
        entry.sort = sort
    await db.flush()
    await db.refresh(entry)
    return entry


async def remove_entry(db: AsyncSession, entry: SafetyEntry) -> SafetyEntry:
    """Take an entry off its list, keeping it for the undo (D12)."""
    if entry.removed_at is None:
        entry.removed_at = datetime.now(timezone.utc)
        await db.flush()
        await db.refresh(entry)
    return entry


async def restore_entry(db: AsyncSession, entry: SafetyEntry) -> SafetyEntry:
    """Undo a Remove: the entry comes back where it was."""
    if entry.removed_at is not None:
        entry.removed_at = None
        await db.flush()
        await db.refresh(entry)
    return entry


# ── The queue ────────────────────────────────────────────────────────────────


def submission_day(campaign: Campaign, now: datetime | None = None) -> date:
    """The day a submission is dated with (T3): today, in the campaign's
    timezone, which is the table's idea of "Tuesday". Never a time."""
    moment = now or datetime.now(timezone.utc)
    return moment.astimezone(zone_named(campaign.timezone) or timezone.utc).date()


async def session_in_campaign(
    db: AsyncSession, campaign_id: uuid.UUID, session_id: uuid.UUID
) -> bool:
    """Whether a concern may be about this session. Columns only: a full
    ``Session`` load would drag in its ``column_property``."""
    found = await db.scalar(
        select(Session.id).where(
            Session.id == session_id, Session.campaign_id == campaign_id
        )
    )
    return found is not None


async def submit(
    db: AsyncSession,
    campaign: Campaign,
    *,
    kind: str,
    text: str,
    session_id: uuid.UUID | None,
) -> None:
    """Write an anonymous submission and tell the GMs.

    **This function is never given the sender**, so it cannot store, log or
    notify with them — the router drops the user before calling it. Keep it
    that way: a ``user`` parameter here is the first step of every way this
    goes wrong.
    """
    db.add(
        SafetySubmission(
            campaign_id=campaign.id,
            kind=kind,
            text=text,
            session_id=session_id,
            submitted_on=submission_day(campaign),
        )
    )
    await db.flush()
    await tell_the_gms(db, campaign.id)


async def tell_the_gms(db: AsyncSession, campaign_id: uuid.UUID) -> None:
    """Put "Something is waiting in Table rules & safety" in every GM's bell.

    **Every** GM, with no ``actor_id``: ``notify`` leaves the actor out, so a
    co-GM who sent the submission would be the one GM not told, which names
    them. A GM who already has an unread row for this campaign gets no second
    one — the bell already says so, and fewer rows are fewer timestamps.

    T4(a): this runs as the submission is written.
    """
    gms = await notification_service.campaign_members(db, campaign_id, gm_only=True)
    if not gms:
        return
    already = await db.execute(
        select(Notification.user_id).where(
            Notification.campaign_id == campaign_id,
            Notification.kind == NotificationKind.safety_waiting.value,
            Notification.read_at.is_(None),
            Notification.user_id.in_(gms),
        )
    )
    told = set(already.scalars().all())
    await notification_service.notify(
        db,
        kind=NotificationKind.safety_waiting,
        subject_type="campaign",
        subject_id=campaign_id,
        recipients=[gm for gm in gms if gm not in told],
        campaign_id=campaign_id,
    )


async def waiting(db: AsyncSession, campaign_id: uuid.UUID) -> list[dict]:
    """The queue as a GM reads it: newest day first, and inside a day by the
    row's random id, so the order says nothing about who sent what when."""
    rows = await db.execute(
        select(SafetySubmission, Session.number, Session.title)
        .outerjoin(Session, Session.id == SafetySubmission.session_id)
        .where(SafetySubmission.campaign_id == campaign_id)
        .order_by(SafetySubmission.submitted_on.desc(), SafetySubmission.id)
    )
    return [
        {
            "id": row.id,
            "kind": row.kind,
            "text": row.text,
            "session": (
                {"id": row.session_id, "number": number, "title": title}
                if row.session_id is not None
                else None
            ),
            "submitted_on": row.submitted_on,
        }
        for row, number, title in rows.all()
    ]


async def waiting_count(db: AsyncSession, campaign_id: uuid.UUID) -> int:
    """How many are waiting, for Table mode's quiet count (T4(a)). A number:
    no text, no kind, no day."""
    return (
        await db.scalar(
            select(func.count())
            .select_from(SafetySubmission)
            .where(SafetySubmission.campaign_id == campaign_id)
        )
    ) or 0


async def get_submission(
    db: AsyncSession, campaign_id: uuid.UUID, submission_id: uuid.UUID
) -> SafetySubmission | None:
    """A waiting submission, held to the end of the transaction: of two GMs
    settling it at once, the second finds it gone (#1599)."""
    return await db.scalar(
        select(SafetySubmission)
        .where(
            SafetySubmission.id == submission_id,
            SafetySubmission.campaign_id == campaign_id,
        )
        .with_for_update()
    )


async def accept_submission(
    db: AsyncSession,
    submission: SafetySubmission,
    *,
    kind: str,
    text: str | None,
    accepted_by: uuid.UUID,
) -> SafetyEntry:
    """Add a submission to the lists as the GM worded it, and delete it, in
    one transaction. The entry keeps nothing of where it came from."""
    wording = text if text is not None else submission.text.strip()
    if len(wording) > SAFETY_ENTRY_TEXT_MAX:
        raise EntryTooLong(
            f"A line or veil can be at most {SAFETY_ENTRY_TEXT_MAX} characters. "
            "Say it in fewer words."
        )
    campaign_id = submission.campaign_id
    entry = await add_entry(
        db, campaign_id, kind=kind, text=wording, created_by=accepted_by
    )
    await db.delete(submission)
    await db.flush()
    await _settle_the_bell(db, campaign_id)
    return entry


async def dismiss_submission(db: AsyncSession, submission: SafetySubmission) -> None:
    """Dismiss it: the row is deleted, and nothing of it is kept."""
    campaign_id = submission.campaign_id
    await db.delete(submission)
    await db.flush()
    await _settle_the_bell(db, campaign_id)


async def _settle_the_bell(db: AsyncSession, campaign_id: uuid.UUID) -> None:
    """Once nothing is waiting, "Something is waiting" is no longer true: mark
    every GM's unread row for this campaign read, so the bell stops badging
    for a queue that is empty."""
    if await waiting_count(db, campaign_id):
        return
    await db.execute(
        update(Notification)
        .where(
            Notification.campaign_id == campaign_id,
            Notification.kind == NotificationKind.safety_waiting.value,
            Notification.read_at.is_(None),
        )
        .values(read_at=datetime.now(timezone.utc))
        .execution_options(synchronize_session=False)
    )
