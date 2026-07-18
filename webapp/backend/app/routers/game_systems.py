"""Game system registry API routes (#133).

Read-only endpoint listing the active game systems a campaign may link to
(``Campaign.game_system_id``). Any authenticated user may read the registry —
it carries no campaign-specific or sensitive data.
"""

import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.database import get_db
from app.models.user import User
from app.services import game_system_service

router = APIRouter()


class GameSystemListItem(BaseModel):
    id: uuid.UUID
    key: str
    name: str
    short_name: str
    publisher: str | None
    aliases: list[str]

    model_config = {"from_attributes": True}


@router.get("/game-systems", response_model=list[GameSystemListItem])
async def list_game_systems(
    _: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[GameSystemListItem]:
    """Return all active game systems in the registry."""
    return await game_system_service.list_active_systems(db)
