"""No Celery publish runs on the event loop (#841).

``task.delay()`` is blocking network I/O — a result-backend subscribe and a
broker push, with retries — and called from an ``async def`` it stops every
other request in that worker process until it returns. On a stalled Redis that
was measured at 19 s per call (refused) and unbounded (paused). ``app.enqueue``
moves publishes to a dedicated thread; these tests keep it that way.

Two guards, because each misses what the other catches:

* **The static one** reads every module under ``app/`` and fails if a publish
  (``.delay``, ``.apply_async``, ``.send_task``, ``.revoke``) can run on the
  loop: written directly inside an ``async def``, or inside a synchronous
  helper that an ``async def`` calls directly rather than through
  ``off_loop``. It covers every route and service at once, including ones no
  test exercises, and it fails the moment the mistake is written rather than
  when a broker happens to be slow. That is the one that stops regressions.

* **The behavioural one** proves the mechanism does what the static rule
  assumes: while a notifying request's publish is stalled, another request on
  the same event loop is still answered. It is deterministic — the stalled
  publish waits on an event the test sets only after the second request has
  come back — so it cannot flake on a slow machine; on the old code it fails
  because the second request cannot even start until the stall times out.

``app/tasks/`` is exempt from the static rule. Its ``async def``s run inside a
Celery task's own ``asyncio.run``, one task per process, where nothing else is
waiting on that loop; blocking there is what the task was going to do anyway.
The services those tasks call are *not* exempt, and are checked.
"""

from __future__ import annotations

import ast
import asyncio
import threading
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.models.campaign import Campaign
from app.models.session import Session
from app.models.timeslot import TimeSlot

APP_ROOT = Path(__file__).resolve().parents[1] / "app"
EXEMPT = ("tasks",)  # directories under app/ whose async defs may block

#: Method names that publish to the broker (``control.revoke`` broadcasts).
PUBLISH_METHODS = frozenset({"delay", "apply_async", "send_task", "revoke"})


# ── The static guard ──────────────────────────────────────────────────────────


def _called_name(call: ast.Call) -> str | None:
    func = call.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def _is_publish(call: ast.Call) -> bool:
    return isinstance(call.func, ast.Attribute) and call.func.attr in PUBLISH_METHODS


class _Scopes(ast.NodeVisitor):
    """Every call in a module, attributed to the innermost enclosing def."""

    def __init__(self) -> None:
        self.stack: list[ast.FunctionDef | ast.AsyncFunctionDef] = []
        # (function node, call node) for every call inside a function body.
        self.calls: list[tuple[ast.FunctionDef | ast.AsyncFunctionDef, ast.Call]] = []

    def _enter(self, node):
        self.stack.append(node)
        self.generic_visit(node)
        self.stack.pop()

    visit_FunctionDef = _enter
    visit_AsyncFunctionDef = _enter

    def visit_Call(self, node: ast.Call) -> None:
        if self.stack:
            self.calls.append((self.stack[-1], node))
        self.generic_visit(node)


def _modules(root: Path):
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root)
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        scopes = _Scopes()
        scopes.visit(tree)
        yield rel, scopes.calls


def find_blocking_publishes(root: Path = APP_ROOT) -> list[str]:
    """Every place a publish can run on an event loop, as ``path:line`` lines.

    Publishing sync functions are found across all of ``app/`` (a service may
    call a helper that lives anywhere), then closed over sync-to-sync calls by
    name, so a helper that calls a helper that publishes counts. Matching is by
    bare name, which errs towards flagging: a false positive is fixed by going
    through ``off_loop``, which is right anyway.
    """
    modules = list(_modules(root))

    publishing: set[str] = set()
    sync_calls: dict[str, set[str]] = {}
    for _, calls in modules:
        for fn, call in calls:
            if isinstance(fn, ast.AsyncFunctionDef):
                continue
            if _is_publish(call):
                publishing.add(fn.name)
            name = _called_name(call)
            if name:
                sync_calls.setdefault(fn.name, set()).add(name)
    changed = True
    while changed:
        changed = False
        for fn_name, callees in sync_calls.items():
            if fn_name not in publishing and callees & publishing:
                publishing.add(fn_name)
                changed = True

    problems = []
    for rel, calls in modules:
        if rel.parts[0] in EXEMPT:
            continue
        for fn, call in calls:
            if not isinstance(fn, ast.AsyncFunctionDef):
                continue
            where = f"app/{rel.as_posix()}:{call.lineno} in {fn.name}()"
            if _is_publish(call):
                problems.append(f"{where}: .{call.func.attr}() on the event loop")
            elif (name := _called_name(call)) in publishing:
                problems.append(f"{where}: {name}() publishes; call it via off_loop")
    return problems


def test_no_publish_runs_on_the_event_loop():
    problems = find_blocking_publishes()
    assert not problems, (
        "A Celery publish is reachable on the event loop. Use "
        "`await enqueue(task, ...)` for .delay(), or "
        "`await off_loop(fn, ...)` for apply_async, control.revoke and sync "
        "helpers that publish (see app/enqueue.py, #841):\n  " + "\n  ".join(problems)
    )


