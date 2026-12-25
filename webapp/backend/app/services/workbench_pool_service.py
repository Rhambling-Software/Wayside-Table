"""Redis-backed prefetch pool for "instant" GM Workbench tools (#155).

The zero-latency draw buffer behind prefetchable tools (e.g. ``instant_npc``).
A background Celery task runs the tool and pushes each item from its
``pool_field`` list into a per-campaign+tool Redis list; the draw endpoint
``LPOP``s one so "conjure an NPC" never waits on the LLM. Modelled on the name
prefetch cache (``planning_tasks.py``): same lock+TTL philosophy, but a list
(drawn one at a time) rather than a single cached batch.

Keeping the Redis access here (out of routers/tasks) also lets tests patch these
functions directly instead of mocking the raw client.
"""

import hashlib
import json
import logging

from app import redis_pool

logger = logging.getLogger(__name__)

# ``campaign_id`` is ``pool_owner``: the campaign and its game.
_POOL_KEY = "workbench_pool:{campaign_id}:{tool_id}"
_POOL_TTL_SECONDS = 2 * 3600  # 2 hours, matching the name cache
_MAX_POOL = 15  # cap so a runaway refill can't grow the list unbounded
REFILL_THRESHOLD = 2  # trigger a background refill when the pool drops to/below


def _pool_key(campaign_id: str, tool_id: str) -> str:
    return _POOL_KEY.format(campaign_id=campaign_id, tool_id=tool_id)


async def pool_size(campaign_id: str, tool_id: str) -> int:
    """Return the number of items currently buffered for a campaign+tool."""
    async with redis_pool.adhoc_client() as r:
        return int(await r.llen(_pool_key(campaign_id, tool_id)))


async def draw_from_pool(campaign_id: str, tool_id: str) -> dict | None:
    """Atomically pop the next buffered item, or None if the pool is empty."""
    async with redis_pool.adhoc_client() as r:
        raw = await r.lpop(_pool_key(campaign_id, tool_id))
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        return None


async def put_back(campaign_id: str, tool_id: str, item: dict) -> None:
    """Return a drawn item to the front: the draw it was for did not happen."""
    key = _pool_key(campaign_id, tool_id)
    async with redis_pool.adhoc_client() as r:
        await r.lpush(key, json.dumps(item))
        await r.expire(key, _POOL_TTL_SECONDS)


def pool_owner(campaign) -> str:
    """What a pool is kept under: the campaign and the game it plays, so an
    idea made for one game is not drawn after a change to another (#1694)."""
    game = f"{campaign.game_system_id or ''}|{campaign.game_system or ''}"
    return f"{campaign.id}:{hashlib.sha256(game.encode()).hexdigest()[:12]}"


async def fill_pool(campaign_id: str, tool_id: str, items: list[dict]) -> int:
    """Append items to the pool (JSON-encoded), capped at ``_MAX_POOL``.

    Refreshes the key's TTL. Returns the pool length after the fill. A no-op for
    an empty ``items`` list.
    """
    if not items:
        return await pool_size(campaign_id, tool_id)
    key = _pool_key(campaign_id, tool_id)
    async with redis_pool.adhoc_client() as r:
        current = int(await r.llen(key))
        room = max(0, _MAX_POOL - current)
        to_add = items[:room]
        if to_add:
            await r.rpush(key, *[json.dumps(item) for item in to_add])
            await r.expire(key, _POOL_TTL_SECONDS)
        return int(await r.llen(key))
