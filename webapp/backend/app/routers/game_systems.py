"""Game system registry API routes (#133).

Read-only endpoint listing the active game systems a campaign may link to
(``Campaign.game_system_id``). Any authenticated user may read the registry —
it carries no campaign-specific or sensitive data.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.database import get_db
from app.models.game_system import GameSystem
from app.models.user import User
from app.services import game_system_service, sheet_definitions_service

router = APIRouter()


class SheetOptionItem(BaseModel):
    key: str
    label: str
    hint: str | None = None
    default: bool = False


class GameSystemListItem(BaseModel):
    id: uuid.UUID
    key: str
    name: str
    short_name: str
    publisher: str | None
    aliases: list[str]
    #: The optional rules its character sheet offers a GM (#1513).
    sheet_options: list[SheetOptionItem] = []

    model_config = {"from_attributes": True}


class GameSystemSchemaResponse(BaseModel):
    system_id: uuid.UUID
    system_key: str
    version: int
    status: str
    definition: dict


@router.get("/game-systems", response_model=list[GameSystemListItem])
async def list_game_systems(
    _: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[GameSystemListItem]:
    """Return all active game systems in the registry, each with the optional
    rules its built-in character sheet offers (#1513)."""
    systems = await game_system_service.list_active_systems(db)
    options = _sheet_options_by_system()
    return [
        GameSystemListItem.model_validate(s).model_copy(
            update={"sheet_options": options.get(s.key, [])}
        )
        for s in systems
    ]


def _sheet_options_by_system() -> dict[str, list[SheetOptionItem]]:
    out: dict[str, list[SheetOptionItem]] = {}
    for f in sheet_definitions_service.builtin_files():
        if f.entity_kind != "character":
            continue
        declared = (f.definition or {}).get("options") or {}
        out[f.system_key] = [
            SheetOptionItem(
                key=k,
                label=str(v.get("label") or k),
                hint=v.get("hint"),
                default=bool(v.get("default")),
            )
            for k, v in declared.items()
            if isinstance(v, dict)
        ]
    return out


@router.get("/game-systems/{system_id}/schema", response_model=GameSystemSchemaResponse)
async def get_game_system_schema(
    system_id: uuid.UUID,
    _: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> GameSystemSchemaResponse:
    """Return the active stat schema for a game system, or 404 if none (#139).

    Consumed by the stat-block editor (#140). Self-heals the built-in schema
    rows (`get_active_schema` -> `ensure_builtin_schemas`) so a fresh install
    or test database always sees the seeded schemas.
    """
    schema = await game_system_service.get_active_schema(db, system_id)
    if schema is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="This game system has no stat schema.",
        )
    system = await db.get(GameSystem, system_id)
    return GameSystemSchemaResponse(
        system_id=system_id,
        system_key=system.key if system is not None else "",
        version=schema.version,
        status=schema.status,
        definition=schema.definition or {},
    )
