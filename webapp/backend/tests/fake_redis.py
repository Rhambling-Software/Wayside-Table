"""An in-process Redis, just large enough for the provider slot service (#356).

There is no Redis in this suite — ``conftest.py`` mocks external services — and
the property the slot tests assert is not observable through a mock that records
calls. "No more than two at once" is a claim about *state shared between
concurrent callers*, so the state has to be real even when the server is not.

Deliberately not a general fake. It implements the dozen commands
``app.services.provider_slots`` uses and nothing else, and the one place it
takes care to be exact is sorted-set ordering: rank decides admission, so a
``zrank`` that only approximated Redis would test nothing at all.

``fakeredis`` would be the obvious alternative and is not in the dev
dependencies. Adding one to test a single module is a poor trade for a surface
this small — and a surface this small is itself a design constraint worth
keeping, because every command added here is one more thing the slot service
depends on a real Redis doing identically.

Lives at ``tests/`` rather than beside its first caller because two suites need
it: the unit tests in ``test_provider_concurrency.py`` and the conformance case
that proves every adapter is actually gated (``tests/conformance``).
"""

from __future__ import annotations

import asyncio
import fnmatch
import types

from app.services import provider_slots


class FakeRedis:
    """The commands ``provider_slots`` uses, in process, with real semantics.

    Sorted sets are dicts of member -> score, ordered by ``(score, member)`` on
    read, which is what makes ``zrank`` mean what Redis means by it.

    TTLs are recorded and never enforced. Expiry is driven instead by moving the
    clock the slot service reads, because that is the thing that actually
    decides whether a lease is live — a fake that expired keys on its own would
    be asserting its own timer.
    """

    def __init__(self) -> None:
        self.strings: dict[str, str] = {}
        self.zsets: dict[str, dict[str, float]] = {}
        self.lists: dict[str, list[str]] = {}
        self.ttls: dict[str, int] = {}

    # ── sorted sets ───────────────────────────────────────────────────────────

    def _z(self, key: str) -> dict[str, float]:
        return self.zsets.setdefault(key, {})

    def _ordered(self, key: str) -> list[str]:
        return [
            m for m, _ in sorted(self._z(key).items(), key=lambda kv: (kv[1], kv[0]))
        ]

    async def zadd(self, key, mapping, xx=False, ch=False, **_):
        z = self._z(key)
        touched = 0
        for member, score in mapping.items():
            if xx and member not in z:
                continue
            if ch:
                touched += 1 if z.get(member) != float(score) else 0
            else:
                touched += 1 if member not in z else 0
            z[member] = float(score)
        return touched

    async def zrem(self, key, *members):
        z = self._z(key)
        return sum(1 for m in members if z.pop(m, None) is not None)

    async def zrank(self, key, member):
        order = self._ordered(key)
        return order.index(member) if member in order else None

    async def zcard(self, key):
        return len(self._z(key))

    async def zrangebyscore(self, key, minimum, maximum):
        lo = float("-inf") if minimum in ("-inf", b"-inf") else float(minimum)
        hi = float("inf") if maximum in ("+inf", b"+inf") else float(maximum)
        return [m for m in self._ordered(key) if lo <= self._z(key)[m] <= hi]

    async def zremrangebyscore(self, key, minimum, maximum):
        doomed = await self.zrangebyscore(key, minimum, maximum)
        return await self.zrem(key, *doomed) if doomed else 0

    # ── strings ───────────────────────────────────────────────────────────────

    async def incr(self, key):
        value = int(self.strings.get(key, "0")) + 1
        self.strings[key] = str(value)
        return value

    async def set(self, key, value, ex=None, **_):
        self.strings[key] = value
        if ex:
            self.ttls[key] = ex
        return True

    async def get(self, key):
        return self.strings.get(key)

    async def delete(self, *keys):
        return sum(1 for k in keys if self.strings.pop(k, None) is not None)

    async def expire(self, key, seconds):
        self.ttls[key] = seconds
        return True

    # ── lists ─────────────────────────────────────────────────────────────────

    async def lpush(self, key, *values):
        self.lists.setdefault(key, [])[0:0] = [str(v) for v in reversed(values)]
        return len(self.lists[key])

    async def ltrim(self, key, start, end):
        items = self.lists.get(key, [])
        self.lists[key] = items[start : (None if end == -1 else end + 1)]
        return True

    async def lrange(self, key, start, end):
        items = self.lists.get(key, [])
        return items[start : (None if end == -1 else end + 1)]

    # ── scan ──────────────────────────────────────────────────────────────────

    async def scan_iter(self, match=None, count=None):
        for key in list(self.strings):
            if match is None or fnmatch.fnmatch(key, match):
                yield key

    # ── for the tests ─────────────────────────────────────────────────────────

    def in_use(self, kind, provider, host) -> int:
        return len(self.zsets.get(provider_slots.slot_key(kind, provider, host), {}))


