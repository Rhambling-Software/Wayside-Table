"""Name styles and Prep's generating tools.

Part of what was one file, ``campaigns.py`` (#1669). Mounted under
``/api/campaigns`` with the others.
"""

import logging
import uuid

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import ai_use, usage_service
from app.auth.dependencies import require_gm
from app.auth.limits import AI
from app.database import get_db
from app.enqueue import enqueue
from app.models.session import Session
from app.models.user import User
from app.routers.campaign_common import _run_session_or_404
from app.schemas.prep import GenerationResultResponse
from app.services import game_system_service
from app.services.generation_service import NameStyleRef

logger = logging.getLogger(__name__)


router = APIRouter()


# ── Names (#1257, D330, D331) ──────────────────────────────────────────────────
#
# A set of names is drawn by the built-in generator and recorded as a ``names``
# run by the workbench route (``POST …/workbench/names/generate``) or the
# session route. Nothing here calls a model except Describe, and only when the
# campaign has one.


@router.get("/{campaign_id}/names/styles")
async def list_name_styles(
    campaign_id: uuid.UUID,
    kind: str = Query(min_length=1, max_length=50),
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """The styles a kind of page offers, in order, for this campaign's game
    system (GM only), and whether the campaign has an AI to describe names."""
    from app.services import generation_service, name_service, settings_service

    campaign = await generation_service.load_campaign(db, campaign_id)
    system_key = generation_service._campaign_system_key(campaign)
    rows = name_service.style_rows(kind.strip().lower(), system_key)
    if rows is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Wayside Table doesn't recognize the kind “{kind}”.",
        )
    llm_cfg = await settings_service.get_llm_config(db, campaign_id=campaign_id)
    return {
        "kind": kind.strip().lower(),
        "styles": rows,
        "ai_configured": llm_cfg is not None,
    }


class NameDescribeRequest(NameStyleRef):
    name: str = Field(min_length=1, max_length=200)
    # The pronouns the roll chose for this person (#1378), so the line is
    # written with them.
    pronouns: str | None = Field(default=None, max_length=120)


@router.post("/{campaign_id}/names/describe", dependencies=[AI])
async def describe_name(
    campaign_id: uuid.UUID,
    data: NameDescribeRequest,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """One line about a name, written by the campaign's own AI (GM only).

    409 when the campaign has no AI: names come without a description then.
    """
    from app.services import generation_service, name_service, settings_service

    llm_cfg = await settings_service.get_llm_config(db, campaign_id=campaign_id)
    await ai_use.ask(db, campaign_id, "names.describe", llm_cfg, actor_id=_user.id)
    if llm_cfg is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=name_service.NO_AI_DETAIL
        )
    campaign = await generation_service.load_campaign(db, campaign_id)
    system_context = await game_system_service.resolve_system_prompt_context(
        db, campaign
    )
    # No database connection is held while the model writes.
    await db.commit()
    try:
        async with usage_service.recorded(campaign_id, "names.describe", llm_cfg):
            description = await name_service.describe(
                llm_cfg=llm_cfg,
                kind=data.kind,
                style=data.style,
                name=data.name.strip(),
                campaign_name=campaign.name
                if campaign is not None
                else "Wayside Table",
                system=system_context,
                pronouns=data.pronouns,
            )
    except Exception as exc:
        logger.warning("Name description failed for campaign %s: %s", campaign_id, exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The AI couldn't write a description. Try again.",
        ) from exc
    return {"description": description}


# ── GM Workbench generation history (#138) ─────────────────────────────────────
#
# The persistence + async-status layer the GM Workbench polls. Workbench tools
# (#136) write generation runs here (pending → ready/failed); this router exposes
# the history surface: list/filter, and delete with an undo. What keeps a run
# from the daily sweep is a prep sheet (D39); History's old pin/unpin is gone
# (P12). All GM-only and campaign-scoped; a result that belongs to another
# campaign 404s rather than leaking across campaigns.


# ``GenerationResultResponse`` lives in ``app.schemas.prep`` since lane 6, which
# reads the same rows as a sheet's History section.


