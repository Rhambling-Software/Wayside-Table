import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.lore_entry import LoreEntry, LoreRelationship, LoreType
from app.services import relationship_service


async def test_create_bot_relationship_proposals_dedupes_pending_and_inverse(
    db: AsyncSession,
    campaign: Campaign,
):
    source = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Archivist Pell",
        body="A careful city archivist.",
    )
    target = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.organization,
        title="Ashen Circle",
        body="A secretive order.",
    )
    db.add_all([source, target])
    await db.flush()
    db.add(
        LoreRelationship(
            campaign_id=campaign.id,
            from_entry_id=source.id,
            to_entry_id=target.id,
            relation_label="member of",
            inverse_label="has member",
            proposed_by_bot=True,
        )
    )
    await db.flush()

    created = await relationship_service.create_bot_relationship_proposals(
        db,
        campaign_id=campaign.id,
        session_id=uuid.uuid4(),
        proposals=[
            {
                "from_entry_id": source.id,
                "to_entry_id": target.id,
                "relation_label": "member of",
            },
            {
                "from_entry_id": target.id,
                "to_entry_id": source.id,
                "relation_label": "has member",
            },
            {
                "from_entry_id": source.id,
                "to_entry_id": target.id,
                "relation_label": "investigates",
                "inverse_label": "is investigated by",
            },
        ],
    )

    assert len(created) == 1
    assert created[0].relation_label == "investigates"
    all_relationships = (
        (
            await db.execute(
                select(LoreRelationship).where(
                    LoreRelationship.campaign_id == campaign.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(all_relationships) == 2


async def test_create_bot_relationship_proposals_caps_floods(
    db: AsyncSession,
    campaign: Campaign,
):
    entries = [
        LoreEntry(
            campaign_id=campaign.id,
            entry_type=LoreType.npc,
            title=f"NPC {index}",
            body=f"NPC body {index}.",
        )
        for index in range(14)
    ]
    db.add_all(entries)
    await db.flush()
    proposals = [
        {
            "from_entry_id": entries[index].id,
            "to_entry_id": entries[index + 1].id,
            "relation_label": f"knows {index}",
        }
        for index in range(13)
    ]

    created = await relationship_service.create_bot_relationship_proposals(
        db,
        campaign_id=campaign.id,
        session_id=uuid.uuid4(),
        proposals=proposals,
    )

    assert len(created) == relationship_service._MAX_RELATIONSHIP_PROPOSALS_PER_SESSION
