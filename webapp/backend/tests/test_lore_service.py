import uuid

from app.models.lore_entry import LoreEntry, LoreEntryAlias, LoreType
from app.services import lore_service


def test_prepare_lore_proposals_merges_duplicate_target_and_alias_updates():
    campaign_id = uuid.uuid4()
    session_id = uuid.uuid4()
    target_id = uuid.uuid4()
    target = LoreEntry(
        id=target_id,
        campaign_id=campaign_id,
        entry_type=LoreType.npc,
        title="Archivist Pell",
        body="A careful city archivist.",
        aliases=[
            LoreEntryAlias(
                id=uuid.uuid4(),
                lore_entry_id=target_id,
                alias="Pell",
            )
        ],
    )

    prepared, stats = lore_service._prepare_lore_proposals(
        [
            {
                "entry_type": "npc",
                "title": "Archivist Pell",
                "body": "Pell carries a silver key.",
                "proposed_for_entry_id": str(target_id),
            },
            {
                "entry_type": "npc",
                "title": "pell",
                "body": "Pell carries a silver key.",
                "proposed_for_entry_id": None,
            },
            {
                "entry_type": "npc",
                "title": "Pell",
                "body": "Pell keeps the forbidden index.",
                "proposed_for_entry_id": None,
            },
        ],
        [target],
        session_id,
    )

    assert len(prepared) == 1
    assert prepared[0]["title"] == "Archivist Pell"
    assert prepared[0]["proposed_for_entry_id"] == target_id
    assert prepared[0]["body"].count("Pell carries a silver key.") == 1
    assert "Pell keeps the forbidden index." in prepared[0]["body"]
    assert stats["skipped_duplicate"] == 1


def test_prepare_lore_proposals_caps_model_floods():
    session_id = uuid.uuid4()
    lore_types = [item.value for item in LoreType]
    raw_items = [
        {
            "entry_type": lore_types[index % len(lore_types)],
            "title": f"Flood Candidate {index}",
            "body": f"Public lore fact {index}.",
            "proposed_for_entry_id": None,
        }
        for index in range(40)
    ]

    prepared, stats = lore_service._prepare_lore_proposals(raw_items, [], session_id)

    assert len(prepared) == lore_service._MAX_SESSION_LORE_PROPOSALS
    assert stats["skipped_over_limit"] == 40 - lore_service._MAX_SESSION_LORE_PROPOSALS
