"""Provider-aware concurrency caps for the queue (#356).

Session processing is bursty and correlated: most groups play Friday or
Saturday evening, so a week's recordings arrive inside a few hours of each
other. Every provider has a limit and they are not the same limit — llama.cpp
serves ``--parallel`` slots, the bundled WhisperX server serialises on one GPU,
a CPU deployment is effectively serial, and a managed API publishes a rate limit
that changes without notice.

Before this module the pipeline had exactly one control: the worker's
``--concurrency=2``. That is a cap on *tasks*, not on provider requests, and the
two are unrelated — one task makes dozens of LLM calls, and two tasks against a
one-slot Whisper box is one too many. Exceeding a limit produced rate-limit
errors on hosted providers and, on self-hosted ones, something worse: llama.cpp
does not refuse an oversubscribed request, it queues it internally and slows
every in-flight request down together, so a burst became a pile of requests all
reaching their timeout at once.

**A burst should cost latency, not failures.** Nobody needs their recap within
thirty seconds. What a GM does need is to be told that the wait is a queue and
roughly how long it is, which is what :func:`record_session_wait` is for.

## The lease

A slot is a *lease*, not a lock, because the holder is a Celery worker that can
be OOM-killed mid-transcription. A lock would then be held forever by a process
that no longer exists, and the only recovery would be an operator flushing a
Redis key. A lease expires on its own.

Three keys per ``{kind, provider, host}``:

``qb:slot:{kind}:{provider}:{host}``
    ZSET of lease ids scored by expiry. Pruned by score on every acquire, which
    is what makes a crashed holder's slot free itself.

``qb:slotorder:{kind}:{provider}:{host}``
    ZSET of the same lease ids scored by a monotonic counter. **Rank is taken
    from here, never from the expiry set.** Renewing a lease pushes its expiry
    forward; if rank came from expiry, a long-running holder would be re-sorted
    behind a newcomer and both would believe they held the same slot. Scoring
    admission separately from expiry is what makes "the first N ids in" the
    holders, stably, under renewal. (This is the fair-semaphore shape from
    *Redis in Action* ch. 6, for the same reason it gives.)

``qb:slotwait:{kind}:{provider}:{host}``
    ZSET of waiters scored by *when their wait times out*. Because every waiter
    uses the same ceiling, expiry order is arrival order, so one ZSET gives both
    the pruning and the queue position with no second key.

Acquire is ``prune → INCR → ZADD both → ZRANK order``: if the rank is below the
limit the slot is ours, otherwise we remove ourselves and report no slot. It is
not a single atomic operation and does not need to be — every process derives
the same ordering from the same monotonic counter, so two racing acquirers get
two distinct ranks and exactly one of them can be under the limit.

## Why not a Lua script, or a Redis list as a token bucket

A Lua script would make acquire atomic in one round trip. It would also be
untestable without a real Redis, and this suite has none (see
``tests/conftest.py`` — external services are mocked). A BLPOP token list is
simpler still, but a token popped by a worker that then dies is gone until
someone notices; recovering it needs exactly the expiry bookkeeping above.

## Failing open

If Redis is unreachable the pipeline runs **uncapped** rather than stopping.
The cap is an optimisation over how fast work drains, not a correctness
guarantee, and a Redis outage that also froze every transcription would be a far
worse failure than a briefly oversubscribed GPU. Every such lease is marked
``degraded`` and logged.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import random
import time
import uuid
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, TypeVar
from urllib.parse import urlparse

import httpx
import redis.asyncio as aioredis

from app import redis_pool
from app.config import settings
from app.providers.errors import ProviderRateLimitError

log = logging.getLogger(__name__)

T = TypeVar("T")

KIND_ASR = "asr"
KIND_LLM = "llm"

# ── Key namespaces (Redis DB 0 — the app's own; never DB 1/2, Celery's) ───────
_SLOT_PREFIX = "qb:slot:"
_ORDER_PREFIX = "qb:slotorder:"
_SEQ_PREFIX = "qb:slotseq:"
_WAIT_PREFIX = "qb:slotwait:"
_HOLD_PREFIX = "qb:slothold:"
_META_PREFIX = "qb:slotmeta:"
# When a lease against {kind, provider, host} last released cleanly (ADMIN-14,
# §3.2) — the instance health page's "One finished 4 minutes ago" needs this
# per provider, and the queue view had nothing that recorded it before.
_FINISHED_PREFIX = "qb:slotfinished:"
SESSION_WAIT_PREFIX = "qb:session_wait:"
_ASIDE_PREFIX = "qb:slotaside:"

# The admission counter must outlive every lease that references it. If it
# expired while holders were still in the order set, the next acquire would come
# back with sequence 1, rank 0, and take a slot somebody else is using.
_SEQ_TTL_SECONDS = 24 * 3600

# Slack added to a lease TTL beyond the work it covers, so an operation that
# finishes right on its timeout still owns its slot when it releases.
_LEASE_SLACK_SECONDS = 90.0

# A lease held across a whole ASR phase is renewed rather than given a huge TTL:
# the TTL is the *recovery* time after a worker dies, and hours of it would pin a
# GPU behind a process that no longer exists.
ASR_LEASE_TTL_SECONDS = 300.0
ASR_RENEW_SECONDS = 90.0

# Rolling window of recent hold durations, per key, behind the wait estimate.
_HOLD_WINDOW = 20
_HOLD_TTL_SECONDS = 7 * 24 * 3600

# What to assume before that window has anything in it. Deliberately generous:
# an estimate that is too low reads as a broken product ("it said two minutes
# twenty minutes ago"), one that is too high reads as a slow one.
_DEFAULT_HOLD_SECONDS = {KIND_ASR: 600.0, KIND_LLM: 60.0}

# How long a "last finished" timestamp is worth keeping (ADMIN-14). A week
# comfortably outlives the 40-minute stuck threshold below; there is no
# reason to hold it any longer than the hold-duration window above does.
_FINISHED_TTL_SECONDS = 7 * 24 * 3600

# The drawing's own number ("nothing has finished in 40 minutes" reads as
# stuck, "one finished 4 minutes ago" reads as merely busy) — see
# queue_snapshot's verdict for the rest of the rule.
_STUCK_AFTER_SECONDS = 40 * 60

# How long an in-task LLM wait may last before the task gives up. Retrying the
# whole task is not an option here — the transcription is already done and
# re-running it would cost far more than the wait — so the wait happens in
# place, and this is the bound that keeps a wedged provider from holding a
# worker forever.
LLM_WAIT_CEILING_SECONDS = 900.0

# How often a waiter re-checks. Jittered between the two so a burst of workers
# that started together does not re-check together forever. Not per-kind: the
# ceiling above is an LLM policy, but the polling itself gates every kind.
_SLOT_POLL_MIN_SECONDS = 2.0
_SLOT_POLL_MAX_SECONDS = 5.0

# Queue retries for the ASR slot in ``process_audio``. Short, jittered and flat
# — never exponential. Exponential backoff is right for a failing dependency and
# wrong for a queue: it reorders a burst so that whoever waited longest waits
# longest again, and it idles the provider while every waiter sleeps.
ASR_RETRY_MIN_SECONDS = 20
ASR_RETRY_MAX_SECONDS = 40

#: How long a recording waits for the transcription server before it is called
#: failed. A busy evening on a server many groups share takes hours to clear, and
#: waiting costs nothing, so this only ends a wait that nobody is working on.
ASR_QUEUE_MAX_WAIT = timedelta(hours=24)
#: How often a recording that finds the server free lets an earlier one go first.
#: The earlier one asks at least every ``ASR_RETRY_MAX_SECONDS``, so after this many
#: times it isn't coming, and nobody waits for a message that was lost.
ASR_STEP_ASIDE_TIMES = 3

# The longest a provider's own ``Retry-After`` is allowed to push a re-queue
# out. Honouring the header is right; honouring it unbounded is not — a
# misconfigured gateway answering ``Retry-After: 86400`` would park a session
# for a day, and the header is the one number in this whole path that is chosen
# by somebody else's server.
ASR_RETRY_AFTER_MAX_SECONDS = 600

# How many times a 429 is honoured before the error is surfaced.
RATE_LIMIT_MAX_ATTEMPTS = 3
_RATE_LIMIT_BACKOFF_SECONDS = (5.0, 15.0, 45.0)
_RATE_LIMIT_MAX_SLEEP = 120.0

#: The session whose processing this code is running for, if any.
#:
#: A context variable rather than a parameter because the LLM wait happens
#: inside ``generate_structured_text``, eighteen call sites deep, and threading
#: a session id through all of them to reach one Redis write would be a much
#: larger and more fragile change than the feature justifies. Each Celery task
#: runs its own ``asyncio.run``, so the value cannot leak between sessions.
current_session_id: ContextVar[str | None] = ContextVar(
    "qb_provider_slot_session_id", default=None
)


#: True while this code is serving an HTTP request (set by
#: ``RequestScopeMiddleware``).
#:
#: An in-place wait for a slot is right for a Celery task and wrong for a
#: request: the browser, the reverse proxy and the person all give up long
#: before fifteen minutes, and the request pins a worker throughout. So a wait
#: inside a request becomes a fail-fast, wherever in the stack it is asked for.
#:
#: A flag at the boundary rather than a ``wait_for_slot=False`` threaded down
#: from each request-path caller: today's callers would be right and the one
#: written next month would silently hang, which is the eighteen-call-sites
#: failure this package exists to prevent.
serving_a_request: ContextVar[bool] = ContextVar("qb_serving_a_request", default=False)


class ProviderBusy(RuntimeError):
    """No slot was free and the caller would not (or could not) wait.

    Raised at the request paths — ``/ask``, the admin Test button — where
    hanging for fifteen minutes is worse than saying so. The message names the
    cap explicitly, because "busy" that could mean *our* queue or *their*
    outage is a support ticket.
    """


#: The provider package's own 429, under the name this module grew up with.
#:
#: There were briefly two of these — #356 and #359 were built in parallel and
#: each needed a typed 429 — and one is obviously right. The adapters raise
#: :class:`~app.providers.errors.ProviderRateLimitError`, it already carries the
#: ``retry_after`` this module acts on, and ``app.providers`` is the lower layer,
#: so that is the one that survives. The alias stays because it reads better at
#: the call sites here, where the subject is the queue rather than the adapter.
#:
#: This is a strict alias, not a subclass: ``except ProviderRateLimited`` and
#: ``except ProviderRateLimitError`` catch exactly the same thing, which is the
#: only property worth guaranteeing.
ProviderRateLimited = ProviderRateLimitError


@dataclass
class Lease:
    """One held slot.

    ``degraded`` marks a lease that was granted without Redis agreeing to it —
    see the module docstring on failing open. It is still released and still
    contributes a hold duration; it simply never bounded anything.
    """

    kind: str
    provider: str
    host: str
    lease_id: str
    limit: int | None
    ttl: float
    acquired_at: float
    degraded: bool = False
    released: bool = False
    _renewer: asyncio.Task | None = field(default=None, repr=False)

    @property
    def key(self) -> str:
        return slot_key(self.kind, self.provider, self.host)


# ── Naming ────────────────────────────────────────────────────────────────────


def endpoint_host(url: str) -> str:
    """Return the ``host:port`` a URL points at, for use in a slot key.

    The host is part of the key because the limit belongs to the *box*, not to
    the adapter: two campaigns pointed at two llama.cpp servers have four slots
    between them, not two, and one server serving both the LLM and (via a
    different adapter) something else still only has its own.
    """
    raw = (url or "").strip()
    if not raw:
        return "unspecified"
    if "://" not in raw:
        raw = f"//{raw}"
    return urlparse(raw).netloc.lower() or "unspecified"


def call_lease_ttl(timeout: float) -> float:
    """The lease TTL for a single request bounded by *timeout*.

    A lease must outlive the request it covers, or a slow-but-alive call has its
    slot reclaimed underneath it and the endpoint ends up with one more request
    in flight than it declared. The slack also covers the gap between the
    transport timing out and the caller getting round to releasing.
    """
    return float(timeout) + _LEASE_SLACK_SECONDS


def slot_key(kind: str, provider: str, host: str) -> str:
    return f"{_SLOT_PREFIX}{kind}:{provider}:{host}"


def _order_key(kind: str, provider: str, host: str) -> str:
    return f"{_ORDER_PREFIX}{kind}:{provider}:{host}"


def _seq_key(kind: str, provider: str, host: str) -> str:
    return f"{_SEQ_PREFIX}{kind}:{provider}:{host}"


def _wait_key(kind: str, provider: str, host: str) -> str:
    return f"{_WAIT_PREFIX}{kind}:{provider}:{host}"


def _hold_key(kind: str, provider: str, host: str) -> str:
    return f"{_HOLD_PREFIX}{kind}:{provider}:{host}"


def _meta_key(kind: str, provider: str, host: str) -> str:
    return f"{_META_PREFIX}{kind}:{provider}:{host}"


def _finished_key(kind: str, provider: str, host: str) -> str:
    return f"{_FINISHED_PREFIX}{kind}:{provider}:{host}"


def session_wait_key(session_id: str) -> str:
    return f"{SESSION_WAIT_PREFIX}{session_id}"


# ── Redis client ──────────────────────────────────────────────────────────────


def _redis() -> aioredis.Redis:
    """Return a pool-backed async client for Redis DB 0.

    The pool behind it is built on first use rather than at import — so a Celery
    worker forking before it ever touches a slot does not inherit a connection,
    and importing this module in a test costs nothing — and is keyed on the
    running event loop.

    Per loop is not a detail: every Celery task is its own ``asyncio.run``, and
    a connection opened under a loop that has since closed answers every command
    with ``RuntimeError: Event loop is closed``. Failing open then turns the cap
    off for the whole post-session fan-out without anything looking broken,
    which is #573. See :mod:`app.redis_pool`.
    """
    return redis_pool.client()


# ── Limits ────────────────────────────────────────────────────────────────────


def resolve_limit(kind: str, declared: int | None) -> int | None:
    """Return the cap in force: the operator's override, else *declared*.

    The override wins outright and in both directions. A self-hoster running
    ``--parallel 4`` needs to be able to say so, and one who has learned their
    box thrashes at 2 needs to be able to say that too — neither is something an
    adapter's class default can know.

    ``0`` and negatives are read as *unset*. Taken literally, ``0`` would mean
    "never run anything", which no operator typing it into a ``.env`` means, and
    the pipeline would simply stop with the queue as its explanation.
    """
    raw = (
        settings.qb_llm_concurrency_limit
        if kind == KIND_LLM
        else settings.qb_asr_concurrency_limit
    )
    try:
        override = int(raw) if raw is not None else 0
    except (TypeError, ValueError):
        override = 0
    if override > 0:
        return override
    if declared is not None and declared > 0:
        return declared
    return None


# ── Rate-limit detection ──────────────────────────────────────────────────────


def parse_retry_after(value: str | None) -> float | None:
    """Read a ``Retry-After`` header: delta-seconds, or an HTTP date."""
    if not value:
        return None
    raw = value.strip()
    try:
        return max(0.0, float(raw))
    except ValueError:
        pass
    try:
        from email.utils import parsedate_to_datetime

        when = parsedate_to_datetime(raw)
    except (TypeError, ValueError):
        return None
    if when is None:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())


def raise_for_rate_limit(response: httpx.Response, *, provider: str) -> None:
    """Turn a 429 into :class:`ProviderRateLimited`, leaving everything else.

    Called before each transport's own status check so that "the provider is
    rate limiting us" stops being indistinguishable from "the provider is
    broken". The two want opposite handling: one is a wait, the other is a
    failure to show the GM.
    """
    if response.status_code != 429:
        return
    retry_after = parse_retry_after(response.headers.get("retry-after"))
    raise ProviderRateLimited(
        f"{provider} rate-limited the request (HTTP 429)"
        + (f"; it asked for {retry_after:.0f}s" if retry_after else ""),
        provider=provider,
        retry_after=retry_after,
    )


def as_rate_limit(exc: BaseException) -> ProviderRateLimited | None:
    """Read *exc* as a rate limit, whoever raised it, or None if it is not one.

    Structural rather than by class, and still worth having now that there is
    only one class. Anything carrying ``status_code == 429`` is a provider
    saying "too often" no matter which layer built the exception, so an adapter
    that raises its own type — a gateway wrapper, a managed provider's SDK
    error, the next contributor's — is honoured without being added to a tuple
    somebody has to remember. Forgetting silently converts "wait thirty seconds"
    into a failed session, which is the failure this whole module exists to
    remove.

    ``retry_after`` and ``provider`` are read the same way, so the provider's
    own advice survives whichever type carried it.
    """
    if isinstance(exc, ProviderRateLimited):
        return exc
    if getattr(exc, "status_code", None) != 429:
        return None
    return ProviderRateLimited(
        str(exc),
        provider=str(getattr(exc, "provider", "") or ""),
        retry_after=getattr(exc, "retry_after", None),
    )


def _rate_limit_delay(exc: ProviderRateLimited, attempt: int) -> float:
    """How long to wait after a 429. The provider's own answer wins."""
    if exc.retry_after is not None:
        return min(exc.retry_after, _RATE_LIMIT_MAX_SLEEP)
    idx = min(attempt - 1, len(_RATE_LIMIT_BACKOFF_SECONDS) - 1)
    base = _RATE_LIMIT_BACKOFF_SECONDS[idx]
    return min(base * (0.75 + random.random() * 0.5), _RATE_LIMIT_MAX_SLEEP)


