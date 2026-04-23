"""Lore relationship business logic."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.lore_entry import LoreEntry, LoreRelationship


async def list_relationships(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID | None = None,
    approved_only: bool = True,
) -> list[LoreRelationship]:
    """Return relationships for a campaign, optionally filtered to a single entry (either direction)."""
    q = select(LoreRelationship).where(LoreRelationship.campaign_id == campaign_id)
    if approved_only:
        q = q.where(LoreRelationship.proposed_by_bot == False)  # noqa: E712
    if entry_id is not None:
        from sqlalchemy import or_
        q = q.where(
            or_(
                LoreRelationship.from_entry_id == entry_id,
                LoreRelationship.to_entry_id == entry_id,
            )
        )
    q = q.order_by(LoreRelationship.created_at)
    result = await db.execute(q)
    return list(result.scalars().all())


async def list_bot_proposals(
    db: AsyncSession,
    campaign_id: uuid.UUID,
) -> list[LoreRelationship]:
    """Return pending bot-proposed relationships for a campaign (GM view only)."""
    result = await db.execute(
        select(LoreRelationship)
        .where(
            LoreRelationship.campaign_id == campaign_id,
            LoreRelationship.proposed_by_bot == True,  # noqa: E712
        )
        .order_by(LoreRelationship.bot_proposed_at, LoreRelationship.created_at)
    )
    return list(result.scalars().all())


async def get_relationship(
    db: AsyncSession,
    relationship_id: uuid.UUID,
    campaign_id: uuid.UUID,
) -> LoreRelationship | None:
    return await db.scalar(
        select(LoreRelationship).where(
            LoreRelationship.id == relationship_id,
            LoreRelationship.campaign_id == campaign_id,
        )
    )


async def create_relationship(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    from_entry_id: uuid.UUID,
    to_entry_id: uuid.UUID,
    relation_label: str,
    inverse_label: str | None,
    creator_id: uuid.UUID | None = None,
) -> LoreRelationship:
    rel = LoreRelationship(
        campaign_id=campaign_id,
        from_entry_id=from_entry_id,
        to_entry_id=to_entry_id,
        relation_label=relation_label.strip(),
        inverse_label=inverse_label.strip() if inverse_label else None,
        created_by=creator_id,
    )
    db.add(rel)
    await db.commit()
    await db.refresh(rel)
    return rel


async def update_relationship(
    db: AsyncSession,
    rel: LoreRelationship,
    updates: dict,
) -> LoreRelationship:
    for key, value in updates.items():
        setattr(rel, key, value)
    await db.commit()
    await db.refresh(rel)
    return rel


async def delete_relationship(db: AsyncSession, rel: LoreRelationship) -> None:
    await db.delete(rel)
    await db.commit()


async def approve_relationship_proposal(
    db: AsyncSession,
    rel: LoreRelationship,
) -> LoreRelationship:
    rel.proposed_by_bot = False
    rel.bot_proposed_at = None
    await db.commit()
    await db.refresh(rel)
    return rel


async def create_bot_relationship_proposals(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    session_id: uuid.UUID,
    proposals: list[dict],
) -> list[LoreRelationship]:
    """Persist bot-proposed relationships, skipping exact duplicates of approved ones.

    Each proposal dict: {from_entry_id, to_entry_id, relation_label, inverse_label (optional)}
    """
    # Load approved relationships to deduplicate.
    existing = await list_relationships(db, campaign_id, approved_only=True)
    existing_keys = {
        (str(r.from_entry_id), str(r.to_entry_id), r.relation_label.lower().strip())
        for r in existing
    }

    now = datetime.now(timezone.utc)
    created = []
    for p in proposals:
        from_id = p.get("from_entry_id")
        to_id = p.get("to_entry_id")
        label = (p.get("relation_label") or "").strip()
        if not from_id or not to_id or not label:
            continue
        key = (str(from_id), str(to_id), label.lower())
        if key in existing_keys:
            continue
        existing_keys.add(key)
        rel = LoreRelationship(
            campaign_id=campaign_id,
            from_entry_id=from_id,
            to_entry_id=to_id,
            relation_label=label,
            inverse_label=(p.get("inverse_label") or "").strip() or None,
            proposed_by_bot=True,
            bot_proposed_at=now,
        )
        db.add(rel)
        created.append(rel)

    if created:
        await db.commit()
        for r in created:
            await db.refresh(r)

    return created
