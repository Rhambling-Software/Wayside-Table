"""Questions about a campaign that several of its routes ask.

Part of what was one file, ``campaigns.py`` (#1669). No routes of its own.
"""

import uuid

from fastapi import HTTPException, status
from sqlalchemy import select as sel
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from app.services import ai_use
from app.models.campaign import CampaignMember, MemberRole
from app.models.session import Session


# ── GM Planning Workspace ──────────────────────────────────────────────────────


async def _run_session_or_404(
    db: AsyncSession, campaign_id: uuid.UUID, session_id: uuid.UUID | None
) -> uuid.UUID | None:
    """A run's optional session, which must be this campaign's."""
    if session_id is None:
        return None
    from app.models.session import Session as SessionModel

    owner = await db.scalar(
        sel(SessionModel.campaign_id).where(SessionModel.id == session_id)
    )
    if owner != campaign_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that session in this campaign.",
        )
    return session_id


# ── Party loot ledger, XP, and gold (#112) ─────────────────────────────────────
#
# Campaign-scoped CRUD, inline per the issue. Permission matrix:
#   * GM (member.role == gm): unrestricted create / update / delete.
#   * Player: read-only by default. Create is allowed only when the campaign's
#     ``players_can_add_loot`` flag is on. A player may only update / delete
#     (and transfer) entries they created themselves — never a GM's or another
#     player's entries.


async def _member_role(
    db: AsyncSession, campaign_id: uuid.UUID, user_id: uuid.UUID
) -> MemberRole | None:
    """Return the caller's role in the campaign, or None if not a member."""
    return await db.scalar(
        sel(CampaignMember.role).where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.user_id == user_id,
        )
    )


async def _validate_session_in_campaign(
    db: AsyncSession, campaign_id: uuid.UUID, *session_ids: uuid.UUID | None
) -> None:
    """Refuse a write that names a session this campaign doesn't have. A None
    is a session left out, and passes."""
    wanted = {session_id for session_id in session_ids if session_id is not None}
    if not wanted:
        return
    found = await db.scalars(
        sel(Session.id).where(
            Session.id.in_(wanted), Session.campaign_id == campaign_id
        )
    )
    if set(found) != wanted:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="That session isn't in this campaign.",
        )


async def require_llm(
    db: AsyncSession, campaign_id: uuid.UUID, feature: ai_use.Feature, user: User
) -> None:
    """Refuse before AI work is queued: 409 while AI features are off, 503 when
    the worker would skip or fail it for want of a model (#1820), and the
    add-on's refusal if it says no."""
    from app.services import settings_service

    llm_cfg = await settings_service.get_llm_config(db, campaign_id=campaign_id)
    await ai_use.ask(db, campaign_id, feature, llm_cfg, actor_id=user.id)
    if llm_cfg is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No LLM endpoint is set. An admin sets one in Admin → AI models.",
        )
