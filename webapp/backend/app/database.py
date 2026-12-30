from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import NullPool

from app.config import settings

#: The most connections the web server opens, over all its processes. Postgres
#: allows 100, and the workers, backups and a person at a prompt need some.
WEB_CONNECTIONS = 60


def pool_limits(processes: int) -> dict[str, int]:
    """One web process's share of :data:`WEB_CONNECTIONS` (#1152): a third kept
    open, the rest opened in a burst. A request that finds none free waits for
    one. Going past what Postgres allows is an error for whoever asks next."""
    share = WEB_CONNECTIONS // processes
    kept = share // 3
    return {"pool_size": kept, "max_overflow": share - kept}


engine = create_async_engine(
    settings.database_url,
    echo=False,
    # An error names the statement, never its values: those are people's words.
    hide_parameters=True,
    pool_pre_ping=True,
    # Bound the pool explicitly rather than relying on the 5 + 10 defaults. Under
    # bursts of concurrent requests (and long-lived endpoints like the SSE record
    # stream) the defaults are easy to exhaust; with the default two processes
    # each keeps 10 connections with up to 20 overflow. See #96.
    **pool_limits(settings.web_processes),
)

AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


@asynccontextmanager
async def task_session() -> AsyncGenerator[AsyncSession, None]:
    """Async DB session for use inside Celery tasks.

    Celery forks worker processes, so the shared connection pool can be bound
    to a different event loop than the one created by asyncio.run() inside the
    task.  This helper creates a throw-away NullPool engine for each call so
    every task gets a fresh connection with no cross-loop state.
    """
    task_engine = create_async_engine(
        settings.database_url,
        echo=False,
        hide_parameters=True,
        poolclass=NullPool,
    )
    session_factory = async_sessionmaker(
        task_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
    try:
        async with session_factory() as session:
            yield session
    finally:
        await task_engine.dispose()


class Base(DeclarativeBase):
    """Base class for all ORM models."""


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency that provides a database session per request.

    Commits when the path operation returns and rolls back if it raises.

    **Always ``Depends(get_db, scope="function")``** (#851). A yield-dependency
    at FastAPI's default ``"request"`` scope is torn down *after the response
    has been sent*, so the commit below would run once the client already had
    its 200: its next request could miss the write, and a commit that failed
    would be logged with the client told it had succeeded. ``"function"``
    tears down when the path operation (and its response serialisation)
    returns, before a byte is sent, so a failed commit is a 500.

    Every use must agree: FastAPI caches a dependency per scope, so a default-
    scoped ``Depends(get_db)`` beside a function-scoped one would give one
    request two sessions on two connections. ``test_commit_before_response``
    fails the build on one that is not function-scoped.

    A streaming response's body runs after this has closed. That is what the
    streaming routes want — the SSE stream releases its connection before it
    loops (#96) — but a generator that needs the database opens its own
    session (``task_session``) rather than using this one.
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
