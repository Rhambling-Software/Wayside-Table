"""Campaign API routes.

Route ordering matters: literal paths (/join, /me) must come before
parameterised paths (/{campaign_id}) so FastAPI matches them first.
"""

import io
import re
import uuid
import zipfile

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import (
    get_current_user,
    require_admin,
    require_campaign_member,
    require_gm,
)
from app.database import get_db
from app.limiter import limiter
from app.models.campaign import Campaign
from app.models.user import User
from app.schemas.campaign import (
    CampaignCreate,
    CampaignResponse,
    CampaignSummary,
    AddMemberRequest,
    CampaignUpdate,
    JoinRequest,
    MemberResponse,
    MemberUpdate,
)
from datetime import datetime

from pydantic import BaseModel, Field, field_validator
from app.schemas.session import CampaignNoteEntry, SessionListItem
from app.services import analytics_service, audit_service, campaign_service, lore_service, milestone_service, relationship_service, session_note_service, session_service


# ── Analytics schemas (inline) ─────────────────────────────────────────────────

class MemberAnalyticsResponse(BaseModel):
    user_id: uuid.UUID
    display_name: str
    role: str
    sessions_eligible: int
    sessions_attended: int
    attendance_rate: float | None
    vote_sessions_eligible: int
    vote_sessions_participated: int
    vote_participation_rate: float | None


class CampaignAnalyticsResponse(BaseModel):
    total_sessions: int
    proposed_sessions: int
    confirmed_sessions: int
    completed_sessions: int
    cancelled_sessions: int
    average_gap_days: float | None
    sessions_last_30_days: int
    members: list[MemberAnalyticsResponse]


# ── Lore schemas (inline) ──────────────────────────────────────────────────────

class LoreEntryCreate(BaseModel):
    entry_type: str = Field(max_length=50)
    title: str = Field(max_length=200)
    pronouns: str | None = Field(default=None, max_length=100)
    body: str = Field(max_length=100000)
    gm_notes: str | None = Field(default=None, max_length=100000)
    linked_session_id: uuid.UUID | None = None
    session_appearance_ids: list[uuid.UUID] | None = None


class LoreEntryUpdate(BaseModel):
    entry_type: str | None = Field(default=None, max_length=50)
    title: str | None = Field(default=None, max_length=200)
    pronouns: str | None = Field(default=None, max_length=100)
    body: str | None = Field(default=None, max_length=100000)
    gm_notes: str | None = Field(default=None, max_length=100000)
    image_url: str | None = Field(default=None, max_length=2048)
    linked_session_id: uuid.UUID | None = None
    session_appearance_ids: list[uuid.UUID] | None = None


class LoreEntryResponse(BaseModel):
    id: uuid.UUID
    campaign_id: uuid.UUID
    entry_type: str
    title: str
    pronouns: str | None = None
    body: str
    gm_notes: str | None = None
    summary: str | None = None
    image_url: str | None = None
    session_appearance_ids: list[uuid.UUID] = Field(default_factory=list)
    linked_session_id: uuid.UUID | None
    proposed_for_entry_id: uuid.UUID | None = None
    created_by: uuid.UUID | None
    created_at: datetime
    updated_at: datetime
    proposed_by_bot: bool = False
    bot_proposed_at: datetime | None = None

    model_config = {"from_attributes": True}


class SessionStub(BaseModel):
    id: uuid.UUID
    title: str | None = None
    canonical_name: str | None = None

    model_config = {"from_attributes": True}


class LoreRelationshipWithTitles(BaseModel):
    id: uuid.UUID
    from_entry_id: uuid.UUID
    from_entry_title: str
    from_entry_type: str
    to_entry_id: uuid.UUID
    to_entry_title: str
    to_entry_type: str
    relation_label: str
    inverse_label: str | None = None

    model_config = {"from_attributes": True}


class LoreArticleResponse(BaseModel):
    """Rich single-entry response for the article view — includes relationships with titles and session stubs."""
    entry: LoreEntryResponse
    relationships: list[LoreRelationshipWithTitles]
    sessions: list[SessionStub]


# ── Relationship schemas (inline) ─────────────────────────────────────────────

