"""OIDC authentication routes: /auth/login, /auth/callback, /auth/logout."""

import hmac
import logging
import re
import secrets
import uuid
from datetime import datetime, timezone
from urllib.parse import quote, urlsplit

from fastapi import APIRouter, Cookie, Depends, Form, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.addons import policy
from app.auth.link_pages import (
    link_confirm_page,
    link_conflict_page,
    link_expired_page,
)
from app.auth.cookies import SESSION_COOKIE, cookie_options, cookie_secure
from app.auth.oidc import (
    build_authorization_url,
    exchange_code_for_tokens,
    fetch_oidc_discovery,
    fetch_userinfo,
    generate_pkce_pair,
    generate_state,
    verified_claims,
)
from app.auth.session import (
    DiscordAccount,
    consume_discord_link_token,
    consume_pkce_state,
    create_session,
    delete_session,
    get_session,
    read_discord_link_token,
    store_discord_link_done,
    store_discord_link_failure,
    store_pkce_state,
)
from app.config import settings
from app.database import get_db
from app.limiter import limiter
from app.models.platform_link import PlatformLink, PlatformType
from app.models.user import User
from app.services import invite_service

logger = logging.getLogger(__name__)


def _provider_name(userinfo: dict, fallback: str) -> str:
    """The provider's display name with control characters dropped and
    whitespace collapsed (#1377), so a stored name is always one clean line."""
    from app.name_text import clean_name

    for key in ("name", "preferred_username"):
        value = userinfo.get(key)
        if isinstance(value, str) and clean_name(value):
            return clean_name(value)
    return fallback


router = APIRouter()


def _client_ip(request: Request) -> str:
    """Return the real client IP, preferring X-Real-IP set by the reverse proxy."""
    return request.headers.get("X-Real-IP") or (
        request.client.host if request.client else "unknown"
    )


#: Marks the browser that started a sign-in, so the callback only signs in that
#: one. One value per browser rather than per sign-in: two tabs may each start
#: one, and either may finish first.
_SIGN_IN_COOKIE = "qb_sign_in"
_SIGN_IN_COOKIE_SECONDS = 600  # as long as the state it is checked against

#: The one shape of `?next=` that also carries a campaign invite code
#: (`_safe_next` handles the general same-origin case separately — see its
#: docstring and `_is_safe_relative_path` — this pattern exists so the code
#: can be lifted back out of an already-validated `next` below).
#:
#: `/auth/link?token=…` is the Discord linking round trip.  `/join/<code>` is
#: the shareable invite link (#387) — a signed-out player opening one has to
#: come back to it after authenticating, or the invite dead-ends on the
#: dashboard with no hint of which campaign they were invited to.  The invite
#: pattern is a full match on the exact shape `secrets.token_urlsafe` produces,
#: so no query string, no traversal and no `//host` can ride in on it.
#:
#: The code it captures matters beyond the redirect since #643: with
#: `INVITE_CODE` set, a redeemable campaign invite is what admits a new player,
#: so `login` lifts the code out of an allowlisted `next` into the OIDC state.
#: A code anywhere else — a query string, a `next` this pattern refuses — is
#: never read, because only what survives `_safe_next` reaches the match.
_SAFE_NEXT_INVITE = re.compile(r"^/join/([A-Za-z0-9_-]{1,64})$")

#: The registration refusal when nothing admits a new user. It used to say
#: "ask your GM for an invite code and try again", pointing at a login-page
#: field bb77ceb removed — there was nowhere left to type one.
_REGISTRATION_CLOSED_MESSAGE = (
    "Signing up to this Wayside Table needs an invite. Ask your GM for an "
    "invite link, open it, and sign in from there."
)

#: The refusal when a new user arrived through a campaign invite that no longer
#: opens anything. One sentence for revoked, expired, used up and archived, as
#: everywhere else invites are refused (#643).
_DEAD_INVITE_SIGNUP_MESSAGE = (
    "That invite link is no longer valid, so it can't be used to sign up. "
    "Ask your GM for a new one."
)


