"""Invitations, joining, ownership, members and their characters.

Part of what was one file, ``campaigns.py`` (#1669). Mounted under
``/api/campaigns`` with the others.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select as sel
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import (
    get_current_user,
    require_campaign_member,
    require_gm,
    require_membership_manager,
    require_owner,
)
from app.database import get_db
from app.enqueue import enqueue
from app.limiter import limiter
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.user import User
from app.pagination import Pagination, pagination
from app.schemas.campaign import (
    CampaignResponse,
    AddMemberRequest,
    AssignUnlinkedMemberRequest,
    CharacterCreate,
    CharacterResponse,
    CharacterUpdate,
    InviteCreate,
    InviteResponse,
    JoinApprovalUpdate,
    JoinRequestResponse,
    MemberResponse,
    MemberRoleUpdate,
    MemberRecordingsCount,
    MemberUpdate,
    OwnershipOfferCreate,
    OwnershipOfferResponse,
)
from app.services import (
    audit_service,
    campaign_character_service,
    campaign_service,
    invite_service,
    ownership_service,
)


class UnlinkedLoreOwnerResponse(BaseModel):
    lore_entry_id: uuid.UUID
    lore_entry_title: str
    owner_role: str


class UnlinkedMemberResponse(BaseModel):
    id: uuid.UUID
    display_name: str
    role: str
    character_name: str | None = None
    character_pronouns: str | None = None
    character_lore_entry_id: uuid.UUID | None = None
    owner_assignments: list[UnlinkedLoreOwnerResponse] = Field(default_factory=list)

    model_config = {"from_attributes": True}


router = APIRouter()


# ── Invites and join approval (#643) ───────────────────────────────────────────
#
# Every route here authorises through `require_membership_manager`, i.e.
# `invite_service.can_manage_membership` — "GM or owner", with the owner half
# arriving in #644. Do not swap one of them to `require_gm`.


def _invite_response(invite) -> InviteResponse:
    return InviteResponse(
        id=invite.id,
        code=invite.code,
        label=invite.label,
        created_at=invite.created_at,
        expires_at=invite.expires_at,
        max_uses=invite.max_uses,
        use_count=invite.use_count,
        is_live=invite_service.invite_is_live(invite),
        invited_role=invite.invited_role,
    )


@router.get("/{campaign_id}/invites", response_model=list[InviteResponse])
async def list_invites(
    campaign_id: uuid.UUID,
    campaign: Campaign = Depends(require_membership_manager),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[InviteResponse]:
    """Every invite not revoked, newest first, with whether each still works."""
    invites = await invite_service.list_invites(db, campaign.id)
    return [_invite_response(invite) for invite in invites]


@router.post(
    "/{campaign_id}/invites",
    response_model=InviteResponse,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("60/hour")
async def create_invite(
    request: Request,
    campaign_id: uuid.UUID,
    body: InviteCreate,
    campaign: Campaign = Depends(require_membership_manager),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> InviteResponse:
    """Issue a new invite link — expires in N days, or never (D92) — and,
    optionally, runs out after a number of uses."""
    invite = await invite_service.create_invite(
        db,
        campaign,
        current_user,
        expires_in_days=body.expires_in_days,
        max_uses=body.max_uses,
        label=body.label,
    )
    await audit_service.log_event(
        db,
        event="campaign.invite.created",
        description=f"Invite link created for campaign {campaign.id}",
        actor_id=current_user.id,
        campaign_id=campaign.id,
        target_type="invite",
        target_id=str(invite.id),
        context={
            "expires_in_days": body.expires_in_days,
            "max_uses": body.max_uses,
        },
    )
    await db.commit()
    return _invite_response(invite)


@router.delete(
    "/{campaign_id}/invites/{invite_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def revoke_invite(
    campaign_id: uuid.UUID,
    invite_id: uuid.UUID,
    campaign: Campaign = Depends(require_membership_manager),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """Revoke an invite. It stops working at once and leaves the GM's list."""
    invite = await invite_service.get_invite(db, campaign.id, invite_id)
    if invite is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that invite. Check the link and try again.",
        )
    await invite_service.revoke_invite(db, invite)
    await audit_service.log_event(
        db,
        event="campaign.invite.revoked",
        description=f"Invite link revoked for campaign {campaign.id}",
        actor_id=current_user.id,
        campaign_id=campaign.id,
        target_type="invite",
        target_id=str(invite.id),
    )
    await db.commit()


