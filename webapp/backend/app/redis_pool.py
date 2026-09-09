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

#: Live pools, keyed by the loop their connections belong to.
#:
#: Keyed by the loop object rather than ``id(loop)`` because a freed loop's id
#: can be reused by the next one, which would hand a new loop a dead pool — the
#: precise bug this module exists to remove. Holding a reference to a loop is
#: harmless: closed ones are dropped on the next call, so at most one dead loop
#: is retained, and only until somebody asks for a client.
_pools: dict[asyncio.AbstractEventLoop, aioredis.ConnectionPool] = {}


def _new_pool() -> aioredis.ConnectionPool:
    """A pool for Redis DB 0 — the app's own; never DB 1/2, which are Celery's."""
    return aioredis.ConnectionPool.from_url(settings.redis_url, decode_responses=True)


def pool() -> aioredis.ConnectionPool:
    """The connection pool for the running event loop, built on first use.

    Called with no loop running — from synchronous setup code, or a test — this
    returns an unshared pool rather than caching one, because there is no loop
    to key it to and guessing wrong is how #573 happened.
    """
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return _new_pool()

    for dead in [known for known in _pools if known.is_closed()]:
        _pools.pop(dead, None)

    existing = _pools.get(loop)
    if existing is None:
        existing = _pools[loop] = _new_pool()
    return existing


def client() -> aioredis.Redis:
    """A pool-backed async client for Redis DB 0, safe on any loop.

    Cheap: the client is a wrapper that checks a connection out per command and
    returns it. Closing one (``async with``) releases the client without tearing
    down the shared pool.
    """
    return aioredis.Redis(connection_pool=pool())
