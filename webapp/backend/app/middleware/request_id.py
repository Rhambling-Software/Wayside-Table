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

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.logging_config import request_id_ctx


class RequestIDMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = Headers(scope=scope).get("X-Request-ID") or str(uuid.uuid4())

        async def send_with_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["X-Request-ID"] = request_id
            await send(message)

        token = request_id_ctx.set(request_id)
        try:
            await self.app(scope, receive, send_with_id)
        finally:
            request_id_ctx.reset(token)
