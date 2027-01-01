"""Signing in with an emailed code: /auth/ways, /auth/code (#1148).

docs/design/passwordless-sign-in.md. The code itself is ``app.auth.codes``; who
may have an account is ``app.auth.accounts``, shared with the identity
provider's routes in ``routers/auth.py``.

Asking for a code answers the same for every address. Only someone who has the
code from the email learns whether there is an account.
"""

import asyncio
import logging
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from redis.exceptions import RedisError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import accounts, codes, passkeys
from app.auth.cookies import (
    cookie_options,
    cookie_secure,
    set_proof_cookie,
    set_session_cookie,
)
from app.auth.session import create_session, prove_session
from app.config import settings
from app.database import get_db
from app.limiter import get_rate_limit_key, limiter
from app.models.user import User
from app.name_text import clean_name
from app.notifications.email import email_backend
from app.routers.auth import _SAFE_NEXT_INVITE, _safe_next
from app.services import settings_service

logger = logging.getLogger(__name__)
router = APIRouter()

MAX_NAME = 100


class WaysOut(BaseModel):
    """How people sign in to this server."""

    email: bool
    provider: bool
    provider_name: str
    passkeys: bool
    #: This server's own, when it has them (#1871).
    terms_url: str | None
    privacy_url: str | None


class AskIn(BaseModel):
    email: str = Field(max_length=500)
    next: str | None = Field(default=None, max_length=2000)
    invite_code: str = Field(default="", max_length=200)


class AskOut(BaseModel):
    email: str
    # The server can't send email yet, so its log has the code instead.
    in_log: bool = False


class CodeIn(BaseModel):
    code: str = Field(max_length=40)


class NameIn(BaseModel):
    name: str = Field(max_length=500)


class SignInOut(BaseModel):
    """``signed_in`` says where to go. ``name``: there is no account, so ask
    for a name and make one. ``invite``: a new account here needs an invite.
    ``paused``: an administrator has paused new accounts.
    ``provider``: an account shows this address from the identity provider,
    and is signed in to that way. ``offer_passkey``: the first time here with a
    code, so offer one (section 3)."""

    state: Literal["signed_in", "name", "invite", "paused", "provider"]
    redirect: str | None = None
    offer_passkey: bool = False


def email_codes_only() -> None:
    if not settings.signs_in_with_email:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="This server doesn't sign people in with emailed codes.",
        )


def _refuse(code: int, detail: str, **headers: str) -> HTTPException:
    return HTTPException(status_code=code, detail=detail, headers=headers or None)


def _unavailable() -> HTTPException:
    return _refuse(
        status.HTTP_503_SERVICE_UNAVAILABLE,
        "Wayside Table can't sign anyone in right now. Try again in a few minutes.",
    )


def _set_code_cookie(response: Response, browser: str) -> None:
    response.set_cookie(
        key=codes.CODE_COOKIE,
        value=browser,
        max_age=codes.CODE_SECONDS,
        path="/auth",
        **cookie_options(),
    )


def _too_many(exc: codes.TooMany) -> HTTPException:
    # The page shows the time from Retry-After in the reader's own zone.
    said = {
        "address": "Wayside Table has sent too many codes to this address.",
        "source": "Too many codes have been asked for from your network.",
        "server": "Wayside Table has sent as many codes as it can this hour.",
    }[exc.what]
    return _refuse(
        status.HTTP_429_TOO_MANY_REQUESTS,
        f"{said} Try again in {exc.wait}.",
        **{"Retry-After": str(exc.seconds)},
    )


@router.get("/ways", response_model=WaysOut)
async def ways_to_sign_in(
    db: AsyncSession = Depends(get_db, scope="function"),
) -> WaysOut:
    about = await settings_service.get_site_about(db)
    return WaysOut(
        email=settings.signs_in_with_email,
        provider=settings.signs_in_with_provider,
        provider_name=settings.oidc_name.strip(),
        passkeys=passkeys.enabled(),
        terms_url=about.terms_url or None,
        privacy_url=about.privacy_url or None,
    )


