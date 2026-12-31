"""An add-on's own database session.

Each opens a connection of its own: the app may be holding one while it asks, and
with one shared pool, requests could wait for each other's. In the web server only
so many are open at once, so that many requests to an add-on can't take what
Postgres has left for everyone.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from weakref import WeakKeyDictionary

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import task_session

#: Over all the web server's processes, beside ``database.WEB_CONNECTIONS``. Each
#: worker job has a loop of its own, and never opens this many.
CONNECTIONS = 20
_turns: WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = (
    WeakKeyDictionary()
)


@asynccontextmanager
async def session() -> AsyncGenerator[AsyncSession, None]:
    """Don't open one inside another: with all of them taken, both would wait."""
    turns = _turns.setdefault(
        asyncio.get_running_loop(),
        asyncio.Semaphore(max(2, CONNECTIONS // settings.web_processes)),
    )
    async with turns, task_session() as db:
        yield db
