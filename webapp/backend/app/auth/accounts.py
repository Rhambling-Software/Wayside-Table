"""Making an account: who may, and what the first one gets (#643, #1148).

Shared by both ways of signing in: ``routers/auth.py`` (an identity provider)
and ``routers/sign_in.py`` (an emailed code).
"""

from __future__ import annotations

import hmac
import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.addons import policy
from app.config import settings
from app.models.user import User
from app.services import invite_service, settings_service

REGISTRATION_CLOSED = (
    "Signing up to this Wayside Table needs an invite. Ask your GM for an "
    "invite link, open it, and sign in from there."
)
#: An administrator has paused new accounts (#1152).
SIGN_UPS_PAUSED = (
    "This Wayside Table isn't taking new accounts right now. If a GM sent you "
    "an invite link, open it and sign in from there. If not, try again later."
)
#: One sentence for revoked, expired, used up and archived, as everywhere else
#: invites are refused (#643).
DEAD_INVITE = (
    "That invite link is no longer valid, so it can't be used to sign up. "
    "Ask your GM for a new one."
)


class SignUpRefused(Exception):
    """Nobody may make this account. The message is for the person."""

    def __init__(self, message: str, reason: str) -> None:
        super().__init__(message)
        self.reason = reason


async def nobody_yet(db: AsyncSession) -> bool:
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
    if not await nobody_yet(db):
        return False
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended('qb:first-user', 0))")
    )
    return await nobody_yet(db)


def passes_instance_gate(invite_code: str) -> bool:
    """Whether the instance-wide registration gate admits a new user by itself.

    Open when ``INVITE_CODE`` is unset; otherwise only for the matching code.
    Compared as bytes: ``hmac.compare_digest`` raises ``TypeError`` for a ``str``
    with non-ASCII characters.
    """
    if not settings.invite_code:
        return True
    return hmac.compare_digest(
        (invite_code or "").encode("utf-8"), settings.invite_code.encode("utf-8")
    )


async def check_admitted(
    db: AsyncSession, invite_code: str, campaign_invite_code: str
) -> bool:
    """Refuse a sign-up that nothing lets in. True if the server itself does,
    False if it is up to the campaign invite.

    While sign-ups are paused, only a campaign's invite lets anyone in, or the
    ``INVITE_CODE`` an administrator gave them.
    """
    paused = await settings_service.sign_ups_are_paused(db)
    if passes_instance_gate(invite_code) and (settings.invite_code or not paused):
        return True
    if not campaign_invite_code:
        if paused:
            raise SignUpRefused(SIGN_UPS_PAUSED, "paused")
        raise SignUpRefused(REGISTRATION_CLOSED, "no_invite")
    return False


async def make_account(
    db: AsyncSession, *, invite_code: str, campaign_invite_code: str, **fields
) -> tuple[User, "invite_service.Redemption | None"]:
    """A new user with *fields*, not committed. The first on a server is its
    administrator and owner (D68).

    The user and the invite's use are one savepoint, so an invite that is
    refused — revoked since the sign-in began, or its last use taken by someone
    else — leaves no account behind.
    """
    admitted_by_instance = await check_admitted(db, invite_code, campaign_invite_code)
    is_first = await _is_first_user(db)
    redemption = None
    try:
        await policy.require(policy.Question("account.create"))
        async with db.begin_nested():
            user = User(
                id=uuid.uuid4(),
                is_admin=is_first,
                is_server_owner=is_first,
                last_login_at=datetime.now(timezone.utc),
                **fields,
            )
            db.add(user)
            await db.flush()
            if not admitted_by_instance:
                redemption = await invite_service.redeem_invite(
                    db, campaign_invite_code, user
                )
    except invite_service.InviteRefused:
        raise SignUpRefused(DEAD_INVITE, "dead_invite") from None
    except (policy.AddonRefused, policy.AddonUnavailable) as exc:
        raise SignUpRefused(str(exc), "addon") from None
    return user, redemption


def landing(redemption, campaign_invite_code: str, next_url: str) -> str:
    """Where a person goes once signed in.

    Somebody a campaign invite let in has already used it, so they go straight
    to the campaign or, when it needs approval, back to the invite page to be
    told they are waiting. ``/join/<code>`` by itself would say "this invite
    link is no longer valid" whenever theirs was its last use.
    """
    if redemption is not None and redemption.outcome == "joined":
        return f"{settings.app_url}/campaigns/{redemption.campaign.id}"
    if redemption is not None:
        return f"{settings.app_url}/join/{campaign_invite_code}?requested=1"
    return next_url or f"{settings.app_url}/dashboard"