async def _get_owned_generation_result(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    result_id: uuid.UUID,
    *,
    include_deleted: bool = False,
):
    """Fetch a generation result, 404ing unless it belongs to *campaign_id*
    (and, unless *include_deleted*, hasn't been deleted from History)."""
    from app.services import generation_result_service

    result = await generation_result_service.get_result(db, result_id)
    if (
        result is None
        or result.campaign_id != campaign_id
        or (result.deleted_at is not None and not include_deleted)
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that result. Check the link and try again.",
        )
    return result


async def _history_row(db: AsyncSession, result) -> GenerationResultResponse:
    from app.services import history_service

    (view,) = await history_service.run_views(db, [result])
    return GenerationResultResponse(**view)


@router.get(
    "/{campaign_id}/workbench/history",
    response_model=list[GenerationResultResponse],
)
async def list_workbench_history(
    campaign_id: uuid.UUID,
    tool_id: list[str] | None = Query(default=None),
    session_id: uuid.UUID | None = Query(default=None),
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[GenerationResultResponse]:
    """History, newest first. ``tool_id`` may repeat (History's groups,
    PR-149); ``session_id`` narrows to one session's runs. Each row says where
    the run lives and when it clears (PR-150)."""
    from app.services import generation_result_service, history_service

    rows = await generation_result_service.list_results(
        db, campaign_id, tool_id=tool_id, session_id=session_id
    )
    return [
        GenerationResultResponse(**view)
        for view in await history_service.run_views(db, rows)
    ]


@router.get(
    "/{campaign_id}/workbench/history/{result_id}",
    response_model=GenerationResultResponse,
)
async def get_workbench_result(
    campaign_id: uuid.UUID,
    result_id: uuid.UUID,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> GenerationResultResponse:
    """Fetch one generation result (GM only), 404 unless it belongs to the campaign.

    The polling primitive for async tools (#158): the frontend POSTs a tool,
    gets a ``pending`` row, then polls this until it flips to ``ready``/``failed``.
    """
    result = await _get_owned_generation_result(db, campaign_id, result_id)
    return await _history_row(db, result)


@router.delete(
    "/{campaign_id}/workbench/history/{result_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_workbench_result(
    campaign_id: uuid.UUID,
    result_id: uuid.UUID,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """Delete from History (IS-344): soft, with ``…/restore`` as its undo; the
    sweep purges it a day later. A run a prep sheet keeps (an item, For later,
    or its plan) is removed from the sheet instead: 409."""
    from app.services import generation_result_service, history_service

    result = await _get_owned_generation_result(db, campaign_id, result_id)
    if await history_service.is_kept(db, result):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This is kept in a prep sheet. Remove it from the sheet instead.",
        )
    await generation_result_service.soft_delete(db, result)


@router.post(
    "/{campaign_id}/workbench/history/{result_id}/restore",
    response_model=GenerationResultResponse,
)
async def restore_workbench_result(
    campaign_id: uuid.UUID,
    result_id: uuid.UUID,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> GenerationResultResponse:
    """Delete's undo, within the day before the sweep purges it."""
    from app.services import generation_result_service

    result = await _get_owned_generation_result(
        db, campaign_id, result_id, include_deleted=True
    )
    await generation_result_service.restore(db, result)
    return await _history_row(db, result)


# ── GM Workbench generation endpoint (#136) ────────────────────────────────────
#
# The single generalized entry point for every workbench tool. The tool is
# resolved from the registry by `tool_id`; the endpoint never grows a branch per
# tool — adding a tool is a registry entry (see services/generation_service.py).
# Declared AFTER the literal `/workbench/history…` routes so those win their
# exact paths (route-ordering convention).


def _format_param_errors(exc) -> str:
    """Render a Pydantic ValidationError into a compact human-readable detail."""
    parts = []
    for err in exc.errors():
        loc = ".".join(str(item) for item in err.get("loc", ())) or "body"
        parts.append(f"{loc}: {err.get('msg', 'invalid')}")
    return "; ".join(parts) or "Invalid parameters."


@router.post(
    "/{campaign_id}/workbench/{tool_id}/generate",
    response_model=GenerationResultResponse,
    dependencies=[AI],
)
async def run_workbench_tool(
    campaign_id: uuid.UUID,
    tool_id: str,
    params: dict | None = Body(default=None),
    session_id: uuid.UUID | None = Query(default=None),
    user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> GenerationResultResponse:
    """Run a GM Workbench tool (GM only).

    Validates the body against the tool's ``input_model`` (422 on failure; 404
    for an unknown ``tool_id``). Sync-allowed tools run inline and return a
    ``ready`` (or ``failed``) GenerationResult; async tools return a ``pending``
    result and enqueue a Celery task, which the frontend polls for via
    ``GET …/workbench/history``. ``session_id`` is optional metadata linking the
    run to a session — it must belong to this campaign when supplied.
    """
    from pydantic import ValidationError

    from app.services import (
        generation_result_service,
        generation_service,
        settings_service,
    )

    tool = generation_service.get_tool(tool_id)
    if tool is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Wayside Table has no workbench tool “{tool_id}”.",
        )

    try:
        validated = tool.input_model(**(params or {}))
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=_format_param_errors(exc),
        )
    tool_params = validated.model_dump()

    if session_id is not None:
        session = await db.get(Session, session_id)
        if session is None or session.campaign_id != campaign_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Wayside Table can't find that session in this campaign.",
            )

    llm_cfg = await settings_service.get_llm_config(db, campaign_id=campaign_id)
    if tool.needs_llm:
        await ai_use.ask(
            db,
            campaign_id,
            generation_service.feature_of(tool.tool_id),
            llm_cfg,
            actor_id=user.id,
        )
    if llm_cfg is None and tool.needs_llm:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No LLM endpoint is set. An admin sets one in Admin → AI models.",
        )

    if tool.sync_allowed:
        # Fast, small-JSON tools run inline: create the row, execute, then flip
        # it to ready/failed. The transient pending state is never observed.
        campaign = await generation_service.load_campaign(db, campaign_id)
        row = await generation_result_service.run_and_record(
            db,
            campaign=campaign,
            tool=tool,
            params=tool_params,
            llm_cfg=llm_cfg,
            session_id=session_id,
            created_by=user.id,
        )
        return GenerationResultResponse.model_validate(row)

    # Async tools are queued; the frontend polls the history surface.
    row = await generation_result_service.create_result(
        db,
        campaign_id=campaign_id,
        tool_id=tool_id,
        params=tool_params,
        session_id=session_id,
        created_by=user.id,
    )
    from app.tasks.wiki_tasks import run_workbench_generation

    try:
        await enqueue(run_workbench_generation, str(row.id))
    except Exception as exc:
        # Nobody will ever run it: say so now, not when the clean-up finds it.
        detail = "Wayside Table couldn't start this. Try again in a minute."
        await generation_result_service.mark_failed(db, row.id, error=detail)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=detail
        ) from exc
    return GenerationResultResponse.model_validate(row)


