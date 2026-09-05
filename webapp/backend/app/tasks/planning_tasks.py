"""Celery tasks for the GM campaign planning workspace."""

import asyncio
import logging
import uuid

from app.tasks.celery_app import celery_app

logger = logging.getLogger(__name__)

_NAME_CACHE_TTL_SECONDS = 2 * 3600  # 2 hours
_NAME_CACHE_KEY = "name_cache:{campaign_id}:{category}"

_ALL_CATEGORIES = [
    "player_character",
    "npc",
    "settlement",
    "country",
    "geography",
    "organization",
    "deity",
    "business",
    "historical_event",
    "artifact",
    "creature",
    "concept",
    "document",
]


def _cache_key(campaign_id: str, category: str) -> str:
    return _NAME_CACHE_KEY.format(campaign_id=campaign_id, category=category)


@celery_app.task(bind=True, max_retries=2, default_retry_delay=30)
def prefetch_name_options(self, campaign_id: str) -> dict:
    """Generate name options for all categories and cache them in Redis.

    Uses a Redis lock (name_prefetch_lock:{campaign_id}) so concurrent
    triggers from multiple tabs only run once per campaign.
    """

    async def _run() -> dict:
        import json

        import redis.asyncio as aioredis
        from sqlalchemy import select
        from sqlalchemy.orm import selectinload

        from app.config import settings
        from app.database import task_session
        from app.models.campaign import Campaign
        from app.services import audio_service, game_system_service, settings_service

        lock_key = f"name_prefetch_lock:{campaign_id}"
        results: dict[str, str] = {}

        async with aioredis.from_url(settings.redis_url, decode_responses=True) as r:
            acquired = await r.set(lock_key, "1", ex=300, nx=True)
            if not acquired:
                logger.info(
                    "prefetch_name_options: lock held for campaign %s, skipping",
                    campaign_id,
                )
                return {"skipped": True}

            try:
                async with task_session() as db:
                    campaign_result = await db.execute(
                        select(Campaign)
                        .options(selectinload(Campaign.game_system_ref))
                        .where(
                            Campaign.id == uuid.UUID(campaign_id),
                            # A trashed campaign resolves as absent (#405); the
                            # `if campaign` fallback below then applies, so no
                            # generated planning output carries its name.
                            Campaign.deleted_at.is_(None),
                        )
                    )
                    campaign = campaign_result.scalar_one_or_none()
                    # The campaign's own LLM if it has one (#128). Taken from
                    # the loaded row, so a trashed campaign — which resolves as
                    # absent just above — falls through to the instance
                    # default exactly as it did before, rather than reaching
                    # for the providers of a campaign being deleted.
                    llm_cfg = await settings_service.get_llm_config(
                        db, campaign_id=campaign.id if campaign else None
                    )

                    campaign_name = campaign.name if campaign else "Quest Board"
                    game_system = (
                        await game_system_service.resolve_system_prompt_context(
                            db, campaign
                        )
                        if campaign
                        else None
                    )
                    system_key = (
                        campaign.game_system_ref.key
                        if campaign and campaign.game_system_ref is not None
                        else None
                    )

                if llm_cfg is None:
                    logger.warning(
                        "prefetch_name_options: LLM not configured, skipping campaign %s",
                        campaign_id,
                    )
                    return {"skipped": True, "reason": "llm_not_configured"}

                for category in _ALL_CATEGORIES:
                    try:
                        options = await audio_service.generate_name_options(
                            category=category,
                            prompt=None,
                            campaign_name=campaign_name,
                            game_system=game_system,
                            target=llm_cfg,
                            system_key=system_key,
                        )
                        key = _cache_key(campaign_id, category)
                        await r.set(
                            key, json.dumps(options), ex=_NAME_CACHE_TTL_SECONDS
                        )
                        results[category] = "ok"
                        logger.debug(
                            "prefetch_name_options: cached %s for campaign %s",
                            category,
                            campaign_id,
                        )
                    except Exception as exc:
                        logger.warning(
                            "prefetch_name_options: failed category %s for campaign %s: %s",
                            category,
                            campaign_id,
                            exc,
                        )
                        results[category] = "error"
            finally:
                await r.delete(lock_key)

        return results

    try:
        return asyncio.run(_run())
    except Exception as exc:
        logger.error(
            "prefetch_name_options task failed for campaign %s: %s", campaign_id, exc
        )
        raise self.retry(exc=exc)


_WB_PREFETCH_LOCK = "workbench_prefetch_lock:{campaign_id}:{tool_id}"


@celery_app.task(bind=True, max_retries=2, default_retry_delay=30)
def prefetch_workbench_pool(self, campaign_id: str, tool_id: str) -> dict:
    """Refill the Redis draw pool for a prefetchable GM Workbench tool (#155).

    The generalised counterpart of :func:`prefetch_name_options`: a per-campaign
    + tool lock so concurrent triggers run once, then a single tool run whose
    ``pool_field`` items are pushed into the workbench draw pool. Only tools
    flagged ``prefetchable`` with a ``pool_field`` are eligible.
    """

    async def _run() -> dict:
        import redis.asyncio as aioredis

        from app.config import settings
        from app.database import task_session
        from app.services import (
            generation_service,
            settings_service,
            workbench_pool_service,
        )

        tool = generation_service.get_tool(tool_id)
        if tool is None or not tool.prefetchable or not tool.pool_field:
            return {"skipped": True, "reason": "not_prefetchable"}

        lock_key = _WB_PREFETCH_LOCK.format(campaign_id=campaign_id, tool_id=tool_id)
        async with aioredis.from_url(settings.redis_url, decode_responses=True) as r:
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
                    campaign = await generation_service.load_campaign(
                        db, uuid.UUID(campaign_id)
                    )
                    params = tool.input_model().model_dump()
                    result = await generation_service.run_tool(
                        db, tool, campaign, params, llm_cfg
                    )
                items = result.output.get(tool.pool_field) or []
                size = await workbench_pool_service.fill_pool(
                    campaign_id, tool_id, items
                )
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
