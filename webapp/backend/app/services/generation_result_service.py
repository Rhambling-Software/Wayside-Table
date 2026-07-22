"""Lifecycle helpers for GM Workbench generation results (#138).

The persistence + async-status layer the whole Workbench polls. Workbench tools
(#136) create a row in ``pending`` state, run their generation asynchronously,
then transition it to ``ready`` (with output) or ``failed`` (with an error) —
the same shape the lore draft pipeline uses. GMs can pin rows they want to keep
(pinned rows are never auto-deleted), unpin, delete, and list/filter history.

Router endpoints (``routers/campaigns.py``) and the daily retention beat task
(``tasks/reminder_tasks.py``) call these; keep DB access here, out of routers.
"""

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.generation_result import (
    GENERATION_STATUS_FAILED,
    GENERATION_STATUS_PENDING,
    GENERATION_STATUS_READY,
    GenerationResult,
)


async def create_result(
    db: AsyncSession,
    *,
    campaign_id: uuid.UUID,
    tool_id: str,
    params: dict,
    status: str = GENERATION_STATUS_PENDING,
    output: dict | None = None,
    session_id: uuid.UUID | None = None,
    created_by: uuid.UUID | None = None,
    token_usage: dict | None = None,
) -> GenerationResult:
    """Create a generation-result row (defaults to ``pending``)."""
    result = GenerationResult(
        campaign_id=campaign_id,
        tool_id=tool_id,
        params=params or {},
        status=status,
        output=output,
        session_id=session_id,
        created_by=created_by,
        token_usage=token_usage,
    )
    db.add(result)
    await db.commit()
    await db.refresh(result)
    return result


async def get_result(db: AsyncSession, result_id: uuid.UUID) -> GenerationResult | None:
    """Return a result by id, or None if it does not exist."""
    return await db.get(GenerationResult, result_id)


async def mark_ready(
    db: AsyncSession,
    result_id: uuid.UUID,
    *,
    output: dict,
    token_usage: dict | None = None,
) -> GenerationResult | None:
    """Transition a row ``pending`` → ``ready`` with its output.

    Clears any prior error. ``token_usage`` is stored only when provided (so a
    retry that omits it does not wipe an earlier capture). Returns None if the
    row is missing.
    """
    result = await db.get(GenerationResult, result_id)
    if result is None:
        return None
    result.status = GENERATION_STATUS_READY
    result.output = output
    result.error = None
    if token_usage is not None:
        result.token_usage = token_usage
    await db.commit()
    await db.refresh(result)
    return result


async def mark_failed(
    db: AsyncSession, result_id: uuid.UUID, *, error: str
) -> GenerationResult | None:
    """Transition a row ``pending`` → ``failed`` with an error message.

    Returns None if the row is missing.
    """
    result = await db.get(GenerationResult, result_id)
    if result is None:
        return None
    result.status = GENERATION_STATUS_FAILED
    result.error = error
    await db.commit()
    await db.refresh(result)
    return result


async def list_results(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    *,
    tool_id: str | None = None,
    pinned: bool | None = None,
    limit: int = 50,
) -> list[GenerationResult]:
    """List a campaign's results, newest first, optionally filtered.

    ``tool_id`` narrows to one tool; ``pinned`` (when not None) narrows to
    pinned or unpinned rows.
    """
    stmt = select(GenerationResult).where(GenerationResult.campaign_id == campaign_id)
    if tool_id is not None:
        stmt = stmt.where(GenerationResult.tool_id == tool_id)
    if pinned is not None:
        stmt = stmt.where(GenerationResult.pinned.is_(pinned))
    stmt = stmt.order_by(
        GenerationResult.created_at.desc(), GenerationResult.id.desc()
    ).limit(limit)
    rows = await db.scalars(stmt)
    return list(rows)


async def set_pinned(
    db: AsyncSession, result_id: uuid.UUID, pinned: bool
) -> GenerationResult | None:
    """Set or clear the pinned flag. Returns None if the row is missing."""
    result = await db.get(GenerationResult, result_id)
    if result is None:
        return None
    result.pinned = pinned
    await db.commit()
    await db.refresh(result)
    return result


async def delete_result(db: AsyncSession, result_id: uuid.UUID) -> bool:
    """Delete a result row. Returns True if a row was deleted, False if absent."""
    result = await db.get(GenerationResult, result_id)
    if result is None:
        return False
    await db.delete(result)
    await db.commit()
    return True


async def delete_expired(db: AsyncSession, *, older_than_days: int = 30) -> int:
    """Delete UNPINNED rows older than the cutoff. NEVER deletes pinned rows.

    Returns the number of rows deleted. Idempotent — rows already outside the
    window on a prior run are gone, so a re-run deletes nothing further.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(days=older_than_days)
    result = await db.execute(
        delete(GenerationResult).where(
            GenerationResult.pinned.is_(False),
            GenerationResult.created_at < cutoff,
        )
    )
    await db.commit()
    return result.rowcount or 0
