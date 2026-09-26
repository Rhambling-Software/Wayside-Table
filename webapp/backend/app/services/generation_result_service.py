"""Lifecycle helpers for GM Workbench generation results (#138).

The persistence + async-status layer the whole Workbench polls. Workbench tools
(#136) create a row in ``pending`` state, run their generation asynchronously,
then transition it to ``ready`` (with output) or ``failed`` (with an error) —
the same shape the lore draft pipeline uses. A run is kept by being in a prep
sheet (lane 6, D39); everything else clears after 30 days. GMs can delete
(softly, with an undo) and list/filter history; the old keep-pin still works
until the old History panel goes.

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


async def run_and_record(
    db: AsyncSession,
    *,
    campaign,
    tool,
    params: dict,
    llm_cfg,
    session_id: uuid.UUID | None = None,
    created_by: uuid.UUID | None = None,
) -> GenerationResult:
    """Run a Workbench tool inline and record the attempt in ``generation_results``.

    Returns the row in its terminal state — ``ready`` with output and
    token_usage, or ``failed`` with the error. Callers that surface failures as
    HTTP errors should check ``row.status``.

    Exists because the create → run → mark pattern was open-coded in the
    Workbench endpoint while two other endpoints skipped it entirely, running
    the same tools and dropping the output outside the system of record (#288).
    Every inline tool run should go through here so history and token accounting
    stay complete.
    """
    from app.services import generation_service

    row = await create_result(
        db,
        campaign_id=campaign.id,
        tool_id=tool.tool_id,
        params=params,
        session_id=session_id,
        created_by=created_by,
    )
    try:
        result = await generation_service.run_tool(db, tool, campaign, params, llm_cfg)
    except Exception as exc:
        return await mark_failed(
            db, row.id, error=str(exc)[:1000] or type(exc).__name__
        )
    return await mark_ready(
        db, row.id, output=result.output, token_usage=result.token_usage
    )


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
    tool_id: str | list[str] | None = None,
    pinned: bool | None = None,
    session_id: uuid.UUID | None = None,
    limit: int = 50,
) -> list[GenerationResult]:
    """List a campaign's results, newest first, optionally filtered.

    ``tool_id`` narrows to one tool, or to any of a list (History's groups,
    PR-149); ``pinned`` (when not None) narrows to pinned or unpinned rows;
    ``session_id`` to the runs made for one session. A deleted run is left out.
    """
    stmt = select(GenerationResult).where(
        GenerationResult.campaign_id == campaign_id,
        GenerationResult.deleted_at.is_(None),
    )
    if isinstance(tool_id, str):
        stmt = stmt.where(GenerationResult.tool_id == tool_id)
    elif tool_id:
        stmt = stmt.where(GenerationResult.tool_id.in_(tool_id))
    if pinned is not None:
        stmt = stmt.where(GenerationResult.pinned.is_(pinned))
    if session_id is not None:
        stmt = stmt.where(GenerationResult.session_id == session_id)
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


#: How long a run no sheet keeps stays in History (D39), and how long a
#: deleted one waits for its undo.
RETENTION_DAYS = 30
DELETED_GRACE = timedelta(days=1)


async def soft_delete(db: AsyncSession, result: GenerationResult) -> None:
    """History's Delete (IS-344): gone from every read, back with restore."""
    if result.deleted_at is None:
        result.deleted_at = datetime.now(timezone.utc)
        await db.commit()


async def restore(db: AsyncSession, result: GenerationResult) -> None:
    if result.deleted_at is not None:
        result.deleted_at = None
        await db.commit()


def kept_clause(cutoff: datetime):
    """SQL: the run is kept (lane 6, D39).

    Kept is: in a sheet or For later (a live item holds it), or taken out of
    one after *cutoff* (it clears 30 days after its removal, not its making),
    or the plan a sheet names, or still carrying History's retired keep-pin.
    """
    from sqlalchemy import exists, or_

    from app.models.prep_item import PrepItem
    from app.models.prep_sheet import PrepSheet

    return or_(
        GenerationResult.pinned.is_(True),
        exists().where(
            PrepItem.generation_result_id == GenerationResult.id,
            or_(PrepItem.removed_at.is_(None), PrepItem.removed_at >= cutoff),
        ),
        exists().where(PrepSheet.plan_result_id == GenerationResult.id),
    )


async def delete_expired(
    db: AsyncSession, *, older_than_days: int = RETENTION_DAYS
) -> int:
    """The daily sweep: delete what nothing keeps, once it has had its time.

    * A run older than the cutoff that nothing keeps (:func:`kept_clause`): a
      live prep item, a removal within the window, a sheet's plan, or the
      retired pin. NEVER a pinned row, and never a run in a sheet.
    * A run deleted from History more than a day ago, kept or not: its undo
      has lapsed.

    Returns the number of rows deleted. Idempotent.
    """
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=older_than_days)
    expired = await db.execute(
        delete(GenerationResult)
        .where(
            GenerationResult.created_at < cutoff,
            ~kept_clause(cutoff),
        )
        .execution_options(synchronize_session=False)
    )
    purged = await db.execute(
        delete(GenerationResult)
        .where(GenerationResult.deleted_at < now - DELETED_GRACE)
        .execution_options(synchronize_session=False)
    )
    await db.commit()
    return (expired.rowcount or 0) + (purged.rowcount or 0)