# ── Acquire / release ─────────────────────────────────────────────────────────


async def _keep_while_held(client, skey: str, okey: str, *, now: float) -> None:
    """Make both lease keys outlive the longest lease in them (#1688).

    One helper for ``acquire`` and ``renew``, because the two keys only mean
    something together. If the order key goes first, the next caller ranks
    first on an empty order and takes a slot that is still held. The window is
    read off the leases rather than off the caller's ``ttl``: LLM leases differ
    in length, and a short one must not cut a long one's keys short.
    """
    latest = await client.zrange(skey, -1, -1, withscores=True)
    if not latest:
        return
    window = int(latest[0][1] - now + _LEASE_SLACK_SECONDS)
    await client.expire(skey, window)
    await client.expire(okey, window)


async def _drop_orphans(client, skey: str, okey: str) -> None:
    """Remove places in the order that no lease holds any more (#1688).

    An order entry left behind by a lease that is gone outranks every newcomer
    for good, and a one-slot provider then never serves again. The order is
    read *before* the leases: ``acquire`` adds the lease first and its place
    second, so a caller arriving in between is never taken for an orphan.
    """
    ordered = await client.zrange(okey, 0, -1)
    if not ordered:
        return
    held = set(await client.zrange(skey, 0, -1))
    orphans = [member for member in ordered if member not in held]
    if orphans:
        await client.zrem(okey, *orphans)


