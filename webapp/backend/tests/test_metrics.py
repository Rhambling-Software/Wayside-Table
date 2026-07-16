"""Tests for /metrics access control."""

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.config import settings
from app.main import app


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


async def test_metrics_exposes_failure_counters(
    anon_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
):
    # celery_task_failed_total carries a task_name label, so prometheus_client
    # emits no series for it until a label combination has been observed at
    # least once — force that here so the assertion doesn't depend on test
    # execution order across the suite.
    from app.metrics import celery_task_failed_total

    celery_task_failed_total.labels(task_name="test_metrics_probe").inc()

    monkeypatch.setattr(settings, "metrics_token", "")
    response = await anon_client.get("/metrics")
    assert response.status_code == 200
    assert "backup_failed_total" in response.text
    assert "celery_task_failed_total" in response.text
    assert "bot_event_delivery_failed_total" in response.text
