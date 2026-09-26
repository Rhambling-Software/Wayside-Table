"""A pending wiki proposal must not be readable before a GM has seen it (#836).

`LoreEntry.proposed_by_bot` stays `True` until a GM approves or discards a
proposal — the wiki's proposal lists have always filtered on it. The single
entry getter (`lore_service.get_lore_entry`), the getter almost every endpoint
funnels through, never did: it only excludes trashed entries. So a campaign
member who merely knew or guessed a proposal's id could read its full body
(and confirm its existence) through `GET .../lore/{id}` or
`GET .../lore/{id}/versions`, weeks before any GM reviewed it.

The fix hides a still-pending proposal from a non-GM the same way a missing
entry is hidden: 404, with the same body as an id that does not exist at all,
so the response itself gives no signal that anything is there to find.
"""

from datetime import datetime, timezone

from httpx import AsyncClient

from app.models.campaign import Campaign
from app.models.lore_entry import (
    LoreEntry,
    LoreEntryOwner,
    LoreEntryOwnerRole,
    LoreType,
)
from app.models.user import User


async def _entry(db, campaign: Campaign, **overrides) -> LoreEntry:
    fields = {
        "campaign_id": campaign.id,
        "entry_type": LoreType.npc,
        "title": "The Gilded Cipher",
        "body": "A pending suggestion the GM has not looked at yet.",
    }
    fields.update(overrides)
    entry = LoreEntry(**fields)
    db.add(entry)
    await db.flush()
    return entry


async def _proposal(db, campaign: Campaign, **overrides) -> LoreEntry:
    overrides.setdefault("proposed_by_bot", True)
    overrides.setdefault("bot_proposed_at", datetime.now(timezone.utc))
    return await _entry(db, campaign, **overrides)


# ── GET /{campaign_id}/lore/{entry_id} ───────────────────────────────────────


async def test_player_gets_404_reading_a_pending_proposal(
    player_client: AsyncClient, db, campaign_with_player: Campaign
):
    entry = await _proposal(db, campaign_with_player)

    resp = await player_client.get(
        f"/api/campaigns/{campaign_with_player.id}/lore/{entry.id}"
    )

    assert resp.status_code == 404


async def test_proposal_404_has_the_same_body_as_a_missing_entry(
    player_client: AsyncClient, db, campaign_with_player: Campaign
):
    """The whole point: the response must not confirm anything is there."""
    entry = await _proposal(db, campaign_with_player)
    import uuid as _uuid

    real = await player_client.get(
        f"/api/campaigns/{campaign_with_player.id}/lore/{entry.id}"
    )
    missing = await player_client.get(
        f"/api/campaigns/{campaign_with_player.id}/lore/{_uuid.uuid4()}"
    )

    assert real.status_code == missing.status_code == 404
    assert real.json() == missing.json()


async def test_gm_can_read_a_pending_proposal(
    gm_client: AsyncClient, db, campaign: Campaign
):
    entry = await _proposal(db, campaign)

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/lore/{entry.id}")

    assert resp.status_code == 200
    assert resp.json()["entry"]["id"] == str(entry.id)


async def test_a_player_still_reads_an_accepted_entry(
    player_client: AsyncClient, db, campaign_with_player: Campaign
):
    """The guard must not cost the ordinary case."""
    entry = await _entry(db, campaign_with_player)

    resp = await player_client.get(
        f"/api/campaigns/{campaign_with_player.id}/lore/{entry.id}"
    )

    assert resp.status_code == 200
    assert resp.json()["entry"]["id"] == str(entry.id)


# ── GET /{campaign_id}/lore/{entry_id}/versions ──────────────────────────────


async def test_player_gets_404_reading_a_pending_proposals_versions(
    player_client: AsyncClient, db, campaign_with_player: Campaign
):
    entry = await _proposal(db, campaign_with_player)

    resp = await player_client.get(
        f"/api/campaigns/{campaign_with_player.id}/lore/{entry.id}/versions"
    )

    assert resp.status_code == 404


async def test_proposal_versions_404_has_the_same_body_as_a_missing_entry(
    player_client: AsyncClient, db, campaign_with_player: Campaign
):
    entry = await _proposal(db, campaign_with_player)
    import uuid as _uuid

    real = await player_client.get(
        f"/api/campaigns/{campaign_with_player.id}/lore/{entry.id}/versions"
    )
    missing = await player_client.get(
        f"/api/campaigns/{campaign_with_player.id}/lore/{_uuid.uuid4()}/versions"
    )

    assert real.status_code == missing.status_code == 404
    assert real.json() == missing.json()


async def test_gm_can_read_a_pending_proposals_versions(
    gm_client: AsyncClient, db, campaign: Campaign
):
    entry = await _proposal(db, campaign)

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/lore/{entry.id}/versions")

    assert resp.status_code == 200


async def test_a_player_who_is_the_primary_owner_still_reads_accepted_versions(
    player_client: AsyncClient, db, campaign_with_player: Campaign, player_user: User
):
    """The guard must not cost the ordinary case for version history either.

    Version history is otherwise GM-or-primary-owner-only, so a plain member
    (not the owner) is the wrong control here — it would 403 with or without
    this fix and prove nothing about the proposal guard specifically.
    """
    entry = await _entry(
        db, campaign_with_player, entry_type=LoreType.player_character, title="Zara"
    )
    db.add(
        LoreEntryOwner(
            lore_entry_id=entry.id,
            user_id=player_user.id,
            owner_role=LoreEntryOwnerRole.primary,
        )
    )
    await db.flush()

    resp = await player_client.get(
        f"/api/campaigns/{campaign_with_player.id}/lore/{entry.id}/versions"
    )

    assert resp.status_code == 200


# ── GET /{campaign_id}/lore/relationships?entry_id= ──────────────────────────


async def test_player_does_not_see_a_relationship_naming_a_pending_proposal(
    player_client: AsyncClient, db, campaign_with_player: Campaign
):
    """Approved relationships are a second id-keyed read surface that reaches
    a lore entry — guarded the same way as the entry itself and its versions.
    """
    from app.models.lore_entry import LoreRelationship

    proposal = await _proposal(db, campaign_with_player, title="Undisclosed NPC")
    other = await _entry(db, campaign_with_player, title="The Silver Anchor")
    db.add(
        LoreRelationship(
            campaign_id=campaign_with_player.id,
            from_entry_id=other.id,
            to_entry_id=proposal.id,
            relation_label="rumoured to know",
        )
    )
    await db.flush()

    resp = await player_client.get(
        f"/api/campaigns/{campaign_with_player.id}/lore/relationships",
        params={"entry_id": str(proposal.id)},
    )

    assert resp.status_code == 200
    assert resp.json() == []


async def test_gm_sees_a_relationship_naming_a_pending_proposal(
    gm_client: AsyncClient, db, campaign: Campaign
):
    from app.models.lore_entry import LoreRelationship

    proposal = await _proposal(db, campaign, title="Undisclosed NPC")
    other = await _entry(db, campaign, title="The Silver Anchor")
    db.add(
        LoreRelationship(
            campaign_id=campaign.id,
            from_entry_id=other.id,
            to_entry_id=proposal.id,
            relation_label="rumoured to know",
        )
    )
    await db.flush()

    resp = await gm_client.get(
        f"/api/campaigns/{campaign.id}/lore/relationships",
        params={"entry_id": str(proposal.id)},
    )

    assert resp.status_code == 200
    assert len(resp.json()) == 1