async def acquire(
    kind: str,
    provider: str,
    host: str,
    *,
    limit: int | None,
    ttl: float,
    renew_every: float | None = None,
) -> Lease | None:
    """Take a slot, or return None if every slot is in use.

    A ``limit`` of None still takes (and records) a lease — the count is what
    the admin queue view reads — but never refuses one.
    """
    lease_id = uuid.uuid4().hex
    now = time.time()
    try:
        client = _redis()
        skey = slot_key(kind, provider, host)
        okey = _order_key(kind, provider, host)

        expired = await client.zrangebyscore(skey, "-inf", now)
        if expired:
            await client.zrem(skey, *expired)
            await client.zrem(okey, *expired)
            log.info(
                "Reclaimed %d expired %s slot lease(s) on %s/%s — a worker "
                "holding one did not release it.",
                len(expired),
                kind,
                provider,
                host,
            )
        await _drop_orphans(client, skey, okey)

        seq = await client.incr(_seq_key(kind, provider, host))
        await client.expire(_seq_key(kind, provider, host), _SEQ_TTL_SECONDS)
        await client.zadd(skey, {lease_id: now + ttl})
        await client.zadd(okey, {lease_id: seq})
        await _keep_while_held(client, skey, okey, now=now)
        await _write_meta(client, kind, provider, host, limit)

        if limit is not None:
            rank = await client.zrank(okey, lease_id)
            if rank is None or rank >= limit:
                await client.zrem(skey, lease_id)
                await client.zrem(okey, lease_id)
                return None
    except Exception as exc:  # noqa: BLE001 — see "Failing open" in the docstring
        log.warning(
            "Could not reach Redis to take a %s slot on %s/%s (%s: %s); running "
            "without a concurrency cap for this call.",
            kind,
            provider,
            host,
            type(exc).__name__,
            exc,
        )
        return Lease(
            kind=kind,
            provider=provider,
            host=host,
            lease_id=lease_id,
            limit=limit,
            ttl=ttl,
            acquired_at=now,
            degraded=True,
        )

    lease = Lease(
        kind=kind,
        provider=provider,
        host=host,
        lease_id=lease_id,
        limit=limit,
        ttl=ttl,
        acquired_at=now,
    )
    if renew_every:
        lease._renewer = asyncio.create_task(_renew_forever(lease, renew_every))
    return lease


