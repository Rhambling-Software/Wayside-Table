"""How many ``/ask`` questions one person may ask in a day (#1820, D418).

Every answer is a call to the language model, and one person could make any
number of them. An administrator sets the number in Admin → AI models; 0 is no
limit. It is per person over every campaign here, so moving to another server
doesn't start it again.

A day is 24 hours from the first question, not a calendar day, which would be
some players' evening. The count is in Redis DB 0 (never DB 1 or 2: those are
Celery's). If it can't be read the question is refused: the limit is the
protection.
"""

from __future__ import annotations

import logging
import math

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app import redis_pool
from app.services import settings_service

log = logging.getLogger(__name__)

DAY_SECONDS = 24 * 60 * 60


def _key(discord_user_id: str) -> str:
    return f"qb:ask:{discord_user_id}"


async def charge(db: AsyncSession, discord_user_id: str | None) -> None:
    """Count one question, or refuse it with a 429 that says when to ask again.

    Without *discord_user_id* (a bot older than 5.6.0) there is nobody to count
    it against, and it is let through.
    """
    limit = await settings_service.get_ask_daily_limit(db)
    if not discord_user_id or limit == 0:
        return
    key = _key(discord_user_id)
    try:
        r = redis_pool.client()
        used = await r.incrby(key, 1)
        left = await r.ttl(key)
        if left < 0:
            # The first question of a day starts it. One that lost its expiry
            # would otherwise be counted for good.
            await r.expire(key, DAY_SECONDS)
            left = DAY_SECONDS
        if used > limit:
            await r.incrby(key, -1)
    except Exception:  # noqa: BLE001 - Redis down: refuse, do not allow
        log.warning("Could not read the /ask counter", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Wayside Table can't answer questions right now. Try again in a few minutes.",
        ) from None
    if used > limit:
        asked = "1 question" if limit == 1 else f"{limit} questions"
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                f"You've asked {asked} in the last day, which is the limit here. "
                f"You can ask again in {_wait(left)}."
            ),
            headers={"Retry-After": str(left)},
        )


async def give_back(discord_user_id: str | None) -> None:
    """A question that got no answer doesn't count."""
    if not discord_user_id:
        return
    key = _key(discord_user_id)
    try:
        r = redis_pool.client()
        if int(await r.get(key) or 0) > 0:
            await r.incrby(key, -1)
    except Exception:  # noqa: BLE001 - the failure being reported matters more
        log.warning("Could not give back an /ask question", exc_info=True)


def _wait(seconds: int) -> str:
    hours = math.ceil(seconds / 3600)
    if hours > 1:
        return f"about {hours} hours"
    minutes = max(1, math.ceil(seconds / 60))
    return "a minute" if minutes == 1 else f"about {minutes} minutes"
