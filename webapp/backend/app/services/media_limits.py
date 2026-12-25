"""Who may add a picture or a file, and how often the server will fetch one (#1181).

Two small rules that every route that stores a picture shares, so none of them
can forget either:

* :func:`require_may_add` -- the campaign's "Who can add pictures and files"
  (``campaigns.media_add_mode``): everyone who can edit the page (the default),
  or only the GMs. Asked on every upload route and on the bring-it-in routes,
  on the server; the editor's hiding of a button is not the rule.
* :func:`charge_fetch` -- a limit on how many pictures the server will fetch
  from other sites for one person and for one campaign in a window, so the
  bring-it-in routes cannot be used to hammer another site. A fixed window in
  Redis DB 0 (never DB 1 or 2: those are Celery's). If Redis cannot be reached
  the fetch is refused, not allowed: the limit is the protection.
"""

from __future__ import annotations

import logging
import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import redis_pool
from app.models.campaign import Campaign, CampaignMember, MemberRole

log = logging.getLogger(__name__)

#: Fetches one person may start in one window, over all campaigns.
FETCHES_PER_USER = 30
#: Fetches one campaign may start in one window, over all its members.
FETCHES_PER_CAMPAIGN = 60
#: The window, in seconds.
FETCH_WINDOW_SECONDS = 600

GM_ONLY_WORDS = "Only the GMs of this campaign can add pictures and files."
SLOW_DOWN_WORDS = (
    "Too many pictures have been brought in from other sites just now. "
    "Try again in a few minutes."
)


async def media_add_mode(db: AsyncSession, campaign_id: uuid.UUID) -> str:
    mode = await db.scalar(
        select(Campaign.media_add_mode).where(Campaign.id == campaign_id)
    )
    return mode or "editors"


async def require_may_add(
    db: AsyncSession, campaign_id: uuid.UUID, user_id: uuid.UUID
) -> None:
    """403 unless the campaign lets *user_id* add pictures and files.

    Under ``gm_only`` only a GM of the campaign may; under ``editors`` this
    allows everyone, because the route has already checked the person may edit
    the page the file goes on. The caller must also have checked that *user_id*
    is a member."""
    if await media_add_mode(db, campaign_id) != "gm_only":
        return
    is_gm = await db.scalar(
        select(CampaignMember.user_id).where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.user_id == user_id,
            CampaignMember.role == MemberRole.gm,
        )
    )
    if is_gm is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=GM_ONLY_WORDS)


async def charge_fetch(
    campaign_id: uuid.UUID, user_id: uuid.UUID, *, count: int = 1
) -> None:
    """Count *count* fetches against *user_id* and *campaign_id*; 429 if either
    is over its limit for the window, 503 if the counter cannot be read.

    Charged before the fetch, and kept if the fetch fails: a refused or failed
    download still cost the other site a request."""
    keys = (
        (f"qb:media-fetch:user:{user_id}", FETCHES_PER_USER),
        (f"qb:media-fetch:campaign:{campaign_id}", FETCHES_PER_CAMPAIGN),
    )
    try:
        r = redis_pool.client()
        for key, limit in keys:
            used = await r.incrby(key, count)
            if used == count or await r.ttl(key) < 0:
                # The first charge of a window starts it; a key that somehow
                # lost its expiry would otherwise limit forever.
                await r.expire(key, FETCH_WINDOW_SECONDS)
            if used > limit:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=SLOW_DOWN_WORDS,
                    headers={"Retry-After": str(FETCH_WINDOW_SECONDS)},
                )
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001 - Redis down: refuse, do not allow
        log.warning("Could not read the picture fetch counter", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Wayside Table can't bring in pictures right now. Try again in a few minutes.",
        ) from None