async def release(lease: Lease | None, *, used: bool = True) -> None:
    """Give the slot back and record how long it was held, if it was *used*.

    Idempotent: a caller that releases in a ``finally`` and again on a retry
    path must not double-count a hold duration into the wait estimate.
    """
    if lease is None or lease.released:
        return
    lease.released = True

    renewer = lease._renewer
    lease._renewer = None
    if renewer is not None:
        renewer.cancel()
        try:
            await renewer
        except asyncio.CancelledError:
            pass
        except Exception as exc:  # noqa: BLE001
            log.debug("Lease renewer ended with %s", exc)

    if lease.degraded:
        return

    held = max(0.0, time.time() - lease.acquired_at)
    try:
        client = _redis()
        await client.zrem(
            slot_key(lease.kind, lease.provider, lease.host), lease.lease_id
        )
        await client.zrem(
            _order_key(lease.kind, lease.provider, lease.host), lease.lease_id
        )
        if not used:
            return
        hkey = _hold_key(lease.kind, lease.provider, lease.host)
        await client.lpush(hkey, f"{held:.3f}")
        await client.ltrim(hkey, 0, _HOLD_WINDOW - 1)
        await client.expire(hkey, _HOLD_TTL_SECONDS)
        # A clean release is "finished" for ADMIN-14's purposes (§3.2) — a
        # degraded lease (Redis was unreachable when it was taken) never
        # reaches here, which is correct: this instance never actually
        # confirmed the work landed against a slot it agreed to.
        await client.set(
            _finished_key(lease.kind, lease.provider, lease.host),
            str(time.time()),
            ex=_FINISHED_TTL_SECONDS,
        )
    except Exception as exc:  # noqa: BLE001
        log.warning(
            "Could not release the %s slot on %s/%s (%s: %s); it will expire on "
            "its own in %.0fs.",
            lease.kind,
            lease.provider,
            lease.host,
            type(exc).__name__,
            exc,
            lease.ttl,
        )


