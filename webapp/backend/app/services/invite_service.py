"""Campaign invites, redemption and join approval (#643).

**One way in.** ``redeem_invite`` is the only function that turns an invite code
into membership. The dashboard Join box (``POST /api/campaigns/join``), the
``/join/<code>`` landing page (which posts to the same endpoint) and signing up
through an invite link (``routers/auth.py`` callback) all call it. Before #643
there were two separate lookups of ``campaigns.invite_code``, and the rules a
link had to pass lived in whichever copy you happened to read.

**Refusals don't leak.** Unknown, revoked, expired and used-up invites, and
invites into a trashed or archived campaign, all raise the same
``InviteRefused`` with the same message. Telling a stranger "this invite
expired" confirms it once existed; telling them "this campaign is archived"
names a campaign they may not be entitled to know about.

**"GM or owner."** Managing who joins — issuing and revoking invites, the
approval toggle, approving and declining requests — is decided by
``can_manage_membership`` and nothing else; campaign ownership (#644) filled in
the owner half there.
"""

from __future__ import annotations

import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Literal

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.addons import policy
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.campaign_invite import (
    CampaignInvite,
    CampaignJoinRequest,
    InviteRedemption,
)
from app.models.user import User
from app.services import member_lock

#: The one answer for every invite that does not open anything. Shared by the
#: preview, the Join box and the sign-up gate so none of them can drift into
#: saying *why*.
DEAD_INVITE_MESSAGE = "This invite link is no longer valid. Ask your GM for a new one."


class InviteRefused(ValueError):
    """The invite cannot be redeemed. Always carries ``DEAD_INVITE_MESSAGE``."""

    def __init__(self) -> None:
        super().__init__(DEAD_INVITE_MESSAGE)


RedemptionOutcome = Literal["joined", "requested", "already_member"]


@dataclass
class Redemption:
    """What ``redeem_invite`` did."""

    outcome: RedemptionOutcome
    campaign: Campaign


def generate_code() -> str:
    """A fresh invite code — the shape ``routers/auth._SAFE_NEXT_INVITE`` accepts."""
    return secrets.token_urlsafe(8)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _role_of(invite: CampaignInvite | None) -> MemberRole:
    """The role an invite's holder joins with: a player, except on the
    invitation "Start a new campaign from this one" made for one of the old
    campaign's GMs (#125, Q190), who keeps the role. Only that code sets
    ``invited_role``; the invites page makes players."""
    if invite is not None and invite.invited_role == MemberRole.gm.value:
        return MemberRole.gm
    return MemberRole.player


def invite_is_live(invite: CampaignInvite, now: datetime | None = None) -> bool:
    """Whether the invite itself can still be used — revoked, expired, used up.

    The campaign's own state (trashed, archived) is checked separately in
    ``_campaign_accepts_joins``; this answers only for the link, which is what
    the GM's invite list displays.
    """
    now = now or _utcnow()
    if invite.revoked_at is not None:
        return False
    if invite.expires_at is not None and invite.expires_at <= now:
        return False
    if invite.max_uses is not None and invite.use_count >= invite.max_uses:
        return False
    return True


def _campaign_accepts_joins(campaign: Campaign | None) -> bool:
    """A trashed (#405) or archived campaign takes nobody new."""
    return (
        campaign is not None
        and campaign.deleted_at is None
        and not campaign.is_archived
    )


async def find_redeemable_invite(
    db: AsyncSession, code: str
) -> tuple[CampaignInvite, Campaign] | None:
    """Resolve *code* to its invite and campaign, or None if it opens nothing.

    Read-only and unlocked, for the unauthenticated preview. Anything that acts
    on the answer must go through ``redeem_invite``, which re-checks under a
    row lock — the answer here can be stale by the time a click arrives.
    """
    if not code:
        return None
    invite = await db.scalar(select(CampaignInvite).where(CampaignInvite.code == code))
    if invite is None or not invite_is_live(invite):
        return None
    campaign = await db.get(Campaign, invite.campaign_id)
    if not _campaign_accepts_joins(campaign):
        return None
    return invite, campaign


