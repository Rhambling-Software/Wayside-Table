"""Lore relationship business logic."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.lore_entry import LoreEntry, LoreRelationship

_MAX_RELATIONSHIP_PROPOSALS_PER_SESSION = 12


def _normalise_label(value: str | None) -> str:
    return " ".join((value or "").lower().split())


def _relationship_keys(
    from_entry_id,
    to_entry_id,
    relation_label: str,
    inverse_label: str | None = None,
) -> set[tuple[str, str, str]]:
    keys = {
        (str(from_entry_id), str(to_entry_id), _normalise_label(relation_label)),
    }
    if inverse_label:
        keys.add((str(to_entry_id), str(from_entry_id), _normalise_label(inverse_label)))
    return {key for key in keys if key[2]}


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
    """Persist bot-proposed relationships, skipping duplicates of existing ones.

    Each proposal dict: {from_entry_id, to_entry_id, relation_label, inverse_label (optional)}
    """
    # Include pending bot proposals so reruns do not stack duplicates in the queue.
    existing = await list_relationships(db, campaign_id, approved_only=False)
    existing_keys: set[tuple[str, str, str]] = set()
    for rel in existing:
        existing_keys.update(
            _relationship_keys(
                rel.from_entry_id,
                rel.to_entry_id,
                rel.relation_label,
                rel.inverse_label,
            )
        )

    now = datetime.now(timezone.utc)
    created = []
    for p in proposals:
        from_id = p.get("from_entry_id")
        to_id = p.get("to_entry_id")
        label = (p.get("relation_label") or "").strip()
        if not from_id or not to_id or not label:
            continue
        inverse = (p.get("inverse_label") or "").strip() or None
        candidate_keys = _relationship_keys(from_id, to_id, label, inverse)
        if existing_keys.intersection(candidate_keys):
            continue
        if len(created) >= _MAX_RELATIONSHIP_PROPOSALS_PER_SESSION:
            break
        existing_keys.update(candidate_keys)
        rel = LoreRelationship(
            campaign_id=campaign_id,
            from_entry_id=from_id,
            to_entry_id=to_id,
            relation_label=label,
            inverse_label=inverse,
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