async def renew(lease: Lease) -> bool:
    """Push a held lease's expiry forward. False when the slot was already lost.

    ``ZADD XX`` rather than a plain add: if the lease expired while we were
    working, somebody else may now hold the slot, and re-adding ourselves would
    quietly put two workers on a one-slot GPU. Losing it is worth a warning, not
    a silent repair.
    """
    if lease.degraded or lease.released:
        return False
    client = _redis()
    skey = slot_key(lease.kind, lease.provider, lease.host)
    now = time.time()
    changed = await client.zadd(
        skey, {lease.lease_id: now + lease.ttl}, xx=True, ch=True
    )
    if not changed:
        return False
    await _keep_while_held(
        client,
        skey,
        _order_key(lease.kind, lease.provider, lease.host),
        now=now,
    )
    return True


async def _renew_forever(lease: Lease, every: float) -> None:
    """Keep *lease* alive while its holder works."""
    while True:
        try:
            await asyncio.sleep(every)
            if not await renew(lease):
                log.warning(
                    "Lost the %s slot on %s/%s — the lease expired before the "
                    "work finished. Another worker may now be running against "
                    "the same endpoint.",
                    lease.kind,
                    lease.provider,
                    lease.host,
                )
                return
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not renew a %s lease: %s", lease.kind, exc)


async def _write_meta(
    client: Any, kind: str, provider: str, host: str, limit: int | None
) -> None:
    """Record what this key is, so the admin view can describe a key it finds.

    The limit is not derivable from the lease sets, and the admin endpoint has
    no way to resolve every provider a worker might have used — it may not even
    share the deployment's ``.env``. Written on every acquire so it tracks a
    changed override without a restart, and kept for a day so an idle provider
    still appears in the list at zero.
    """
    payload = json.dumps(
        {"kind": kind, "provider": provider, "host": host, "limit": limit}
    )
    await client.set(_meta_key(kind, provider, host), payload, ex=_SEQ_TTL_SECONDS)


