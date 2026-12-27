"""Passkeys: /auth/passkeys, /auth/passkey, /auth/confirm/passkey (#1148, part 3).

docs/design/passwordless-sign-in.md, section 3. The checking is
``app.auth.passkeys``. A passkey only ever opens an account that has it: it
makes no account, so who may sign up isn't asked here.
"""

import logging
import uuid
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
from pydantic import BaseModel, ConfigDict, Field
from redis.exceptions import RedisError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import accounts, passkeys
from app.auth.cookies import SESSION_COOKIE, cookie_options
from app.auth.dependencies import (
    get_current_user,
    hold_account,
    require_proof_to_add,
    require_recent_proof,
)
from app.database import get_db
from app.limiter import limiter
from app.models.user import User
from app.models.user_passkey import MAX_PASSKEY_NAME, UserPasskey
from app.name_text import clean_name
from app.notifications.email import build_passkey_added_email
from app.routers.auth import _safe_next
from app.routers.sign_in import SignInOut, _signed_in, _unavailable, confirmed_here
from app.services import settings_service, sign_in_address

logger = logging.getLogger(__name__)


def passkeys_only() -> None:
    if not passkeys.enabled():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="This server doesn't use passkeys.",
        )


router = APIRouter(dependencies=[Depends(passkeys_only)])

#: The browser's answer is a few kilobytes at most.
MAX_FIELD = 20_000


class _Answer(BaseModel):
    """What the browser made, as its ``toJSON()`` gives it. Its size is all
    that is checked here; the library checks what is in it."""

    model_config = ConfigDict(extra="ignore")

    clientDataJSON: str = Field(max_length=MAX_FIELD)  # noqa: N815
    attestationObject: str | None = Field(default=None, max_length=MAX_FIELD)  # noqa: N815
    authenticatorData: str | None = Field(default=None, max_length=MAX_FIELD)  # noqa: N815
    signature: str | None = Field(default=None, max_length=MAX_FIELD)
    userHandle: str | None = Field(default=None, max_length=MAX_FIELD)  # noqa: N815


class Credential(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str = Field(max_length=2000)
    rawId: str = Field(max_length=2000)  # noqa: N815
    type: str = Field(max_length=50)
    response: _Answer

    def given(self) -> dict:
        return self.model_dump(exclude_none=True)


class NewPasskeyIn(BaseModel):
    credential: Credential
    name: str = Field(max_length=500)


class UsedPasskeyIn(BaseModel):
    credential: Credential
    next: str | None = Field(default=None, max_length=2000)


class RenameIn(BaseModel):
    name: str = Field(max_length=500)


class PasskeyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    created_at: datetime
    last_used_at: datetime | None


def _name(typed: str) -> str:
    name = clean_name(typed)
    if not name:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Enter a name."
        )
    if len(name) > MAX_PASSKEY_NAME:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"A passkey's name can be at most {MAX_PASSKEY_NAME} characters.",
        )
    return name


async def _of(db: AsyncSession, user: User) -> list[UserPasskey]:
    mine = select(UserPasskey).where(UserPasskey.user_id == user.id)
    rows = await db.scalars(mine.order_by(UserPasskey.created_at, UserPasskey.id))
    return list(rows)


async def _one_of(db: AsyncSession, user: User, passkey_id: uuid.UUID) -> UserPasskey:
    key = await db.scalar(
        select(UserPasskey).where(
            UserPasskey.id == passkey_id, UserPasskey.user_id == user.id
        )
    )
    if key is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Your account doesn't have that passkey any more.",
        )
    return key


def _asked(response: Response, options: dict, browser: str) -> dict:
    response.set_cookie(
        key=passkeys.PASSKEY_COOKIE,
        value=browser,
        max_age=passkeys.CHALLENGE_SECONDS,
        path="/auth",
        **cookie_options(),
    )
    return options


def _refused(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)


# ── The account's own passkeys ────────────────────────────────────────────────


@router.get("/passkeys", response_model=list[PasskeyOut])
async def my_passkeys(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[UserPasskey]:
    return await _of(db, current_user)


def _check_room(has: int) -> None:
    if has >= passkeys.MAX_PASSKEYS:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"An account can have at most {passkeys.MAX_PASSKEYS} passkeys. "
            "Remove one first.",
        )