_PROVIDER_UNREACHABLE_MESSAGE = (
    "Could not reach the identity provider. Check OIDC_DISCOVERY_URL and try again."
)


async def _nobody_yet(db: AsyncSession) -> bool:
    """Whether the server has no real user (the "Deleted user" row is not one)."""
    count = await db.scalar(
        select(func.count()).select_from(User).where(User.is_system.is_(False))
    )
    return not count


async def _is_first_user(db: AsyncSession) -> bool:
    """Whether the account about to be made is the server's first.

    Asked again under a lock, held until the account is committed: two people
    signing in to a new server together must not both become its owner.
    """
    if not await _nobody_yet(db):
        return False
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended('qb:first-user', 0))")
    )
    return await _nobody_yet(db)


def _is_safe_relative_path(value: str) -> bool:
    """Whether *value* is a same-origin path — the general case behind
    `_safe_next` (#728, PUB-1/SH-032: "you will come back to where you were"
    has to be true for an ordinary page, not only the two special-cased
    shapes below).

    Deliberately strict, since this is the only thing standing between a
    crafted `?next=` and an open redirect:

    * exactly one leading ``/`` — never ``//`` or ``/\\``, both of which a
      browser resolves as protocol-relative and will happily follow off this
      origin;
    * no backslash anywhere, not only right after the leading slash;
    * no control character, including newline and tab (a newline in
      particular is a header-injection vector once this value reaches a
      redirect's `Location` header);
    * no scheme and no authority anywhere in the value. ``urlsplit`` can only
      ever find either at the very start of a string, so this is otherwise
      implied by the checks above — kept explicit because it is the actual
      property being asserted, not an accident of how the leading-slash
      checks happen to enforce it.
    * no ``..`` path segment, even though one cannot actually leave this
      origin: what makes that true is dot-segment removal performed by *the
      browser* (RFC 3986 §5), not by us, and a non-browser client or an
      intermediary is not guaranteed to resolve it the same way. A path that
      says ``/join/...`` and lands on ``/admin`` is also a path that lies
      about its destination — this function's job is to answer "would I
      send someone here", and "yes, and somewhere other than it says" is a
      worse answer than "no". Compared as whole path segments, so a
      filename like ``..foo`` or ``x..y`` is not caught by accident.

    The query string is deliberately not inspected beyond being syntactically
    a query string — ``urlsplit`` already separates it into ``.query``, out
    of reach of the scheme/authority/traversal checks above. This function's
    guarantee is about the *destination*, never about what that destination
    then does with its own parameters; a page reading and following a
    `redirect=` value of its own would be that page's vulnerability, exactly
    as exploitable from a link in an email as from here.

    A bare fragment (``#section``) or an empty string fails the leading-``/``
    check and is refused the same way, without needing a rule of its own.
    """
    if not value or value[0] != "/":
        return False
    if len(value) > 1 and value[1] in ("/", "\\"):
        return False
    if "\\" in value:
        return False
    if any(ord(ch) < 0x20 or ch == "\x7f" for ch in value):
        return False
    parsed = urlsplit(value)
    if parsed.scheme or parsed.netloc:
        return False
    if ".." in parsed.path.split("/"):
        return False
    return True


def _safe_next(next_url: str | None) -> str:
    """Return *next_url* if it is safe to redirect to after sign-in, else "".

    Two shapes are allowlisted outright and keep their existing behaviour
    unchanged: `/auth/...` (the Discord linking round trip) and
    `_SAFE_NEXT_INVITE` (a shareable invite link). Everything else has to
    pass `_is_safe_relative_path` — a general same-origin-path check, and
    only that — added so the sign-in page's "you will come back to where you
    were" is true for any page in the app, not only those two.
    """
    if not next_url:
        return ""
    if next_url.startswith("/auth/"):
        return next_url
    if _SAFE_NEXT_INVITE.match(next_url):
        return next_url
    if _is_safe_relative_path(next_url):
        return next_url
    return ""


