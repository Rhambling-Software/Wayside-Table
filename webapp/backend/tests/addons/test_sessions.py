"""How many database sessions an add-on has open at once (#1153)."""

import asyncio
from contextlib import asynccontextmanager

from app.addons import api, sessions
from app.config import settings


async def test_only_so_many_are_open_at_once(monkeypatch):
    now = most = 0

    @asynccontextmanager
    async def opened():
        nonlocal now, most
        now, most = now + 1, max(most, now + 1)
        yield object()
        now -= 1

    async def one():
        async with api.session():
            await asyncio.sleep(0.001)

    monkeypatch.setattr(sessions, "task_session", opened)
    monkeypatch.setattr(settings, "web_processes", 4)
    await asyncio.gather(*(one() for _ in range(40)))
    assert (now, most) == (0, sessions.CONNECTIONS // 4)