def test_the_static_guard_catches_both_shapes(tmp_path):
    """It must fail on the two ways the mistake gets written, and not on the fix."""
    services = tmp_path / "services"
    services.mkdir()
    (services / "bad.py").write_text(
        "def _queue(x):\n"
        "    some_task.delay(x)\n"
        "\n"
        "def _queue_all(xs):\n"
        "    for x in xs:\n"
        "        _queue(x)\n"
        "\n"
        "async def direct():\n"
        "    some_task.delay(1)\n"
        "\n"
        "async def via_helper():\n"
        "    _queue_all([1])\n"
        "\n"
        "async def fine():\n"
        "    await enqueue(some_task, 1)\n"
        "    await off_loop(_queue_all, [1])\n"
        "    await off_loop(some_task.apply_async, args=[1])\n",
        encoding="utf-8",
    )
    tasks = tmp_path / "tasks"
    tasks.mkdir()
    (tasks / "worker.py").write_text(
        "async def inside_a_task():\n    some_task.delay(1)\n", encoding="utf-8"
    )

    problems = find_blocking_publishes(tmp_path)

    assert [p.split(" in ")[1].split(":")[0] for p in problems] == [
        "direct()",
        "via_helper()",
    ]


# ── The helper itself ─────────────────────────────────────────────────────────


async def test_off_loop_keeps_what_the_callers_rely_on(monkeypatch):
    """Same result, same exception, same log attribution — on another thread."""
    from app import enqueue as enqueue_module
    from app.logging_config import request_id_ctx

    loop_thread = threading.get_ident()
    token = request_id_ctx.set("req-841")
    try:
        seen = await enqueue_module.off_loop(
            lambda: (threading.get_ident(), request_id_ctx.get())
        )
    finally:
        request_id_ctx.reset(token)
    assert seen[0] != loop_thread
    assert seen[1] == "req-841"

    def refuse():
        raise ConnectionError("broker down")

    with pytest.raises(ConnectionError, match="broker down"):
        await enqueue_module.off_loop(refuse)

    class _Task:
        def delay(self, *args, **kwargs):
            return (args, kwargs)

    assert await enqueue_module.enqueue(_Task(), 1, eta=2) == ((1,), {"eta": 2})


def test_a_forked_child_gets_its_own_publish_thread(monkeypatch):
    """An executor inherited across fork has a dead thread and would run nothing."""
    from app import enqueue as enqueue_module

    first = enqueue_module._pool()
    assert enqueue_module._pool() is first
    monkeypatch.setattr(enqueue_module, "_executor_pid", -1)  # "we are a child now"
    assert enqueue_module._pool() is not first


# ── The behavioural guard ─────────────────────────────────────────────────────


@pytest.fixture
def stalled_delivery(monkeypatch):
    """``deliver_notification.delay`` as a stalled broker: it blocks until released.

    The thread it blocks is whichever one publishes. If that is the event loop,
    nothing else in the process runs until ``release`` is set — which the test
    only does from the loop — so the publish gives up after ``timeout`` and
    records that it did.
    """
    from app.tasks.notifications import deliver_notification

    state = {
        "entered": threading.Event(),
        "release": threading.Event(),
        "timed_out": False,
        "published": [],
    }

    def stalled(notification_id, *args, **kwargs):
        state["entered"].set()
        if not state["release"].wait(timeout=5):
            state["timed_out"] = True
        state["published"].append(notification_id)

    monkeypatch.setattr(deliver_notification, "delay", stalled)
    return state


async def test_a_stalled_publish_does_not_stall_other_requests(
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    vote_session: Session,
    db,
    stalled_delivery,
    monkeypatch,
):
    """Confirming a session notifies the table; while that publish is stuck,
    the same event loop still answers ``/health``. The confirm then finishes,
    with every delivery queued and nothing lost."""
    from unittest.mock import MagicMock

    import app.tasks.reminder_tasks as reminder_tasks

    monkeypatch.setattr(reminder_tasks, "send_session_confirmed", MagicMock())
    slot = await db.scalar(
        select(TimeSlot).where(TimeSlot.session_id == vote_session.id)
    )

    confirm = asyncio.create_task(
        gm_client.post(
            f"/api/sessions/{vote_session.id}/confirm",
            json={"time_slot_id": str(slot.id)},
        )
    )
    try:
        # Wait for the publish to be under way, without blocking the loop to do it.
        entered = await asyncio.to_thread(stalled_delivery["entered"].wait, 10)
        assert entered, "the confirm never reached its notification publish"
        # If the publish ran on the loop, this coroutine could not resume until
        # it had given up, so it has already timed out by the time we look.
        assert not stalled_delivery["timed_out"], (
            "the test only got the event loop back after the stalled publish "
            "gave up: the publish was holding the loop"
        )

        health = await asyncio.wait_for(gm_client.get("/health"), timeout=4)

        assert health.status_code == 200
        assert not stalled_delivery["timed_out"]
        assert not confirm.done(), "the confirm should still be waiting on its publish"
    finally:
        # Let the confirm finish either way, so a failure above does not leave
        # it running into the fixtures' teardown.
        stalled_delivery["release"].set()
        resp = await asyncio.wait_for(confirm, timeout=20)

    assert resp.status_code == 200
    assert resp.json()["status"] == "confirmed"
    # The player, told once; the GM who confirmed is not told (#887).
    assert len(stalled_delivery["published"]) == 1
    reminder_tasks.send_session_confirmed.delay.assert_called_once()