@router.put("/{campaign_id}/join-approval", response_model=CampaignResponse)
async def set_join_approval(
    campaign_id: uuid.UUID,
    body: JoinApprovalUpdate,
    campaign: Campaign = Depends(require_membership_manager),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> CampaignResponse:
    """The "New members need my approval" toggle.

    Its own endpoint rather than a field on the campaign PATCH, because that
    PATCH is GM-only and this setting is "GM or owner" (#644). Turning it off
    leaves requests already waiting where they are: they were made under the
    rule the GM had then, and approving them is still one click.
    """
    campaign.join_requires_approval = body.join_requires_approval
    await audit_service.log_event(
        db,
        event="campaign.join_approval.updated",
        description=(
            f"Join approval {'required' if body.join_requires_approval else 'not required'}"
            f" for campaign {campaign.id}"
        ),
        actor_id=current_user.id,
        campaign_id=campaign.id,
        target_type="campaign",
        target_id=str(campaign.id),
        context={"join_requires_approval": body.join_requires_approval},
    )
    await db.commit()
    refreshed = await campaign_service.get_campaign(db, campaign.id)
    return await campaign_service.to_campaign_response(db, refreshed, current_user)


@router.get("/{campaign_id}/join-requests", response_model=list[JoinRequestResponse])
async def list_join_requests(
    campaign_id: uuid.UUID,
    campaign: Campaign = Depends(require_membership_manager),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[JoinRequestResponse]:
    """People waiting for approval, oldest first."""
    rows = await invite_service.list_join_requests(db, campaign.id)
    return [
        JoinRequestResponse(
            id=join_request.id,
            user_id=user.id,
            display_name=user.effective_display_name,
            avatar_url=user.avatar_url,
            requested_at=join_request.created_at,
            invite_label=invite.label if invite is not None else None,
        )
        for join_request, user, invite in rows
    ]


async def _get_join_request_or_404(db, campaign_id, request_id):
    join_request = await invite_service.get_join_request(db, campaign_id, request_id)
    if join_request is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that join request. Check the link and try again.",
        )
    return join_request


@router.post(
    "/{campaign_id}/join-requests/{request_id}/approve",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def approve_join_request(
    campaign_id: uuid.UUID,
    request_id: uuid.UUID,
    campaign: Campaign = Depends(require_membership_manager),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """Let a waiting person in as a player."""
    join_request = await _get_join_request_or_404(db, campaign.id, request_id)
    user_id = join_request.user_id
    await invite_service.approve_join_request(
        db, join_request, actor_id=current_user.id
    )
    await audit_service.log_event(
        db,
        event="campaign.join_request.approved",
        description=f"Join request from {user_id} approved for campaign {campaign.id}",
        actor_id=current_user.id,
        campaign_id=campaign.id,
        target_type="member",
        target_id=str(user_id),
    )
    await db.commit()


@router.post(
    "/{campaign_id}/join-requests/{request_id}/decline",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def decline_join_request(
    campaign_id: uuid.UUID,
    request_id: uuid.UUID,
    campaign: Campaign = Depends(require_membership_manager),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """Turn a waiting person away. They are not told; they simply never get in."""
    join_request = await _get_join_request_or_404(db, campaign.id, request_id)
    user_id = join_request.user_id
    await invite_service.decline_join_request(db, join_request)
    await audit_service.log_event(
        db,
        event="campaign.join_request.declined",
        description=f"Join request from {user_id} declined for campaign {campaign.id}",
        actor_id=current_user.id,
        campaign_id=campaign.id,
        target_type="user",
        target_id=str(user_id),
    )
    await db.commit()


# ── Ownership (#644) ───────────────────────────────────────────────────────────
#
# The owner is a property of the campaign, not a role. Offers go through
# `ownership_service`, which never commits: each route commits once after its
# audit entry. A refusal that resolved an offer on the way (an expired or stale
# one) is committed before the error is raised, so the resolution sticks.


async def _ownership_refusal(db: AsyncSession, exc: ownership_service.OwnershipError):
    await db.commit()
    return HTTPException(status_code=exc.status_code, detail=str(exc))


async def _offer_response(db: AsyncSession, offer) -> OwnershipOfferResponse:
    from app.schemas.campaign import CampaignOwnerRef

    people = {
        user.id: user
        for user in (
            await db.execute(
                sel(User).where(User.id.in_([offer.from_user_id, offer.to_user_id]))
            )
        ).scalars()
    }

    def ref(user_id):
        user = people.get(user_id)
        return CampaignOwnerRef(
            id=user_id,
            display_name=user.effective_display_name if user else "Unknown",
        )

    return OwnershipOfferResponse(
        id=offer.id,
        campaign_id=offer.campaign_id,
        from_user=ref(offer.from_user_id),
        to_user=ref(offer.to_user_id),
        created_at=offer.created_at,
        expires_at=offer.expires_at,
    )


@router.get(
    "/{campaign_id}/ownership/offer", response_model=OwnershipOfferResponse | None
)
async def get_ownership_offer(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> OwnershipOfferResponse | None:
    """The pending ownership offer, for its two parties; null for everyone else.

    Null rather than 403 for other members, so the campaign page can ask on
    every load without special-casing who is looking. An offer past its expiry
    is treated as expired by this read, in memory, and comes back null; the
    Beat task ``expire_ownership_offers`` resolves it (#1178).
    """
    campaign = await db.get(Campaign, campaign_id)
    offer = await ownership_service.get_open_offer(db, campaign_id, expire=False)
    if offer is None or current_user.id not in (campaign.owner_id, offer.to_user_id):
        return None
    return await _offer_response(db, offer)


@router.post(
    "/{campaign_id}/ownership/offer",
    response_model=OwnershipOfferResponse,
    status_code=status.HTTP_201_CREATED,
)
async def offer_ownership(
    campaign_id: uuid.UUID,
    body: OwnershipOfferCreate,
    current_user: User = Depends(require_owner),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> OwnershipOfferResponse:
    """Offer ownership to another member. Nothing changes until they accept."""
    campaign = await db.get(Campaign, campaign_id)
    try:
        offer = await ownership_service.create_offer(
            db, campaign, current_user, body.user_id
        )
    except ownership_service.OwnershipError as exc:
        raise await _ownership_refusal(db, exc)
    await audit_service.log_event(
        db,
        event="campaign.ownership.offered",
        description=f"Ownership of campaign {campaign_id} offered to {body.user_id}",
        actor_id=current_user.id,
        campaign_id=campaign_id,
        target_type="user",
        target_id=str(body.user_id),
        context={"offer_id": str(offer.id), "expires_at": offer.expires_at.isoformat()},
    )
    await db.commit()
    return await _offer_response(db, offer)


@router.delete("/{campaign_id}/ownership/offer", status_code=status.HTTP_204_NO_CONTENT)
async def cancel_ownership_offer(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_owner),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """The owner withdraws a pending offer."""
    campaign = await db.get(Campaign, campaign_id)
    try:
        offer = await ownership_service.cancel_offer(db, campaign)
    except ownership_service.OwnershipError as exc:
        raise await _ownership_refusal(db, exc)
    await audit_service.log_event(
        db,
        event="campaign.ownership.offer_cancelled",
        description=f"Ownership offer for campaign {campaign_id} cancelled",
        actor_id=current_user.id,
        campaign_id=campaign_id,
        target_type="user",
        target_id=str(offer.to_user_id),
        context={"offer_id": str(offer.id)},
    )
    await db.commit()


@router.post("/{campaign_id}/ownership/accept", response_model=CampaignResponse)
async def accept_ownership_offer(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> CampaignResponse:
    """The recipient accepts, and becomes the owner in the same transaction.

    Membership is the only dependency: who may accept is "the person the offer
    names", which only the offer row can say. Returns the campaign, so the page
    can redraw the owner-only controls at once.
    """
    campaign = await db.get(Campaign, campaign_id)
    previous_owner = campaign.owner_id
    try:
        offer = await ownership_service.accept_offer(db, campaign, current_user)
    except ownership_service.OwnershipError as exc:
        raise await _ownership_refusal(db, exc)
    await audit_service.log_event(
        db,
        event="campaign.ownership.transferred",
        description=(
            f"Ownership of campaign {campaign_id} transferred from "
            f"{previous_owner} to {current_user.id}"
        ),
        actor_id=current_user.id,
        campaign_id=campaign_id,
        target_type="campaign",
        target_id=str(campaign_id),
        context={
            "offer_id": str(offer.id),
            "from_user_id": str(previous_owner),
            "to_user_id": str(current_user.id),
        },
    )
    await db.commit()
    refreshed = await campaign_service.get_campaign(db, campaign_id)
    return await campaign_service.to_campaign_response(db, refreshed, current_user)


@router.post("/{campaign_id}/ownership/decline", status_code=status.HTTP_204_NO_CONTENT)
async def decline_ownership_offer(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """The recipient declines. The owner stays the owner."""
    campaign = await db.get(Campaign, campaign_id)
    try:
        offer = await ownership_service.decline_offer(db, campaign, current_user)
    except ownership_service.OwnershipError as exc:
        raise await _ownership_refusal(db, exc)
    await audit_service.log_event(
        db,
        event="campaign.ownership.offer_declined",
        description=f"Ownership offer for campaign {campaign_id} declined",
        actor_id=current_user.id,
        campaign_id=campaign_id,
        target_type="user",
        target_id=str(current_user.id),
        context={"offer_id": str(offer.id)},
    )
    await db.commit()


# ── Members ────────────────────────────────────────────────────────────────────


@router.delete("/{campaign_id}/members/me", status_code=status.HTTP_204_NO_CONTENT)
async def leave_campaign(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """Leave a campaign voluntarily.

    The owner cannot leave while they own it (#644); anyone else can, including
    the last GM.
    """
    try:
        await campaign_service.leave_campaign(db, campaign_id, current_user.id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.put("/{campaign_id}/members/{user_id}/role", response_model=MemberResponse)
async def set_member_role(
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    body: MemberRoleUpdate,
    current_user: User = Depends(require_owner),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> MemberResponse:
    """Make a member a GM, or remove the GM role. Owner only (#644).

    Before #644 nothing could make anyone a GM: only creating or importing a
    campaign did. The owner may change their own role too, and may remove the
    last GM — the campaign then has no GM until they assign one.
    """
    campaign = await db.get(Campaign, campaign_id)
    try:
        await ownership_service.set_member_role(
            db, campaign, user_id, body.role, actor=current_user
        )
    except ownership_service.OwnershipError as exc:
        raise await _ownership_refusal(db, exc)
    await db.commit()
    for member in await campaign_service.list_members(
        db, campaign_id, viewer_id=current_user.id
    ):
        if member.user_id == user_id:
            return member
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="Wayside Table can't find that member. Check the link and try again.",
    )


@router.get("/{campaign_id}/members/search", response_model=list[dict])
async def search_non_members(
    campaign_id: uuid.UUID,
    q: str = Query(default="", max_length=200),
    _: Campaign = Depends(require_membership_manager),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[dict]:
    """Search for users not yet in this campaign (GM or owner). Used by both
    the add-member UI and the unlinked-member "Attach to an account" search
    (D56, #729) — both follow the same instance-configured scope, since this
    is the one endpoint each calls.

    *current_user* is the searcher, whose own campaigns decide the
    `played_with` scope and each result's `shared_campaign`.

    Fewer than two characters (after trimming) finds nobody (#702): a letter
    would otherwise list a slice of every account on the instance. It answers
    ``[]`` rather than 422, as the session search does for a blank query, so a
    client that asks early is never shown an error.
    """
    q = q.strip()
    if len(q) < 2:
        return []
    results = await campaign_service.search_non_members(
        db, campaign_id, q, current_user.id
    )
    return [
        {
            "user_id": str(r.user.id),
            "display_name": r.user.effective_display_name,
            "avatar_url": r.user.avatar_url,
            "shared_campaign": (
                {
                    "id": str(r.shared_campaign.id),
                    "name": r.shared_campaign.name,
                    "is_one_shot": r.shared_campaign.is_one_shot,
                    "is_archived": r.shared_campaign.is_archived,
                }
                if r.shared_campaign is not None
                else None
            ),
            "shared_campaigns": [
                {
                    "id": str(c.id),
                    "name": c.name,
                    "is_one_shot": c.is_one_shot,
                    "is_archived": c.is_archived,
                }
                for c in r.shared_campaigns
            ],
        }
        for r in results
    ]


@router.post("/{campaign_id}/members", response_model=MemberResponse, status_code=201)
async def add_member(
    campaign_id: uuid.UUID,
    body: AddMemberRequest,
    _: Campaign = Depends(require_membership_manager),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> MemberResponse:
    """Add a user directly to this campaign as a player (GM or owner).

    "GM or owner" since #644, like invites and join requests: adding someone by
    name is the same decision as approving their request, and an owner who can
    do one but not the other would only be sent round to the invite link.
    """
    person = await db.get(User, body.user_id)
    if person is None or person.is_system:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that person. Search for them again.",
        )
    try:
        await campaign_service.add_member(
            db, campaign_id, body.user_id, actor_id=current_user.id
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    members = await campaign_service.list_members(
        db, campaign_id, viewer_id=current_user.id
    )
    for m in members:
        if m.user_id == body.user_id:
            return m
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="Wayside Table added the member but can't load them. Reload the page.",
    )


@router.get("/{campaign_id}/members", response_model=list[MemberResponse])
async def list_members(
    campaign_id: uuid.UUID,
    response: Response,
    page: Pagination = Depends(pagination),
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[MemberResponse]:
    """Members of the campaign. Another member's email is the GM's to read (#677)."""
    total = await campaign_service.count_members(db, campaign_id)
    response.headers["X-Total-Count"] = str(total)
    return await campaign_service.list_members(
        db,
        campaign_id,
        viewer_id=current_user.id,
        limit=page.limit,
        offset=page.offset,
    )


@router.get(
    "/{campaign_id}/unlinked-members", response_model=list[UnlinkedMemberResponse]
)
async def list_unlinked_members(
    campaign_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[UnlinkedMemberResponse]:
    """Return imported member stubs for a campaign (GM only)."""
    stubs = await campaign_service.list_unlinked_members(db, campaign_id)
    return [
        UnlinkedMemberResponse(
            id=stub.id,
            display_name=stub.display_name,
            role=stub.role.value if hasattr(stub.role, "value") else str(stub.role),
            character_name=stub.character_name,
            character_pronouns=stub.character_pronouns,
            character_lore_entry_id=stub.character_lore_entry_id,
            owner_assignments=[
                UnlinkedLoreOwnerResponse(
                    lore_entry_id=assignment.lore_entry_id,
                    lore_entry_title=assignment.lore_entry.title
                    if assignment.lore_entry
                    else "Unknown entry",
                    owner_role=assignment.owner_role.value
                    if hasattr(assignment.owner_role, "value")
                    else str(assignment.owner_role),
                )
                for assignment in sorted(
                    stub.lore_entry_owners,
                    key=lambda owner: (
                        owner.lore_entry.title if owner.lore_entry else "",
                        owner.owner_role.value
                        if hasattr(owner.owner_role, "value")
                        else str(owner.owner_role),
                    ),
                )
            ],
        )
        for stub in stubs
    ]


@router.post(
    "/{campaign_id}/unlinked-members/{unlinked_member_id}/assign",
    response_model=MemberResponse,
    status_code=201,
)
async def assign_unlinked_member(
    campaign_id: uuid.UUID,
    unlinked_member_id: uuid.UUID,
    body: AssignUnlinkedMemberRequest,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> MemberResponse:
    """Assign an imported member stub to a real user account (GM only).

    An imported GM comes back as a GM only when the owner assigns them; roles
    are the owner's to give (#644)."""
    try:
        member = await campaign_service.assign_unlinked_member(
            db,
            campaign_id=campaign_id,
            unlinked_member_id=unlinked_member_id,
            user_id=body.user_id,
            actor_id=current_user.id,
        )
    except ValueError as exc:
        detail = str(exc)
        status_code = (
            status.HTTP_404_NOT_FOUND
            if "not found" in detail.lower()
            else status.HTTP_400_BAD_REQUEST
        )
        raise HTTPException(status_code=status_code, detail=detail)
    await audit_service.log_event(
        db,
        event="campaign.member.assigned",
        description=(
            f"Imported member {unlinked_member_id} assigned to {body.user_id} "
            f"in campaign {campaign_id}"
        ),
        actor_id=current_user.id,
        campaign_id=campaign_id,
        target_type="member",
        target_id=str(body.user_id),
        context={
            "unlinked_member_id": str(unlinked_member_id),
            "role": member.role.value,
        },
    )
    await db.commit()
    members = await campaign_service.list_members(
        db, campaign_id, viewer_id=current_user.id
    )
    for item in members:
        if item.user_id == member.user_id:
            return item
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="Wayside Table assigned the member but can't load them. Reload the page.",
    )


@router.patch("/{campaign_id}/members/{user_id}", response_model=MemberResponse)
async def update_member(
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    data: MemberUpdate,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> MemberResponse:
    """Update a member's character info.

    Members can update their own record. GMs can update character assignment
    fields for any member (sheet URL and notes remain self-service only).
    """
    if current_user.id != user_id:
        # Check if the current user is the GM of this campaign.
        from sqlalchemy import select as _sel
        from app.models.campaign import CampaignMember as _CM, MemberRole as _MR

        gm_check = await db.execute(
            _sel(_CM).where(
                _CM.campaign_id == campaign_id,
                _CM.user_id == current_user.id,
                _CM.role == _MR.gm,
            )
        )
        if gm_check.scalar_one_or_none() is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You can change only your own member record.",
            )
        # GMs may only set character assignment fields on behalf of other members.
        incoming = data.model_dump(exclude_unset=True)
        data = MemberUpdate(
            **{
                key: incoming[key]
                for key in (
                    "character_name",
                    "character_pronouns",
                    "character_lore_entry_id",
                )
                if key in incoming
            }
        )
    else:
        # Self-service updates do not allow arbitrary lore linking.
        incoming = data.model_dump(exclude_unset=True)
        data = MemberUpdate(
            **{
                key: incoming[key]
                for key in (
                    "character_name",
                    "character_pronouns",
                    "character_sheet_url",
                    "character_sheet_notes",
                )
                if key in incoming
            }
        )
    try:
        member = await campaign_service.update_member(
            db, campaign_id, user_id, data, actor_id=current_user.id
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        )
    if member is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that member. Check the link and try again.",
        )
    # Re-fetch with user info to build MemberResponse
    members = await campaign_service.list_members(
        db, campaign_id, viewer_id=current_user.id
    )
    for m in members:
        if m.user_id == user_id:
            return m
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="Wayside Table can't find that member. Check the link and try again.",
    )


@router.delete(
    "/{campaign_id}/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_member(
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """Remove a member from a campaign.

    A GM removes players; the owner removes anyone but themselves; nobody
    removes the owner (#644). See `campaign_service.remove_member` for why a GM
    may not remove another GM. Membership is the dependency because the rule
    depends on who the target is, which a dependency cannot see.
    """
    try:
        await campaign_service.remove_member(db, campaign_id, user_id, current_user.id)
    except campaign_service.MemberRemovalForbidden as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    await audit_service.log_event(
        db,
        event="campaign.member.removed",
        description=f"Member {user_id} removed from campaign {campaign_id}",
        actor_id=current_user.id,
        campaign_id=campaign_id,
        target_type="member",
        target_id=str(user_id),
        context={"campaign_id": str(campaign_id), "removed_user_id": str(user_id)},
    )
    await db.commit()


# ── Characters (#330) ──────────────────────────────────────────────────────────


async def _authorise_character_action(
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    current_user: User,
    db: AsyncSession,
) -> bool:
    """Authorise the GM of *campaign_id*, or *user_id* acting for themselves.

    Mirrors the rule the legacy member PATCH endpoint already uses: acting on
    someone else's characters requires the GM role; acting on your own does
    not, even if you happen to be the GM. Returns True in the former case —
    the caller uses that to decide whether GM-only fields (``lore_entry_id``)
    may be set — and raises 403 if neither applies.
    """
    if current_user.id == user_id:
        return False
    gm_check = await db.scalar(
        sel(CampaignMember).where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.user_id == current_user.id,
            CampaignMember.role == MemberRole.gm,
        )
    )
    if gm_check is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can manage only your own characters.",
        )
    return True


def _strip_fields_the_actor_may_not_set(
    fields: dict, acting_as_gm_for_other: bool
) -> dict:
    """Drop character fields this actor is not allowed to write.

    #330 moved characters onto their own endpoints, and the split the legacy
    member PATCH enforced has to survive that move intact — it runs in *both*
    directions and it is easy to carry only half across:

    * **Only a GM may set ``lore_entry_id``.** A player must not be able to
      point their character row at an arbitrary wiki page.
    * **Only the player may set ``sheet_url`` and ``sheet_notes``.** Those are
      the player's own record of their character. A GM assigning who someone
      plays is a table decision; a GM editing their sheet notes is not.
    """
    fields = dict(fields)
    if acting_as_gm_for_other:
        fields.pop("sheet_url", None)
        fields.pop("sheet_notes", None)
    else:
        fields.pop("lore_entry_id", None)
    return fields


async def _get_owned_character(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    character_id: uuid.UUID,
):
    """Fetch a character, 404ing unless it belongs to this campaign + member."""
    character = await campaign_character_service.get_character(db, character_id)
    if (
        character is None
        or character.campaign_id != campaign_id
        or character.user_id != user_id
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that character. Check the link and try again.",
        )
    return character


@router.get(
    "/{campaign_id}/members/{user_id}/characters",
    response_model=list[CharacterResponse],
)
async def list_member_characters(
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    _: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[CharacterResponse]:
    """List every character a member runs (any campaign member may read)."""
    return await campaign_character_service.list_characters(db, campaign_id, user_id)


@router.post(
    "/{campaign_id}/members/{user_id}/characters",
    response_model=CharacterResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_member_character(
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    data: CharacterCreate,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> CharacterResponse:
    """Add a character to a membership (GM, or the member themselves).

    A GM adding a character for someone else sets who they play, not their
    sheet — see ``_strip_fields_the_actor_may_not_set``.
    """
    acting_as_gm_for_other = await _authorise_character_action(
        campaign_id, user_id, current_user, db
    )
    fields = _strip_fields_the_actor_may_not_set(
        {"sheet_url": data.sheet_url, "sheet_notes": data.sheet_notes},
        acting_as_gm_for_other,
    )
    try:
        character = await campaign_character_service.create_character(
            db,
            campaign_id,
            user_id,
            name=data.name,
            pronouns=data.pronouns,
            sheet_url=fields.get("sheet_url"),
            sheet_notes=fields.get("sheet_notes"),
            # Not stripped from a GM acting on someone else, unlike the sheet
            # fields: what the transcriber mishears a character's name as is a
            # property of the recording, and the GM is who reads the transcript
            # and notices (#579).
            heard_as=data.heard_as,
            make_active=data.make_active,
            actor_id=current_user.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    await db.commit()
    await db.refresh(character)
    return character


@router.patch(
    "/{campaign_id}/members/{user_id}/characters/{character_id}",
    response_model=CharacterResponse,
)
async def update_member_character(
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    character_id: uuid.UUID,
    data: CharacterUpdate,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> CharacterResponse:
    """Update a character (GM, or the member themselves).

    Both directions of the pre-#330 boundary are preserved (see
    ``_strip_fields_the_actor_may_not_set``): only a GM may set
    ``lore_entry_id``, and only the player themselves may set their sheet URL
    and sheet notes.
    """
    acting_as_gm_for_other = await _authorise_character_action(
        campaign_id, user_id, current_user, db
    )
    character = await _get_owned_character(db, campaign_id, user_id, character_id)

    fields = _strip_fields_the_actor_may_not_set(
        data.model_dump(exclude_unset=True), acting_as_gm_for_other
    )

    try:
        character = await campaign_character_service.update_character(
            db, character, fields=fields, actor_id=current_user.id
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    await db.commit()
    await db.refresh(character)
    return character


@router.delete(
    "/{campaign_id}/members/{user_id}/characters/{character_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_member_character(
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    character_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """Delete a character, promoting another to active if needed (GM, or the member themselves)."""
    await _authorise_character_action(campaign_id, user_id, current_user, db)
    character = await _get_owned_character(db, campaign_id, user_id, character_id)
    await campaign_character_service.delete_character(db, character)
    await db.commit()


@router.post(
    "/{campaign_id}/members/{user_id}/characters/{character_id}/activate",
    response_model=CharacterResponse,
)
async def activate_member_character(
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    character_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> CharacterResponse:
    """Make one character the active one (GM, or the member themselves)."""
    await _authorise_character_action(campaign_id, user_id, current_user, db)
    await _get_owned_character(db, campaign_id, user_id, character_id)
    try:
        character = await campaign_character_service.set_active(
            db, campaign_id, user_id, character_id
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    await db.commit()
    await db.refresh(character)
    return character


async def _authorise_member_erasure(
    db: AsyncSession, campaign_id: uuid.UUID, member_id: uuid.UUID, user: User
) -> None:
    """The erase's gate, and its count's: this campaign's GM or an admin (#118).

    One check for both, so whoever may see what an erase would take is exactly
    whoever may run it.
    """
    is_gm = await db.scalar(
        sel(CampaignMember).where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.user_id == user.id,
            CampaignMember.role == MemberRole.gm,
        )
    )
    if not user.is_admin and is_gm is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only a GM of this campaign or an admin can do this.",
        )

    target = await db.scalar(
        sel(CampaignMember).where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.user_id == member_id,
        )
    )
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="That person isn't a member of this campaign.",
        )


@router.get(
    "/{campaign_id}/members/{member_id}/recordings",
    response_model=MemberRecordingsCount,
)
async def member_recordings_count(
    campaign_id: uuid.UUID,
    member_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> MemberRecordingsCount:
    """What erasing this member's recordings would remove, counted (#778).

    For the erase confirmation (CA-203): "Ade's audio from 11 sessions". The
    count is the erase's own plan (``erasure_tasks.plan_member_erasure``), not
    a second reading of the data, so it is what the erase will do if it runs
    now. Counts only — no names, no text.
    """
    await _authorise_member_erasure(db, campaign_id, member_id, current_user)

    from app.tasks.erasure_tasks import count_member_erasure

    return MemberRecordingsCount(
        **await count_member_erasure(db, campaign_id, member_id)
    )


@router.post(
    "/{campaign_id}/members/{member_id}/erase-recordings",
    status_code=status.HTTP_202_ACCEPTED,
)
async def erase_member_recordings_endpoint(
    campaign_id: uuid.UUID,
    member_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Scrub a member's contributions from the campaign's recorded material.

    Authorised for the GM of *this* campaign or an instance admin. Validates the
    target member exists in the campaign, then enqueues the erasure task and
    returns 202. ``member_id`` is the member's ``user_id`` (CampaignMember PK).

    Takes no body: erasure never regenerates summaries (D94, #797), so there is
    nothing left to configure. Undeclared here, FastAPI never parses the
    request body, so an older client still sending
    ``{"regenerate_summaries": false}`` is simply ignored rather than
    rejected.
    """
    await _authorise_member_erasure(db, campaign_id, member_id, current_user)

    from app.tasks.erasure_tasks import (
        erase_member_recordings,
        member_foundry_actor_ids,
        member_speaker_identity,
    )
    from app.services.foundry_members import member_foundry_user_ids

    # Read now: a member removed before the task runs takes their characters,
    # and so the link to what they typed in Foundry, with them (#1382).
    actor_ids = await member_foundry_actor_ids(db, campaign_id, member_id)
    user_ids = await member_foundry_user_ids(db, campaign_id, member_id)
    # The names they spoke under go the same way (#1582).
    names, discord_user_id = await member_speaker_identity(db, campaign_id, member_id)
    await enqueue(
        erase_member_recordings,
        str(campaign_id),
        str(member_id),
        actor_id=str(current_user.id),
        foundry_actor_ids=actor_ids or None,
        foundry_user_ids=user_ids or None,
        speaker_names=sorted(names) or None,
        discord_user_id=discord_user_id,
    )
    return {"detail": "Recording erasure has been queued."}