def install_fake_redis(monkeypatch) -> FakeRedis:
    """Point the slot service at an in-process Redis for one test.

    Without this the slot service reaches a Redis that is not there, fails open
    by design, and runs *uncapped* — so a concurrency test would pass or fail
    for reasons that have nothing to do with the gate.
    """
    fake = FakeRedis()
    monkeypatch.setattr(provider_slots, "_redis", lambda: fake)
    return fake


class LoopBoundPool:
    """A pool with a real ``redis.asyncio`` pool's one fatal property (#573).

    A connection is opened on whichever event loop is running at the time and
    keeps that loop's reader, writer and selector. Ask it for anything from a
    later loop and it raises — ``RuntimeError: Event loop is closed`` once the
    original has been closed, which is what a Celery worker's next
    ``asyncio.run`` sees.

    Nothing else about a pool is modelled. This exists so a test can ask "was
    the connection reused across a loop boundary?", which is unobservable
    through :class:`FakeRedis` alone because nothing in process cares which loop
    it is called from.
    """

    def __init__(self, state: FakeRedis) -> None:
        self.state = state
        self.loop = None
        self.opened = 0

    def check(self) -> None:
        running = asyncio.get_running_loop()
        if self.loop is None:
            self.loop = running
            self.opened += 1
            return
        if self.loop is running:
            return
        if self.loop.is_closed():
            raise RuntimeError("Event loop is closed")
        raise RuntimeError("Task attached to a different loop")


class LoopBoundRedis:
    """A :class:`FakeRedis` reached through a :class:`LoopBoundPool`."""

    def __init__(self, pool: LoopBoundPool) -> None:
        self._pool = pool

    def __getattr__(self, name):
        attr = getattr(self._pool.state, name)
        if not callable(attr):
            return attr

        def guarded(*args, **kwargs):
            self._pool.check()
            return attr(*args, **kwargs)

        return guarded


def install_loop_bound_redis(monkeypatch) -> tuple[FakeRedis, list[LoopBoundPool]]:
    """Give the slot service a Redis that minds which event loop it is on.

    Patches the ``redis.asyncio`` module :mod:`app.redis_pool` builds clients
    from, rather than ``provider_slots._redis`` as :func:`install_fake_redis`
    does, because the thing under test *is* the caching in between. Returns the
    shared state and the list of pools built, so a test can assert both that the
    calls agreed with each other and that a second loop got its own connection.
    """
    from app import redis_pool

    state = FakeRedis()
    pools: list[LoopBoundPool] = []

    class _ConnectionPool:
        @staticmethod
        def from_url(*_args, **_kwargs) -> LoopBoundPool:
            pool = LoopBoundPool(state)
            pools.append(pool)
            return pool

    def _Redis(*, connection_pool: LoopBoundPool) -> LoopBoundRedis:
        return LoopBoundRedis(connection_pool)

    monkeypatch.setattr(redis_pool, "_pools", {})
    monkeypatch.setattr(
        redis_pool,
        "aioredis",
        types.SimpleNamespace(ConnectionPool=_ConnectionPool, Redis=_Redis),
    )
    return state, pools


def install_fast_polling(monkeypatch) -> None:
    """Poll in milliseconds, so a queue drains inside a test.

    The production interval is seconds, tuned so a burst of workers does not
    hammer Redis for hours. A test that waited that out would be measuring
    ``asyncio.sleep``.
    """
    monkeypatch.setattr(provider_slots, "_SLOT_POLL_MIN_SECONDS", 0.001)
    monkeypatch.setattr(provider_slots, "_SLOT_POLL_MAX_SECONDS", 0.003)