# ── Prefetch draw pool for "instant" tools (#155) ──────────────────────────────


class WorkbenchDrawResponse(BaseModel):
    item: dict | None
    cached: bool
    # The one-item run the drawn item is (#693, lane 6), so it can be inserted
    # into a sheet, pinned and found in History. Null when nothing was drawn.
    result_id: uuid.UUID | None = None


def _require_prefetchable_tool(tool_id: str):
    """Resolve a prefetchable+poolable tool or 404."""
    from app.services import generation_service

    tool = generation_service.get_tool(tool_id)
    if tool is None or not tool.prefetchable or not tool.pool_field:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"The tool “{tool_id}” has nothing to draw from.",
        )
    return tool


@router.post(
    "/{campaign_id}/workbench/{tool_id}/prefetch",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[AI],
)
async def trigger_workbench_prefetch(
    campaign_id: uuid.UUID,
    tool_id: str,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Warm the draw pool for a prefetchable workbench tool in the background (GM only)."""
    from app.services import settings_service

    _require_prefetchable_tool(tool_id)
    llm_cfg = await settings_service.get_llm_config(db, campaign_id=campaign_id)
    await ai_use.ask(db, campaign_id, "workbench.pool", llm_cfg, actor_id=_user.id)
    if llm_cfg is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No LLM endpoint is set. An admin sets one in Admin → AI models.",
        )
    from app.tasks.planning_tasks import prefetch_workbench_pool

    await enqueue(prefetch_workbench_pool, str(campaign_id), tool_id)
    return {"detail": "Pool warm-up queued."}


@router.post(
    "/{campaign_id}/workbench/{tool_id}/draw",
    response_model=WorkbenchDrawResponse,
    dependencies=[AI],
)
async def draw_workbench_item(
    campaign_id: uuid.UUID,
    tool_id: str,
    session_id: uuid.UUID | None = Query(default=None),
    user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> WorkbenchDrawResponse:
    """Draw one pre-generated item from a prefetchable tool's pool (GM only, #155).

    Pops the next buffered item with no LLM wait; when the pool runs low it
    queues a background refill. If the pool is cold, it generates a batch inline,
    returns one, buffers the rest, and kicks off a refill.

    Every draw leaves a one-item run (#693, lane 6), with no tokens spent, named
    by ``result_id``; ``session_id`` is the sheet it was drawn for. A cold draw's
    batch stays recorded too, as the run that spent the tokens.
    """
    from app.models.generation_result import GENERATION_STATUS_READY
    from app.services import (
        generation_result_service,
        generation_service,
        settings_service,
        workbench_pool_service,
    )
    from app.tasks.planning_tasks import prefetch_workbench_pool

    tool = _require_prefetchable_tool(tool_id)
    # Also what was made ahead of time: the tool isn't there while AI is off.
    await ai_use.refuse_if_off(db, campaign_id)
    session_id = await _run_session_or_404(db, campaign_id, session_id)
    cid = str(campaign_id)

    async def _served(drawn: dict) -> uuid.UUID:
        row = await generation_result_service.create_result(
            db,
            campaign_id=campaign_id,
            tool_id=tool_id,
            params=tool.input_model(count=1).model_dump()
            if "count" in tool.input_model.model_fields
            else {},
            status=GENERATION_STATUS_READY,
            output={tool.pool_field: [drawn]},
            session_id=session_id,
            created_by=user.id,
        )
        return row.id

    campaign = await generation_service.load_campaign(db, campaign_id)
    pool = workbench_pool_service.pool_owner(campaign)
    item = await workbench_pool_service.draw_from_pool(pool, tool_id)
    if item is not None:
        try:
            result_id = await _served(item)
        except Exception:
            # Paid for, and nobody got it.
            await workbench_pool_service.put_back(pool, tool_id, item)
            raise
        remaining = await workbench_pool_service.pool_size(pool, tool_id)
        if remaining <= workbench_pool_service.REFILL_THRESHOLD:
            await enqueue(prefetch_workbench_pool, cid, tool_id)
        return WorkbenchDrawResponse(item=item, cached=True, result_id=result_id)

    # Cold pool — generate a batch inline, return one, buffer the rest, refill.
    llm_cfg = await settings_service.get_llm_config(db, campaign_id=campaign_id)
    await ai_use.ask(db, campaign_id, "workbench", llm_cfg, actor_id=user.id)
    if llm_cfg is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No LLM endpoint is set. An admin sets one in Admin → AI models.",
        )
    params = tool.input_model().model_dump()
    # Recorded like every other inline tool run (#288). A cold-pool draw
    # generates a whole batch and buffers the remainder in Redis; without this
    # the batch — and its token cost — never appeared in Workbench history.
    row = await generation_result_service.run_and_record(
        db,
        campaign=campaign,
        tool=tool,
        params=params,
        llm_cfg=llm_cfg,
        created_by=user.id,
    )
    if row.status != GENERATION_STATUS_READY:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=row.error or "Generation failed.",
        )
    items = (row.output or {}).get(tool.pool_field) or []
    if not items:
        return WorkbenchDrawResponse(item=None, cached=False)
    if len(items) > 1:
        await workbench_pool_service.fill_pool(pool, tool_id, items[1:])
    await enqueue(prefetch_workbench_pool, cid, tool_id)
    return WorkbenchDrawResponse(
        item=items[0], cached=False, result_id=await _served(items[0])
    )