# ── Waiting ───────────────────────────────────────────────────────────────────


async def _enter_queue(
    kind: str, provider: str, host: str, ceiling: float
) -> tuple[str, int]:
    """Register as waiting and return ``(waiter_id, 1-based position)``."""
    waiter_id = uuid.uuid4().hex
    now = time.time()
    client = _redis()
    wkey = _wait_key(kind, provider, host)
    await client.zremrangebyscore(wkey, "-inf", now)
    # Scored by when this wait gives up, never refreshed. Every waiter uses the
    # same ceiling, so expiry order is arrival order and one ZSET answers both
    # "who is stale" and "who is next" — a position that shuffled on each poll
    # would be worse than none.
    await client.zadd(wkey, {waiter_id: now + ceiling})
    await client.expire(wkey, int(ceiling) + 60)
    rank = await client.zrank(wkey, waiter_id)
    return waiter_id, (rank or 0) + 1


async def _leave_queue(kind: str, provider: str, host: str, waiter_id: str) -> None:
    try:
        await _redis().zrem(_wait_key(kind, provider, host), waiter_id)
    except Exception as exc:  # noqa: BLE001
        log.debug("Could not clear a queue marker: %s", exc)


async def waiting_count(kind: str, provider: str, host: str) -> int:
    client = _redis()
    wkey = _wait_key(kind, provider, host)
    await client.zremrangebyscore(wkey, "-inf", time.time())
    return int(await client.zcard(wkey) or 0)


async def typical_hold_seconds(kind: str, provider: str, host: str) -> float:
    """Median of the recent hold durations for this key.

    Median rather than mean: one four-hour session in a window of twenty
    ordinary ones would otherwise quadruple every estimate shown for the rest of
    the evening.

    Non-positive durations are discarded rather than averaged in. A run of
    instant failures — a provider refusing every request at the socket — would
    otherwise fill the window with zeroes and have the queue confidently promise
    a wait of no time at all, which is the least useful thing it could say to
    someone whose session is not moving.
    """
    try:
        raw = await _redis().lrange(_hold_key(kind, provider, host), 0, -1)
    except Exception:  # noqa: BLE001
        raw = []
    values = sorted(
        value for value in (float(v) for v in raw or [] if _is_number(v)) if value > 0
    )
    if not values:
        return _DEFAULT_HOLD_SECONDS.get(kind, 120.0)
    mid = len(values) // 2
    if len(values) % 2:
        return values[mid]
    return (values[mid - 1] + values[mid]) / 2


def _is_number(value: Any) -> bool:
    try:
        float(value)
    except (TypeError, ValueError):
        return False
    return True


def estimate_wait_seconds(*, position: int, limit: int | None, typical: float) -> int:
    """How long a waiter in *position* should expect to wait.

    ``ceil(position / lanes)`` rounds of the typical hold. Crude on purpose: the
    honest input is "how long one of these usually takes", and dressing it up
    with arrival rates would produce a more precise number that is no more
    accurate. It is shown to a GM rounded to minutes.
    """
    lanes = max(1, limit or 1)
    rounds = max(1, math.ceil(max(1, position) / lanes))
    return int(typical * rounds)


# ── The per-session "you are queued" record ───────────────────────────────────


async def record_session_wait(
    session_id: str | None,
    *,
    kind: str,
    position: int,
    estimated_seconds: int,
    unanswered: bool = False,
    ttl: int = 3600,
) -> None:
    """Note that this session's processing is waiting on a provider slot, or,
    with *unanswered*, for a server that is off.

    ``since`` is preserved across updates. Each ``process_audio`` retry is a
    fresh process, so re-stamping it would reset the clock on every poll and the
    GM would never see the wait grow.
    """
    if not session_id:
        return
    try:
        client = _redis()
        key = session_wait_key(session_id)
        since = None
        existing = await client.get(key)
        if existing:
            try:
                since = json.loads(existing).get("since")
            except (ValueError, AttributeError):
                since = None
        payload = {
            "kind": kind,
            "position": int(position),
            "estimated_seconds": int(estimated_seconds),
            "since": since or datetime.now(timezone.utc).isoformat(),
        }
        if unanswered:
            payload["unanswered"] = True
        await client.set(key, json.dumps(payload), ex=ttl)
    except Exception as exc:  # noqa: BLE001
        log.debug("Could not record the queue position for %s: %s", session_id, exc)


async def clear_session_wait(session_id: str | None) -> None:
    if not session_id:
        return
    try:
        await _redis().delete(session_wait_key(session_id))
    except Exception as exc:  # noqa: BLE001
        log.debug("Could not clear the queue position for %s: %s", session_id, exc)


async def read_session_wait(session_id: str) -> dict | None:
    """Return the stored wait for a session, or None. Never raises.

    Read from the session detail request path, where a Redis hiccup must cost
    an absent note and not a 500 on the whole page.
    """
    try:
        raw = await _redis().get(session_wait_key(session_id))
    except Exception as exc:  # noqa: BLE001
        log.debug("Could not read the queue position for %s: %s", session_id, exc)
        return None
    if not raw:
        return None
    try:
        value = json.loads(raw)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


