"""Invite landing — the one endpoint a `/join/<code>` link can call before login.

Deliberately unauthenticated, which makes it the odd one out under `/api`.  It
has to be: the whole point of a shareable invite link (#387) is that a player
who has never signed in can open it and be told what they have been invited
*to* before deciding whether to create an account.  Asking them to authenticate
first and explaining afterwards is the flow this replaces.

The security model is the same as the public analytics share link
(`app/routers/public.py`): **the code is the secret**.  So this endpoint

  * answers with the four things the landing page has to render and nothing
    else — no member list, no session history, no Discord IDs, no GM email;
  * returns 404 for anything it cannot resolve, including a soft-deleted
    campaign, so an old link cannot be used to confirm that a campaign once
    existed.  The join path was made to behave this way in #405; the preview
    has to match it, or it becomes the oracle the join path refuses to be;
  * is rate-limited, so the code space cannot be walked.

An archived campaign resolves and reports ``archived: true`` rather than 404.
It cannot accept the join that follows, and "this campaign is archived" is a
better answer for a player holding a real link than "no such invite".
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.limiter import limiter
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.user import User

router = APIRouter()


class InvitePreview(BaseModel):
    """The least a landing page needs to say "you've been invited to X by Y"."""

    campaign_id: uuid.UUID
    campaign_name: str
    # None when the campaign has somehow lost its GM (the sole-GM guards make
    # that hard, not impossible) — the page then drops the "by …" clause.
    gm_display_name: str | None
    member_count: int
    archived: bool


@router.get("/{code}", response_model=InvitePreview)
@limiter.limit("30/minute")
async def preview_invite(
    request: Request,
    code: str,
    db: AsyncSession = Depends(get_db),
) -> InvitePreview:
    """Resolve an invite code to the campaign it opens.  No authentication."""
    campaign = await db.scalar(
        select(Campaign).where(
            Campaign.invite_code == code,
            Campaign.deleted_at.is_(None),
        )
    )
    if campaign is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Invite not found"
        )

    member_count = (
        await db.scalar(
            select(func.count())
            .select_from(CampaignMember)
            .where(CampaignMember.campaign_id == campaign.id)
        )
    ) or 0

    # The founding GM, not "a GM": co-GMs are added later, and the name a player
    # recognises on an invite is whoever set the campaign up.
    gm = await db.scalar(
        select(User)
        .join(CampaignMember, CampaignMember.user_id == User.id)
        .where(
            CampaignMember.campaign_id == campaign.id,
            CampaignMember.role == MemberRole.gm,
        )
        .order_by(CampaignMember.joined_at, CampaignMember.user_id)
        .limit(1)
    )

    return InvitePreview(
        campaign_id=campaign.id,
        campaign_name=campaign.name,
        gm_display_name=gm.effective_display_name if gm else None,
        member_count=member_count,
        archived=campaign.is_archived,
    )
