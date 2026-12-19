"""Prometheus metrics for Quest Board.

Exposes a /metrics endpoint (text/plain Prometheus exposition format).
Private-network scrapes are allowed by default. Public scrapes require a
Bearer token via METRICS_TOKEN so that a published backend port does not
silently expose operational details.

Metrics collected:
  - http_requests_total          (counter, labels: method, path, status_code)
  - http_request_duration_seconds (histogram, labels: method, path)
  - active_sessions_total        (gauge, sampled on each /metrics scrape)
  - backup_failed_total          (counter) — scheduled backup task failures
  - celery_task_failed_total     (counter, labels: task_name) — any Celery
                                  task that raises, via the task_failure signal
  - bot_event_delivery_failed_total (counter) — bot notification delivery
                                  failures (Redis stream publish or HTTP
                                  /notify fast path)
  - bot_events_trimmed_unread_total (gauge) — bot events aged out of the
                                  stream before the bot read them; non-zero
                                  means the stream cap is too small for this
                                  deployment (#415)

Usage: mount the router in main.py like any other router.
"""

import secrets
import time

from fastapi import APIRouter, HTTPException, Request, Response, status
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response as StarletteResponse

from app.config import settings
from app.limiter import _is_private_or_loopback

router = APIRouter()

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

# Background-job failure counters — these only ever increment; they exist so
# an alert rule can fire on a failure nobody would otherwise see outside a
# stdout log line (see docs/OPERATIONS.md "Alerting").

backup_failed_total = Counter(
    "backup_failed_total",
    "Total scheduled database backup failures",
)

celery_task_failed_total = Counter(
    "celery_task_failed_total",
    "Total Celery tasks that raised an exception",
    ["task_name"],
)

bot_event_delivery_failed_total = Counter(
    "bot_event_delivery_failed_total",
    "Total bot notification delivery failures (Redis stream publish or HTTP /notify)",
)

# Non-zero means the stream cap (settings.bot_events_maxlen) is too small for
# this deployment's volume: events aged out before the bot read them, and the
# stream is the durable path, so they are simply gone (#415). A gauge rather
# than a counter — it reports the currently-observable gap, which is what an
# operator needs to decide whether to raise the cap.
bot_events_trimmed_unread_total = Gauge(
    "bot_events_trimmed_unread_total",
    "Bot events trimmed from the stream before the bot consumed them",
)


def _normalize_path(path: str) -> str:
    """Replace UUID segments with {id} to keep cardinality low."""
    import re

    return re.sub(
        r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
        "{id}",
        path,
        flags=re.IGNORECASE,
    )


# ── Middleware ─────────────────────────────────────────────────────────────────


class PrometheusMiddleware(BaseHTTPMiddleware):
    """Record request count and latency for every HTTP request."""

    async def dispatch(self, request: Request, call_next) -> StarletteResponse:
        # Don't instrument the /metrics endpoint itself to avoid noise.
        if request.url.path == "/metrics":
            return await call_next(request)

        method = request.method
        path = _normalize_path(request.url.path)
        start = time.perf_counter()

        response = await call_next(request)

        duration = time.perf_counter() - start
        status_code = str(response.status_code)

        http_requests_total.labels(
            method=method, path=path, status_code=status_code
        ).inc()
        http_request_duration_seconds.labels(method=method, path=path).observe(duration)

        return response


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
        if not secrets.compare_digest(supplied_token, expected_token):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You don't have access to this.",
            )

    return Response(
        content=generate_latest(),
        media_type=CONTENT_TYPE_LATEST,
    )