# ── The two shapes callers use ────────────────────────────────────────────────


async def acquire_now(
    kind: str,
    provider: str,
    host: str,
    *,
    limit: int | None,
    ttl: float,
    renew_every: float | None = None,
    session_id: str | None = None,
    ahead: int | None = None,
) -> Lease | None:
    """One attempt, no waiting. Records the session's queue position on failure.
    *ahead* is how many wait before it, for a caller that knows.

    This is the ``process_audio`` shape: a worker with no slot should go back to
    the pool and let Celery hand it other work, not sleep holding a process.
    """
    lease = await acquire(
        kind, provider, host, limit=limit, ttl=ttl, renew_every=renew_every
    )
    if lease is not None and ahead and await _steps_aside(session_id):
        await release(lease, used=False)
        lease = None
    if lease is not None:
        await clear_session_wait(session_id)
        return lease

    try:
        waiting = ahead
        if waiting is None:
            waiting = await waiting_count(kind, provider, host)
        typical = await typical_hold_seconds(kind, provider, host)
        position = waiting + 1
        await record_session_wait(
            session_id,
            kind=kind,
            position=position,
            estimated_seconds=estimate_wait_seconds(
                position=position, limit=limit, typical=typical
            ),
        )
    except Exception as exc:  # noqa: BLE001
        log.debug("Could not describe the %s queue: %s", kind, exc)
    return None


async def _steps_aside(session_id: str | None) -> bool:
    try:
        client = _redis()
        key = f"{_ASIDE_PREFIX}{session_id}"
        times = await client.incr(key)
        # Long enough for the times to be counted together, and short enough to
        # be forgotten by the time the server is free again.
        await client.expire(key, 2 * ASR_STEP_ASIDE_TIMES * ASR_RETRY_MAX_SECONDS)
        return times <= ASR_STEP_ASIDE_TIMES
    except Exception as exc:  # noqa: BLE001 - the order is lost, not the turn
        log.debug("Could not let another recording go first: %s", exc)
        return False


async def acquire_waiting(
    kind: str,
    provider: str,
    host: str,
    *,
    limit: int | None,
    ttl: float,
    wait_seconds: float,
    session_id: str | None = None,
) -> Lease:
    """Poll until a slot frees, up to *wait_seconds*. Raises :class:`ProviderBusy`.

    The in-task shape: used where the task has already paid for expensive work
    (a transcription) and giving the whole task back to the queue would repeat
    it. ``wait_seconds=0`` is the request-path shape — one attempt, then a clear
    error rather than a hung page.
    """
    lease = await acquire(kind, provider, host, limit=limit, ttl=ttl)
    if lease is not None:
        return lease

    if wait_seconds > 0 and serving_a_request.get():
        # Somebody is watching a spinner. See ``serving_a_request``.
        log.info(
            "No %s slot free on %s/%s and this is a request — failing fast "
            "rather than waiting %.0fs for one.",
            kind,
            provider,
            host,
            wait_seconds,
        )
        wait_seconds = 0.0

    if wait_seconds <= 0:
        raise ProviderBusy(_busy_message(kind, provider, host, limit))

    deadline = time.time() + wait_seconds
    waiter_id, position = await _enter_queue(kind, provider, host, wait_seconds)
    try:
        typical = await typical_hold_seconds(kind, provider, host)
        await record_session_wait(
            session_id or current_session_id.get(),
            kind=kind,
            position=position,
            estimated_seconds=estimate_wait_seconds(
                position=position, limit=limit, typical=typical
            ),
        )
        log.info(
            "Waiting for a %s slot on %s/%s: position %d, cap %s, up to %.0fs.",
            kind,
            provider,
            host,
            position,
            limit,
            wait_seconds,
        )
        while time.time() < deadline:
            await asyncio.sleep(
                random.uniform(_SLOT_POLL_MIN_SECONDS, _SLOT_POLL_MAX_SECONDS)
            )
            lease = await acquire(kind, provider, host, limit=limit, ttl=ttl)
            if lease is not None:
                return lease
        raise ProviderBusy(
            _busy_message(kind, provider, host, limit)
            + f" Waited {wait_seconds:.0f}s for a free slot."
        )
    finally:
        await _leave_queue(kind, provider, host, waiter_id)
        await clear_session_wait(session_id or current_session_id.get())


def _busy_message(kind: str, provider: str, host: str, limit: int | None) -> str:
    return (
        f"Every {kind.upper()} slot for {provider} at {host} is in use "
        f"(Wayside Table's own cap is {limit}). The endpoint was not contacted — "
        f"this is a queue here, not a fault there. Try again shortly, or raise "
        f"QB_{kind.upper()}_CONCURRENCY_LIMIT if your endpoint really does serve "
        f"more than {limit} at once."
    )


