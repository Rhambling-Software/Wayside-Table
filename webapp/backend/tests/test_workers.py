"""Are the server's workers running (#1877)?"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.services import workers

real_ask = workers._ask


def _answers(monkeypatch, *answers):
    """Each ask gets the next answer. Returns how long each was given."""
    waits = []
    left = list(answers)

    def ask(wait):
        waits.append(wait)
        return left.pop(0)

    monkeypatch.setattr(workers, "_ask", ask)
    return waits


async def test_both_at_once_asks_once(monkeypatch):
    waits = _answers(monkeypatch, {"celery", "recordings"})
    assert await workers.running() == workers.Running(True, True)
    assert len(waits) == 1


async def test_a_busy_worker_gets_a_second_longer_chance(monkeypatch):
    waits = _answers(monkeypatch, {"celery"}, {"recordings"})
    assert await workers.running() == workers.Running(True, True)
    assert waits[1] > waits[0]


async def test_no_answer_twice_is_not_running(monkeypatch):
    _answers(monkeypatch, {"celery"}, {"celery"})
    assert await workers.running() == workers.Running(True, False)


@pytest.mark.parametrize("raises", [True, False])
def test_what_celery_answers(monkeypatch, raises):
    from app.tasks.celery_app import celery_app

    def active_queues():
        if raises:
            raise OSError("redis")
        return {"celery@a": [{"name": "celery"}, {"name": "recordings"}]}

    monkeypatch.setattr(
        celery_app.control,
        "inspect",
        lambda timeout: SimpleNamespace(active_queues=active_queues),
    )
    assert real_ask(1) == (None if raises else {"celery", "recordings"})


async def test_the_page_is_the_administrators(admin_client, monkeypatch):
    path = "/api/admin/workers"
    unknown = {"everyday": None, "recordings": None}
    assert (await admin_client.get(path)).json() == unknown
    _answers(monkeypatch, {"celery"}, {"celery"})
    assert (await admin_client.get(path)).json() == {
        "everyday": True,
        "recordings": False,
    }


async def test_a_gm_may_not(gm_client):
    assert (await gm_client.get("/api/admin/workers")).status_code == 403
