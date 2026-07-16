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

engine = create_async_engine(
    settings.database_url,
    echo=False,
    pool_pre_ping=True,
    # Bound the pool explicitly rather than relying on the 5 + 10 defaults. Under
    # bursts of concurrent requests (and long-lived endpoints like the SSE record
    # stream) the defaults are easy to exhaust; 10 persistent connections with up
    # to 20 overflow (30 max) gives headroom while staying well under Postgres'
    # default max_connections. See #96.
    pool_size=10,
    max_overflow=20,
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
    """FastAPI dependency that provides a database session per request."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