def _passes_instance_gate(invite_code: str) -> bool:
    """Whether the instance-wide registration gate admits a new user by itself.

    Open when ``INVITE_CODE`` is unset; otherwise only for the matching code.
    Compared as bytes: ``hmac.compare_digest`` raises ``TypeError`` for a ``str``
    with non-ASCII characters, which used to surface inside the callback's
    broad ``except`` as "A database error occurred".
    """
    if not settings.invite_code:
        return True
    return hmac.compare_digest(
        (invite_code or "").encode("utf-8"), settings.invite_code.encode("utf-8")
    )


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
        default=None,
        description=(
            "The instance INVITE_CODE, if set. Not needed when `next` is a "
            "/join/<code> invite link that can still be redeemed."
        ),
    ),
    next: str | None = Query(
        default=None, description="Path to redirect to after login"
    ),
    qb_sign_in: str | None = Cookie(default=None, alias=_SIGN_IN_COOKIE),
) -> RedirectResponse:
    """Initiate the OIDC authorization flow with PKCE.

    Stores (state → code_verifier + invite_code + next_url + the campaign
    invite code from an allowlisted `/join/<code>` next) in Redis for 10
    minutes, then redirects the browser to the provider's authorization
    endpoint.  next is filtered through `_safe_next` to prevent open redirects.
    A short-lived cookie marks this browser as the one the callback may sign in.
    """
    logger.info("login_initiated", extra={"ip": _client_ip(request)})
    try:
        discovery = await fetch_oidc_discovery()
    except Exception:
        logger.warning("login_oidc_discovery_failed", extra={"ip": _client_ip(request)})
        return _error_redirect(_PROVIDER_UNREACHABLE_MESSAGE)

    # Validate next to prevent open redirect — see _SAFE_NEXT_INVITE above.
    safe_next = _safe_next(next)
    # The campaign invite being followed, if any (#643) — read only from a
    # `next` that already passed the allowlist.
    invite_match = _SAFE_NEXT_INVITE.match(safe_next)
    campaign_invite_code = invite_match.group(1) if invite_match else ""

    code_verifier, code_challenge = generate_pkce_pair()
    state = generate_state()
    nonce = generate_state()
    browser = qb_sign_in or secrets.token_urlsafe(32)

    await store_pkce_state(
        state,
        code_verifier,
        invite_code or "",
        next_url=safe_next,
        campaign_invite_code=campaign_invite_code,
        browser=browser,
        nonce=nonce,
    )
    auth_url = build_authorization_url(discovery, state, code_challenge, nonce)
    response = RedirectResponse(url=auth_url, status_code=302)
    response.set_cookie(
        key=_SIGN_IN_COOKIE,
        value=browser,
        max_age=_SIGN_IN_COOKIE_SECONDS,
        path="/auth",
        **cookie_options(),
    )
    return response


