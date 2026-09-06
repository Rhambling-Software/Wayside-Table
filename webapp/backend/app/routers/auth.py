"""OIDC authentication routes: /auth/login, /auth/callback, /auth/logout."""

import hmac
import logging
import re
import uuid
from datetime import datetime, timezone
from urllib.parse import quote

from fastapi import APIRouter, Cookie, Depends, Query, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.oidc import (
    build_authorization_url,
    exchange_code_for_tokens,
    fetch_jwks,
    fetch_oidc_discovery,
    fetch_userinfo,
    generate_pkce_pair,
    generate_state,
    validate_id_token,
)
from app.auth.session import (
    consume_pkce_state,
    create_session,
    delete_session,
    store_pkce_state,
)
from app.config import settings
from app.database import get_db
from app.limiter import limiter
from app.models.user import User

logger = logging.getLogger(__name__)

router = APIRouter()


def _client_ip(request: Request) -> str:
    """Return the real client IP, preferring X-Real-IP set by the reverse proxy."""
    return request.headers.get("X-Real-IP") or (
        request.client.host if request.client else "unknown"
    )


_COOKIE_NAME = "qb_session"

#: Where `?next=` may point after login.  An allowlist rather than a
#: same-origin check, because the value is handed straight to
#: `RedirectResponse` at the end of the callback: anything that is not a
#: literal path we recognise is an open redirect waiting to happen.
#:
#: `/auth/link?token=…` is the Discord linking round trip.  `/join/<code>` is
#: the shareable invite link (#387) — a signed-out player opening one has to
#: come back to it after authenticating, or the invite dead-ends on the
#: dashboard with no hint of which campaign they were invited to.  The invite
#: pattern is a full match on the exact shape `secrets.token_urlsafe` produces,
#: so no query string, no traversal and no `//host` can ride in on it.
_SAFE_NEXT_INVITE = re.compile(r"^/join/[A-Za-z0-9_-]{1,64}$")


def _safe_next(next_url: str | None) -> str:
    """Return *next_url* if it is a path we are willing to redirect to, else ""."""
    if not next_url:
        return ""
    if next_url.startswith("/auth/"):
        return next_url
    if _SAFE_NEXT_INVITE.match(next_url):
        return next_url
    return ""


def _cookie_secure() -> bool:
    """Return whether auth cookies should require HTTPS."""
    return settings.app_url.startswith("https://")


def _cookie_opts() -> dict:
    return {
        "httponly": True,
        "samesite": "lax",
        "secure": _cookie_secure(),
    }


def _error_redirect(message: str) -> RedirectResponse:
    """Redirect the browser to the frontend error page with a human-readable message."""
    return RedirectResponse(
        url=f"{settings.app_url}/auth-error?message={quote(message)}",
        status_code=302,
    )


@router.get("/login", include_in_schema=True)
@limiter.limit("10/minute")
async def login(
    request: Request,
    invite_code: str | None = Query(
        default=None, description="Required if INVITE_CODE is set"
    ),
    next: str | None = Query(
        default=None, description="Path to redirect to after login"
    ),
) -> RedirectResponse:
    """Initiate the OIDC authorization flow with PKCE.

    Stores (state → code_verifier + invite_code + next_url) in Redis for
    10 minutes, then redirects the browser to the provider's authorization
    endpoint.  next is filtered through `_safe_next` to prevent open redirects.
    """
    logger.info("login_initiated", extra={"ip": _client_ip(request)})
    try:
        discovery = await fetch_oidc_discovery()
    except Exception:
        logger.warning("login_oidc_discovery_failed", extra={"ip": _client_ip(request)})
        return _error_redirect(
            "Could not reach the identity provider. "
            "Check OIDC_DISCOVERY_URL and try again."
        )

    # Validate next to prevent open redirect — see _SAFE_NEXT_INVITE above.
    safe_next = _safe_next(next)

    code_verifier, code_challenge = generate_pkce_pair()
    state = generate_state()

    await store_pkce_state(state, code_verifier, invite_code or "", next_url=safe_next)
    auth_url = build_authorization_url(discovery, state, code_challenge)
    return RedirectResponse(url=auth_url, status_code=302)


