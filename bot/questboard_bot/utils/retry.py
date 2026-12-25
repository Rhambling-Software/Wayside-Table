"""Try a call again when Discord or Wayside Table only failed for a moment (#1617).

The retry wraps one call, never a whole notification handler: a handler run
twice would post twice.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from typing import TypeVar

import aiohttp
import discord
import httpx

log = logging.getLogger(__name__)

T = TypeVar("T")

#: Seconds to wait before each further try. discord.py already repeats most 5xx
#: answers itself within a few seconds; this is for an outage longer than that.
RETRY_DELAYS: tuple[float, ...] = (2.0, 10.0, 30.0)


def is_transient(exc: BaseException) -> bool:
    """Whether the same call may well work a little later."""
    if isinstance(exc, discord.RateLimited):
        return True
    if isinstance(exc, discord.HTTPException):
        return _is_transient_status(exc.status)
    if isinstance(exc, httpx.HTTPStatusError):
        return _is_transient_status(getattr(exc.response, "status_code", None))
    return isinstance(
        exc, (httpx.TransportError, aiohttp.ClientError, asyncio.TimeoutError, OSError)
    )


def _is_transient_status(status: object) -> bool:
    return isinstance(status, int) and (status >= 500 or status == 429)


async def again(
    call: Callable[[], Awaitable[T]],
    *,
    what: str,
    delays: Sequence[float] | None = None,
) -> T:
    """Await ``call()``, and again after each delay while it fails transiently.

    Any other error, and the last transient one, is raised. ``delays=()`` tries
    once.
    """
    for delay in RETRY_DELAYS if delays is None else delays:
        try:
            return await call()
        except Exception as exc:
            if not is_transient(exc):
                raise
            log.warning("Could not %s (%s); trying again in %gs.", what, exc, delay)
        await asyncio.sleep(delay)
    return await call()
