"""Celery tasks for the GM campaign planning workspace."""

import asyncio
import logging
import uuid

from app.tasks.celery_app import celery_app

logger = logging.getLogger(__name__)

_WB_PREFETCH_LOCK = "workbench_prefetch_lock:{campaign_id}:{tool_id}"


@celery_app.task(bind=True, max_retries=2, default_retry_delay=30)
def prefetch_workbench_pool(self, campaign_id: str, tool_id: str) -> dict:
    """Refill the Redis draw pool for a prefetchable GM Workbench tool (#155).

    A per-campaign + tool lock so concurrent triggers run once, then a single tool run whose
    ``pool_field`` items are pushed into the workbench draw pool. Only tools
    flagged ``prefetchable`` with a ``pool_field`` are eligible.
    """

    async def _run() -> dict:
        from app import redis_pool
        from app.database import task_session
        from app.services import (
            ai_use,
            generation_service,
            settings_service,
            workbench_pool_service,
        )

        tool = generation_service.get_tool(tool_id)
        if tool is None or not tool.prefetchable or not tool.pool_field:
            return {"skipped": True, "reason": "not_prefetchable"}

        lock_key = _WB_PREFETCH_LOCK.format(campaign_id=campaign_id, tool_id=tool_id)
        async with redis_pool.adhoc_client() as r:
            acquired = await r.set(lock_key, "1", ex=300, nx=True)
            if not acquired:
                logger.info(
                    "prefetch_workbench_pool: lock held for %s/%s, skipping",
                    campaign_id,
                    tool_id,
                )
                return {"skipped": True, "reason": "locked"}
            try:
                async with task_session() as db:
                    # Warming a pool spends real tokens, so it spends the
                    # campaign's own where it has them (#128).
                    llm_cfg = await settings_service.get_llm_config(
                        db, campaign_id=uuid.UUID(campaign_id)
                    )
                    if llm_cfg is None:
                        return {"skipped": True, "reason": "llm_not_configured"}
                    if not await ai_use.allowed(
                        db, uuid.UUID(campaign_id), "workbench.pool", llm_cfg
                    ):
                        return {"skipped": True, "reason": "refused"}
                    campaign = await generation_service.load_campaign(
                        db, uuid.UUID(campaign_id)
                    )
                    if campaign is None:
                        return {"skipped": True, "reason": "campaign_gone"}
                    # Before the run: ideas made for this game stay under it.
                    owner = workbench_pool_service.pool_owner(campaign)
                    params = tool.input_model().model_dump()
                    result = await generation_service.run_tool(
                        db, tool, campaign, params, llm_cfg, feature="workbench.pool"
                    )
                items = result.output.get(tool.pool_field) or []
                size = await workbench_pool_service.fill_pool(owner, tool_id, items)
                return {"filled": len(items), "pool_size": size}
            finally:
                await r.delete(lock_key)

    try:
        return asyncio.run(_run())
    except Exception as exc:
        logger.error(
            "prefetch_workbench_pool failed for campaign %s tool %s: %s",
            campaign_id,
            tool_id,
            exc,
        )
        raise self.retry(exc=exc)
