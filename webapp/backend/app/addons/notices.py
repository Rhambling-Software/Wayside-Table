"""A line an add-on shows on one of the app's own pages
(docs/design/add-on-seam.md, section 6).

The page asks once, as it opens. A notice is extra: an add-on that fails or is
slow shows nothing, and the page is as it would be without one.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal

from app.addons import loader
from app.addons.policy import ANSWER_SECONDS, Action

logger = logging.getLogger(__name__)

#: ``campaign`` is the top of every page of a campaign. There, a notice is shown
#: in place of the campaign's ``read_only_reason``. ``campaign-ai`` is beside what
#: uses AI there: one that ``blocks`` is shown and greys all of it out (#1857).
Page = Literal["home", "campaign", "campaign-ai", "new-campaign", "delete-account"]


@dataclass(frozen=True)
class Place:
    page: Page
    #: Who is looking.
    account_id: uuid.UUID
    #: ``campaign`` and ``campaign-ai``: which one. They are a member of it.
    campaign_id: uuid.UUID | None = None


@dataclass(frozen=True)
class Notice:
    #: Sentences for the person. The add-on writes them.
    title: str
    text: str | None = None
    #: ``hint`` is a quiet line, ``warn`` stands out.
    kind: Literal["hint", "quiet", "warn"] = "quiet"
    action: Action | None = None
    #: What the page is for can't be done now, so its button waits. The add-on's
    #: ``policy`` is still what refuses.
    blocks: bool = False


Notices = Callable[[Place], Awaitable[list[Notice]]]


async def at(place: Place) -> list[Notice]:
    addon = loader.current()
    if addon is None or addon.notices is None:
        return []
    try:
        async with asyncio.timeout(ANSWER_SECONDS):
            return list(await addon.notices(place))
    except Exception as exc:  # noqa: BLE001 - whatever it is, the page goes on
        logger.error(
            "The add-on has no notices for %s: %s", place.page, type(exc).__name__
        )
        return []