@router.post("/passkeys/options")
@limiter.limit("20/minute")
async def start_adding(
    request: Request,
    response: Response,
    qb_passkey: str | None = Cookie(default=None, alias=passkeys.PASSKEY_COOKIE),
    current_user: User = Depends(require_proof_to_add),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """What the browser needs to make a passkey."""
    has = await _of(db, current_user)
    _check_room(len(has))
    try:
        options, browser = await passkeys.options_to_add(qb_passkey, current_user, has)
    except RedisError:
        raise _unavailable() from None
    return _asked(response, options, browser)


@router.post(
    "/passkeys", response_model=PasskeyOut, status_code=status.HTTP_201_CREATED
)
@limiter.limit("20/minute")
async def add_passkey(
    request: Request,
    body: NewPasskeyIn,
    tell: BackgroundTasks,
    qb_passkey: str | None = Cookie(default=None, alias=passkeys.PASSKEY_COOKIE),
    # Its challenge was given out after a recent proof.
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> UserPasskey:
    """Keep the passkey the browser made, and email the account's addresses."""
    name = _name(body.name)
    try:
        key = await passkeys.check_new(
            current_user, qb_passkey, body.credential.given()
        )
    except RedisError:
        raise _unavailable() from None
    except passkeys.PasskeyRefused:
        raise _refused("Wayside Table couldn't add the passkey. Try again.") from None
    # Two at once take turns, so neither goes over the limit.
    await hold_account(db, current_user)
    _check_room(
        await db.scalar(
            select(func.count())
            .select_from(UserPasskey)
            .where(UserPasskey.user_id == current_user.id)
        )
    )
    key.name = name
    key.created_at = datetime.now(timezone.utc)
    db.add(key)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="That passkey is already in use.",
        ) from None
    current_user.passkey_offered_at = current_user.passkey_offered_at or key.created_at
    smtp = await settings_service.get_smtp_config(db)
    # Both, because somebody else can have added one of them.
    told = {to.lower() for to in (current_user.sign_in_email, current_user.email) if to}
    notices = [(to, build_passkey_added_email(name)) for to in sorted(told)]
    await db.commit()
    await db.refresh(key)
    logger.info("passkey_added", extra={"user_id": str(current_user.id)})
    sign_in_address.send(tell, smtp, notices)
    return key


@router.post("/passkeys/offered", status_code=status.HTTP_204_NO_CONTENT)
async def was_offered(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """The person has seen the offer after signing in. It is made once."""
    if current_user.passkey_offered_at is None:
        current_user.passkey_offered_at = datetime.now(timezone.utc)
        await db.commit()


@router.patch("/passkeys/{passkey_id}", response_model=PasskeyOut)
async def rename_passkey(
    passkey_id: uuid.UUID,
    body: RenameIn,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> UserPasskey:
    key = await _one_of(db, current_user, passkey_id)
    key.name = _name(body.name)
    await db.commit()
    await db.refresh(key)
    return key


@router.delete("/passkeys/{passkey_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_passkey(
    passkey_id: uuid.UUID,
    current_user: User = Depends(require_recent_proof),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """It stops signing in at once. Every account has another way in: an address
    or a provider."""
    await db.delete(await _one_of(db, current_user, passkey_id))
    await db.commit()
    logger.info("passkey_removed", extra={"user_id": str(current_user.id)})


# ── Using one ─────────────────────────────────────────────────────────────────


async def _use(
    db: AsyncSession,
    browser: str | None,
    credential: Credential,
    purpose: str,
    user_id: str = "",
) -> User:
    """Whose passkey it is, once its signature is right, or PasskeyRefused. The
    caller commits."""
    given = credential.given()
    challenge = await passkeys.take_challenge(browser, given, purpose, user_id)
    key = await db.scalar(
        select(UserPasskey)
        .where(UserPasskey.credential_id == passkeys.credential_id(given))
        # Two uses at once take turns, so the count can't go back.
        .with_for_update()
    )
    if key is None:
        raise passkeys.PasskeyRefused("not one of ours")
    if user_id and str(key.user_id) != user_id:
        raise passkeys.PasskeyRefused("someone else's")
    key.sign_count = passkeys.check_used(key, challenge, given)
    key.last_used_at = datetime.now(timezone.utc)
    return await db.get_one(User, key.user_id)


@router.post("/passkey/options")
@limiter.limit("30/minute")
async def start_signing_in(
    request: Request,
    response: Response,
    qb_passkey: str | None = Cookie(default=None, alias=passkeys.PASSKEY_COOKIE),
) -> dict:
    """What the browser needs to use a passkey. The same for everyone."""
    try:
        options, browser = await passkeys.options_to_use(qb_passkey, passkeys.SIGN_IN)
    except RedisError:
        raise _unavailable() from None
    return _asked(response, options, browser)


@router.post("/passkey/check", response_model=SignInOut)
@limiter.limit("20/minute")
async def sign_in_with_passkey(
    request: Request,
    response: Response,
    body: UsedPasskeyIn,
    qb_passkey: str | None = Cookie(default=None, alias=passkeys.PASSKEY_COOKIE),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SignInOut:
    try:
        user = await _use(db, qb_passkey, body.credential, passkeys.SIGN_IN)
    except RedisError:
        raise _unavailable() from None
    except passkeys.PasskeyRefused:
        raise _refused(
            "The passkey didn't sign you in. Try again, or use a code."
        ) from None
    user.last_login_at = datetime.now(timezone.utc)
    await db.commit()
    return await _signed_in(
        response, user, accounts.landing(None, "", _safe_next(body.next))
    )


@router.post("/confirm/passkey/options")
@limiter.limit("30/minute")
async def start_confirming(
    request: Request,
    response: Response,
    qb_passkey: str | None = Cookie(default=None, alias=passkeys.PASSKEY_COOKIE),
    current_user: User = Depends(get_current_user),
) -> dict:
    try:
        options, browser = await passkeys.options_to_use(
            qb_passkey, passkeys.CONFIRM, str(current_user.id)
        )
    except RedisError:
        raise _unavailable() from None
    return _asked(response, options, browser)


@router.post("/confirm/passkey", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("20/minute")
async def confirm_with_passkey(
    request: Request,
    response: Response,
    body: UsedPasskeyIn,
    qb_passkey: str | None = Cookie(default=None, alias=passkeys.PASSKEY_COOKIE),
    qb_session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    try:
        await _use(
            db, qb_passkey, body.credential, passkeys.CONFIRM, str(current_user.id)
        )
        await db.commit()
        await confirmed_here(response, qb_session)
    except RedisError:
        raise _unavailable() from None
    except passkeys.PasskeyRefused:
        raise _refused("That passkey didn't work. Try again.") from None
