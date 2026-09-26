"""Rolling a wiki entry back to an earlier version (#408).

The version table has existed since `d2e3f4a5b6c7` and has always been
read-only: every edit snapshots the previous state, and nothing could ever put
one back. Recovering from a bad edit meant copying an old body out of the
history view and pasting it into the editor field by field — with the sidebar
and timeline JSON left to reconstruct by hand, or simply given up on.
"""

import uuid

from httpx import AsyncClient
from sqlalchemy import select

from app.models.campaign import Campaign
from app.models.lore_entry import LoreEntry, LoreType
from app.models.lore_entry_version import LoreEntryVersion
from app.services import wiki_text


async def _entry(db, campaign: Campaign, **overrides) -> LoreEntry:
    fields = {
        "campaign_id": campaign.id,
        "entry_type": LoreType.npc,
        "title": "Marek the Gatekeeper",
        "body": "The original body, written over months.",
        "sidebar_fields": [{"label": "Age", "value": "300"}],
        "timeline_events": [{"title": "Arrived", "details": "In the first winter."}],
    }
    fields.update(overrides)
    entry = LoreEntry(**fields)
    db.add(entry)
    await db.flush()
    return entry


async def _versions(db, entry_id) -> list[LoreEntryVersion]:
    return list(
        (
            await db.execute(
                select(LoreEntryVersion)
                .where(LoreEntryVersion.lore_entry_id == entry_id)
                .order_by(LoreEntryVersion.created_at)
            )
        )
        .scalars()
        .all()
    )


async def test_a_version_can_be_restored_onto_the_live_entry(
    gm_client: AsyncClient, db, campaign: Campaign
):
    entry = await _entry(db, campaign)
    original_body = entry.body

    resp = await gm_client.patch(
        f"/api/campaigns/{campaign.id}/lore/{entry.id}",
        json={"body": "Clobbered by a careless edit."},
    )
    assert resp.status_code == 200

    versions = await _versions(db, entry.id)
    assert len(versions) == 1, "the edit should have snapshotted the previous body"

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/lore/{entry.id}"
        f"/versions/{versions[0].id}/restore"
    )

    assert resp.status_code == 200
    assert resp.json()["body"] == original_body
    await db.refresh(entry)
    assert entry.body == original_body


async def test_restoring_snapshots_the_state_it_replaced(
    gm_client: AsyncClient, db, campaign: Campaign
):
    """A restore that cannot itself be undone is a second way to lose text."""
    entry = await _entry(db, campaign)

    await gm_client.patch(
        f"/api/campaigns/{campaign.id}/lore/{entry.id}",
        json={"body": "The version I might actually want back."},
    )
    first = (await _versions(db, entry.id))[0]

    await gm_client.post(
        f"/api/campaigns/{campaign.id}/lore/{entry.id}/versions/{first.id}/restore"
    )

    versions = await _versions(db, entry.id)
    assert len(versions) == 2, "the restore did not snapshot what it overwrote"
    assert versions[-1].body == "The version I might actually want back."


async def test_a_restore_is_undoable_by_restoring_again(
    gm_client: AsyncClient, db, campaign: Campaign
):
    entry = await _entry(db, campaign)
    original = entry.body

    await gm_client.patch(
        f"/api/campaigns/{campaign.id}/lore/{entry.id}",
        json={"body": "Second draft."},
    )
    v1 = (await _versions(db, entry.id))[0]
    await gm_client.post(
        f"/api/campaigns/{campaign.id}/lore/{entry.id}/versions/{v1.id}/restore"
    )
    await db.refresh(entry)
    assert entry.body == original

    # Now undo the restore itself.
    v2 = (await _versions(db, entry.id))[-1]
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/lore/{entry.id}/versions/{v2.id}/restore"
    )

    assert resp.status_code == 200
    await db.refresh(entry)
    assert entry.body == "Second draft."


