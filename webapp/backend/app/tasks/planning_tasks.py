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
                        .where(Campaign.id == uuid.UUID(campaign_id))
                    )
                    campaign = campaign_result.scalar_one_or_none()
                    llm_cfg = await settings_service.get_llm_config(db)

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
                            endpoint_url=llm_cfg.endpoint_url,
                            api_key=llm_cfg.api_key,
                            model=llm_cfg.model,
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
