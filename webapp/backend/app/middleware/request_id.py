"""Middleware that stamps every request with a unique ID.

The ID is:
- Generated as a UUID4 for each incoming request (or taken from the
  X-Request-ID header if the upstream reverse proxy supplies one).
- Stored in request-scoped context variables so structured log records
  emitted during that request automatically include it.
- Echoed back in the X-Request-ID response header so callers can correlate
  their own logs with server-side logs.
"""

import uuid

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.logging_config import request_id_ctx


class RequestIDMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        token = request_id_ctx.set(request_id)
        try:
            response = await call_next(request)
        finally:
            request_id_ctx.reset(token)
        response.headers["X-Request-ID"] = request_id
        return response
