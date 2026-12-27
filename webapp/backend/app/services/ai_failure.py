"""What people are told when an AI request fails, and what an admin can read.

A provider's own error text can name the server's address, its account and its
model. A GM used to be shown it (#1820). They now get a sentence that says what
to do (:func:`words`), and the provider's text goes to Admin → Audit log
(:func:`record`), which only an admin can open.
"""

from __future__ import annotations

import logging
import uuid

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.addons.policy import AddonRefused, AddonUnavailable
from app.providers.errors import (
    ProviderError,
    ProviderInputTooLargeError,
    ProviderRateLimitError,
)
from app.services.llm_service import OutputBudgetExhausted, ReplyCutShort
from app.services.llm_transport import ContextWindowExceededError

logger = logging.getLogger(__name__)

BUSY = "The AI service is busy. Try again in a few minutes."
TOO_LONG = "That's more than the AI model can read at once. Shorten it, then try again."
REFUSED = (
    "The AI service refused the request. An admin can see why in Admin → Audit log."
)
DOWN = "The AI service isn't answering. Try again in a few minutes."
SLOW = "The AI service took too long to answer. Try again."
NOTHING = "The AI stopped before it wrote anything. Try again."
OTHER = "The AI couldn't finish this. Try again."

#: Statuses a service gives when the same request may work a little later.
_PASSING = frozenset({408, 425, 429, 500, 502, 503, 504, 529})
_MAX_DETAIL = 500
EVENT = "ai.request_failed"


def words(exc: BaseException) -> str:
    """What the person who asked is told."""
    if isinstance(exc, (ReplyCutShort, AddonRefused, AddonUnavailable)):
        return str(exc)
    if isinstance(exc, OutputBudgetExhausted):
        return NOTHING
    if isinstance(exc, (ContextWindowExceededError, ProviderInputTooLargeError)):
        return TOO_LONG
    if isinstance(exc, ProviderError):
        if isinstance(exc, ProviderRateLimitError) or exc.status_code == 429:
            return BUSY
        if exc.status_code == 413:
            return TOO_LONG
        if exc.status_code is not None and 400 <= exc.status_code < 500:
            return REFUSED
        return DOWN
    if isinstance(exc, (httpx.TimeoutException, TimeoutError)):
        return SLOW
    if isinstance(exc, (httpx.HTTPError, httpx.InvalidURL, ConnectionError)):
        return DOWN
    # Exactly these two: Wayside Table raises them with its own sentence. A
    # subclass is another library's, and its text can quote the reply.
    if type(exc) in (RuntimeError, ValueError):
        return str(exc)[:_MAX_DETAIL] or OTHER
    return OTHER


def is_passing(exc: BaseException) -> bool:
    """Whether the same request may work in a minute. A request that ran out
    of time isn't: it already cost a whole answer, and would again."""
    if isinstance(exc, ProviderInputTooLargeError):
        return False
    if isinstance(exc, ProviderError):
        return isinstance(exc, ProviderRateLimitError) or exc.status_code in _PASSING
    if isinstance(exc, httpx.TimeoutException):
        return isinstance(exc, (httpx.ConnectTimeout, httpx.PoolTimeout))
    return isinstance(exc, (httpx.TransportError, ConnectionError))


async def record(
    db: AsyncSession,
    exc: BaseException,
    *,
    doing: str,
    campaign_id: uuid.UUID | None = None,
    actor_id: uuid.UUID | None = None,
) -> str:
    """Keep the error's own text for an admin, when the person isn't shown it.
    Returns what they are shown. In the caller's transaction, which commits."""
    shown = words(exc)
    detail = str(exc).strip()
    if detail and detail != shown:
        from app.services import audit_service

        context: dict = {"error": detail[:_MAX_DETAIL], "kind": type(exc).__name__}
        if isinstance(exc, ProviderError) and exc.status_code is not None:
            context["status"] = exc.status_code
        await audit_service.log_event(
            db,
            EVENT,
            f"An AI request failed: {doing}.",
            actor_id=actor_id,
            context=context,
            campaign_id=campaign_id,
        )
    return shown
