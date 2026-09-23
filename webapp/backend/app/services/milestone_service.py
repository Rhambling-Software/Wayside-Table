"""Campaign milestone business logic."""

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.milestone import Milestone
from app.models.npc import NPC, NPCAppearance


@dataclass(frozen=True)
class Reappearance:
    """An NPC turning up again — a milestone with no row behind it.

    Not every milestone is a ``Milestone``. When an NPC appears in a second (or
    third) session, that is a thing that happened to the campaign and it is
    listed with the milestones, generated on read from the appearance rows. It
    has no primary key, nobody wrote it and nobody can edit it — which is
    exactly what ``IS-359`` means by a generated milestone.

    Returned as this small dataclass rather than as a half-built response so
    each surface can decide what a generated entry looks like in its own shape:
    the milestones list has always given it the *session's* id and a
    ``now()`` timestamp, and the timeline (#729) must do neither.
    """

    npc_id: uuid.UUID
    npc_name: str
    session_id: uuid.UUID


async def list_reappearances(
    db: AsyncSession, campaign_id: uuid.UUID
) -> list[Reappearance]:
    """Every repeat appearance by every NPC in this campaign.

    Two queries whatever the number of NPCs (#96): the NPCs, then all of their
    appearances at once, ordered by ``(npc_id, created_at)`` so each NPC's
    appearances arrive in the order they were recorded — which is what makes
    "all but the first" mean what it says.
    """
    npcs = (
        (await db.execute(select(NPC).where(NPC.campaign_id == campaign_id)))
        .scalars()
        .all()
    )
    npc_ids = [npc.id for npc in npcs]
    if not npc_ids:
        return []

    by_npc: dict[uuid.UUID, list[NPCAppearance]] = {}
    appearances = (
        (
            await db.execute(
                select(NPCAppearance)
                .where(NPCAppearance.npc_id.in_(npc_ids))
                .order_by(NPCAppearance.npc_id, NPCAppearance.created_at)
            )
        )
        .scalars()
        .all()
    )
    for appearance in appearances:
        by_npc.setdefault(appearance.npc_id, []).append(appearance)

    return [
        Reappearance(npc_id=npc.id, npc_name=npc.name, session_id=appearance.session_id)
        for npc in npcs
        # Skip the first appearance; every later one is a reappearance.
        for appearance in by_npc.get(npc.id, [])[1:]
    ]


async def list_milestones(db: AsyncSession, campaign_id: uuid.UUID) -> list[Milestone]:
    result = await db.execute(
        select(Milestone)
        .where(Milestone.campaign_id == campaign_id)
        .order_by(
            Milestone.milestone_date.desc().nulls_first(),
            Milestone.created_at.desc(),
        )
    )
    return list(result.scalars().all())


async def create_milestone(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    creator_id: uuid.UUID,
    title: str,
    description: str | None,
    session_id: uuid.UUID | None,
    milestone_date: datetime | None,
    icon: str | None = None,
) -> Milestone:
    milestone = Milestone(
        campaign_id=campaign_id,
        created_by=creator_id,
        title=title,
        description=description,
        session_id=session_id,
        milestone_date=milestone_date,
        icon=icon,
    )
    db.add(milestone)
    await db.commit()
    await db.refresh(milestone)
    return milestone


async def update_milestone(
    db: AsyncSession,
    milestone: Milestone,
    updates: dict,
) -> Milestone:
    """Apply a partial update to a milestone.

    Only keys present in `updates` are written — callers should build this
    dict with `model_dump(exclude_unset=True)` so unmentioned fields are
    never touched.  Passing a key with value `None` explicitly sets that
    column to NULL (e.g. to unlink a session).
    """
    for key, value in updates.items():
        setattr(milestone, key, value)
    await db.commit()
    await db.refresh(milestone)
    return milestone


async def delete_milestone(db: AsyncSession, milestone: Milestone) -> None:
    await db.delete(milestone)
    await db.commit()
