"""The Foundry connection's HTTP and WebSocket surface (#5, #6).

Mounted at ``/api``. The campaign routes are Quest Board's own pages; the three
``/foundry/...`` routes are the module's: its manifest and zip are public (a
Foundry server downloads them with no cookie), and the socket authenticates by
token, not by cookie. Contract: ``docs/design/foundry-connection.md``.
"""

import json
import logging
import uuid

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Request,
    Response,
    WebSocket,
    status,
)
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import (
    _reject_if_trashed,
    get_current_user,
    is_campaign_owner,
    require_gm,
    require_owner,
)
from app.database import get_db
from app.limiter import limiter
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.foundry import FoundryToken
from app.models.user import User
from app.services import foundry_link

logger = logging.getLogger(__name__)

router = APIRouter()


# ── Campaign routes ──────────────────────────────────────────────────────────


@router.get("/campaigns/{campaign_id}/foundry")
async def get_foundry_status(
    campaign_id: uuid.UUID,
    user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    campaign = await db.get(Campaign, campaign_id)
    return await foundry_link.build_status(
        db,
        foundry_link.redis_client(),
        campaign_id,
        can_unpair=is_campaign_owner(campaign, user),
    )


@router.post(
    "/campaigns/{campaign_id}/foundry/pairing-code",
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("10/minute")
async def create_pairing_code(
    request: Request,
    campaign_id: uuid.UUID,
    user: User = Depends(require_gm),
) -> dict:
    try:
        code, expires = await foundry_link.create_pairing_code(
            foundry_link.redis_client(), campaign_id, user.id
        )
    except (RedisError, RuntimeError):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Could not make a pairing code just now. Try again in a moment.",
        )
    return {"code": code, "expires_at": expires.isoformat()}


@router.delete(
    "/campaigns/{campaign_id}/foundry/gms/{token_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_foundry_gm(
    campaign_id: uuid.UUID,
    token_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """The campaign's owner, or the Quest Board user whose code paired this GM."""
    await _reject_if_trashed(db, campaign_id)
    campaign = await db.get(Campaign, campaign_id)
    owner = is_campaign_owner(campaign, user)
    if not owner:
        is_gm = (
            await db.execute(
                select(CampaignMember).where(
                    CampaignMember.campaign_id == campaign_id,
                    CampaignMember.user_id == user.id,
                    CampaignMember.role == MemberRole.gm,
                )
            )
        ).scalar_one_or_none() is not None
        if not is_gm:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="GM role required for this campaign",
            )

    token = (
        await db.execute(
            select(FoundryToken).where(
                FoundryToken.id == token_id,
                FoundryToken.campaign_id == campaign_id,
                FoundryToken.revoked_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if token is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="That GM isn't paired"
        )
    if not owner and token.paired_by_user_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the campaign's owner, or the person who paired this GM, can remove them",
        )
    await foundry_link.revoke_token(db, token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "/campaigns/{campaign_id}/foundry", status_code=status.HTTP_204_NO_CONTENT
)
async def unpair_foundry_world(
    campaign_id: uuid.UUID,
    _owner: User = Depends(require_owner),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    await foundry_link.unpair_world(db, campaign_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ── The module, served per server (D334) ─────────────────────────────────────


@router.get("/foundry/module.json")
async def foundry_manifest() -> Response:
    return Response(
        content=json.dumps(foundry_link.build_manifest(), indent=2),
        media_type="application/json",
    )


@router.get("/foundry/quest-board.zip")
async def foundry_zip() -> Response:
    return Response(
        content=foundry_link.build_module_zip(),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="quest-board.zip"'},
    )


# ── The socket ───────────────────────────────────────────────────────────────


@router.websocket("/foundry/ws")
async def foundry_socket(websocket: WebSocket) -> None:
    """Any Origin is accepted and recorded; the token is the authentication."""
    await websocket.accept()
    logger.info(
        "Foundry socket opened (origin=%s)", websocket.headers.get("origin", "none")
    )
    session = foundry_link.FoundrySession(
        websocket,
        session_factory=websocket.app.state.foundry_session_factory,
        redis=foundry_link.redis_client(),
        origin=websocket.headers.get("origin"),
    )
    await session.run()
