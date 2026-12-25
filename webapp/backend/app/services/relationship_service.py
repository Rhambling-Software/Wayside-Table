"""Lore relationship business logic."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.audience import AUDIENCE_CHOSEN, AUDIENCE_GM, AUDIENCE_TABLE
from app.models.lore_entry import (
    LoreEntry,
    LoreRelationship,
    LoreRelationshipAudiencePerson,
)
from app.services.audience_service import (
    Audience,
    PeopleTable,
    Viewer,
    audience_of,
    sql_can_see,
)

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
        keys.add(
            (str(to_entry_id), str(from_entry_id), _normalise_label(inverse_label))
        )
    return {key for key in keys if key[2]}


# ── Who sees a relationship (lane 8 PR 2a) ───────────────────────────────────

#: The relationship's people table, for :func:`sql_can_see`.
PEOPLE = PeopleTable(model=LoreRelationshipAudiencePerson, owner="relationship_id")


def relationship_audience(rel: LoreRelationship) -> Audience:
    """The relationship's own audience (``audience_people`` loaded; the
    queries here load it). Unloaded, a ``chosen`` one fails closed."""
    kind = getattr(rel, "audience_kind", None) or AUDIENCE_TABLE
    people = rel.__dict__.get("audience_people")
    if people is None and kind == AUDIENCE_CHOSEN:
        return Audience(AUDIENCE_GM)
    return audience_of(
        kind, rel.audience_user_id, people or (), party_id=rel.audience_party_id
    )


async def set_relationship_audience(
    db: AsyncSession, rel: LoreRelationship, audience: Audience
) -> None:
    """Store *audience* on the relationship. The caller commits."""
    rel.audience_kind = audience.kind
    rel.audience_user_id = audience.user_id
    rel.audience_party_id = audience.party_id
    await db.execute(
        delete(LoreRelationshipAudiencePerson).where(
            LoreRelationshipAudiencePerson.relationship_id == rel.id
        )
    )
    for user_id in sorted(audience.user_ids):
        db.add(LoreRelationshipAudiencePerson(relationship_id=rel.id, user_id=user_id))
    for character_id in sorted(audience.character_ids):
        db.add(
            LoreRelationshipAudiencePerson(
                relationship_id=rel.id, character_id=character_id
            )
        )


async def load(db: AsyncSession, relationship_id: uuid.UUID) -> LoreRelationship | None:
    """A relationship with its people loaded, fresh from the database."""
    return await db.scalar(
        select(LoreRelationship)
        .options(selectinload(LoreRelationship.audience_people))
        .where(LoreRelationship.id == relationship_id)
        .execution_options(populate_existing=True)
    )


async def list_relationships(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID | None = None,
    approved_only: bool = True,
    viewer: Viewer | None = None,
) -> list[LoreRelationship]:
    """Return relationships for a campaign, optionally filtered to a single entry (either direction).

    With *viewer*, only those inside the relationship's own audience (one
    query); the caller still checks both pages.
    """
    q = (
        select(LoreRelationship)
        .options(selectinload(LoreRelationship.audience_people))
        .where(LoreRelationship.campaign_id == campaign_id)
    )
    if viewer is not None:
        q = q.where(
            sql_can_see(
                viewer,
                kind=LoreRelationship.audience_kind,
                user_id=LoreRelationship.audience_user_id,
                party_id=LoreRelationship.audience_party_id,
                owner_id=LoreRelationship.id,
                people=PEOPLE,
            )
        )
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
        .options(selectinload(LoreRelationship.audience_people))
        .where(
            LoreRelationship.campaign_id == campaign_id,
            LoreRelationship.proposed_by_bot == True,  # noqa: E712
            # Neither end in the trash: its link would lead nowhere (#1599).
            ~select(LoreEntry.id)
            .where(
                LoreEntry.id.in_(
                    [LoreRelationship.from_entry_id, LoreRelationship.to_entry_id]
                ),
                LoreEntry.deleted_at.is_not(None),
            )
            .exists(),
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
        select(LoreRelationship)
        .options(selectinload(LoreRelationship.audience_people))
        .where(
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
    *,
    audience: Audience | None = None,
    start_session_id: uuid.UUID | None = None,
    end_session_id: uuid.UUID | None = None,
    suggested: bool = False,
) -> LoreRelationship:
    """A new relationship. *suggested* (a player, where players suggest)
    makes it a proposal in the GMs' queue rather than a relationship."""
    rel = LoreRelationship(
        campaign_id=campaign_id,
        from_entry_id=from_entry_id,
        to_entry_id=to_entry_id,
        relation_label=relation_label.strip(),
        inverse_label=inverse_label.strip() if inverse_label else None,
        created_by=creator_id,
        start_session_id=start_session_id,
        end_session_id=end_session_id,
        proposed_by_bot=suggested,
        bot_proposed_at=datetime.now(timezone.utc) if suggested else None,
    )
    db.add(rel)
    await db.flush()
    if audience is not None and audience.kind != AUDIENCE_TABLE:
        await set_relationship_audience(db, rel, audience)
    await db.commit()
    return await load(db, rel.id) or rel


async def update_relationship(
    db: AsyncSession,
    rel: LoreRelationship,
    updates: dict,
    *,
    audience: Audience | None = None,
) -> LoreRelationship:
    for key, value in updates.items():
        setattr(rel, key, value)
    if audience is not None:
        await set_relationship_audience(db, rel, audience)
    await db.commit()
    return await load(db, rel.id) or rel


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
    return await load(db, rel.id) or rel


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
