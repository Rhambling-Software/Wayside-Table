"""The last look before anything is sent to an AI: has the campaign turned AI
features off since the work began (#1857)?

Every job asks when it starts, and finds no model if they are off. This is for the
ones already at work, some of them for an hour. Every request to a language model
passes :func:`check`, with the campaign its ``LLMConfig`` is for, and so does every
request to a speech server, for the campaign named by :func:`working_for`.

It is a mark in Redis, set by ``ai_switch.turn``, because it is looked at before each
request. With Redis away nothing is stopped here, and jobs still ask when they start.
"""

from __future__ import annotations

import logging
from contextvars import ContextVar

from app import redis_pool

logger = logging.getLogger(__name__)

#: Longer than any job takes. New ones ask the database.
_LASTS = 2 * 24 * 60 * 60
_campaign: ContextVar[str | None] = ContextVar("ai_gate_campaign", default=None)


class AiTurnedOff(RuntimeError):
    def __init__(self) -> None:
        super().__init__("Stopped because AI features were turned off.")


def _key(campaign_id) -> str:
    return f"qb:ai-off:{campaign_id}"


def working_for(campaign_id) -> None:
    """Whose audio the rest of this task sends."""
    _campaign.set(str(campaign_id))


async def mark(campaign_id, on: bool) -> None:
    try:
        async with redis_pool.client() as store:
            if on:
                await store.delete(_key(campaign_id))
            else:
                await store.set(_key(campaign_id), "1", ex=_LASTS)
    except Exception as exc:  # noqa: BLE001 - the switch itself is saved
        logger.error("Could not stop what is already at work: %s", type(exc).__name__)


async def check(campaign_id=None) -> None:
    """Raise :class:`AiTurnedOff` if it may no longer be sent."""
    campaign_id = campaign_id or _campaign.get()
    if campaign_id is None:
        return
    try:
        async with redis_pool.client() as store:
            off = await store.get(_key(campaign_id))
    except Exception as exc:  # noqa: BLE001
        logger.warning("Could not look at the AI switch: %s", type(exc).__name__)
        return
    if off:
        raise AiTurnedOff
