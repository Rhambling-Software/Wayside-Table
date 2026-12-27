"""Profile → Signing in: /auth/address, /auth/confirm (#1148, part 2).

docs/design/passwordless-sign-in.md, sections 4 to 6. What needs a code from
the last 10 minutes says so with ``require_recent_proof``; ``/auth/confirm`` is
how the app gives it one.
"""

import logging
from datetime import datetime, timezone

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Cookie,
    Depends,
    HTTPException,
    Request,
    Response,
    status,
)
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import codes
from app.auth.cookies import SESSION_COOKIE, cookie_secure
from app.auth.dependencies import (
    get_current_user,
    hold_account,
    require_recent_proof,
)
from app.auth.session import get_session
from app.config import settings
from app.database import get_db
from app.limiter import limiter
from app.models.user import User
from app.routers.sign_in import (
    AskOut,
    CodeIn,
    confirmed_here,
    email_codes_only,
    send_code,
    sign_in_here,
    typed_address,
    use_code,
)
from app.services import settings_service, sign_in_address

logger = logging.getLogger(__name__)
router = APIRouter()

MSG_OLD_LINK = (
    "This link doesn't work any more. If you can't sign in, ask your server's "
    "administrator to set your address."
)


class HowISignIn(BaseModel):
    """The ways into the caller's own account."""

    email: str | None
    confirmed_at: datetime | None
    provider: bool
    provider_used_at: datetime | None
    # This session confirmed with the provider, so changing the address takes
    # the account back (``sign_in_address.set_by_owner``).
    by_provider: bool = False
    # Otherwise, whether the address could be restored after a change made now.
    restorable: bool = False


class NewAddressIn(BaseModel):
    email: str = Field(max_length=500)


class RestoreIn(BaseModel):
    token: str = Field(max_length=2000)


class RestoreOut(BaseModel):
    email: str


class SignedOutOut(BaseModel):
    redirect: str


def _mine(user: User) -> HowISignIn:
    return HowISignIn(
        email=user.sign_in_email,
        confirmed_at=user.sign_in_email_confirmed_at,
        provider=user.oidc_sub is not None,
        provider_used_at=user.provider_used_at,
        restorable=sign_in_address.can_be_restored(user, datetime.now(timezone.utc)),
    )


@router.get("/address", response_model=HowISignIn)
async def how_i_sign_in(
    qb_session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    current_user: User = Depends(get_current_user),
) -> HowISignIn:
    session = await get_session(qb_session) if qb_session else None
    mine = _mine(current_user)
    mine.by_provider = session is not None and session.by_provider
    return mine


# ── Confirming that it's you ──────────────────────────────────────────────────


@router.post("/confirm/code", response_model=AskOut)
@limiter.limit("10/minute")
async def ask_to_confirm(
    request: Request,
    response: Response,
    qb_code: str | None = Cookie(default=None, alias=codes.CODE_COOKIE),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> AskOut:
    """Email a code to the caller's own address."""
    email_codes_only()
    address = current_user.sign_in_email
    if not address:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Your account has no address to send a code to.",
        )
    await send_code(
        request,
        response,
        db,
        address,
        browser=qb_code,
        purpose=codes.CONFIRM,
        user_id=str(current_user.id),
    )
    return AskOut(email=address)


@router.post("/confirm", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("20/minute")
async def confirm_its_me(
    request: Request,
    response: Response,
    body: CodeIn,
    qb_code: str | None = Cookie(default=None, alias=codes.CODE_COOKIE),
    qb_session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    current_user: User = Depends(get_current_user),
) -> None:
    email_codes_only()
    asked = await use_code(qb_code, body.code, codes.CONFIRM, str(current_user.id))
    # The address can have changed since the code was asked for.
    if asked.address != current_user.sign_in_email:
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="That code has expired. Ask for a new one.",
        )
    await confirmed_here(response, qb_session)


# ── The address ───────────────────────────────────────────────────────────────


@router.post("/address/code", response_model=AskOut)
@limiter.limit("10/minute")
async def ask_for_new_address(
    request: Request,
    response: Response,
    body: NewAddressIn,
    qb_code: str | None = Cookie(default=None, alias=codes.CODE_COOKIE),
    current_user: User = Depends(require_recent_proof),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> AskOut:
    """Email a code to the address the caller wants to sign in with."""
    email_codes_only()
    address = typed_address(body.email)
    if address == current_user.sign_in_email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You sign in with that address already.",
        )
    await send_code(
        request,
        response,
        db,
        address,
        browser=qb_code,
        purpose=codes.ADDRESS,
        user_id=str(current_user.id),
    )
    return AskOut(email=address)


@router.post("/address", response_model=HowISignIn)
@limiter.limit("20/minute")
async def use_new_address(
    request: Request,
    response: Response,
    body: CodeIn,
    tell: BackgroundTasks,
    qb_code: str | None = Cookie(default=None, alias=codes.CODE_COOKIE),
    qb_session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> HowISignIn:
    """Sign in with it from now on. The old address is told, with a way back
    unless this person confirmed who they are with the identity provider."""
    email_codes_only()
    asked = await use_code(qb_code, body.code, codes.ADDRESS, str(current_user.id))
    session = await get_session(qb_session) if qb_session else None
    smtp = await settings_service.get_smtp_config(db)
    await hold_account(db, current_user)
    number = current_user.session_number
    try:
        notices = await sign_in_address.set_by_owner(
            db,
            current_user,
            asked.address,
            by_provider=session is not None and session.by_provider,
        )
    except sign_in_address.AddressTaken as exc:
        # Said only to someone who has just shown that the address is theirs.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    await db.commit()
    await db.refresh(current_user)
    logger.info("sign_in_address_changed", extra={"user_id": str(current_user.id)})
    if current_user.session_number != number:
        # Every device was signed out. This is the one that took it back.
        await sign_in_here(response, current_user, by_provider=True)
    sign_in_address.send(tell, smtp, notices)
    return _mine(current_user)


@router.post("/address/restore", response_model=RestoreOut)
@limiter.limit("10/minute")
async def restore_address(
    request: Request,
    body: RestoreIn,
    tell: BackgroundTasks,
    look: bool = False,
    db: AsyncSession = Depends(get_db, scope="function"),
) -> RestoreOut:
    """The link in the email to an old address. ``look`` only says which
    address it puts back. Needs no session: the person may be locked out."""
    try:
        user, address, made = await sign_in_address.read_restore_link(
            db, body.token, to_use=not look
        )
        if look:
            return RestoreOut(email=address)
        smtp = await settings_service.get_smtp_config(db)
        notices = await sign_in_address.restore(db, user, address, made)
    except sign_in_address.RestoreLinkOld:
        raise HTTPException(
            status_code=status.HTTP_410_GONE, detail=MSG_OLD_LINK
        ) from None
    except sign_in_address.AddressTaken as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    await db.commit()
    logger.info("sign_in_address_restored", extra={"user_id": str(user.id)})
    sign_in_address.send(tell, smtp, notices)
    return RestoreOut(email=address)


# ── Every device ──────────────────────────────────────────────────────────────


@router.post("/sign-out-everywhere", response_model=SignedOutOut)
@limiter.limit("10/minute")
async def sign_out_everywhere(
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SignedOutOut:
    """End every session of the caller's account, this one too."""
    current_user.session_number += 1
    await db.commit()
    logger.info("signed_out_everywhere", extra={"user_id": str(current_user.id)})
    response.delete_cookie(key=SESSION_COOKIE, samesite="lax", secure=cookie_secure())
    return SignedOutOut(redirect=f"{settings.app_url}/login")
