"""Fixtures for the campaign export tests (#830): lane 7's ``world`` and ``api``.

The same invented table as the discussions and wiki tests, and a client that
can be anyone, so "the GM reads it and the player does not" is one test that
means it. See :mod:`tests.discussions.world`.
"""

from contextlib import asynccontextmanager
from pathlib import Path

import pytest

from app.services import files_service, settings_service
from app.tasks import map_tiles
from tests.discussions.world import api, world  # noqa: F401


@pytest.fixture
def walks(monkeypatch):
    """The campaigns whose imported maps the worker was asked to take in
    turn: one task for an import, whatever its maps (#1077). Nothing is sent
    to a broker."""
    asked: list[str] = []
    monkeypatch.setattr(map_tiles.restore_imported_maps, "delay", asked.append)
    return asked


@pytest.fixture
def queued(monkeypatch, walks):
    """The maps whose check an **upload** asked the worker for, one task
    each, and nothing sent to a broker. An import's are in ``walks``."""
    asked: list[str] = []
    monkeypatch.setattr(map_tiles.restore_imported_map, "delay", asked.append)
    monkeypatch.setattr(map_tiles.cut_map_tiles, "delay", lambda *a: None)
    return asked


@pytest.fixture
def worker(db, monkeypatch):
    """Run the worker's check in the test's own session."""

    @asynccontextmanager
    async def _session():
        yield db

    monkeypatch.setattr(map_tiles, "task_session", _session)
    return map_tiles._restore_imported_map_async


@pytest.fixture
def walker(worker):
    """Run one delivery of an import's walk of its maps in the test's own
    session (#1077)."""
    return map_tiles._restore_imported_maps_async


@pytest.fixture
def limit(monkeypatch):
    """Set the import limit for a test, in bytes."""

    def set_to(size: int) -> None:
        async def limit_bytes(db):
            return size

        monkeypatch.setattr(
            settings_service, "get_campaign_import_limit_bytes", limit_bytes
        )

    return set_to


@pytest.fixture
def discarded(monkeypatch):
    """How many files a failed import had written when they were removed."""
    seen: list[int] = []
    real = files_service.discard_campaign_media

    def recording(campaign_id):
        root = (
            Path(files_service.settings.media_root)
            / "private"
            / "campaigns"
            / str(campaign_id)
        )
        seen.append(sum(p.is_file() for p in root.rglob("*")) if root.exists() else 0)
        return real(campaign_id)

    monkeypatch.setattr(files_service, "discard_campaign_media", recording)
    return seen