@router.get("/callback", include_in_schema=True)
@limiter.limit("10/minute")
async def callback(
    request: Request,
    code: str = Query(default=""),
    state: str = Query(default=""),
    error: str = Query(
        default="",
        description="Sent instead of `code` when the provider did not sign them in.",
    ),
    qb_sign_in: str | None = Cookie(default=None, alias=_SIGN_IN_COOKIE),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> RedirectResponse:
    """Handle the OIDC provider redirect after the user authenticates.

    Validates CSRF state, exchanges the code for tokens (PKCE), fetches
    the user profile, upserts the User record, creates a Redis session,
    and sets the session cookie. A provider that refused, or a person who
    cancelled there, comes back with `error` and is told so.
    """
    # ── 1. Validate & consume state (CSRF + replay protection) ────────────────
    pkce_data = await consume_pkce_state(state)
    if pkce_data is None:
        logger.warning("auth_invalid_state", extra={"ip": _client_ip(request)})
        return _error_redirect(
            "The sign-in request expired or was already used. Please try again."
        )
    # The browser finishing a sign-in must be the one that started it, or a
    # callback URL sent to someone else would sign them in as the sender.
    started_by: str = pkce_data.get("browser", "")
    if not started_by or not hmac.compare_digest(
        (qb_sign_in or "").encode(), started_by.encode()
    ):
        logger.warning("auth_other_browser", extra={"ip": _client_ip(request)})
        return _error_redirect(
            "This sign-in was started in another browser, or this browser is "
            "blocking cookies. Start again from here."
        )

    code_verifier: str = pkce_data["code_verifier"]
    invite_code: str = pkce_data.get("invite_code", "")
    next_url: str = pkce_data.get("next_url", "")
    campaign_invite_code: str = pkce_data.get("campaign_invite_code", "")

    if error or not code:
        # The provider's own word is not logged: it came in the address.
        logger.info("auth_provider_refused", extra={"ip": _client_ip(request)})
        if error == "access_denied":
            return _error_redirect(
                "You weren’t signed in: the sign-in was canceled or refused at "
                "your identity provider. Please try again."
            )
        return _error_redirect(
            "Your identity provider couldn’t sign you in. Please try again."
        )

    # ── 2. Exchange code for tokens ────────────────────────────────────────────
    try:
        discovery = await fetch_oidc_discovery()
    except Exception:
        logger.warning("auth_oidc_discovery_failed", extra={"ip": _client_ip(request)})
        return _error_redirect(_PROVIDER_UNREACHABLE_MESSAGE)
    try:
        tokens = await exchange_code_for_tokens(discovery, code, code_verifier)
    except Exception:
        logger.warning("auth_code_exchange_failed", extra={"ip": _client_ip(request)})
        return _error_redirect(
            "Failed to exchange the authorization code with your identity provider. "
            "Please try signing in again."
        )

    # ── 2a. Validate the ID token: it says who signed in ──────────────────────
    try:
        claims = await verified_claims(
            tokens["id_token"], discovery, nonce=pkce_data.get("nonce", "")
        )
        sub: str = claims["sub"]
    except Exception:
        logger.warning("auth_id_token_invalid", extra={"ip": _client_ip(request)})
        return _error_redirect(
            "The identity provider returned an invalid token. Please try signing in again."
        )

    # ── 3. Fetch user profile from provider ───────────────────────────────────
    try:
        userinfo = await fetch_userinfo(discovery, tokens["access_token"])
        if userinfo.get("sub") != sub:
            # OpenID Connect Core 5.3.2: a profile for anyone else is not used.
            raise ValueError("The profile is not the ID token's subject")
    except Exception:
        return _error_redirect(
            "Signed in successfully but could not retrieve your profile. "
            "Please try again."
        )

    issuer: str = discovery["issuer"]

    # ── 4. Upsert user record ──────────────────────────────────────────────────
    redemption = None
    try:
        result = await db.execute(
            select(User).where(User.oidc_sub == sub, User.oidc_issuer == issuer)
        )
        user = result.scalar_one_or_none()
        is_new_user = user is None

        if user is None:
            # New user — the registration gate (#643). Admitted if INVITE_CODE
            # is unset or matched, or if the campaign invite they followed can
            # be redeemed right now. Between bb77ceb and #643 this refused
            # everyone, because nothing sent a code any more.
            admitted_by_instance = _passes_instance_gate(invite_code)
            if not admitted_by_instance and not campaign_invite_code:
                logger.info(
                    "auth_registration_refused",
                    extra={"ip": _client_ip(request), "reason": "no_invite"},
                )
                return _error_redirect(_REGISTRATION_CLOSED_MESSAGE)

            # First user ever becomes admin automatically. Exclude the reserved
            # "Deleted user" tombstone (is_system) so a fresh install whose only
            # row is the seeded tombstone still auto-admins its first real user.
            is_first = await _is_first_user(db)
            # The user and the redemption in one savepoint, so an invite that
            # is refused — revoked since the login began, or its last use taken
            # by someone else under the row lock — leaves no account behind.
            try:
                await policy.require(policy.Question("account.create"))
                async with db.begin_nested():
                    user = User(
                        id=uuid.uuid4(),
                        oidc_sub=sub,
                        oidc_issuer=issuer,
                        display_name=_provider_name(userinfo, sub),
                        email=userinfo.get("email"),
                        avatar_url=userinfo.get("picture"),
                        is_admin=is_first,
                        # The first administrator is also the server's owner
                        # (D68): the migration's backfill only covered servers
                        # that existed before the column did.
                        is_server_owner=is_first,
                        last_login_at=datetime.now(timezone.utc),
                    )
                    db.add(user)
                    await db.flush()
                    if not admitted_by_instance:
                        redemption = await invite_service.redeem_invite(
                            db, campaign_invite_code, user
                        )
            except invite_service.InviteRefused:
                logger.info(
                    "auth_registration_refused",
                    extra={"ip": _client_ip(request), "reason": "dead_invite"},
                )
                return _error_redirect(_DEAD_INVITE_SIGNUP_MESSAGE)
            except (policy.AddonRefused, policy.AddonUnavailable) as exc:
                return _error_redirect(str(exc))
        else:
            # Existing user — refresh profile from provider
            old_name = user.effective_display_name
            user.display_name = _provider_name(userinfo, user.display_name)
            if userinfo.get("email"):
                user.email = userinfo["email"]
            if userinfo.get("picture"):
                user.avatar_url = userinfo["picture"]
            user.last_login_at = datetime.now(timezone.utc)
            if user.effective_display_name != old_name:
                # The provider renamed them: carry it into their past sessions
                # (#1377). In a savepoint so a failure never blocks the login;
                # the log line names no one.
                from app.services import person_rename

                try:
                    async with db.begin_nested():
                        await person_rename.rename_person(
                            db, user, old_name, user.effective_display_name
                        )
                except Exception:
                    logger.warning(
                        "person_rename_failed", extra={"user_id": str(user.id)}
                    )

        await db.commit()
        await db.refresh(user)
    except Exception:
        # Logged, because the redirect below says only "a database error" and
        # the cause was otherwise recorded nowhere — which is how a non-ASCII
        # compare_digest crash hid behind this message.
        logger.exception("auth_user_upsert_failed", extra={"ip": _client_ip(request)})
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

    # Redirect to next_url if set (validated by _safe_next at login time),
    # otherwise fall back to the frontend dashboard. A player admitted by a
    # campaign invite has already been redeemed above, so they go straight to
    # the campaign — or, when it needs approval, back to the invite page to be
    # told they are waiting. `/join/<code>` unqualified would say "this invite
    # link is no longer valid" whenever theirs was its last use.
    if redemption is not None and redemption.outcome == "joined":
        redirect_target = f"{settings.app_url}/campaigns/{redemption.campaign.id}"
    elif redemption is not None:
        redirect_target = f"{settings.app_url}/join/{campaign_invite_code}?requested=1"
    elif next_url:
        redirect_target = next_url
    else:
        redirect_target = f"{settings.app_url}/dashboard"
    response = RedirectResponse(url=redirect_target, status_code=302)
    response.set_cookie(
        key=SESSION_COOKIE,
        value=session_id,
        max_age=settings.session_ttl_seconds,
        **cookie_options(),
    )
    return response


@router.post("/logout")
@limiter.limit("10/minute")
async def logout(
    request: Request,
    qb_session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
) -> JSONResponse:
    """Delete the server-side session and clear the cookie (#1163).

    A POST, because a GET that changes state is one a link, an image or a
    prefetch can follow. The cookie is SameSite=Lax, so a cross-site POST
    arrives without it and ends nothing; that is the same protection every
    other cookie-authenticated write in the app relies on.

    Answers with the page to land on rather than a redirect, so the frontend
    (which calls this with fetch) navigates there itself.
    """
    if qb_session:
        await delete_session(qb_session)
    logger.info("logout", extra={"ip": _client_ip(request)})

    response = JSONResponse({"redirect": f"{settings.app_url}/login"})
    response.delete_cookie(key=SESSION_COOKIE, samesite="lax", secure=cookie_secure())
    return response


@router.get("/logout")
@limiter.limit("10/minute")
async def logout_link(request: Request) -> RedirectResponse:
    """Harmless since #1163: ends nothing, sends an old link or bookmark home."""
    return RedirectResponse(url=f"{settings.app_url}/", status_code=302)


async def _session_user(db: AsyncSession, qb_session: str | None) -> User | None:
    """The signed-in user, or None. A browser opened these routes, so the caller
    sends it to sign in rather than answering 401."""
    user_id = await get_session(qb_session) if qb_session else None
    return await db.get(User, uuid.UUID(user_id)) if user_id else None


def _sign_in_then_link(token: str) -> RedirectResponse:
    """Sign in first, then come back to the page that asks to confirm."""
    next_path = f"/auth/link?token={quote(token)}"
    return RedirectResponse(url=f"/auth/login?next={quote(next_path)}", status_code=303)


async def _link_dead_end(
    db: AsyncSession, token: str, account: DiscordAccount | None, user: User
) -> Response | None:
    """The page for a link that can't be made, or None when it can.

    The bot is told too, so its poller can stop waiting and say the right thing
    rather than "your link expired" (#392).
    """
    if account is None:
        await store_discord_link_failure(token, "expired")
        return link_expired_page()
    taken = await db.scalar(
        select(PlatformLink.id).where(
            PlatformLink.platform == PlatformType.discord,
            PlatformLink.platform_user_id == account.user_id,
            PlatformLink.user_id != user.id,
        )
    )
    if taken:
        # The one dead end a player cannot reason their way out of: running
        # `/link` again produces this same answer for ever, because the
        # conflict is on the *other* account. The page names `/unlink`, and the
        # recorded failure makes the bot's DM name it too (#392).
        await consume_discord_link_token(token)
        await store_discord_link_failure(token, "conflict")
        return link_conflict_page()
    return None


async def _linked_discord(db: AsyncSession, user: User) -> PlatformLink | None:
    return await db.scalar(
        select(PlatformLink).where(
            PlatformLink.user_id == user.id,
            PlatformLink.platform == PlatformType.discord,
        )
    )


@router.get("/link")
@limiter.limit("10/minute")
async def discord_link(
    request: Request,
    token: str = Query(...),
    qb_session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """Ask the signed-in user to confirm linking the Discord account behind a token.

    Changes nothing: the page names the account and posts back to make the link.
    If the user is not logged in they are redirected to /auth/login with a
    next= param so they land back here after authenticating.
    """
    user = await _session_user(db, qb_session)
    if user is None:
        return _sign_in_then_link(token)
    account = await read_discord_link_token(token)
    dead_end = await _link_dead_end(db, token, account, user)
    if dead_end is not None:
        return dead_end
    mine = await _linked_discord(db, user)
    return link_confirm_page(
        token,
        account.name,
        user.effective_display_name,
        replaces=mine is not None and mine.platform_user_id != account.user_id,
    )


@router.post("/link")
@limiter.limit("10/minute")
async def confirm_discord_link(
    request: Request,
    token: str = Form(...),
    qb_session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """Use the one-time token and link its Discord account to the signed-in user.

    On success, redirects to /profile?linked=discord.
    """
    user = await _session_user(db, qb_session)
    if user is None:
        return _sign_in_then_link(token)
    account = await consume_discord_link_token(token)
    dead_end = await _link_dead_end(db, token, account, user)
    if dead_end is not None:
        return dead_end

    mine = await _linked_discord(db, user)
    if mine is None:
        mine = PlatformLink(user_id=user.id, platform=PlatformType.discord)
        db.add(mine)
    mine.platform_user_id = account.user_id
    mine.verified_at = datetime.now(timezone.utc)
    await db.commit()

    # The completion record the bot polls for (15-min TTL).
    await store_discord_link_done(token, str(user.id))
    return RedirectResponse(
        url=f"{settings.app_url}/profile?linked=discord",
        status_code=303,
    )