async def test_restore_brings_back_the_structured_fields_too(
    gm_client: AsyncClient, db, campaign: Campaign
):
    """Sidebar and timeline JSON are the parts nobody could reconstruct by hand."""
    entry = await _entry(db, campaign)
    original_sidebar = list(entry.sidebar_fields)
    original_timeline = list(entry.timeline_events)

    await gm_client.patch(
        f"/api/campaigns/{campaign.id}/lore/{entry.id}",
        json={"sidebar_fields": [], "timeline_events": []},
    )
    version = (await _versions(db, entry.id))[0]

    await gm_client.post(
        f"/api/campaigns/{campaign.id}/lore/{entry.id}/versions/{version.id}/restore"
    )

    await db.refresh(entry)
    assert entry.sidebar_fields == original_sidebar
    assert entry.timeline_events == original_timeline


async def test_gm_notes_survive_a_restore(
    gm_client: AsyncClient, db, campaign: Campaign
):
    # The notes are a GM block in the text since lane 8, and the old page's
    # notes box writes that block.
    entry = await _entry(
        db,
        campaign,
        body=wiki_text.compose_legacy(
            "Secretly a dragon.", "The original body, written over months."
        ),
    )

    await gm_client.patch(
        f"/api/campaigns/{campaign.id}/lore/{entry.id}",
        json={"gm_notes": "Wrong notes."},
    )
    await db.refresh(entry)
    assert wiki_text.split_legacy(entry.body).gm_notes == "Wrong notes."
    version = (await _versions(db, entry.id))[0]

    await gm_client.post(
        f"/api/campaigns/{campaign.id}/lore/{entry.id}/versions/{version.id}/restore"
    )

    await db.refresh(entry)
    assert wiki_text.split_legacy(entry.body).gm_notes == "Secretly a dragon."


# ── Scoping and authorisation ─────────────────────────────────────────────────


async def test_a_version_from_another_entry_cannot_be_restored(
    gm_client: AsyncClient, db, campaign: Campaign
):
    """Otherwise one entry's history could be written over a different entry."""
    victim = await _entry(db, campaign, title="Victim")
    other = await _entry(db, campaign, title="Other", body="Other body.")

    await gm_client.patch(
        f"/api/campaigns/{campaign.id}/lore/{other.id}",
        json={"body": "Other, edited."},
    )
    other_version = (await _versions(db, other.id))[0]

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/lore/{victim.id}"
        f"/versions/{other_version.id}/restore"
    )

    assert resp.status_code == 404
    await db.refresh(victim)
    assert victim.title == "Victim"


async def test_an_unknown_version_is_a_404(
    gm_client: AsyncClient, db, campaign: Campaign
):
    entry = await _entry(db, campaign)

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/lore/{entry.id}"
        f"/versions/{uuid.uuid4()}/restore"
    )

    assert resp.status_code == 404


async def test_a_player_cannot_restore_a_version(
    player_client: AsyncClient, db, campaign_with_player: Campaign
):
    """Every other write to an entry is GM-only; this is a write."""
    entry = await _entry(db, campaign_with_player)

    resp = await player_client.post(
        f"/api/campaigns/{campaign_with_player.id}/lore/{entry.id}"
        f"/versions/{uuid.uuid4()}/restore"
    )

    assert resp.status_code == 403


async def test_the_restore_is_recorded_in_the_audit_log(
    gm_client: AsyncClient, db, campaign: Campaign
):
    from app.models.audit_log import AuditLog

    entry = await _entry(db, campaign)
    await gm_client.patch(
        f"/api/campaigns/{campaign.id}/lore/{entry.id}", json={"body": "Edited."}
    )
    version = (await _versions(db, entry.id))[0]

    await gm_client.post(
        f"/api/campaigns/{campaign.id}/lore/{entry.id}/versions/{version.id}/restore"
    )

    row = await db.scalar(
        select(AuditLog)
        .where(AuditLog.event == "lore.version_restored")
        .order_by(AuditLog.created_at.desc())
        .limit(1)
    )
    assert row is not None
    assert row.context["version_id"] == str(version.id)