@router.get("/callback", include_in_schema=True)
@limiter.limit("10/minute")
async def callback(
    request: Request,
    code: str = Query(...),
    state: str = Query(...),
    db: AsyncSession = Depends(get_db),
) -> RedirectResponse:
    """Handle the OIDC provider redirect after the user authenticates.

    Validates CSRF state, exchanges the code for tokens (PKCE), fetches
    the user profile, upserts the User record, creates a Redis session,
    and sets the session cookie.
    """
    # ── 1. Validate & consume state (CSRF + replay protection) ────────────────
    pkce_data = await consume_pkce_state(state)
    if pkce_data is None:
        logger.warning("auth_invalid_state", extra={"ip": _client_ip(request)})
        return _error_redirect(
            "The sign-in request expired or was already used. Please try again."
        )

    code_verifier: str = pkce_data["code_verifier"]
    invite_code: str = pkce_data.get("invite_code", "")
    next_url: str = pkce_data.get("next_url", "")

    # ── 2. Exchange code for tokens ────────────────────────────────────────────
    discovery = await fetch_oidc_discovery()
    try:
        tokens = await exchange_code_for_tokens(discovery, code, code_verifier)
    except Exception:
        logger.warning("auth_code_exchange_failed", extra={"ip": _client_ip(request)})
        return _error_redirect(
            "Failed to exchange the authorization code with your identity provider. "
            "Please try signing in again."
        )

    # ── 2a. Validate the ID token signature and standard claims ───────────────
    id_token = tokens.get("id_token")
    if id_token:
        try:
            jwks = await fetch_jwks(discovery)
            validate_id_token(id_token, discovery, jwks)
        except Exception:
            logger.warning("auth_id_token_invalid", extra={"ip": _client_ip(request)})
            return _error_redirect(
                "The identity provider returned an invalid token. Please try signing in again."
            )

    # ── 3. Fetch user profile from provider ───────────────────────────────────
    try:
        userinfo = await fetch_userinfo(discovery, tokens["access_token"])
    except Exception:
        return _error_redirect(
            "Signed in successfully but could not retrieve your profile. "
            "Please try again."
        )

    sub: str = userinfo["sub"]
    issuer: str = discovery["issuer"]

    # ── 4. Upsert user record ──────────────────────────────────────────────────
    try:
        result = await db.execute(
            select(User).where(User.oidc_sub == sub, User.oidc_issuer == issuer)
        )
        user = result.scalar_one_or_none()
        is_new_user = user is None

        if user is None:
            # New user — check invite code gate
            if settings.invite_code and not hmac.compare_digest(
                invite_code, settings.invite_code
            ):
                return _error_redirect(
                    "A valid invite code is required to register. "
                    "Please ask your GM for an invite code and try again."
                )
            # First user ever becomes admin automatically. Exclude the reserved
            # "Deleted user" tombstone (is_system) so a fresh install whose only
            # row is the seeded tombstone still auto-admins its first real user.
            from sqlalchemy import func

            user_count = (
                await db.scalar(
                    select(func.count())
                    .select_from(User)
                    .where(User.is_system.is_(False))
                )
                or 0
            )
            user = User(
                id=uuid.uuid4(),
                oidc_sub=sub,
                oidc_issuer=issuer,
                display_name=(
                    userinfo.get("name") or userinfo.get("preferred_username") or sub
                ),
                email=userinfo.get("email"),
                avatar_url=userinfo.get("picture"),
                is_admin=(user_count == 0),
                last_login_at=datetime.now(timezone.utc),
            )
            db.add(user)
            await db.flush()
        else:
            # Existing user — refresh profile from provider
            user.display_name = (
                userinfo.get("name")
                or userinfo.get("preferred_username")
                or user.display_name
            )
            if userinfo.get("email"):
                user.email = userinfo["email"]
            if userinfo.get("picture"):
                user.avatar_url = userinfo["picture"]
            user.last_login_at = datetime.now(timezone.utc)

        await db.commit()
        await db.refresh(user)
    except Exception:
        return _error_redirect(
            "A database error occurred while creating your account. "
            "Please contact the administrator."
        )

    logger.info(
        "login_success",
        extra={
            "user_id": str(user.id),
            "ip": _client_ip(request),
            "is_new_user": is_new_user,
        },
    )

    # ── 5. Create server-side session and set cookie ───────────────────────────
    session_id = await create_session(str(user.id))

    # Redirect to next_url if set (must start with /auth/ — validated at login time),
    # otherwise fall back to the frontend dashboard.
    redirect_target = next_url if next_url else f"{settings.app_url}/dashboard"
    response = RedirectResponse(url=redirect_target, status_code=302)
    response.set_cookie(
        key=_COOKIE_NAME,
        value=session_id,
        max_age=settings.session_ttl_seconds,
        **_cookie_opts(),
    )
    return response


