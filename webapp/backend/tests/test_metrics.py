"""Tests for /metrics access control."""

from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete

from app.config import settings
from app.database import AsyncSessionLocal
from app.main import app
from app.models.backup_log import BackupLog, BackupStatus


@pytest_asyncio.fixture
async def public_client(db):
    app.dependency_overrides.clear()
    transport = ASGITransport(app=app, client=("8.8.8.8", 12345))
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


async def test_metrics_allows_private_peer(
    anon_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(settings, "metrics_token", "")
    response = await anon_client.get("/metrics")
    assert response.status_code == 200
    assert "http_requests_total" in response.text


async def test_metrics_blocks_public_peer_without_token(
    public_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(settings, "metrics_token", "")
    response = await public_client.get("/metrics")
    assert response.status_code == 403


async def test_metrics_allows_public_peer_with_valid_token(
    public_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(settings, "metrics_token", "metrics-secret")
    response = await public_client.get(
        "/metrics",
        headers={"Authorization": "Bearer metrics-secret"},
    )
    assert response.status_code == 200
    assert "http_requests_total" in response.text


async def test_metrics_refuses_a_token_outside_ascii(
    public_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(settings, "metrics_token", "metrics-secret")
    response = await public_client.get(
        "/metrics", headers={"Authorization": b"Bearer caf\xe9"}
    )
    assert response.status_code == 403


async def test_metrics_serves_what_the_worker_counted(
    anon_client: AsyncClient, monkeypatch: pytest.MonkeyPatch, worker_metrics
):
    """The worker is another process: its counts reach the scrape through Redis,
    not through a counter of the backend's own (#1603)."""
    worker_metrics["celery_task_failed_total|app.tasks.some_task"] = 2
    worker_metrics["bot_event_delivery_failed_total|"] = 3
    worker_metrics["bot_events_trimmed_unread_total|"] = 4

    monkeypatch.setattr(settings, "metrics_token", "")
    lines = (await anon_client.get("/metrics")).text.splitlines()

    assert 'celery_task_failed_total{task_name="app.tasks.some_task"} 2.0' in lines
    assert "bot_event_delivery_failed_total 3.0" in lines
    assert "bot_events_trimmed_unread_total 4.0" in lines


async def test_metrics_says_when_the_last_good_backup_finished(
    anon_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
):
    """0 when there has never been one, so an alert on its age fires for an
    instance that was never backed up."""
    monkeypatch.setattr(settings, "metrics_token", "")
    finished = datetime(2026, 9, 20, 3, 5, tzinfo=timezone.utc)

    async with AsyncSessionLocal() as db:
        await db.execute(delete(BackupLog))
        await db.commit()
    lines = (await anon_client.get("/metrics")).text.splitlines()
    assert "backup_failed_total 0.0" in lines
    assert "backup_completed_timestamp_seconds 0.0" in lines

    async with AsyncSessionLocal() as db:
        db.add(BackupLog(status=BackupStatus.success, completed_at=finished))
        db.add(
            BackupLog(
                status=BackupStatus.failed, completed_at=finished + timedelta(days=1)
            )
        )
        await db.commit()
    try:
        lines = (await anon_client.get("/metrics")).text.splitlines()
    finally:
        async with AsyncSessionLocal() as db:
            await db.execute(delete(BackupLog))
            await db.commit()
    assert "backup_failed_total 1.0" in lines
    [age] = [x for x in lines if x.startswith("backup_completed_timestamp_seconds ")]
    assert float(age.split()[1]) == finished.timestamp()


async def test_metrics_survives_redis_being_away(
    anon_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
):
    from app import metrics

    def _down():
        raise ConnectionError("no redis")

    monkeypatch.setattr(metrics, "_worker_store", _down)
    monkeypatch.setattr(settings, "metrics_token", "")

    metrics.celery_task_failed_total.inc("anything")  # and counting never raises
    response = await anon_client.get("/metrics")

    assert response.status_code == 200
    assert "http_requests_total" in response.text
    assert "backup_completed_timestamp_seconds" in response.text


async def test_an_unrouted_path_is_not_a_label_of_its_own(anon_client):
    await anon_client.get("/wp-admin/anything-a-scanner-likes")
    resp = await anon_client.get("/metrics")
    assert 'path="unmatched"' in resp.text
    assert "anything-a-scanner-likes" not in resp.text


async def test_what_a_route_was_asked_for_is_not_a_label(anon_client):
    """An outsider could otherwise make as many labels as they like."""
    await anon_client.get("/api/invites/a-code-somebody-made-up")
    text = (await anon_client.get("/metrics")).text
    assert 'path="/api/invites/{code}"' in text
    assert "a-code-somebody-made-up" not in text
