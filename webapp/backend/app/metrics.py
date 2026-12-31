"""Prometheus metrics for Wayside Table.

Exposes a /metrics endpoint (text/plain Prometheus exposition format).
Private-network scrapes are allowed by default. Public scrapes require a
Bearer token via METRICS_TOKEN so that a published backend port does not
silently expose operational details.

Metrics collected:
  - http_requests_total          (counter, labels: method, path, status_code)
  - http_request_duration_seconds (histogram, labels: method, path)
  - backup_failed_total          (counter) — backups recorded as failed
  - backup_completed_timestamp_seconds (gauge) — when the last good backup
                                  finished; 0 when there has never been one
  - celery_task_failed_total     (counter, labels: task_name) — any Celery
                                  task that raises, via the task_failure signal
  - bot_event_delivery_failed_total (counter) — bot notification delivery
                                  failures (Redis stream publish or HTTP
                                  /notify fast path)
  - bot_events_trimmed_unread_total (gauge) — bot events aged out of the
                                  stream before the bot read them; non-zero
                                  means the stream cap is too small for this
                                  deployment (#415)

Everything below the HTTP pair happens in the worker, and a Prometheus counter
lives in the memory of the process that increments it. The backend serves
/metrics, so those counters read 0 here however often they were incremented
there (#1603). They are kept where both can see them instead: the worker's in
Redis, the backups in ``backup_logs``, and both are read at each scrape. The HTTP
pair is still per process, which is right for a backend run as one.

Usage: mount the router in main.py like any other router.
"""

import asyncio
import logging
import secrets
import time
from collections.abc import Iterator

from fastapi import APIRouter, HTTPException, Request, Response, status
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Histogram,
    generate_latest,
)
from prometheus_client.core import CounterMetricFamily, GaugeMetricFamily, Metric
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.config import settings
from app.limiter import _is_private_or_loopback

router = APIRouter()
log = logging.getLogger(__name__)

# ── Metric definitions ─────────────────────────────────────────────────────────

http_requests_total = Counter(
    "http_requests_total",
    "Total HTTP requests received",
    ["method", "path", "status_code"],
)