async def redeem_invite(db: AsyncSession, code: str, user: User) -> Redemption:
    """Use an invite code to join its campaign, or to ask to.

    1. Lock the invite row (``SELECT … FOR UPDATE``), so two people redeeming
       the last use of an invite cannot both read ``use_count`` before either
       writes it. The lock is held until the caller commits.
    2. Refuse if it is unknown, revoked, expired or used up.
    3. Refuse if its campaign is trashed or archived.
    4. If *user* is already a member — or already waiting for approval — do
       nothing and consume no use: re-clicking a link you already used must not
       burn a place someone else was sent it for.
    5. Otherwise count the use, record the redemption, and either add *user* as
       in the invite's role or queue a join request, per
       ``join_requires_approval``.

    Never commits. The dashboard join commits straight after; the sign-up
    callback creates the user in the same transaction, so a refusal here leaves
    no account behind. Never makes anyone a GM (#643 comment on #644) except through an
    invitation the clone made for one of the old campaign's GMs
    (``invited_role``, #125): the invites page only ever adds players.

    Raises ``InviteRefused`` for every refusal, with one message.
    """
    invite = await db.scalar(
        select(CampaignInvite)
        .where(CampaignInvite.code == code)
        .with_for_update()
        # The ORM may already hold this row from an earlier read in the same
        # session; without populate_existing that stale copy would be returned
        # and the lock would guard a use_count nobody re-read.
        .execution_options(populate_existing=True)
    )
    if invite is None or not invite_is_live(invite):
        raise InviteRefused()

    campaign = await db.get(Campaign, invite.campaign_id)
    if not _campaign_accepts_joins(campaign):
        raise InviteRefused()

    # The invite's own lock doesn't hold off a second, different invite.
    await member_lock.lock(db, campaign.id, user.id)
    is_member = await db.scalar(
        select(CampaignMember.user_id).where(
            CampaignMember.campaign_id == campaign.id,
            CampaignMember.user_id == user.id,
        )
    )
    if is_member is not None:
        return Redemption(outcome="already_member", campaign=campaign)

    pending = await db.scalar(
        select(CampaignJoinRequest.id).where(
            CampaignJoinRequest.campaign_id == campaign.id,
            CampaignJoinRequest.user_id == user.id,
        )
    )
    if pending is not None:
        return Redemption(outcome="requested", campaign=campaign)

    await policy.require(
        policy.Question(
            "campaign.join",
            campaign_id=campaign.id,
            owner_id=campaign.owner_id,
            actor_id=user.id,
            person_id=user.id,
        ),
        db,
    )

    invite.use_count += 1
    outcome: RedemptionOutcome = (
        "requested" if campaign.join_requires_approval else "joined"
    )
    db.add(
        InviteRedemption(
            invite_id=invite.id,
            user_id=user.id,
            campaign_id=campaign.id,
            outcome=outcome,
        )
    )
    if outcome == "requested":
        db.add(
            CampaignJoinRequest(
                campaign_id=campaign.id, user_id=user.id, invite_id=invite.id
            )
        )
    else:
        db.add(
            CampaignMember(
                campaign_id=campaign.id, user_id=user.id, role=_role_of(invite)
            )
        )
        await db.flush()
        from app.services import notification_service

        await notification_service.notify_member_joined(db, campaign.id, user.id)
    await db.flush()
    return Redemption(outcome=outcome, campaign=campaign)


# ── Who may manage membership ─────────────────────────────────────────────────


async def can_manage_membership(
    db: AsyncSession, campaign: Campaign, user: User
) -> bool:
    """Whether *user* may decide who joins *campaign*.

    Covers issuing and revoking invites, the "New members need my approval"
    toggle, and approving or declining join requests. Every one of those checks
    this function and nothing else.

    The campaign's GMs, and its **owner** (#644) — even while the owner is only
    a player, because membership is part of what they are accountable for. That
    is also what keeps a campaign with no GM (which #644 allows) from stranding
    a waiting request: the owner can still approve it.

    Membership only. This grants the owner nothing that reads campaign content;
    those routes stay on `require_gm`.
    """
    if campaign.owner_id == user.id:
        return True
    role = await db.scalar(
        select(CampaignMember.role).where(
            CampaignMember.campaign_id == campaign.id,
            CampaignMember.user_id == user.id,
        )
    )
    return role == MemberRole.gm


# ── Invite management ─────────────────────────────────────────────────────────


async def list_invites(
    db: AsyncSession, campaign_id: uuid.UUID
) -> list[CampaignInvite]:
    """Every invite a GM has not revoked, newest first — live and dead alike.

    Expired and used-up links stay in the list, marked as such, so a GM can see
    that the link they sent last month has stopped working rather than wonder
    where it went. Revoking removes one from view.
    """
    result = await db.execute(
        select(CampaignInvite)
        .where(
            CampaignInvite.campaign_id == campaign_id,
            CampaignInvite.revoked_at.is_(None),
        )
        .order_by(CampaignInvite.created_at.desc(), CampaignInvite.id)
    )
    return list(result.scalars().all())


