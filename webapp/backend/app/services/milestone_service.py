"""Campaign milestone business logic."""

import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from types import SimpleNamespace

from app.models.milestone import Milestone
from app.models.npc import NPC, NPCAppearance
from app.models.session import Session


async def list_milestones(db: AsyncSession, campaign_id: uuid.UUID) -> list[Milestone]:
    """Return manual milestones plus generated recurring-NPC milestones."""
    result = await db.execute(
        select(Milestone)
        .where(Milestone.campaign_id == campaign_id)
        .order_by(
            Milestone.milestone_date.desc().nulls_first(),
            Milestone.created_at.desc(),
        )
    )
    manual = list(result.scalars().all())

    npc_rows = list(
        (
            await db.execute(
                select(NPC, Session)
                .join(NPCAppearance, NPCAppearance.npc_id == NPC.id)
                .join(Session, Session.id == NPCAppearance.session_id)
                .where(NPC.campaign_id == campaign_id)
                .order_by(Session.confirmed_time, Session.created_at)
            )
        ).all()
    )
    appearances_by_npc: dict[uuid.UUID, list[Session]] = {}
    npc_names: dict[uuid.UUID, str] = {}
    for npc, session in npc_rows:
        appearances_by_npc.setdefault(npc.id, []).append(session)
        npc_names[npc.id] = npc.name

    generated = []
    for npc_id, sessions in appearances_by_npc.items():
        unique_sessions = []
        seen = set()
        for session in sessions:
            if session.id in seen:
                continue
            seen.add(session.id)
            unique_sessions.append(session)
        if len(unique_sessions) < 2:
            continue
        first_session = unique_sessions[0]
        for index, trigger_session in enumerate(unique_sessions[1:], start=2):
            milestone_dt = trigger_session.confirmed_time or trigger_session.created_at
            generated.append(
                SimpleNamespace(
                    id=f"npc-repeat:{npc_id}:{trigger_session.id}",
                    campaign_id=campaign_id,
                    title=f"{npc_names[npc_id]} reappeared",
                    description=(
                        f"First seen in {first_session.title or 'an earlier session'}, "
                        f"then appeared again in {trigger_session.title or 'a later session'} "
                        f"(appearance #{index})."
                    ),
                    session_id=trigger_session.id,
                    created_by=None,
                    created_at=milestone_dt,
                    milestone_date=milestone_dt,
                    icon="scroll",
                    generated=True,
                    source_npc_id=npc_id,
                )
            )

    combined = manual + generated
    combined.sort(
        key=lambda m: (
            getattr(m, "milestone_date", None) is not None,
            getattr(m, "milestone_date", None) or getattr(m, "created_at", None),
            getattr(m, "created_at", None),
        ),
        reverse=True,
    )
    return combined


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
