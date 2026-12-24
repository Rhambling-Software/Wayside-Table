"""Celery publishes, made off the event loop (#841).

``task.delay()`` is synchronous network I/O, and it is more of it than it
looks. Before the broker sees anything, Celery subscribes the *enqueueing*
process to the task's result channel (``RedisBackend.on_task_call``), which on
first use opens a pub/sub connection to the result backend; then kombu pushes
the message to the broker, with retries. Called from an ``async def`` that is
all done on the event loop thread, and while it waits nothing else in that
worker process runs: no other request, no ``/ready``, not even a clean
shutdown.

Measured against a real Redis, on the code before this module existed: a
healthy ``.delay()`` costs about 3 ms (plus about 0.2 s for the first one in a
process, which opens the connections); a stopped Redis held the loop for 19 s
per ``.delay()``; a paused one — the TCP connection accepted, nothing answering
— held it indefinitely, because the result backend had no socket timeout. The
timeouts are now bounded in ``celery_app``; this module is the other half, so
that even the bounded wait is spent by one request rather than by the whole
process.

Every publish reachable from an ``async def`` goes through here:

    await enqueue(some_task, arg1, arg2)            # some_task.delay(arg1, arg2)
    await off_loop(some_task.apply_async, args=[...], task_id=task_id)
    await off_loop(sync_helper_that_publishes, ...)

``tests/test_enqueue_off_loop.py`` fails the build if a publish appears on an
async path without it.

**What it keeps the same.** The caller still awaits the publish, so it has
happened — or raised, with the same exception — before the next line runs:
"commit, then enqueue" and "enqueue, then record that it was queued" orderings
are exactly as before, and so is every ``except`` around a refused enqueue.
The task method is looked up on the loop thread, at the call, so a test that
patches ``task.delay`` still sees the call.

**One thread, per process.** Publishes run one at a time, on a single
dedicated thread, just as they used to run one at a time on the loop thread.
That is deliberate rather than cautious: Celery keeps its result backend —
and with it that pub/sub connection — per *thread*, so a pool of threads would
open a connection per thread, and a stalled broker would tie up the shared
threadpool FastAPI uses for sync dependencies. With one thread, a stall costs
the requests that are publishing, and only them.

The executor is created lazily and re-created in a forked child (a Celery
prefork worker runs the same services), because a ``ThreadPoolExecutor``'s
threads do not survive ``fork`` and an inherited one would accept work that
nothing ever runs.

The context (request id, user id for the log filter) is copied into the
thread, so anything logged during the publish is attributed as before.
"""

from __future__ import annotations

import asyncio
import contextvars
import functools
import os
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any, TypeVar

T = TypeVar("T")

_lock = threading.Lock()
_executor: ThreadPoolExecutor | None = None
_executor_pid: int | None = None


def _pool() -> ThreadPoolExecutor:
    global _executor, _executor_pid
    with _lock:
        if _executor is None or _executor_pid != os.getpid():
            _executor = ThreadPoolExecutor(
                max_workers=1, thread_name_prefix="qb-broker"
            )
            _executor_pid = os.getpid()
        return _executor


async def off_loop(fn: Callable[..., T], /, *args: Any, **kwargs: Any) -> T:
    """Run a blocking broker call on the publish thread and await its result.

    For ``apply_async``, ``control.revoke``, and synchronous helpers that
    publish — anything that is not a plain ``.delay()``.
    """
    loop = asyncio.get_running_loop()
    call = functools.partial(contextvars.copy_context().run, fn, *args, **kwargs)
    return await loop.run_in_executor(_pool(), call)


async def enqueue(task: Any, /, *args: Any, **kwargs: Any) -> Any:
    """``task.delay(*args, **kwargs)``, off the event loop."""
    return await off_loop(task.delay, *args, **kwargs)
