"""FastAPI dependency injectors for authentication and authorisation."""

import logging
import secrets
import time
import uuid

from fastapi import Cookie, Depends, Header, HTTPException, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import HTTPConnection

from app.auth import passkeys
from app.auth.cookies import PROOF_COOKIE, PROOF_SECONDS, SESSION_COOKIE
from app.auth.session import get_session, proof_of
from app.config import settings
from app.database import get_db
from app.logging_config import user_id_ctx
from app.middleware.session_cookie import keep_signed_in
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.session import Session
from app.models.user import User
from app.models.user_passkey import UserPasskey
from app.services import campaign_access, session_service

logger = logging.getLogger(__name__)


async def get_screen(
    token: str | None = Header(default=None, alias="X-Screen-Token"),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """The shared screen (#1552) the ``X-Screen-Token`` header names, or 401.

    No user is involved: the token's sha256 is looked up among unrevoked
    screens. The token is never logged."""
    from app.services import table_screen_service

    screen = await table_screen_service.screen_for_token(db, token) if token else None
    if screen is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="This screen is not paired any more.",
        )
    return screen


# ── Authentication ────────────────────────────────────────────────────────────


async def session_user(db: AsyncSession, cookie_token: str | None) -> User | None:
    """The person a session cookie signs in, or None: no session, no such
    account any more, or a session ended by "Sign out everywhere"."""
    session = await get_session(cookie_token) if cookie_token else None
    if session is None:
        return None
    user = await db.get(User, uuid.UUID(session.user_id))
    if user is None or user.session_number != session.number:
        return None
    return user


async def get_current_user(
    connection: HTTPConnection,
    cookie_token: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> User:
    """Return the authenticated User, or raise 401.

    Reads the opaque session cookie → Redis → database.
    """
    if not cookie_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sign in to Wayside Table to continue.",
        )

    user = await session_user(db, cookie_token)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Your sign-in has expired. Sign in again.",
        )
    keep_signed_in(connection, cookie_token)
    # Inject user_id into log context so all downstream log records include it.
    user_id_ctx.set(str(user.id))
    return user


# ── Asking again (#1148) ──────────────────────────────────────────────────────


async def hold_account(db: AsyncSession, user: User) -> None:
    """Hold *user*'s row until the caller commits, or 401 if they were signed
    out everywhere since this request began. A change that gives a new way into
    the account calls it, so one sent just before can't outlive that."""
    number = user.session_number
    await db.refresh(user, with_for_update=True)
    if user.session_number != number:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Your sign-in has expired. Sign in again.",
        )


class ProofNeeded(Exception):
    """This needs proof from the last 10 minutes, and there isn't any. ``ways``
    is how the person can give it."""

    def __init__(self, ways: list[str]) -> None:
        super().__init__("Confirm it's you first.")
        self.ways = ways


async def proof_needed_handler(_request: Request, exc: ProofNeeded) -> JSONResponse:
    # ``confirm`` is what the app looks for: it asks for a code, then sends the
    # same request again. Or it sends them to the identity provider.
    return JSONResponse(
        status_code=status.HTTP_403_FORBIDDEN,
        content={
            "detail": str(exc),
            "confirm": True,
            "ways": exc.ways,
            "provider_name": settings.oidc_name.strip(),
        },
    )