async def run_with_slot(
    call: Callable[[], Awaitable[T]],
    *,
    kind: str,
    provider: str,
    host: str,
    limit: int | None,
    ttl: float,
    wait_seconds: float,
    session_id: str | None = None,
) -> T:
    """Run *call* holding a slot, honouring a 429 by giving the slot back.

    Holding the slot through a rate-limit backoff would be exactly wrong: the
    provider has told us to stop for a while, and sitting on a slot for that
    while starves every other caller that could have used it against a
    *different* limit. So the sequence is release → sleep → re-acquire, and the
    re-acquire goes to the back of the queue like anyone else.

    Bounded at :data:`RATE_LIMIT_MAX_ATTEMPTS`, after which the original error
    surfaces unchanged. Every other exception passes straight through — a
    provider that is broken should look broken, not like a slow queue.

    What counts as a rate limit is decided by :func:`as_rate_limit`, so an
    adapter raising its own 429 type is honoured here without this function
    knowing the class.
    """
    attempts = 0
    delay = 0.0
    while True:
        lease = await acquire_waiting(
            kind,
            provider,
            host,
            limit=limit,
            ttl=ttl,
            wait_seconds=wait_seconds,
            session_id=session_id,
        )
        try:
            return await call()
        except Exception as exc:
            limited = as_rate_limit(exc)
            # Inside a request nobody can wait out a backoff, as for a slot.
            if limited is None or serving_a_request.get():
                raise
            attempts += 1
            if attempts >= RATE_LIMIT_MAX_ATTEMPTS:
                log.warning(
                    "%s rate-limited us %d times; giving up and surfacing it.",
                    provider,
                    attempts,
                )
                raise
            delay = _rate_limit_delay(limited, attempts)
            log.info(
                "%s returned 429; releasing the %s slot and retrying in %.0fs "
                "(attempt %d of %d).",
                provider,
                kind,
                delay,
                attempts + 1,
                RATE_LIMIT_MAX_ATTEMPTS,
            )
        finally:
            await release(lease)
        await asyncio.sleep(delay)


# ── Observability ─────────────────────────────────────────────────────────────


async def queue_snapshot() -> list[dict]:
    """Describe every provider slot key Redis knows about.

    Driven off the metadata keys rather than the lease sets, so a provider that
    is configured and momentarily idle still appears at ``in_use: 0`` — "nothing
    is queued" and "I cannot see anything" must not look the same on an admin
    page.
    """
    client = _redis()
    rows: list[dict] = []
    now = time.time()
    async for key in client.scan_iter(match=f"{_META_PREFIX}*", count=100):
        raw = await client.get(key)
        if not raw:
            continue
        try:
            meta = json.loads(raw)
        except ValueError:
            continue
        kind = meta.get("kind") or ""
        provider = meta.get("provider") or ""
        host = meta.get("host") or ""
        limit = meta.get("limit")

        skey = slot_key(kind, provider, host)
        # Counted, not pruned: reclaiming a dead lease takes its place in the
        # order with it, which is ``acquire``'s job. Pruning here left the
        # place behind, so opening the page could stop the queue (#1688).
        in_use = len(await client.zrangebyscore(skey, f"({now}", "+inf"))
        waiting = await waiting_count(kind, provider, host)
        typical = await typical_hold_seconds(kind, provider, host)

        raw_finished = await client.get(_finished_key(kind, provider, host))
        last_finished_at: datetime | None = None
        if raw_finished:
            try:
                last_finished_at = datetime.fromtimestamp(
                    float(raw_finished), tz=timezone.utc
                )
            except (TypeError, ValueError):
                last_finished_at = None

        rows.append(
            {
                "kind": kind,
                "provider": provider,
                "host": host,
                "limit": limit,
                "in_use": in_use,
                "waiting": waiting,
                "estimated_wait_seconds": (
                    estimate_wait_seconds(
                        position=waiting + 1, limit=limit, typical=typical
                    )
                    if waiting
                    else 0
                ),
                "last_finished_at": last_finished_at,
                "verdict": _verdict(in_use, waiting, last_finished_at, now),
            }
        )
    rows.sort(key=lambda r: (r["kind"], r["provider"], r["host"]))
    return rows


def _verdict(
    in_use: int, waiting: int, last_finished_at: datetime | None, now: float
) -> str:
    """``"free" | "busy" | "stuck"`` for ADMIN-14's "Right now" (§3.2).

    ``free`` — nothing is in use or waiting.

    ``stuck`` — something is in use or waiting, *and* something has finished
    against this endpoint before, more than :data:`_STUCK_AFTER_SECONDS` ago.
    "Before" matters: a provider that has never yet finished anything (its
    very first request is still in flight) is reported ``busy``, not
    ``stuck`` — there is no history yet to say the wait is unusual, and
    flagging a brand-new endpoint's first request as stuck would be a false
    alarm on the most ordinary sequence of events there is.

    ``busy`` — everything else: in use or waiting, with either no history yet
    or a recent finish.
    """
    if in_use == 0 and waiting == 0:
        return "free"
    if last_finished_at is None:
        return "busy"
    age = now - last_finished_at.timestamp()
    return "stuck" if age > _STUCK_AFTER_SECONDS else "busy"
