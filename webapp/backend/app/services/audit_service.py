"""Audit logging service — write and query audit_log entries."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog


async def log_event(
    db: AsyncSession,
    event: str,
    description: str,
    *,
    actor_id: uuid.UUID | None = None,
    context: dict | None = None,
    campaign_id: uuid.UUID | None = None,
    target_type: str | None = None,
    target_id: str | None = None,
) -> AuditLog:
    """Write a single audit event and flush it within the current transaction.

    The caller's db session commit is responsible for persisting the row.
    If you need the row persisted even on downstream failure, commit immediately
    after this call.

    Args:
        db:          Active async DB session.
        event:       Machine-readable event name, e.g. "admin.role.grant".
        description: Human-readable summary of what happened.
        actor_id:    UUID of the user who performed the action (None = system).
        context:     Arbitrary JSON dict with additional details.
        campaign_id: Campaign this event is scoped to, where applicable.
        target_type: Type of the affected entity, e.g. "campaign"/"user"/"session"/"member".
        target_id:   ID of the affected entity (stored as text — not a FK, so it
                     can reference an already-deleted row).
    """
    entry = AuditLog(
        actor_id=actor_id,
        event=event,
        description=description,
        context=context,
        created_at=datetime.now(timezone.utc),
        campaign_id=campaign_id,
        target_type=target_type,
        target_id=target_id,
    )
    db.add(entry)
    await db.flush()
    return entry


def _apply_filters(
    stmt,
    *,
    event_filter: str | None,
    actor_id: uuid.UUID | None,
    campaign_id: uuid.UUID | None,
    since: datetime | None,
    until: datetime | None,
):
    if event_filter:
        stmt = stmt.where(AuditLog.event.like(f"{event_filter}%"))
    if actor_id:
        stmt = stmt.where(AuditLog.actor_id == actor_id)
    if campaign_id:
        stmt = stmt.where(AuditLog.campaign_id == campaign_id)
    if since:
        stmt = stmt.where(AuditLog.created_at >= since)
    if until:
        stmt = stmt.where(AuditLog.created_at <= until)
    return stmt


async def get_recent_events(
    db: AsyncSession,
    *,
    limit: int = 200,
    offset: int = 0,
    event_filter: str | None = None,
    actor_id: uuid.UUID | None = None,
    campaign_id: uuid.UUID | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> list[AuditLog]:
    """Return audit log entries, newest first, with optional filters and pagination."""
    stmt = select(AuditLog).order_by(AuditLog.created_at.desc(), AuditLog.id)
    stmt = _apply_filters(
        stmt,
        event_filter=event_filter,
        actor_id=actor_id,
        campaign_id=campaign_id,
        since=since,
        until=until,
    )
    stmt = stmt.offset(offset).limit(limit)
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def count_events(
    db: AsyncSession,
    *,
    event_filter: str | None = None,
    actor_id: uuid.UUID | None = None,
    campaign_id: uuid.UUID | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> int:
    """Return the total number of audit log entries matching the given filters."""
    stmt = select(func.count()).select_from(AuditLog)
    stmt = _apply_filters(
        stmt,
        event_filter=event_filter,
        actor_id=actor_id,
        campaign_id=campaign_id,
        since=since,
        until=until,
    )
    return int(await db.scalar(stmt) or 0)
