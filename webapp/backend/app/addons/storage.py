"""How much an add-on lets a campaign store (docs/design/add-on-seam.md, section 6).

Only shown, in the campaign's Files. What refuses a file is the add-on's
``policy``, asked ``file.store``.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable

from app.addons import loader
from app.addons.policy import ANSWER_SECONDS

logger = logging.getLogger(__name__)

#: In bytes. None is no limit.
StorageLimit = Callable[[uuid.UUID], Awaitable[int | None]]


async def limit_of(campaign_id: uuid.UUID) -> int | None:
    addon = loader.current()
    if addon is None or addon.storage_limit is None:
        return None
    try:
        async with asyncio.timeout(ANSWER_SECONDS):
            return await addon.storage_limit(campaign_id)
    except Exception as exc:  # noqa: BLE001 - whatever it is, the page goes on
        logger.error("The add-on has no storage limit: %s", type(exc).__name__)
        return None