http_request_duration_seconds = Histogram(
    "http_request_duration_seconds",
    "HTTP request duration in seconds",
    ["method", "path"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)

# ── What the worker counts ─────────────────────────────────────────────────────
# These exist so an alert rule can fire on a failure nobody would otherwise see
# outside a log line (see docs/OPERATIONS.md "Alerting").

WORKER_METRICS_KEY = "qb:metrics:worker"


def _worker_store():
    """A Redis client for the worker metrics, on DB 0.

    Synchronous, because Celery's failure signal is; and with short timeouts,
    because counting a failure must never hold up the task that had it.
    """
    import redis

    return redis.Redis.from_url(
        settings.redis_url,
        socket_timeout=1,
        socket_connect_timeout=1,
        decode_responses=True,
    )


class WorkerMetric:
    """A number the worker writes and the backend serves. Writing never raises."""

    def __init__(self, name: str, help_text: str) -> None:
        self.name = name
        self.help_text = help_text

    def _write(self, method: str, amount: float, label: str = "") -> None:
        try:
            with _worker_store() as store:
                getattr(store, method)(
                    WORKER_METRICS_KEY, f"{self.name}|{label}", amount
                )
        except Exception as exc:  # noqa: BLE001 — a metric is never worth a task
            log.warning("Could not record %s: %s", self.name, exc)

    def inc(self, label: str = "") -> None:
        self._write("hincrby", 1, label)

    def set(self, value: float) -> None:
        self._write("hset", value)


celery_task_failed_total = WorkerMetric(
    "celery_task_failed_total",
    "Total Celery tasks that raised an exception",
)

bot_event_delivery_failed_total = WorkerMetric(
    "bot_event_delivery_failed_total",
    "Total bot notification delivery failures (Redis stream publish or HTTP /notify)",
)

# Non-zero means the stream cap (settings.bot_events_maxlen) is too small for
# this deployment's volume: events aged out before the bot read them, and the
# stream is the durable path, so they are simply gone (#415). A gauge rather
# than a counter — it reports the currently-observable gap, which is what an
# operator needs to decide whether to raise the cap.
bot_events_trimmed_unread_total = WorkerMetric(
    "bot_events_trimmed_unread_total",
    "Bot events trimmed from the stream before the bot consumed them",
)


def read_worker_metrics() -> dict[str, float]:
    """Every worker metric as ``{"name|label": value}``."""
    with _worker_store() as store:
        return {k: float(v) for k, v in store.hgetall(WORKER_METRICS_KEY).items()}


def _worker_families(values: dict[str, float]) -> Iterator[Metric]:
    tasks = CounterMetricFamily(
        celery_task_failed_total.name,
        celery_task_failed_total.help_text,
        labels=["task_name"],
    )
    prefix = f"{celery_task_failed_total.name}|"
    for key, value in sorted(values.items()):
        if key.startswith(prefix):
            tasks.add_metric([key.removeprefix(prefix)], value)
    yield tasks
    for metric, family in (
        (bot_event_delivery_failed_total, CounterMetricFamily),
        (bot_events_trimmed_unread_total, GaugeMetricFamily),
    ):
        yield family(
            metric.name, metric.help_text, value=values.get(f"{metric.name}|", 0)
        )


async def _backup_families() -> list[Metric]:
    from sqlalchemy import func, select

    from app.database import task_session
    from app.models.backup_log import BackupLog, BackupStatus

    async with task_session() as db:
        failed, last_good = (
            await db.execute(
                select(
                    func.count().filter(BackupLog.status == BackupStatus.failed),
                    func.max(BackupLog.completed_at).filter(
                        BackupLog.status == BackupStatus.success
                    ),
                )
            )
        ).one()
    return [
        CounterMetricFamily(
            "backup_failed_total", "Total backups recorded as failed", value=failed
        ),
        # 0, not absent, when there has never been one: an alert on its age has
        # to fire on the instance that was never backed up at all.
        GaugeMetricFamily(
            "backup_completed_timestamp_seconds",
            "When the last successful backup finished, as a Unix time",
            value=last_good.timestamp() if last_good else 0,
        ),
    ]


class _Families:
    """Hands ready-made metric families to a registry."""

    def __init__(self, families: list[Metric]) -> None:
        self._families = families

    def collect(self) -> list[Metric]:
        return self._families


async def _shared_metrics() -> bytes:
    """What the worker and the database know, in exposition format.

    Each half fails alone: a scrape during a database outage is exactly when
    the rest of the page is wanted.
    """
    families: list[Metric] = []
    try:
        values = await asyncio.to_thread(read_worker_metrics)
        families += _worker_families(values)
    except Exception as exc:  # noqa: BLE001
        log.warning("Could not read the worker's metrics: %s", exc)
    try:
        families += await _backup_families()
    except Exception as exc:  # noqa: BLE001
        log.warning("Could not read the backup metrics: %s", exc)
    registry = CollectorRegistry(auto_describe=False)
    registry.register(_Families(families))
    return generate_latest(registry)


def _route_path(scope: Scope) -> str:
    """The path with its route's names in place of what was asked for. An invite's
    code, or anything else in it, would be a label of its own, kept for good."""
    route = getattr(scope.get("route"), "path", None)
    if route is None:
        return "unmatched"
    parts = scope["path"].split("/")
    for name, value in reversed(scope.get("path_params", {}).items()):
        at = next((n for n in reversed(range(len(parts))) if parts[n] == value), None)
        if at is None:
            return route  # without its router's prefix, but never a value
        parts[at] = f"{{{name}}}"
    return "/".join(parts)


# ── Middleware ─────────────────────────────────────────────────────────────────


class PrometheusMiddleware:
    """Record request count and latency for every HTTP request.

    The latency is the time until the response starts, so a long stream counts
    once, when it opens.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # Don't instrument the /metrics endpoint itself to avoid noise.
        if scope["type"] != "http" or scope["path"] == "/metrics":
            await self.app(scope, receive, send)
            return

        start = time.perf_counter()

        async def send_and_count(message: Message) -> None:
            if message["type"] == "http.response.start":
                self._count(scope, message["status"], time.perf_counter() - start)
            await send(message)

        await self.app(scope, receive, send_and_count)

    @staticmethod
    def _count(scope: Scope, status_code: int, duration: float) -> None:
        method = scope["method"]
        path = _route_path(scope)
        http_requests_total.labels(
            method=method, path=path, status_code=str(status_code)
        ).inc()
        http_request_duration_seconds.labels(method=method, path=path).observe(duration)


# ── Scrape endpoint ────────────────────────────────────────────────────────────


@router.get("/metrics", include_in_schema=False)
async def metrics(request: Request) -> Response:
    """Prometheus metrics scrape endpoint (text/plain)."""
    client_host = request.client.host if request.client else "unknown"
    if not _is_private_or_loopback(client_host):
        expected_token = settings.metrics_token.strip()
        auth_header = request.headers.get("authorization", "")
        if not expected_token or not auth_header.startswith("Bearer "):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You don't have access to this.",
            )

        supplied_token = auth_header.removeprefix("Bearer ").strip()
        # As bytes: compare_digest raises on text outside ASCII (#1620).
        if not secrets.compare_digest(
            supplied_token.encode("utf-8"), expected_token.encode("utf-8")
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You don't have access to this.",
            )

    return Response(
        content=generate_latest() + await _shared_metrics(),
        media_type=CONTENT_TYPE_LATEST,
    )