class LoreRelationshipCreate(BaseModel):
    from_entry_id: uuid.UUID
    to_entry_id: uuid.UUID
    relation_label: str = Field(max_length=200)
    inverse_label: str | None = Field(default=None, max_length=200)

    @field_validator("relation_label")
    @classmethod
    def validate_relation_label(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("relation_label must not be blank")
        return v


class LoreRelationshipUpdate(BaseModel):
    relation_label: str | None = Field(default=None, max_length=200)
    inverse_label: str | None = Field(default=None, max_length=200)


class LoreRelationshipResponse(BaseModel):
    id: uuid.UUID
    campaign_id: uuid.UUID
    from_entry_id: uuid.UUID
    to_entry_id: uuid.UUID
    relation_label: str
    inverse_label: str | None = None
    proposed_by_bot: bool = False
    bot_proposed_at: datetime | None = None
    created_by: uuid.UUID | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


# ── Milestone schemas (inline) ─────────────────────────────────────────────────

class MilestoneCreate(BaseModel):
    title: str = Field(max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    session_id: uuid.UUID | None = None
    milestone_date: datetime | None = None
    icon: str | None = Field(default=None, max_length=100)


class MilestoneUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    session_id: uuid.UUID | None = None
    milestone_date: datetime | None = None
    icon: str | None = Field(default=None, max_length=100)


class MilestoneResponse(BaseModel):
    id: uuid.UUID | str
    campaign_id: uuid.UUID
    title: str
    description: str | None
    session_id: uuid.UUID | None
    created_by: uuid.UUID | None
    created_at: datetime
    milestone_date: datetime | None
    icon: str | None = None
    model_config = {"from_attributes": True}


router = APIRouter()


def _lore_response(entry, is_gm: bool = True) -> "LoreEntryResponse":
    """Build a LoreEntryResponse, stripping gm_notes for non-GM callers."""
    appearance_ids = [
        a.session_id for a in getattr(entry, "session_appearances", [])
    ]
    return LoreEntryResponse(
        id=entry.id,
        campaign_id=entry.campaign_id,
        entry_type=entry.entry_type.value if hasattr(entry.entry_type, "value") else entry.entry_type,
        title=entry.title,
        pronouns=entry.pronouns,
        body=entry.body,
        gm_notes=entry.gm_notes if is_gm else None,
        summary=entry.summary,
        image_url=entry.image_url,
        session_appearance_ids=appearance_ids,
        linked_session_id=entry.linked_session_id,
        proposed_for_entry_id=entry.proposed_for_entry_id,
        created_by=entry.created_by,
        created_at=entry.created_at,
        updated_at=entry.updated_at,
        proposed_by_bot=entry.proposed_by_bot,
        bot_proposed_at=entry.bot_proposed_at,
    )


# ── Collection endpoints ───────────────────────────────────────────────────────

@router.get("", response_model=list[CampaignSummary])
async def list_campaigns(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[CampaignSummary]:
    """List all campaigns the authenticated user belongs to."""
    return await campaign_service.list_user_campaigns(db, current_user.id)


@router.post("", response_model=CampaignResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("20/hour")
async def create_campaign(
    request: Request,
    data: CampaignCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CampaignResponse:
    """Create a new campaign.  The creator is automatically assigned the GM role."""
    return await campaign_service.create_campaign(db, current_user, data)


# ── Join (literal path — must precede /{campaign_id}) ─────────────────────────

@router.post("/join", response_model=CampaignResponse)
@limiter.limit("20/minute")
async def join_campaign(
    request: Request,
    body: JoinRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CampaignResponse:
    """Join a campaign using its invite code.  Joining user becomes a player."""
    try:
        return await campaign_service.join_campaign(db, current_user, body.invite_code)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


# ── Single-campaign endpoints ──────────────────────────────────────────────────

@router.get("/{campaign_id}", response_model=CampaignResponse)
async def get_campaign(
    campaign_id: uuid.UUID,
    _: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db),
) -> CampaignResponse:
    campaign = await campaign_service.get_campaign(db, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Campaign not found")
    return campaign


@router.patch("/{campaign_id}", response_model=CampaignResponse)
async def update_campaign(
    campaign_id: uuid.UUID,
    data: CampaignUpdate,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db),
) -> CampaignResponse:
    campaign = await campaign_service.get_campaign(db, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Campaign not found")
    return await campaign_service.update_campaign(db, campaign, data)


@router.delete("/{campaign_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_campaign(
    campaign_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db),
) -> None:
    campaign = await campaign_service.get_campaign(db, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Campaign not found")
    await campaign_service.delete_campaign(db, campaign)


@router.post("/{campaign_id}/archive", response_model=CampaignResponse)
async def archive_campaign(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db),
) -> CampaignResponse:
    campaign = await campaign_service.get_campaign(db, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Campaign not found")
    try:
        archived = await campaign_service.archive_campaign(db, campaign)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    await audit_service.log_event(
        db,
        event="campaign.archived",
        description=f"Campaign {campaign_id} archived",
        actor_id=current_user.id,
        context={"campaign_id": str(campaign_id)},
    )
    await db.commit()
    return archived


@router.post("/{campaign_id}/restore", response_model=CampaignResponse)
async def restore_campaign(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> CampaignResponse:
    campaign = await campaign_service.get_campaign(db, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Campaign not found")
    try:
        restored = await campaign_service.restore_campaign(db, campaign)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    await audit_service.log_event(
        db,
        event="campaign.restored",
        description=f"Campaign {campaign_id} restored",
        actor_id=current_user.id,
        context={"campaign_id": str(campaign_id)},
    )
    await db.commit()
    return restored


# ── Invite code ────────────────────────────────────────────────────────────────

@router.post("/{campaign_id}/invite/regenerate", response_model=CampaignResponse)
async def regenerate_invite_code(
    campaign_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db),
) -> CampaignResponse:
    """Generate a new invite code, invalidating the previous one."""
    campaign = await campaign_service.get_campaign(db, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Campaign not found")
    return await campaign_service.regenerate_invite_code(db, campaign)


# ── Members ────────────────────────────────────────────────────────────────────

@router.delete("/{campaign_id}/members/me", status_code=status.HTTP_204_NO_CONTENT)
async def leave_campaign(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Leave a campaign voluntarily. The last GM cannot leave."""
    try:
        await campaign_service.leave_campaign(db, campaign_id, current_user.id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.get("/{campaign_id}/members/search", response_model=list[dict])
async def search_non_members(
    campaign_id: uuid.UUID,
    q: str = Query(default="", min_length=1),
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    """Search for users not yet in this campaign (GM only). Used by the add-member UI."""
    users = await campaign_service.search_non_members(db, campaign_id, q)
    return [
        {"user_id": str(u.id), "display_name": u.effective_display_name, "avatar_url": u.avatar_url}
        for u in users
    ]


@router.post("/{campaign_id}/members", response_model=MemberResponse, status_code=201)
async def add_member(
    campaign_id: uuid.UUID,
    body: AddMemberRequest,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db),
) -> MemberResponse:
    """Add a user directly to this campaign as a player (GM only)."""
    try:
        await campaign_service.add_member(db, campaign_id, body.user_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    members = await campaign_service.list_members(db, campaign_id)
    for m in members:
        if m.user_id == body.user_id:
            return m
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Member not found after add")


@router.get("/{campaign_id}/members", response_model=list[MemberResponse])
async def list_members(
    campaign_id: uuid.UUID,
    _: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db),
) -> list[MemberResponse]:
    return await campaign_service.list_members(db, campaign_id)


@router.patch("/{campaign_id}/members/{user_id}", response_model=MemberResponse)
async def update_member(
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    data: MemberUpdate,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db),
) -> MemberResponse:
    """Update a member's character info.

    Members can update their own record. GMs can update character_name for
    any member (sheet URL and notes remain self-service only).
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
                detail="You can only update your own member record",
            )
        # GMs may only set character_name and character_pronouns on behalf of other members.
        data = MemberUpdate(character_name=data.character_name, character_pronouns=data.character_pronouns)
    member = await campaign_service.update_member(db, campaign_id, user_id, data)
    if member is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Member not found")
    # Re-fetch with user info to build MemberResponse
    members = await campaign_service.list_members(db, campaign_id)
    for m in members:
        if m.user_id == user_id:
            return m
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Member not found")


@router.delete(
    "/{campaign_id}/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_member(
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Remove a member from a campaign.  GMs cannot remove themselves."""
    try:
        await campaign_service.remove_member(
            db, campaign_id, user_id, current_user.id
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    await audit_service.log_event(
        db,
        event="campaign.member.removed",
        description=f"Member {user_id} removed from campaign {campaign_id}",
        actor_id=current_user.id,
        context={"campaign_id": str(campaign_id), "removed_user_id": str(user_id)},
    )
    await db.commit()


@router.get("/{campaign_id}/next-session", response_model=SessionListItem | None)
async def get_next_session(
    campaign_id: uuid.UUID,
    _: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db),
) -> SessionListItem | None:
    """Return the next upcoming confirmed session for this campaign, or null."""
    return await session_service.get_next_confirmed_session(db, campaign_id)


@router.get(
    "/{campaign_id}/my-notes",
    response_model=list[CampaignNoteEntry],
)
async def get_campaign_notes(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db),
) -> list[CampaignNoteEntry]:
    """Return the current user's aggregated session journal for this campaign.

    Includes the user's own notes (any visibility) and public GM notes,
    ordered chronologically by session time.
    """
    return await session_note_service.get_campaign_notes(
        db, current_user.id, campaign_id
    )


# ── Analytics ──────────────────────────────────────────────────────────────────

@router.get("/{campaign_id}/analytics", response_model=CampaignAnalyticsResponse)
async def get_analytics(
    campaign_id: uuid.UUID,
    _: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db),
) -> CampaignAnalyticsResponse:
    """Return aggregated analytics for a campaign (any member)."""
    data = await analytics_service.get_campaign_analytics(db, campaign_id)
    return CampaignAnalyticsResponse(
        total_sessions=data.total_sessions,
        proposed_sessions=data.proposed_sessions,
        confirmed_sessions=data.confirmed_sessions,
        completed_sessions=data.completed_sessions,
        cancelled_sessions=data.cancelled_sessions,
        average_gap_days=data.average_gap_days,
        sessions_last_30_days=data.sessions_last_30_days,
        members=[
            MemberAnalyticsResponse(
                user_id=m.user_id,
                display_name=m.display_name,
                role=m.role,
                sessions_eligible=m.sessions_eligible,
                sessions_attended=m.sessions_attended,
                attendance_rate=m.attendance_rate,
                vote_sessions_eligible=m.vote_sessions_eligible,
                vote_sessions_participated=m.vote_sessions_participated,
                vote_participation_rate=m.vote_participation_rate,
            )
            for m in data.members
        ],
    )


# ── Analytics share token ──────────────────────────────────────────────────────

@router.post("/{campaign_id}/analytics/share-token", status_code=status.HTTP_200_OK)
async def generate_share_token(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Generate (or regenerate) a public analytics share token for this campaign.

    Only the GM can create or rotate the token.  Returns the token and the
    full public share URL so the frontend can display it immediately.
    """
    import secrets
    from app.config import settings

    campaign = await db.get(Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Campaign not found")

    campaign.analytics_share_token = secrets.token_urlsafe(24)
    await db.commit()
    share_url = f"{settings.app_url}/analytics/share/{campaign.analytics_share_token}"
    return {"share_token": campaign.analytics_share_token, "share_url": share_url}


@router.delete("/{campaign_id}/analytics/share-token", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_share_token(
    campaign_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Revoke the public analytics share token — the link immediately stops working."""
    campaign = await db.get(Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Campaign not found")

    campaign.analytics_share_token = None
    await db.commit()


# ── Milestones ─────────────────────────────────────────────────────────────────

@router.get("/{campaign_id}/milestones", response_model=list[MilestoneResponse])
async def list_milestones(
    campaign_id: uuid.UUID,
    _: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db),
) -> list[MilestoneResponse]:
    """Return all milestones for a campaign (any member)."""
    milestones = await milestone_service.list_milestones(db, campaign_id)
    return [MilestoneResponse.model_validate(m) for m in milestones]


@router.post(
    "/{campaign_id}/milestones",
    response_model=MilestoneResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_milestone(
    campaign_id: uuid.UUID,
    data: MilestoneCreate,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db),
) -> MilestoneResponse:
    """Create a new milestone (GM only)."""
    milestone = await milestone_service.create_milestone(
        db,
        campaign_id=campaign_id,
        creator_id=current_user.id,
        title=data.title,
        description=data.description,
        session_id=data.session_id,
        milestone_date=data.milestone_date,
        icon=data.icon,
    )
    return MilestoneResponse.model_validate(milestone)


@router.patch("/{campaign_id}/milestones/{milestone_id}", response_model=MilestoneResponse)
async def update_milestone(
    campaign_id: uuid.UUID,
    milestone_id: uuid.UUID,
    data: MilestoneUpdate,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db),
) -> MilestoneResponse:
    """Update a milestone (GM only)."""
    from app.models.milestone import Milestone
    from sqlalchemy import select as sel
    milestone = await db.scalar(
        sel(Milestone).where(
            Milestone.id == milestone_id,
            Milestone.campaign_id == campaign_id,
        )
    )
    if milestone is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Milestone not found")
    updates = data.model_dump(exclude_unset=True)
    if not updates:
        return MilestoneResponse.model_validate(milestone)
    updated = await milestone_service.update_milestone(db, milestone, updates)
    return MilestoneResponse.model_validate(updated)


@router.delete(
    "/{campaign_id}/milestones/{milestone_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_milestone(
    campaign_id: uuid.UUID,
    milestone_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Delete a milestone (GM only)."""
    from app.models.milestone import Milestone
    from sqlalchemy import select as sel
    milestone = await db.scalar(
        sel(Milestone).where(
            Milestone.id == milestone_id,
            Milestone.campaign_id == campaign_id,
        )
    )
    if milestone is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Milestone not found")
    await milestone_service.delete_milestone(db, milestone)


# ── Lore entries ───────────────────────────────────────────────────────────────

@router.get("/{campaign_id}/lore", response_model=list[LoreEntryResponse])
async def list_lore_entries(
    campaign_id: uuid.UUID,
    search: str | None = Query(default=None, max_length=200),
    entry_type: str | None = Query(default=None, max_length=50),
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db),
) -> list[LoreEntryResponse]:
    """Return lore entries for a campaign (any member).

    Optional ?search= filters by title or body. Optional ?entry_type= filters by type.
    gm_notes is stripped from responses for non-GM members.
    """
    from app.models.campaign import CampaignMember
    from sqlalchemy import select as sel
    member = await db.scalar(
        sel(CampaignMember).where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.user_id == current_user.id,
        )
    )
    is_gm = member is not None and member.role == "gm"
    entries = await lore_service.list_lore_entries(db, campaign_id, search=search, entry_type=entry_type)
    return [_lore_response(e, is_gm=is_gm) for e in entries]


@router.post(
    "/{campaign_id}/lore",
    response_model=LoreEntryResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_lore_entry(
    campaign_id: uuid.UUID,
    data: LoreEntryCreate,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db),
) -> LoreEntryResponse:
    """Create a new lore entry (GM only)."""
    from app.models.lore_entry import LoreType
    try:
        entry_type = LoreType(data.entry_type)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid entry_type. Must be one of: {[t.value for t in LoreType]}",
        )
    entry = await lore_service.create_lore_entry(
        db,
        campaign_id=campaign_id,
        creator_id=current_user.id,
        entry_type=entry_type,
        title=data.title,
        pronouns=data.pronouns,
        body=data.body,
        gm_notes=data.gm_notes,
        linked_session_id=data.linked_session_id,
    )
    if data.session_appearance_ids:
        await lore_service.set_session_appearances(db, entry.id, data.session_appearance_ids)
        entry = await lore_service.get_lore_entry(db, entry.id, campaign_id) or entry
    return _lore_response(entry, is_gm=True)


# ── Lore relationships (literal paths — must precede /{entry_id}) ──────────────

@router.get("/{campaign_id}/lore/relationships", response_model=list[LoreRelationshipResponse])
async def list_lore_relationships(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID | None = Query(default=None),
    _: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db),
) -> list[LoreRelationshipResponse]:
    """Return approved relationships for a campaign, optionally filtered to a single entry."""
    return await relationship_service.list_relationships(db, campaign_id, entry_id=entry_id)


@router.get("/{campaign_id}/lore/relationships/proposals", response_model=list[LoreRelationshipResponse])
async def list_relationship_proposals(
    campaign_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db),
) -> list[LoreRelationshipResponse]:
    """Return pending bot-proposed relationships (GM only)."""
    return await relationship_service.list_bot_proposals(db, campaign_id)


@router.post(
    "/{campaign_id}/lore/relationships",
    response_model=LoreRelationshipResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_lore_relationship(
    campaign_id: uuid.UUID,
    data: LoreRelationshipCreate,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db),
) -> LoreRelationshipResponse:
    """Create a directed relationship between two lore entries (GM only)."""
    from_entry = await lore_service.get_lore_entry(db, data.from_entry_id, campaign_id)
    to_entry = await lore_service.get_lore_entry(db, data.to_entry_id, campaign_id)
    if from_entry is None or to_entry is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="One or both lore entries not found in this campaign")
    if data.from_entry_id == data.to_entry_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="A lore entry cannot have a relationship with itself")
    return await relationship_service.create_relationship(
        db,
        campaign_id=campaign_id,
        from_entry_id=data.from_entry_id,
        to_entry_id=data.to_entry_id,
        relation_label=data.relation_label,
        inverse_label=data.inverse_label,
        creator_id=current_user.id,
    )


@router.patch("/{campaign_id}/lore/relationships/{relationship_id}", response_model=LoreRelationshipResponse)
async def update_lore_relationship(
    campaign_id: uuid.UUID,
    relationship_id: uuid.UUID,
    data: LoreRelationshipUpdate,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db),
) -> LoreRelationshipResponse:
    """Update a relationship's labels (GM only)."""
    rel = await relationship_service.get_relationship(db, relationship_id, campaign_id)
    if rel is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Relationship not found")
    updates = data.model_dump(exclude_unset=True)
    if not updates:
        return rel
    if "relation_label" in updates:
        updates["relation_label"] = updates["relation_label"].strip()
    if "inverse_label" in updates and updates["inverse_label"]:
        updates["inverse_label"] = updates["inverse_label"].strip() or None
    return await relationship_service.update_relationship(db, rel, updates)


@router.delete("/{campaign_id}/lore/relationships/{relationship_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_lore_relationship(
    campaign_id: uuid.UUID,
    relationship_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Delete a relationship (GM only)."""
    rel = await relationship_service.get_relationship(db, relationship_id, campaign_id)
    if rel is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Relationship not found")
    await relationship_service.delete_relationship(db, rel)


@router.post("/{campaign_id}/lore/relationships/{relationship_id}/approve", response_model=LoreRelationshipResponse)
async def approve_relationship_proposal(
    campaign_id: uuid.UUID,
    relationship_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db),
) -> LoreRelationshipResponse:
    """Approve a bot-proposed relationship (GM only)."""
    rel = await relationship_service.get_relationship(db, relationship_id, campaign_id)
    if rel is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Relationship not found")
    if not rel.proposed_by_bot:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="This relationship is not a proposal")
    return await relationship_service.approve_relationship_proposal(db, rel)


# ── Lore entry proposals and parameterised routes ──────────────────────────────

@router.get("/{campaign_id}/lore/proposals", response_model=list[LoreEntryResponse])
async def list_lore_proposals(
    campaign_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db),
) -> list[LoreEntryResponse]:
    """Return pending bot-proposed lore entries (GM only)."""
    entries = await lore_service.list_bot_proposals(db, campaign_id)
    return [_lore_response(e, is_gm=True) for e in entries]


@router.get("/{campaign_id}/lore/{entry_id}", response_model=LoreArticleResponse)
async def get_lore_entry(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db),
) -> LoreArticleResponse:
    """Return a single lore entry with relationships (titles included) and session stubs."""
    from app.models.campaign import CampaignMember
    from app.models.lore_entry import LoreRelationship
    from app.models.session import Session as SessionModel
    from sqlalchemy import select as sel
    from sqlalchemy.orm import selectinload

    member = await db.scalar(
        sel(CampaignMember).where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.user_id == current_user.id,
        )
    )
    is_gm = member is not None and member.role == "gm"

    entry = await lore_service.get_lore_entry(db, entry_id, campaign_id)
    if entry is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lore entry not found")

    # Fetch all approved relationships touching this entry, with both sides eagerly loaded
    rels_result = await db.execute(
        sel(LoreRelationship)
        .options(
            selectinload(LoreRelationship.from_entry),
            selectinload(LoreRelationship.to_entry),
        )
        .where(
            LoreRelationship.campaign_id == campaign_id,
            LoreRelationship.proposed_by_bot == False,  # noqa: E712
            (LoreRelationship.from_entry_id == entry_id) | (LoreRelationship.to_entry_id == entry_id),
        )
    )
    rels = rels_result.scalars().all()

    rel_stubs = [
        LoreRelationshipWithTitles(
            id=r.id,
            from_entry_id=r.from_entry_id,
            from_entry_title=r.from_entry.title if r.from_entry else str(r.from_entry_id),
            from_entry_type=r.from_entry.entry_type.value if r.from_entry and hasattr(r.from_entry.entry_type, "value") else str(r.from_entry.entry_type) if r.from_entry else "concept",
            to_entry_id=r.to_entry_id,
            to_entry_title=r.to_entry.title if r.to_entry else str(r.to_entry_id),
            to_entry_type=r.to_entry.entry_type.value if r.to_entry and hasattr(r.to_entry.entry_type, "value") else str(r.to_entry.entry_type) if r.to_entry else "concept",
            relation_label=r.relation_label,
            inverse_label=r.inverse_label,
        )
        for r in rels
    ]

    # Fetch session stubs for appearances
    appearance_ids = [a.session_id for a in entry.session_appearances]
    session_stubs: list[SessionStub] = []
    if appearance_ids:
        sessions_result = await db.execute(
            sel(SessionModel).where(SessionModel.id.in_(appearance_ids))
        )
        session_stubs = [
            SessionStub(id=s.id, title=s.title, canonical_name=getattr(s, "canonical_name", None))
            for s in sessions_result.scalars().all()
        ]

    return LoreArticleResponse(
        entry=_lore_response(entry, is_gm=is_gm),
        relationships=rel_stubs,
        sessions=session_stubs,
    )


@router.get("/{campaign_id}/lore/{entry_id}/versions")
async def list_lore_versions(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db),
) -> list:
    """Return edit history for a lore entry (GM only), newest first."""
    entry = await lore_service.get_lore_entry(db, entry_id, campaign_id)
    if entry is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lore entry not found")
    versions = await lore_service.list_lore_versions(db, entry_id)
    return [
        {
            "id": str(v.id),
            "entry_type": v.entry_type,
            "title": v.title,
            "body": v.body,
            "edited_by": str(v.edited_by) if v.edited_by else None,
            "created_at": v.created_at.isoformat(),
        }
        for v in versions
    ]


@router.patch("/{campaign_id}/lore/{entry_id}", response_model=LoreEntryResponse)
async def update_lore_entry(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    data: LoreEntryUpdate,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db),
) -> LoreEntryResponse:
    """Update a lore entry (GM only)."""
    from app.models.lore_entry import LoreType
    entry = await lore_service.get_lore_entry(db, entry_id, campaign_id)
    if entry is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lore entry not found")
    updates = data.model_dump(exclude_unset=True)
    session_appearance_ids = updates.pop("session_appearance_ids", None)
    if "entry_type" in updates:
        try:
            updates["entry_type"] = LoreType(updates["entry_type"])
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid entry_type. Must be one of: {[t.value for t in LoreType]}",
            )
    if updates:
        entry = await lore_service.update_lore_entry(db, entry, updates, editor_id=current_user.id)
    if session_appearance_ids is not None:
        await lore_service.set_session_appearances(db, entry.id, session_appearance_ids)
        entry = await lore_service.get_lore_entry(db, entry.id, campaign_id) or entry
    return _lore_response(entry, is_gm=True)


@router.delete(
    "/{campaign_id}/lore/{entry_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_lore_entry(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Delete a lore entry (GM only)."""
    entry = await lore_service.get_lore_entry(db, entry_id, campaign_id)
    if entry is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lore entry not found")
    await lore_service.delete_lore_entry(db, entry)


@router.post(
    "/{campaign_id}/lore/{entry_id}/image",
    status_code=status.HTTP_200_OK,
)
async def upload_lore_image(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    file: UploadFile = File(...),
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Upload an image file for a lore entry (GM only).

    Validates MIME type via file header, re-encodes through Pillow to strip
    EXIF and neutralise polyglot files, then saves to the media volume.
    Returns the public URL stored on the entry.
    """
    from app.models.lore_entry import LoreEntry
    from app.services.image_service import ImageError, save_uploaded_image

    entry = await lore_service.get_lore_entry(db, entry_id, campaign_id)
    if entry is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lore entry not found.")

    data = await file.read()
    try:
        image_url = save_uploaded_image(data, campaign_id, entry_id)
    except ImageError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))

    entry.image_url = image_url
    await db.commit()
    return {"image_url": image_url}


class _ImageFromUrlRequest(BaseModel):
    url: str


@router.post(
    "/{campaign_id}/lore/{entry_id}/image/from-url",
    status_code=status.HTTP_200_OK,
)
async def import_lore_image_from_url(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    body: _ImageFromUrlRequest,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Fetch a remote image by URL and store it for a lore entry (GM only).

    Only https:// URLs are accepted. The resolved IP is checked against an
    SSRF blocklist (RFC 1918, loopback, link-local) both before and after
    the request to guard against DNS rebinding. The downloaded bytes go
    through the same Pillow re-encode pipeline as file uploads.
    Returns the public URL stored on the entry.
    """
    from app.services.image_service import ImageError, import_image_from_url

    entry = await lore_service.get_lore_entry(db, entry_id, campaign_id)
    if entry is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lore entry not found.")

    try:
        image_url = await import_image_from_url(body.url, campaign_id, entry_id)
    except ImageError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))

    entry.image_url = image_url
    await db.commit()
    return {"image_url": image_url}


@router.delete(
    "/{campaign_id}/lore/{entry_id}/image",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_lore_image(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Remove the stored image for a lore entry (GM only)."""
    from app.services.image_service import delete_image

    entry = await lore_service.get_lore_entry(db, entry_id, campaign_id)
    if entry is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lore entry not found.")

    delete_image(campaign_id, entry_id)
    entry.image_url = None
    await db.commit()


@router.post("/{campaign_id}/lore/{entry_id}/approve", response_model=LoreEntryResponse)
async def approve_lore_entry(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db),
) -> LoreEntryResponse:
    """Approve a bot-proposed lore entry, making it visible to all members (GM only)."""
    from app.models.lore_entry import LoreEntry
    from sqlalchemy import select as sel
    from sqlalchemy.orm import selectinload
    entry = await db.scalar(
        sel(LoreEntry)
        .options(selectinload(LoreEntry.session_appearances))
        .where(
            LoreEntry.id == entry_id,
            LoreEntry.campaign_id == campaign_id,
            LoreEntry.proposed_by_bot == True,  # noqa: E712
        )
    )
    if entry is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Proposal not found")
    approved = await lore_service.approve_lore_proposal(db, entry)
    if not hasattr(approved, "session_appearances") or approved.session_appearances is None:
        approved = await lore_service.get_lore_entry(db, approved.id, campaign_id) or approved
    return _lore_response(approved, is_gm=True)


@router.post(
    "/{campaign_id}/lore/{entry_id}/regenerate-summary",
    status_code=status.HTTP_202_ACCEPTED,
)
async def regenerate_lore_summary(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Trigger an LLM summary regeneration for a lore entry (GM only)."""
    entry = await lore_service.get_lore_entry(db, entry_id, campaign_id)
    if entry is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lore entry not found")
    from app.tasks.reminder_tasks import generate_lore_entry_summary
    generate_lore_entry_summary.delay(str(entry_id))
    return {"status": "queued"}


# ── Campaign storyline ──────────────────────────────────────────────────────────


class StorylineResponse(BaseModel):
    id: uuid.UUID
    campaign_id: uuid.UUID
    body: str | None
    last_updated_session_id: uuid.UUID | None
    generated_at: datetime | None
    updated_at: datetime

    model_config = {"from_attributes": True}


class StorylineUpdate(BaseModel):
    body: str | None = None


@router.get("/{campaign_id}/storyline", response_model=StorylineResponse)
async def get_storyline(
    campaign_id: uuid.UUID,
    _: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db),
) -> StorylineResponse:
    """Return the campaign storyline (all members)."""
    from sqlalchemy import select as sel
    from app.models.campaign_storyline import CampaignStoryline

    storyline = await db.scalar(
        sel(CampaignStoryline).where(CampaignStoryline.campaign_id == campaign_id)
    )
    if storyline is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No storyline yet.")
    return StorylineResponse.model_validate(storyline)


@router.patch("/{campaign_id}/storyline", response_model=StorylineResponse)
async def patch_storyline(
    campaign_id: uuid.UUID,
    body: StorylineUpdate,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db),
) -> StorylineResponse:
    """GM manual edit of the storyline body."""
    from sqlalchemy import select as sel
    from app.models.campaign_storyline import CampaignStoryline

    storyline = await db.scalar(
        sel(CampaignStoryline).where(CampaignStoryline.campaign_id == campaign_id)
    )
    if storyline is None:
        storyline = CampaignStoryline(campaign_id=campaign_id)
        db.add(storyline)
        await db.flush()

    if body.body is not None:
        storyline.body = body.body
    await db.commit()
    await db.refresh(storyline)
    return StorylineResponse.model_validate(storyline)


@router.post("/{campaign_id}/storyline/regenerate", status_code=status.HTTP_202_ACCEPTED)
async def regenerate_storyline(
    campaign_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Trigger a full storyline regeneration from scratch (GM only).

    Finds the most recently completed or confirmed session with a summary and
    queues the task with full_regenerate=True so the task rebuilds the entire
    narrative.
    """
    from sqlalchemy import select as sel
    from app.models.session import Session, SessionStatus

    latest = await db.scalar(
        sel(Session)
        .where(
            Session.campaign_id == campaign_id,
            Session.status.in_([SessionStatus.completed, SessionStatus.confirmed]),
            Session.summary.isnot(None),
        )
        .order_by(Session.confirmed_time.desc().nulls_last(), Session.created_at.desc())
        .limit(1)
    )
    if latest is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No sessions with summaries found.",
        )

    from app.tasks.reminder_tasks import update_campaign_storyline
    update_campaign_storyline.apply_async(
        args=[str(latest.id)],
        kwargs={"full_regenerate": True},
    )
    return {"detail": "Full storyline regeneration queued."}


@router.post("/{campaign_id}/storyline/append", status_code=status.HTTP_202_ACCEPTED)
async def append_storyline_chapter(
    campaign_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Append the next unincorporated session as a new chapter (GM only)."""
    from sqlalchemy import select as sel
    from app.models.session import Session, SessionStatus
    from app.models.campaign_storyline import CampaignStoryline

    storyline = await db.scalar(
        sel(CampaignStoryline).where(CampaignStoryline.campaign_id == campaign_id)
    )

    # Find the latest completed or confirmed session with a summary.
    latest = await db.scalar(
        sel(Session)
        .where(
            Session.campaign_id == campaign_id,
            Session.status.in_([SessionStatus.completed, SessionStatus.confirmed]),
            Session.summary.isnot(None),
        )
        .order_by(Session.confirmed_time.desc().nulls_last(), Session.created_at.desc())
        .limit(1)
    )
    if latest is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No sessions with summaries found.",
        )

    from app.tasks.reminder_tasks import update_campaign_storyline
    update_campaign_storyline.delay(str(latest.id))
    return {"detail": "Storyline chapter append queued."}


# ── Campaign export ─────────────────────────────────────────────────────────────

def _safe_filename(text: str, max_len: int = 60) -> str:
    """Sanitise a string for use as a filename component."""
    text = re.sub(r"[^\w\s\-]", "", text, flags=re.UNICODE).strip()
    text = re.sub(r"[\s]+", "_", text)
    return text[:max_len] or "untitled"


@router.get("/{campaign_id}/export")
async def export_campaign(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    """Download a zip archive of all campaign data (GM only)."""
    from sqlalchemy import select as sel
    from app.models.campaign import Campaign, CampaignMember
    from app.models.session import Session, SessionStatus
    from app.models.session_note import SessionNote, NoteVisibility
    from app.models.milestone import Milestone
    from app.models.lore_entry import LoreEntry
    from app.models.user import User as UserModel

    campaign = await db.scalar(sel(Campaign).where(Campaign.id == campaign_id))
    if campaign is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Campaign not found")

    # Fetch all data in parallel-friendly sequential queries.
    sessions = list(
        (
            await db.execute(
                sel(Session)
                .where(
                    Session.campaign_id == campaign_id,
                    Session.status != SessionStatus.cancelled,
                )
                .order_by(Session.confirmed_time.nulls_last(), Session.created_at)
            )
        ).scalars().all()
    )

    session_ids = [s.id for s in sessions]

    # Public notes keyed by session_id.
    public_notes: dict[uuid.UUID, list[SessionNote]] = {}
    if session_ids:
        note_rows = list(
            (
                await db.execute(
                    sel(SessionNote).where(
                        SessionNote.session_id.in_(session_ids),
                        SessionNote.visibility == NoteVisibility.public,
                    )
                )
            ).scalars().all()
        )
        for note in note_rows:
            public_notes.setdefault(note.session_id, []).append(note)

    milestones = list(
        (
            await db.execute(
                sel(Milestone)
                .where(Milestone.campaign_id == campaign_id)
                .order_by(Milestone.milestone_date.nulls_last(), Milestone.created_at)
            )
        ).scalars().all()
    )

    lore_entries = list(
        (
            await db.execute(
                sel(LoreEntry)
                .where(
                    LoreEntry.campaign_id == campaign_id,
                    LoreEntry.proposed_by_bot == False,  # noqa: E712
                )
                .order_by(LoreEntry.entry_type, LoreEntry.title)
            )
        ).scalars().all()
    )

    members_rows = list(
        (
            await db.execute(
                sel(CampaignMember, UserModel)
                .join(UserModel, UserModel.id == CampaignMember.user_id)
                .where(CampaignMember.campaign_id == campaign_id)
                .order_by(CampaignMember.role, UserModel.display_name)
            )
        ).all()
    )

    # ── Build zip in memory ───────────────────────────────────────────────────
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:

        # README.md
        readme_lines = [
            f"# {campaign.name}",
            "",
        ]
        if campaign.game_system:
            readme_lines.append(f"**System:** {campaign.game_system}  ")
        if campaign.description:
            readme_lines += ["", campaign.description, ""]
        readme_lines += [
            "",
            f"Exported from Quest Board — {len(sessions)} session(s), "
            f"{len(lore_entries)} wiki entry/entries, {len(milestones)} milestone(s).",
        ]
        zf.writestr("README.md", "\n".join(readme_lines))

        # sessions/<date>_<title>.md
        for s in sessions:
            date_prefix = (
                s.confirmed_time.strftime("%Y-%m-%d") if s.confirmed_time else "undated"
            )
            fname = f"sessions/{date_prefix}_{_safe_filename(s.title or 'untitled')}.md"

            lines = [f"# {s.title or 'Untitled Session'}"]
            if s.confirmed_time:
                lines.append(f"\n**Date:** {s.confirmed_time.strftime('%Y-%m-%d %H:%M UTC')}")
            lines.append(f"**Status:** {s.status.value}")
            if s.summary:
                lines += ["", "## Summary", "", s.summary]
            if s.transcript:
                lines += ["", "## Transcript", "", s.transcript]
            notes_for_session = public_notes.get(s.id, [])
            if notes_for_session:
                lines += ["", "## GM Notes", ""]
                for note in notes_for_session:
                    lines.append(f"- {note.content}")
            zf.writestr(fname, "\n".join(lines))

        # wiki/<type>_<title>.md
        for entry in lore_entries:
            fname = f"wiki/{entry.entry_type}_{_safe_filename(entry.title)}.md"
            lines = [
                f"# {entry.title}",
                f"\n**Type:** {entry.entry_type}",
                "",
                entry.body or "",
            ]
            zf.writestr(fname, "\n".join(lines))

        # milestones.md
        if milestones:
            lines = ["# Milestones", ""]
            for m in milestones:
                icon = f"{m.icon} " if m.icon else ""
                date_str = ""
                if m.milestone_date:
                    date_str = f" — {m.milestone_date.strftime('%Y-%m-%d')}"
                lines.append(f"## {icon}{m.title}{date_str}")
                if m.description:
                    lines += ["", m.description]
                lines.append("")
            zf.writestr("milestones.md", "\n".join(lines))

        # members.md
        if members_rows:
            lines = ["# Campaign Members", ""]
            for member, user_obj in members_rows:
                display_name = user_obj.effective_display_name
                role_label = "GM" if member.role == "gm" else "Player"
                char_info = f" — *{member.character_name}*" if member.character_name else ""
                lines.append(f"- **{display_name}** ({role_label}){char_info}")
                if member.character_sheet_url:
                    lines.append(f"  - Sheet: {member.character_sheet_url}")
            zf.writestr("members.md", "\n".join(lines))

    buf.seek(0)
    safe_name = _safe_filename(campaign.name)
    filename = f"{safe_name}_export.zip"
    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
