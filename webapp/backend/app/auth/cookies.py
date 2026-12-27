"""The session cookies' names and flags, for everything that sets or reads them."""

from fastapi import Response

from app.config import settings

SESSION_COOKIE = "qb_session"
#: Shows that this browser is the one that confirmed it's them (#1148). A copy
#: of the session taken before that doesn't have it.
PROOF_COOKIE = "qb_proof"
#: How long confirming is enough for (docs/design/passwordless-sign-in.md, 6).
PROOF_SECONDS = 600


def cookie_secure() -> bool:
    """Whether auth cookies should require HTTPS."""
    return settings.app_url.startswith("https://")


def cookie_options() -> dict:
    return {"httponly": True, "samesite": "lax", "secure": cookie_secure()}


def set_session_cookie(response: Response, session_id: str) -> None:
    response.set_cookie(
        key=SESSION_COOKIE,
        value=session_id,
        max_age=settings.session_ttl_seconds,
        **cookie_options(),
    )


def set_proof_cookie(response: Response, proof: str) -> None:
    response.set_cookie(
        key=PROOF_COOKIE, value=proof, max_age=PROOF_SECONDS, **cookie_options()
    )
