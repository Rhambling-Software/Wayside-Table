"""Campaign NPC tracker business logic."""

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.npc import NPC, NPCAppearance
from app.models.session import Session


async def list_npcs(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    limit: int | None = None,
    offset: int = 0,
) -> list[NPC]:
    """Return NPCs for a campaign with their appearances loaded.

    When *limit* is given the query is paginated; ``NPC.id`` is a stable
    tiebreaker so pages never overlap or shuffle.
    """
    query = (
        select(NPC)
        .where(NPC.campaign_id == campaign_id)
        .options(selectinload(NPC.appearances))
        .order_by(NPC.name, NPC.id)
    )
    if limit is not None:
        query = query.limit(limit).offset(offset)
    result = await db.execute(query)
    return list(result.scalars().all())


async def count_npcs(db: AsyncSession, campaign_id: uuid.UUID) -> int:
    """Return the total number of NPCs in a campaign."""
    return int(
        await db.scalar(
            select(func.count()).select_from(NPC).where(NPC.campaign_id == campaign_id)
        )
        or 0
    )


async def _get_npc_with_appearances(db: AsyncSession, npc_id: uuid.UUID) -> NPC:
    result = await db.execute(
        select(NPC)
        .where(NPC.id == npc_id)
        .options(selectinload(NPC.appearances))
        .execution_options(populate_existing=True)
    )
    return result.scalar_one()


async def create_npc(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    creator_id: uuid.UUID,
    name: str,
    description: str | None,
    tags: list[str] | None,
    session_ids: list[uuid.UUID] | None,
) -> NPC:
    npc = NPC(
        campaign_id=campaign_id,
        created_by=creator_id,
        name=name,
        description=description,
        tags=tags or [],
    )
    db.add(npc)
    await db.flush()
    if session_ids:
        await _replace_appearances(db, npc, campaign_id, session_ids)
    await db.commit()
    return await _get_npc_with_appearances(db, npc.id)


async def update_npc(
    db: AsyncSession,
    npc: NPC,
    campaign_id: uuid.UUID,
    updates: dict,
) -> NPC:
    """Apply a partial update to an NPC, including appearance replacement."""
    session_ids = updates.pop("session_ids", None)
    if "tags" in updates and updates["tags"] is None:
        updates["tags"] = []
    for key, value in updates.items():
        setattr(npc, key, value)
    if session_ids is not None:
        await _replace_appearances(db, npc, campaign_id, session_ids)
    await db.commit()
    return await _get_npc_with_appearances(db, npc.id)


async def delete_npc(db: AsyncSession, npc: NPC) -> None:
    await db.delete(npc)
    await db.commit()


async def _replace_appearances(
    db: AsyncSession,
    npc: NPC,
    campaign_id: uuid.UUID,
    session_ids: list[uuid.UUID],
) -> None:
    cleaned_ids = list(dict.fromkeys(session_ids))
    if cleaned_ids:
        valid_sessions = list(
            (
                await db.execute(
                    select(Session.id).where(
                        Session.campaign_id == campaign_id,
                        Session.id.in_(cleaned_ids),
                    )
                )
            )
            .scalars()
            .all()
        )
        if len(valid_sessions) != len(cleaned_ids):
            raise ValueError(
                "One or more selected sessions do not belong to this campaign"
            )

    existing_rows = (
        (await db.execute(select(NPCAppearance).where(NPCAppearance.npc_id == npc.id)))
        .scalars()
        .all()
    )
    existing = {appearance.session_id: appearance for appearance in existing_rows}
    desired = set(cleaned_ids)
    for session_id, appearance in list(existing.items()):
        if session_id not in desired:
            await db.delete(appearance)
    for session_id in cleaned_ids:
        if session_id not in existing:
            db.add(NPCAppearance(npc_id=npc.id, session_id=session_id))