async def require_recent_proof(
    cookie_token: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    proof: str | None = Cookie(default=None, alias=PROOF_COOKIE),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> User:
    """Refuse unless this browser's person used a code or a passkey here, or
    signed in again with the identity provider, in the last 10 minutes. A copy
    of the session in another browser doesn't count (``PROOF_COOKIE``).

    Someone who can't be sent one isn't asked: they have only an identity
    provider, or this server doesn't email codes. What gives them their first
    way in of their own asks all the same (:func:`require_proof_to_add`).
    """
    await _ask_again(db, current_user, cookie_token, proof)
    return current_user


async def require_proof_to_add(
    cookie_token: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    proof: str | None = Cookie(default=None, alias=PROOF_COOKIE),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> User:
    """As :func:`require_recent_proof`, for adding a way to sign in. Someone with
    only an identity provider signs in there again first (D422): otherwise
    whoever has their open session could add an address and keep getting in."""
    await _ask_again(db, current_user, cookie_token, proof, provider_alone=True)
    return current_user


async def _ask_again(
    db: AsyncSession,
    current_user: User,
    cookie_token: str | None,
    proof: str | None,
    *,
    provider_alone: bool = False,
) -> None:
    ways = []
    if passkeys.enabled() and await db.scalar(
        select(UserPasskey.id).where(UserPasskey.user_id == current_user.id).limit(1)
    ):
        ways.append("passkey")
    if settings.signs_in_with_email and current_user.sign_in_email:
        ways.append("code")
    # The provider counts too: whoever took the session of an account from
    # the provider can have added an address of their own, and a code to
    # that one mustn't be the owner's only way to put it right.
    if settings.signs_in_with_provider and current_user.oidc_sub:
        if ways or provider_alone:
            ways.append("provider")
    if not ways:
        return
    session = await get_session(cookie_token) if cookie_token else None
    if (
        session is None
        or session.proved_at is None
        or time.time() - session.proved_at > PROOF_SECONDS
        or not secrets.compare_digest(
            (proof or "").encode(), proof_of(cookie_token, session).encode()
        )
    ):
        raise ProofNeeded(ways)


# ── Authorisation ─────────────────────────────────────────────────────────────


async def _reject_if_trashed(db: AsyncSession, campaign_id: uuid.UUID) -> None:
    """404 if the campaign is in the trash (#405).

    Whoever calls this also calls ``campaign_access.check_id`` (#1143), once it
    knows the person belongs to the campaign: why it is read-only is for members.

    This is the whole soft-delete gate for the authenticated HTTP surface, and
    it lives here rather than being repeated as a `deleted_at IS NULL` filter
    at each read — the approach the wiki trash uses (#408) — because campaigns
    are shaped differently. A wiki entry is only ever reached by selecting one;
    a campaign has 17 child tables whose rows are routinely selected without
    the query ever mentioning `Campaign`, so "filter every read" would mean
    auditing every session, note, ledger and lore query in the codebase and
    would silently fail to cover the next one anyone writes.

    Every campaign-scoped and session-scoped route already funnels through the
    four dependencies below, so gating here covers all of them at once — and a
    new route added tomorrow is covered by construction, because it cannot
    authorise itself without passing through here.

    A route that resolves its campaign from something else (a series, say) has
    to call this itself.

    What this does *not* cover, and what therefore filters explicitly instead,
    is every door that does not open with a session cookie: the public analytics
    link, the bot's routes (`_resolve_guild_campaign` and `_live_session` in
    `routers/bot.py`), the invite join (`invite_service.redeem_invite`, #643),
    the calendar feed, the answer link in an email, and the scheduled tasks
    (which go through `campaign_service.get_live_campaign`).

    404 rather than 403: to everything outside the trash view, a deleted
    campaign does not exist. A missing campaign is left alone — that path
    already 403s below and changing it here would alter behaviour unrelated to
    deletion.
    """
    deleted_at = await db.scalar(
        select(Campaign.deleted_at).where(Campaign.id == campaign_id)
    )
    if deleted_at is not None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that campaign. Check the link and try again.",
        )


async def require_campaign_member(
    campaign_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> User:
    """Require the current user to be a member (any role) of the campaign."""
    await _reject_if_trashed(db, campaign_id)
    result = await db.execute(
        select(CampaignMember).where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.user_id == current_user.id,
        )
    )
    if result.scalar_one_or_none() is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You aren't a member of this campaign. Ask its GM for an invite link.",
        )
    await campaign_access.check_id(db, campaign_id)
    return current_user


async def require_gm(
    campaign_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> User:
    """Require the current user to be the GM of the campaign."""
    await _reject_if_trashed(db, campaign_id)
    result = await db.execute(
        select(CampaignMember).where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.user_id == current_user.id,
            CampaignMember.role == MemberRole.gm,
        )
    )
    if result.scalar_one_or_none() is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only a GM of this campaign can do this.",
        )
    await campaign_access.check_id(db, campaign_id)
    return current_user


def is_campaign_owner(campaign: Campaign | None, user: User) -> bool:
    """Whether *user* owns *campaign* (#644). The one comparison every owner gate uses."""
    return campaign is not None and campaign.owner_id == user.id


