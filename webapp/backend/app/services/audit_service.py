"""Audit logging service — write and query audit_log entries."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog


async def log_event(
    db: AsyncSession,
    event: str,
    description: str,
    *,
    actor_id: uuid.UUID | None = None,
    context: dict | None = None,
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
    """
    entry = AuditLog(
        actor_id=actor_id,
        event=event,
        description=description,
        context=context,
        created_at=datetime.now(timezone.utc),
    )
    db.add(entry)
    await db.flush()
    return entry


async def get_recent_events(
    db: AsyncSession,
    *,
    limit: int = 200,
    event_filter: str | None = None,
    actor_id: uuid.UUID | None = None,
) -> list[AuditLog]:
    """Return recent audit log entries, newest first."""
    stmt = select(AuditLog).order_by(AuditLog.created_at.desc()).limit(limit)
    if event_filter:
        stmt = stmt.where(AuditLog.event.like(f"{event_filter}%"))
    if actor_id:
        stmt = stmt.where(AuditLog.actor_id == actor_id)
    result = await db.execute(stmt)
    return list(result.scalars().all())
