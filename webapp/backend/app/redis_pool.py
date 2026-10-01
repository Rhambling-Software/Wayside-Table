"""One async Redis connection pool per event loop (#573).

An ``redis.asyncio`` connection is bound to the event loop it was opened on —
its ``StreamReader``/``StreamWriter`` hold that loop's selector and transport.
A pool built once at import and shared for the life of the process is therefore
only safe while the process has one loop, which is true of the web app and
false of a Celery worker: every task runs its own ``asyncio.run(...)``, which
closes its loop on the way out. The next task's first command against an
inherited connection raises ``RuntimeError: Event loop is closed``.

That was #573. The symptom was quiet rather than loud, which is why it survived
a release: :mod:`app.services.provider_slots` fails open by design, so every
LLM call in the post-session fan-out logged "could not reach Redis … running
without a concurrency cap" and ran uncapped — the provider concurrency cap
simply never applied to the fan-out. Half the calls, in fact: the failure
poisons the connection, redis-py drops it, the next call opens a fresh one on
the *then*-current loop, which the following task in turn finds closed.

:func:`app.database.task_session` already solves the same problem for
SQLAlchemy by giving each task a throw-away ``NullPool`` engine. This is that
answer for Redis, with pooling kept: cache a pool per running loop, and drop
any whose loop has closed. Within one loop — a request, a task — nothing
changes and connections are still reused.

Callers ask for a *client* (:func:`client`), which is a cheap wrapper checked
out per call, exactly as before. Only the pool behind it is cached, and only
per loop.

Nothing has to close a discarded pool, and nothing can: its connections belong
to a loop that is already closed, so there is no loop left to close them on.
Dropping the reference is enough — the connection, its transport and its socket
are one reference cycle, and the cyclic collector closes the socket when it
takes them. Measured over a thousand ``asyncio.run`` cycles against a real
Redis: open descriptors oscillate between five and about thirty-five as the
collector runs, never trend upward, and return to the starting five on a forced
collection. A pool per task would otherwise be a descriptor per task, which in
a worker that never restarts is a slow way to run out of them.
"""

from __future__ import annotations

import asyncio

import redis.asyncio as aioredis

from app.config import settings

#: Seconds to wait for a TCP connect to Redis (#841). Matches the Celery broker
#: (``app.tasks.celery_app``), so a dead Redis costs the same everywhere.
CONNECT_TIMEOUT_SECONDS = 2.0

#: Seconds to wait for a reply to one command (#841). Without it a paused or
#: black-holed Redis leaves the request that touched it hanging forever — it does
#: not block the event loop, but it never answers.
#:
#: Longer than the connect timeout on purpose. On an async client the wait is
#: measured on the event loop, so a loop that stalls for a few seconds under
#: load (#841 measured such stalls) would count against it, and a session
#: lookup that timed out is an error on every signed-in request. Ten seconds
#: still ends a request against a hung Redis; it is not there to catch a slow
#: one.
#:
#: **Never use it for a blocking read.** A ``socket_timeout`` also caps how long
#: ``BLPOP`` / ``XREAD BLOCK`` / ``pubsub.listen()`` may wait for data, so any
#: client that blocks must come from :func:`blocking_client` instead.
SOCKET_TIMEOUT_SECONDS = 10.0

#: Keyword arguments for every client that sends only short commands.
TIMEOUT_KWARGS: dict[str, float] = {
    "socket_connect_timeout": CONNECT_TIMEOUT_SECONDS,
    "socket_timeout": SOCKET_TIMEOUT_SECONDS,
}

#: Keyword arguments for a client that holds a blocking read open. The connect
#: timeout still applies; the read timeout is deliberately absent (``None``)
#: because the caller bounds its own wait (``get_message(timeout=…)``).
BLOCKING_TIMEOUT_KWARGS: dict[str, float | None] = {
    "socket_connect_timeout": CONNECT_TIMEOUT_SECONDS,
    "socket_timeout": None,
}

#: Live pools, keyed by the loop their connections belong to.
#:
#: Keyed by the loop object rather than ``id(loop)`` because a freed loop's id
#: can be reused by the next one, which would hand a new loop a dead pool — the
#: precise bug this module exists to remove. Holding a reference to a loop is
#: harmless: closed ones are dropped on the next call, so at most one dead loop
#: is retained, and only until somebody asks for a client.
_pools: dict[asyncio.AbstractEventLoop, aioredis.ConnectionPool] = {}

#: The same, for :func:`blocking_client` — a separate pool so a blocking read
#: never inherits the read timeout.
_blocking_pools: dict[asyncio.AbstractEventLoop, aioredis.ConnectionPool] = {}


def _new_pool() -> aioredis.ConnectionPool:
    """A pool for Redis DB 0 — the app's own; never DB 1/2, which are Celery's."""
    return aioredis.ConnectionPool.from_url(
        settings.redis_url, decode_responses=True, **TIMEOUT_KWARGS
    )


def _new_blocking_pool() -> aioredis.ConnectionPool:
    return aioredis.ConnectionPool.from_url(
        settings.redis_url, decode_responses=True, **BLOCKING_TIMEOUT_KWARGS
    )


def _pool_for_loop(
    cache: dict[asyncio.AbstractEventLoop, aioredis.ConnectionPool], build
) -> aioredis.ConnectionPool:
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return build()

    for dead in [known for known in cache if known.is_closed()]:
        cache.pop(dead, None)

    existing = cache.get(loop)
    if existing is None:
        existing = cache[loop] = build()
    return existing


def pool() -> aioredis.ConnectionPool:
    """The connection pool for the running event loop, built on first use.

    Called with no loop running — from synchronous setup code, or a test — this
    returns an unshared pool rather than caching one, because there is no loop
    to key it to and guessing wrong is how #573 happened.
    """
    return _pool_for_loop(_pools, _new_pool)


def client() -> aioredis.Redis:
    """A pool-backed async client for Redis DB 0, safe on any loop.

    Cheap: the client is a wrapper that checks a connection out per command and
    returns it. Closing one (``async with``) releases the client without tearing
    down the shared pool. Commands time out after :data:`SOCKET_TIMEOUT_SECONDS`
    with ``redis.exceptions.TimeoutError``.
    """
    return aioredis.Redis(connection_pool=pool())


def blocking_client() -> aioredis.Redis:
    """A client for code that waits on Redis for data (pub/sub, ``BLPOP``, …).

    Same as :func:`client` but with no read timeout, so a legitimate long wait is
    not cut short by the read timeout. The caller must bound its own wait.
    """
    return aioredis.Redis(
        connection_pool=_pool_for_loop(_blocking_pools, _new_blocking_pool)
    )


def adhoc_client() -> aioredis.Redis:
    """A throw-away client for Redis DB 0 that carries the standard timeouts.

    For call sites that open and close their own connection
    (``async with redis_pool.adhoc_client() as r``). Use this rather than
    ``aioredis.from_url(settings.redis_url, …)`` so no site can forget the
    timeouts (#841). Not cached, so it is safe on any loop.
    """
    return aioredis.from_url(
        settings.redis_url, decode_responses=True, **TIMEOUT_KWARGS
    )