@router.post("/code", response_model=AskOut)
@limiter.limit("10/minute")
async def ask_for_code(
    request: Request,
    response: Response,
    body: AskIn,
    qb_code: str | None = Cookie(default=None, alias=codes.CODE_COOKIE),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> AskOut:
    """Email a code. The same answer whether or not the address has an account:
    this doesn't look."""
    email_codes_only()
    address = typed_address(body.email)
    next_url = _safe_next(body.next)
    invite = _SAFE_NEXT_INVITE.match(next_url)
    in_log = await send_code(
        request,
        response,
        db,
        address,
        browser=qb_code,
        next_url=next_url,
        invite_code=body.invite_code,
        campaign_invite_code=invite.group(1) if invite else "",
    )
    return AskOut(email=address, in_log=in_log)


def typed_address(typed: str) -> str:
    address = codes.clean_address(typed)
    if address is None:
        raise _refuse(
            status.HTTP_400_BAD_REQUEST,
            "That address isn't complete. Enter one like name@example.com.",
        )
    return address


async def send_code(
    request: Request,
    response: Response,
    db: AsyncSession,
    address: str,
    *,
    browser: str | None,
    purpose: str = codes.SIGN_IN,
    **following: str,
) -> bool:
    """Email a code to *address* and give this browser the cookie that goes
    with it, or refuse. True if the code went to the log instead."""
    server_limit = await settings_service.get_sign_in_codes_an_hour(db)
    smtp = await settings_service.get_smtp_config(db)
    first_account = smtp is None and await accounts.nobody_yet(db)
    # Not held while the mail server answers.
    await db.commit()

    following["purpose"] = purpose
    try:
        if purpose == codes.CONFIRM:
            await codes.charge_to_confirm(following["user_id"])
        else:
            await codes.charge(address, get_rate_limit_key(request), server_limit)
        # One the operator made at the server (``app.cli sign_in_code``) is for
        # someone who has this address already, so not for taking a new one.
        asked = None if purpose == codes.ADDRESS else await codes.waiting(address)
        if asked is not None:
            for name, value in following.items():
                setattr(asked, name, value)
        else:
            code, asked = codes.make(address, **following)
            if first_account:
                # Nobody can have set up email yet, and only whoever runs the
                # server can read its log.
                logger.warning(
                    "Code for this server's first account: %s", codes.spaced(code)
                )
            elif smtp is None:
                raise _not_sent()
            else:
                try:
                    await asyncio.to_thread(
                        email_backend.send_sign_in_code, smtp, address, code, purpose
                    )
                except Exception:  # noqa: BLE001 - logged where it is sent
                    raise _not_sent() from None
        new_browser = await codes.keep(browser, asked)
    except codes.TooMany as exc:
        logger.info("sign_in_code_limited", extra={"limit": exc.what})
        raise _too_many(exc) from None
    except RedisError:
        logger.warning("sign_in_code_redis_failed", exc_info=True)
        raise _unavailable() from None
    _set_code_cookie(response, new_browser)
    return first_account


async def use_code(
    browser: str | None, typed: str, purpose: str = codes.SIGN_IN, user_id: str = ""
) -> codes.Asked:
    """What this browser asked for, if the code is right, or the refusal."""
    try:
        return await codes.use(browser, typed, purpose, user_id)
    except codes.CodeWrong as exc:
        tries = "1 try" if exc.left == 1 else f"{exc.left} tries"
        raise _refuse(
            status.HTTP_400_BAD_REQUEST, f"That code is wrong. You have {tries} left."
        ) from None
    except codes.CodeGone as exc:
        raise _refuse(
            status.HTTP_410_GONE,
            f"You've used all {codes.TRIES} tries. Ask for a new code."
            if exc.tried_out
            else "That code has expired. Ask for a new one.",
        ) from None
    except RedisError:
        logger.warning("sign_in_code_redis_failed", exc_info=True)
        raise _unavailable() from None


def _not_sent() -> HTTPException:
    return _refuse(
        status.HTTP_502_BAD_GATEWAY,
        "Wayside Table couldn't send the email. Try again in a few minutes. If it "
        "fails again, tell this server's administrator.",
    )


@router.post("/code/check", response_model=SignInOut)
@limiter.limit("20/minute")
async def check_code(
    request: Request,
    response: Response,
    body: CodeIn,
    qb_code: str | None = Cookie(default=None, alias=codes.CODE_COOKIE),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SignInOut:
    """Sign in with the code, or say what this address needs instead. A wrong
    code is a 400, and one that can't be used any more a 410."""
    email_codes_only()
    asked = await use_code(qb_code, body.code)

    user = await db.scalar(select(User).where(User.sign_in_email == asked.address))
    if user is not None:
        user.last_login_at = datetime.now(timezone.utc)
        await db.commit()
        return await _signed_in(
            response,
            user,
            accounts.landing(None, "", asked.next_url),
            offer=user.passkey_offered_at is None,
        )

    # Never joined because the addresses match (D421): a provider may let
    # people type any address.
    shown = await db.scalar(
        select(User.id)
        .where(
            func.lower(User.email) == asked.address,
            User.sign_in_email.is_(None),
            User.is_system.is_(False),
        )
        .limit(1)
    )
    if shown is not None:
        return SignInOut(state="provider")
    try:
        await accounts.check_admitted(db, asked.invite_code, asked.campaign_invite_code)
    except accounts.SignUpRefused as exc:
        return SignInOut(state="paused" if exc.reason == "paused" else "invite")
    try:
        _set_code_cookie(response, await codes.confirm(asked))
    except RedisError:
        raise _unavailable() from None
    return SignInOut(state="name")


@router.post("/code/account", response_model=SignInOut)
@limiter.limit("10/minute")
async def make_my_account(
    request: Request,
    response: Response,
    body: NameIn,
    qb_code: str | None = Cookie(default=None, alias=codes.CODE_COOKIE),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SignInOut:
    """Make the account for an address this browser has just confirmed."""
    email_codes_only()
    name = clean_name(body.name)
    if not name:
        raise _refuse(status.HTTP_400_BAD_REQUEST, "Enter a name.")
    if len(name) > MAX_NAME:
        raise _refuse(
            status.HTTP_400_BAD_REQUEST, f"A name can be at most {MAX_NAME} characters."
        )
    try:
        asked = await codes.confirmed(qb_code)
    except RedisError:
        raise _unavailable() from None
    if asked is None:
        raise _refuse(status.HTTP_410_GONE, "That code has expired. Ask for a new one.")
    try:
        user, redemption = await accounts.make_account(
            db,
            invite_code=asked.invite_code,
            campaign_invite_code=asked.campaign_invite_code,
            sign_in_email=asked.address,
            sign_in_email_confirmed_at=datetime.now(timezone.utc),
            display_name=name,
            email=asked.address,
        )
        redirect = accounts.landing(
            redemption, asked.campaign_invite_code, asked.next_url
        )
        await db.commit()
    except accounts.SignUpRefused as exc:
        logger.info("auth_registration_refused", extra={"reason": exc.reason})
        raise _refuse(status.HTTP_403_FORBIDDEN, str(exc)) from None
    except IntegrityError:
        # Sent twice: the other one made it.
        await db.rollback()
        raise _refuse(
            status.HTTP_409_CONFLICT,
            f"{asked.address} already has an account. Sign in with a new code.",
        ) from None
    try:
        await codes.forget(qb_code)
    except RedisError:
        pass  # It can only make this same account again, which is refused.
    return await _signed_in(response, user, redirect, is_new=True, offer=True)


async def sign_in_here(
    response: Response, user: User, *, by_provider: bool = False
) -> None:
    """Start a session in this browser for someone who has just shown who they
    are."""
    try:
        session_id, proof = await create_session(
            str(user.id), user.session_number, proved=True, by_provider=by_provider
        )
    except RedisError:
        raise _unavailable() from None
    set_session_cookie(response, session_id)
    set_proof_cookie(response, proof)


async def confirmed_here(response: Response, session_id: str | None) -> None:
    """Someone signed in has just shown who they are again, in this browser."""
    if session_id and (proof := await prove_session(session_id)):
        set_proof_cookie(response, proof)


async def _signed_in(
    response: Response,
    user: User,
    redirect: str,
    *,
    is_new: bool = False,
    offer: bool = False,
) -> SignInOut:
    await sign_in_here(response, user)
    logger.info("login_success", extra={"user_id": str(user.id), "is_new_user": is_new})
    response.delete_cookie(
        key=codes.CODE_COOKIE, path="/auth", samesite="lax", secure=cookie_secure()
    )
    return SignInOut(
        state="signed_in",
        redirect=redirect,
        offer_passkey=offer and passkeys.enabled(),
    )