async def require_owner(
    campaign_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> User:
    """Require the current user to own the campaign (#644).

    Deliberately **not** "GM or owner", and deliberately not implied by
    `require_gm`: the owner may be a player, and a GM who is not the owner must
    be refused. Guards what the campaign's accountable account decides — roles,
    archive, trash, transferring ownership — and nothing that reads content, so
    an owner who is a player still gets 403 from every `require_gm` route.

    No separate membership query: the owner is always a member, because
    ownership can only be offered to, accepted by, or reassigned to a member,
    and the owner can neither leave nor be removed.
    """
    await _reject_if_trashed(db, campaign_id)
    campaign = await db.get(Campaign, campaign_id)
    if not is_campaign_owner(campaign, current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the campaign's owner can do this.",
        )
    await campaign_access.check_id(db, campaign_id)
    return current_user


async def require_owner_or_admin(
    campaign_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> User:
    """`require_owner`, but an instance admin also passes (#644).

    Only for un-archive. It was admin-only before #644, as the way back for a
    GM who archived by mistake (#382); the owner gains it and admins keep it,
    for a campaign whose owner has disappeared.
    """
    await _reject_if_trashed(db, campaign_id)
    campaign = await db.get(Campaign, campaign_id)
    if not (current_user.is_admin or is_campaign_owner(campaign, current_user)):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the campaign's owner or an instance admin can do this.",
        )
    await campaign_access.check_id(db, campaign_id)
    return current_user


async def require_gm_or_owner(
    campaign_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Campaign:
    """Require the campaign's GM or its owner, whatever role the owner has:
    turning AI features on or off (#1857). Returns the campaign."""
    from app.services import invite_service

    await _reject_if_trashed(db, campaign_id)
    campaign = await db.get(Campaign, campaign_id)
    if campaign is None or not await invite_service.can_manage_membership(
        db, campaign, current_user
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only this campaign's GM or owner can change this.",
        )
    await campaign_access.check_id(db, campaign_id)
    return campaign


async def require_membership_manager(
    campaign_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Campaign:
    """Require someone who may decide who joins the campaign (#643).

    Invites, the approval toggle, join requests and adding a member by name use
    this rather than `require_gm`, because the rule is "GM or owner" (#644):
    `invite_service.can_manage_membership` is the one place that rule lives.

    Returns the campaign, which every caller needs next.
    """
    from app.services import invite_service

    await _reject_if_trashed(db, campaign_id)
    campaign = await db.get(Campaign, campaign_id)
    if campaign is None or not await invite_service.can_manage_membership(
        db, campaign, current_user
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only this campaign's GM or owner can manage who joins.",
        )
    await campaign_access.check_id(db, campaign_id)
    return campaign


# ── Site admin ─────────────────────────────────────────────────────────────────


async def require_admin(
    current_user: User = Depends(get_current_user),
) -> User:
    """Require the current user to be a site admin."""
    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only an admin can do this.",
        )
    return current_user


# ── Session-scoped authorisation ───────────────────────────────────────────────
# These resolve the campaign from the session, so callers only need session_id.


async def get_session_for_member(
    session_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Session:
    """Return the Session if the current user is a member of its campaign."""
    session = await session_service.get_session(db, session_id)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that session. Check the link and try again.",
        )
    await _reject_if_trashed(db, session.campaign_id)
    member = await db.scalar(
        select(CampaignMember).where(
            CampaignMember.campaign_id == session.campaign_id,
            CampaignMember.user_id == current_user.id,
        )
    )
    if not member:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You aren't a member of this campaign. Ask its GM for an invite link.",
        )
    await campaign_access.check_id(db, session.campaign_id)
    return session


async def require_bot_auth(
    x_bot_key: str = Header(..., alias="X-Bot-Key"),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """Verify the X-Bot-Key header against the stored bot API key."""
    from app.services.settings_service import get_bot_api_key

    stored = await get_bot_api_key(db)
    # As bytes: compare_digest raises on text outside ASCII (#1620).
    if not stored or not secrets.compare_digest(
        x_bot_key.encode("utf-8"), stored.encode("utf-8")
    ):
        logger.warning("bot_auth_failed", extra={"reason": "invalid_key"})
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="The bot's API key doesn't match. Set the same BOT_API_KEY for the bot and the backend.",
        )


async def get_session_for_gm(
    session_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Session:
    """Return the Session if the current user is the GM of its campaign."""
    session = await session_service.get_session(db, session_id)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that session. Check the link and try again.",
        )
    await _reject_if_trashed(db, session.campaign_id)
    member = await db.scalar(
        select(CampaignMember).where(
            CampaignMember.campaign_id == session.campaign_id,
            CampaignMember.user_id == current_user.id,
            CampaignMember.role == MemberRole.gm,
        )
    )
    if not member:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only a GM of this campaign can do this.",
        )
    await campaign_access.check_id(db, session.campaign_id)
    return session
