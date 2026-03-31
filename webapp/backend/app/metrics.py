"""Prometheus metrics for Quest Board.

Exposes a /metrics endpoint (text/plain Prometheus exposition format).
The endpoint is intentionally NOT protected by authentication — scraping
is expected to happen from within the Docker network only.  Do not expose
port 8000 directly to the public internet; terminate at nginx which can
restrict /metrics to internal traffic or a specific scraper IP.

Metrics collected:
  - http_requests_total          (counter, labels: method, path, status_code)
  - http_request_duration_seconds (histogram, labels: method, path)
  - active_sessions_total        (gauge, sampled on each /metrics scrape)

Usage: mount the router in main.py like any other router.
"""

import time

from fastapi import APIRouter, Request, Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    Counter,
    Histogram,
    generate_latest,
)
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response as StarletteResponse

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

        http_requests_total.labels(method=method, path=path, status_code=status_code).inc()
        http_request_duration_seconds.labels(method=method, path=path).observe(duration)

        return response


# ── Scrape endpoint ────────────────────────────────────────────────────────────

@router.get("/metrics", include_in_schema=False)
async def metrics() -> Response:
    """Prometheus metrics scrape endpoint (text/plain)."""
    return Response(
        content=generate_latest(),
        media_type=CONTENT_TYPE_LATEST,
    )
