"""Middleware that marks "this code is serving an HTTP request" (#356).

One flag, for one rule: **nothing running inside a request may block on a
queue.** Waiting fifteen minutes for a provider slot is exactly right for a
Celery task that has already paid for a transcription and exactly wrong for a
GM who clicked "generate names" — the browser, the reverse proxy and the GM's
patience all give up long before the wait would resolve, and the request holds a
worker the whole time.

The rule is a property of *where the code is running*, not of the call site. The
alternative — passing ``wait_for_slot=False`` down from each request-path caller
— is the shape of defect the provider package exists to prevent: today's four
call sites would be right and the fifth, written next month, would silently
hang instead. A flag set once at the boundary cannot be forgotten by code that
does not know it exists.

Modelled directly on :class:`~app.middleware.request_id.RequestIDMiddleware`,
which has been setting a request-scoped context variable read deep inside
handlers since the logging work — the same mechanism, proven in this codebase,
rather than a new one.
"""

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.services.provider_slots import serving_a_request


class RequestScopeMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        token = serving_a_request.set(True)
        try:
            return await call_next(request)
        finally:
            serving_a_request.reset(token)
