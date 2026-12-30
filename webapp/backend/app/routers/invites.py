"""Invite landing — the one endpoint a `/join/<code>` link can call before login.

Deliberately unauthenticated, which makes it the odd one out under `/api`.  It
has to be: the whole point of a shareable invite link (#387) is that a player
who has never signed in can open it and be told what they have been invited
*to* before deciding whether to create an account.  Asking them to authenticate
first and explaining afterwards is the flow this replaces.

The security model is the same as the public analytics share link
(`app/routers/public.py`): **the code is the secret**.  So this endpoint

  * answers with only what the landing page has to render — no member list,
    no session history, no Discord IDs, no GM email. `records_sessions`
    (#728, IS-196) is a bare boolean for the same reason: it says *whether*
    a session could be recorded, never anything about what was;
  * reveals a campaign **only for an invite that could be redeemed right now**
    (#643).  Unknown, revoked, expired and used-up invites, and invites into a
    trashed or archived campaign, all get the same 404 and the same sentence.
    "This invite expired" would confirm the link once worked, and "this campaign
    is archived" would name a campaign to whoever holds an old link — which is
    why the `archived` flag #387 returned is gone;
  * is rate-limited, so the code space cannot be walked.

What "redeemable" means is decided by `invite_service`, the same code the join
itself runs, so the preview cannot promise a join that would then be refused.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.limiter import limiter
from app.models.campaign import CampaignMember, MemberRole
from app.models.user import User
from app.services import invite_service, settings_service

router = APIRouter()


class InvitePreview(BaseModel):
    """The least a landing page needs to say "you've been invited to X by Y"."""

    campaign_id: uuid.UUID
    campaign_name: str
    # None when the campaign has somehow lost its GM (the sole-GM guards make
    # that hard, not impossible) — the page then drops the "by …" clause.
    gm_display_name: str | None
    member_count: int
    # None when the campaign has never set a system — the drawing's first meta
    # word (PUB-3, IS-196).
    game_system: str | None
    # True only when this campaign *could* record: a Discord server is
    # connected *and* this instance has a bot token configured. Anything
    # looser would tell a stranger the table records when it has no way to.
    records_sessions: bool


@router.get("/{code}", response_model=InvitePreview)
@limiter.limit("30/minute")
async def preview_invite(
    request: Request,
    code: str,
    db: AsyncSession = Depends(get_db, scope="function"),
) -> InvitePreview:
    """Resolve an invite code to the campaign it opens.  No authentication."""
    found = await invite_service.find_redeemable_invite(db, code)
    if found is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=invite_service.DEAD_INVITE_MESSAGE,
        )
    _invite, campaign = found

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

    # D139/A2: there is no instance-wide Discord token any more. A campaign
    # records sessions if it has a connected guild and a bot is actually
    # configured to talk to — the token used to stand in for "a bot exists",
    # and never proved the bot could reach Discord at all (headline 2).
    # Or if there is a server to transcribe with: a GM can then record the room,
    # or upload a recording, with no Discord at all (#1151).
    # And never while AI features are off (#1857).
    records_sessions = (
        await settings_service.get_whisper_config(db, campaign.id) is not None
    )
    if not records_sessions and campaign.guild_id and campaign.ai_enabled:
        records_sessions = bool(await settings_service.get_bot_url(db))

    return InvitePreview(
        campaign_id=campaign.id,
        campaign_name=campaign.name,
        gm_display_name=gm.effective_display_name if gm else None,
        member_count=member_count,
        game_system=campaign.game_system or None,
        records_sessions=records_sessions,
    )