async def create_invite(
    db: AsyncSession,
    campaign: Campaign,
    creator: User,
    *,
    expires_in_days: int | None,
    max_uses: int | None,
    label: str | None,
    invited_role: str = "player",
) -> CampaignInvite:
    """Issue a new invite link for *campaign*. The caller commits.

    ``expires_in_days=None`` means the link never expires (D92) —
    ``expires_at`` is left ``None``, which ``invite_is_live`` already treats
    as live forever.
    """
    invite = CampaignInvite(
        campaign_id=campaign.id,
        code=generate_code(),
        label=(label or "").strip() or None,
        created_by=creator.id,
        # Python-side, so the response can carry it without a refresh.
        created_at=_utcnow(),
        expires_at=(
            _utcnow() + timedelta(days=expires_in_days)
            if expires_in_days is not None
            else None
        ),
        max_uses=max_uses,
        use_count=0,
        invited_role=invited_role,
    )
    db.add(invite)
    await db.flush()
    return invite


async def get_invite(
    db: AsyncSession, campaign_id: uuid.UUID, invite_id: uuid.UUID
) -> CampaignInvite | None:
    """An invite, but only if it belongs to *campaign_id*."""
    invite = await db.get(CampaignInvite, invite_id)
    if invite is None or invite.campaign_id != campaign_id:
        return None
    return invite


async def revoke_invite(db: AsyncSession, invite: CampaignInvite) -> None:
    """Stop an invite working. Idempotent; the caller commits.

    A soft revoke rather than a delete: ``invite_redemptions`` points at the
    row, and the record of which link someone came through should survive the
    link being withdrawn.
    """
    if invite.revoked_at is None:
        invite.revoked_at = _utcnow()
        await db.flush()


# ── Join requests ─────────────────────────────────────────────────────────────


async def list_join_requests(
    db: AsyncSession, campaign_id: uuid.UUID
) -> list[tuple[CampaignJoinRequest, User, CampaignInvite | None]]:
    """Pending requests for *campaign_id*, oldest first, with who and via what."""
    result = await db.execute(
        select(CampaignJoinRequest, User, CampaignInvite)
        .join(User, User.id == CampaignJoinRequest.user_id)
        .outerjoin(CampaignInvite, CampaignInvite.id == CampaignJoinRequest.invite_id)
        .where(CampaignJoinRequest.campaign_id == campaign_id)
        .order_by(CampaignJoinRequest.created_at, CampaignJoinRequest.id)
    )
    return [(request, user, invite) for request, user, invite in result.all()]


async def get_join_request(
    db: AsyncSession, campaign_id: uuid.UUID, request_id: uuid.UUID
) -> CampaignJoinRequest | None:
    """A join request, but only if it belongs to *campaign_id*."""
    request = await db.get(CampaignJoinRequest, request_id)
    if request is None or request.campaign_id != campaign_id:
        return None
    return request


async def approve_join_request(
    db: AsyncSession,
    request: CampaignJoinRequest,
    *,
    actor_id: uuid.UUID | None = None,
) -> None:
    """Let the requester in, in their invite's role. The caller commits.

    If they became a member some other way meanwhile (a GM added them from the
    member search), the request is simply cleared.

    ``actor_id`` is whoever pressed Approve, and is only used to keep them out
    of the "someone joined" notification they just caused (#655).
    """
    campaign_id, user_id = request.campaign_id, request.user_id
    await member_lock.lock(db, campaign_id, user_id)
    existing = await db.get(CampaignMember, (campaign_id, user_id))
    if existing is None:
        await policy.require_for(
            db, "campaign.join", campaign_id, actor_id=actor_id, person_id=user_id
        )
        db.add(
            CampaignMember(
                campaign_id=request.campaign_id,
                user_id=request.user_id,
                role=_role_of(
                    await db.get(CampaignInvite, request.invite_id)
                    if request.invite_id is not None
                    else None
                ),
            )
        )
        await db.flush()
        from app.services import notification_service

        await notification_service.notify_member_joined(
            db, request.campaign_id, request.user_id, actor_id=actor_id
        )
    # By its person, not by the row: another GM may have just answered it.
    await clear_join_request(db, campaign_id, user_id)
    await db.flush()


async def decline_join_request(db: AsyncSession, request: CampaignJoinRequest) -> None:
    """Turn the request down. The caller commits.

    Deleted rather than marked: there is no declined state for any membership
    query to trip over. The use it consumed stays consumed, and the redemption
    row stays as the record that they asked.
    """
    await db.delete(request)
    await db.flush()


async def clear_join_request(
    db: AsyncSession, campaign_id: uuid.UUID, user_id: uuid.UUID
) -> None:
    """Drop any pending request once the user is a member by another route."""
    await db.execute(
        delete(CampaignJoinRequest).where(
            CampaignJoinRequest.campaign_id == campaign_id,
            CampaignJoinRequest.user_id == user_id,
        )
    )
