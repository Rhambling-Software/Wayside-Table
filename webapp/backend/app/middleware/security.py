"""Security headers middleware.

Plain ASGI, as the other middleware is: ``BaseHTTPMiddleware`` runs the rest of
the app in a second task for each request, which several of them in a row made a
fifth of what a small request cost (#1152).
"""

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

# API-only backend: deny all resource loads and framing.
#
# Except that it is not *quite* API-only. `/auth/link` is opened by a
# browser: it asks for confirmation, and #392 gives its two dead ends a
# real page instead of raw JSON. `default-src 'none'` covers style-src by
# fallback, so under the blanket policy those pages would render
# unstyled — and nginx adds its own CSP to proxied responses, so the
# browser enforces the intersection of the two and the backend's is the
# binding one.
#
# The concession is narrow on purpose: inline *style*, and a form that
# posts back to this site, on HTML responses only. Scripts, images,
# fonts and connections stay denied, and the only text on these pages
# that isn't fixed (two account names) is escaped.
_PAGE_POLICY = (
    "default-src 'none'; style-src 'unsafe-inline'; "
    "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)
_API_POLICY = "default-src 'none'; frame-ancestors 'none'"


class SecurityHeadersMiddleware:
    """Add security headers to every response."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Frame-Options"] = "DENY"
                headers["X-Content-Type-Options"] = "nosniff"
                headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
                page = headers.get("content-type", "").startswith("text/html")
                headers["Content-Security-Policy"] = (
                    _PAGE_POLICY if page else _API_POLICY
                )
                # Deny access to sensitive browser features from API responses.
                headers["Permissions-Policy"] = (
                    "camera=(), microphone=(), geolocation=(), payment=(), usb=()"
                )
            await send(message)

        await self.app(scope, receive, send_with_headers)
