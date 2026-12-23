"""The session cookie's name and flags, for everything that sets or reads it."""

from app.config import settings

SESSION_COOKIE = "qb_session"


def cookie_secure() -> bool:
    """Whether auth cookies should require HTTPS."""
    return settings.app_url.startswith("https://")


def cookie_options() -> dict:
    return {"httponly": True, "samesite": "lax", "secure": cookie_secure()}