@router.get("/logout")
@limiter.limit("10/minute")
async def logout(
    request: Request,
    qb_session: str | None = Cookie(default=None, alias=_COOKIE_NAME),
) -> RedirectResponse:
    """Delete the server-side session and clear the cookie."""
    if qb_session:
        await delete_session(qb_session)
    logger.info("logout", extra={"ip": _client_ip(request)})

    response = RedirectResponse(url=f"{settings.app_url}/login", status_code=302)
    response.delete_cookie(key=_COOKIE_NAME, samesite="lax", secure=_cookie_secure())
    return response


@router.get("/link")
@limiter.limit("10/minute")
async def discord_link(
    request: Request,
    token: str = Query(...),
    qb_session: str | None = Cookie(default=None, alias=_COOKIE_NAME),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Consume a bot-generated Discord linking token and create a platform_link record.

    If the user is not logged in they are redirected to /auth/login with a
    next= param so they land back here after authenticating.
    On success, redirects to /profile?linked=discord.
    """
    from app.auth.link_pages import link_conflict_page, link_expired_page
    from app.auth.session import (
        consume_discord_link_token,
        get_session,
        store_discord_link_done,
        store_discord_link_failure,
    )
    from app.models.platform_link import PlatformLink, PlatformType

    # Resolve current user without raising 401 — redirect to login instead.
    current_user: User | None = None
    if qb_session:
        user_id = await get_session(qb_session)
        if user_id:
            result = await db.execute(select(User).where(User.id == uuid.UUID(user_id)))
            current_user = result.scalar_one_or_none()

    if current_user is None:
        next_path = f"/auth/link?token={quote(token)}"
        return RedirectResponse(
            url=f"/auth/login?next={quote(next_path)}",
            status_code=302,
        )

    # 1. Consume the token (GETDEL — single use, 10-minute TTL set by bot)
    discord_user_id = await consume_discord_link_token(token)
    if not discord_user_id:
        # A browser opened this from a DM, so it gets a page rather than
        # `{"detail": "..."}` (#392). The bot is told too, so its poller can
        # stop waiting and say the right thing instead of the timeout message.
        await store_discord_link_failure(token, "expired")
        return link_expired_page()

    # 2. Reject if this Discord ID is already linked to a DIFFERENT Questboard user
    existing_other = await db.scalar(
        select(PlatformLink).where(
            PlatformLink.platform == PlatformType.discord,
            PlatformLink.platform_user_id == discord_user_id,
            PlatformLink.user_id != current_user.id,
        )
    )
    if existing_other:
        # The one dead end a player cannot reason their way out of: running
        # `/link` again produces this same answer for ever, because the
        # conflict is on the *other* account. The page names `/unlink`, and the
        # recorded failure makes the bot's DM name it too (#392).
        await store_discord_link_failure(token, "conflict")
        return link_conflict_page()

    # 3. Upsert the platform_link for the current user
    existing_mine = await db.scalar(
        select(PlatformLink).where(
            PlatformLink.user_id == current_user.id,
            PlatformLink.platform == PlatformType.discord,
        )
    )
    if existing_mine:
        existing_mine.platform_user_id = discord_user_id
        existing_mine.verified_at = datetime.now(timezone.utc)
    else:
        db.add(
            PlatformLink(
                user_id=current_user.id,
                platform=PlatformType.discord,
                platform_user_id=discord_user_id,
                verified_at=datetime.now(timezone.utc),
            )
        )
    await db.commit()

    # 4. Store the completion record so the bot can poll for success (15-min TTL)
    await store_discord_link_done(token, str(current_user.id))

    return RedirectResponse(
        url=f"{settings.app_url}/profile?linked=discord",
        status_code=302,
    )
