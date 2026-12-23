"""Middleware that keeps the browser's session cookie alive with the session (#1729).

``get_session`` pushes the session's end back in Redis on every use, but the
cookie was only ever set at sign-in, so the browser dropped it eight hours
later however busy the page was. A long recording or a game night ended at the
sign-in page.

The dependency that accepts the cookie says so on the request, and every
response to that request sets the same cookie again with its full life. A
response that sets or deletes the cookie itself is left alone, and so is one a
shared cache may keep.

Plain ASGI rather than ``BaseHTTPMiddleware``: it only adds one header, and
must not sit between a streamed response and the client.
"""

from http.cookies import SimpleCookie

from starlette.datastructures import MutableHeaders
from starlette.requests import HTTPConnection
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.auth.cookies import SESSION_COOKIE, cookie_options
from app.config import settings

_STATE_KEY = "session_in_use"


def keep_signed_in(connection: HTTPConnection, session_id: str) -> None:
    """Record that this request's session cookie was accepted."""
    setattr(connection.state, _STATE_KEY, session_id)


def _set_cookie_header(session_id: str) -> str:
    options = cookie_options()
    cookie = SimpleCookie()
    cookie[SESSION_COOKIE] = session_id
    morsel = cookie[SESSION_COOKIE]
    morsel["path"] = "/"
    morsel["max-age"] = settings.session_ttl_seconds
    morsel["httponly"] = options["httponly"]
    morsel["samesite"] = options["samesite"]
    morsel["secure"] = options["secure"]
    return morsel.OutputString()


class SessionCookieMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_cookie(message: Message) -> None:
            if message["type"] == "http.response.start":
                session_id = scope.get("state", {}).get(_STATE_KEY)
                headers = MutableHeaders(scope=message)
                already = any(
                    c.startswith(f"{SESSION_COOKIE}=")
                    for c in headers.getlist("set-cookie")
                )
                shared = "public" in headers.get("cache-control", "").lower()
                if session_id and not already and not shared:
                    headers.append("set-cookie", _set_cookie_header(session_id))
            await send(message)

        await self.app(scope, receive, send_with_cookie)
