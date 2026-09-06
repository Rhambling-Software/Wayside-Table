"""Security headers middleware."""

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Add security headers to every response."""

    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        # API-only backend: deny all resource loads and framing.
        #
        # Except that it is not *quite* API-only. `/auth/link` is opened by a
        # browser and can dead-end, and #392 gives those two dead ends a real
        # page instead of raw JSON. `default-src 'none'` covers style-src by
        # fallback, so under the blanket policy those pages would render
        # unstyled — and nginx adds its own CSP to proxied responses, so the
        # browser enforces the intersection of the two and the backend's is the
        # binding one.
        #
        # The concession is narrow on purpose: inline *style* only, on HTML
        # responses only. Scripts, images, fonts and connections stay denied,
        # and the pages contain no user-controlled text — they are fixed
        # strings — so there is nothing for a style injection to attach to.
        if response.headers.get("content-type", "").startswith("text/html"):
            response.headers["Content-Security-Policy"] = (
                "default-src 'none'; style-src 'unsafe-inline'; "
                "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
            )
        else:
            response.headers["Content-Security-Policy"] = (
                "default-src 'none'; frame-ancestors 'none'"
            )
        # Deny access to sensitive browser features from API responses.
        response.headers["Permissions-Policy"] = (
            "camera=(), microphone=(), geolocation=(), payment=(), usb=()"
        )
        return response
