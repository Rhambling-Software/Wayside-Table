"""Which D&D 5e rules a campaign uses (D371, #1399).

A GM chooses per campaign: the 2024 rules (SRD 5.2.1) or the 2014 rules (SRD
5.1). Content is labelled by edition, never blocked, and where the same thing
exists in both the campaign's edition comes first. Every name here is invented.
"""

from __future__ import annotations

from types import SimpleNamespace

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.reference import editions
from tests.test_reference_search import make_entry, make_pack

# ── The pure rules ────────────────────────────────────────────────────────────


def test_an_edition_is_read_from_the_documents():
    assert editions.edition_of(["srd-2024"]) == "2024"
    assert editions.edition_of(["srd-2014", "tob"]) == "2014"
    assert editions.edition_of(["srd-2014", "srd-2024"]) == "mixed"
    assert editions.edition_of(["tob", None]) is None
    assert editions.edition_of([]) is None


def test_the_campaigns_edition_comes_first():
    assert editions.preferred_documents("2014") == ("srd-2014", "srd-2024")
    assert editions.preferred_documents("2024") == ("srd-2024", "srd-2014")
    assert editions.preferred_documents(None) == ("srd-2024", "srd-2014")


def test_a_campaign_without_the_setting_is_the_2024_rules():
    assert editions.campaign_edition(SimpleNamespace()) == "2024"
    assert editions.campaign_edition(SimpleNamespace(dnd5e_rules="2014")) == "2014"
    assert editions.campaign_edition(SimpleNamespace(dnd5e_rules="1983")) == "2024"


# ── The setting ───────────────────────────────────────────────────────────────


async def test_a_new_campaign_uses_the_2024_rules(campaign: Campaign):
    assert campaign.dnd5e_rules == "2024"


async def test_the_gm_sets_the_rules_and_a_bad_value_is_refused(
    gm_client: AsyncClient, dnd5e_campaign: Campaign
):
    url = f"/api/campaigns/{dnd5e_campaign.id}"
    resp = await gm_client.get(url)
    assert resp.json()["dnd5e_rules"] == "2024"

    resp = await gm_client.patch(url, json={"dnd5e_rules": "2014"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["dnd5e_rules"] == "2014"
    # The campaign list says so too: a character sheet reads the rules there
    # to draw the 2014 paper sheet (#1513).
    listed = (await gm_client.get("/api/campaigns")).json()
    assert (
        next(c for c in listed if c["id"] == str(dnd5e_campaign.id))["dnd5e_rules"]
        == "2014"
    )

    for bad in ("1983", None):
        resp = await gm_client.patch(url, json={"dnd5e_rules": bad})
        assert resp.status_code == 422


async def test_a_player_cannot_set_the_rules(
    player_client: AsyncClient, campaign_with_player: Campaign
):
    resp = await player_client.patch(
        f"/api/campaigns/{campaign_with_player.id}", json={"dnd5e_rules": "2014"}
    )
    assert resp.status_code == 403


# ── Packs carry their edition ─────────────────────────────────────────────────


async def test_each_5e_pack_says_which_rules_it_has(
    gm_client: AsyncClient, db: AsyncSession, dnd5e_campaign: Campaign
):
    # A starter names its document in the manifest's source...
    starter = await make_pack(
        db, key="open5e-srd-2014", scope="campaign", campaign_id=dnd5e_campaign.id
    )
    starter.source = {"documents": ["srd-2014"]}
    # ...an Open5e upload is read from its records.
    upload = await make_pack(
        db, key="open5e-upload", scope="campaign", campaign_id=dnd5e_campaign.id
    )
    for slug, document in (("reed-lance", "srd-2024"), ("fen-cloak", "srd-2014")):
        entry = await make_entry(db, upload, slug=slug, name=slug.title(), kind="item")
        entry.extra = {"document_key": document}
    third = await make_pack(
        db, key="marsh-folk", scope="campaign", campaign_id=dnd5e_campaign.id
    )
    await make_entry(db, third, slug="bog-hag", name="Bog Hag")
    await db.flush()

    resp = await gm_client.get(
        "/api/content-packs",
        params={"scope": "campaign", "campaign_id": str(dnd5e_campaign.id)},
    )
    assert resp.status_code == 200, resp.text
    by_key = {p["key"]: p["edition"] for p in resp.json()}
    assert by_key == {
        "open5e-srd-2014": "2014",
        "open5e-upload": "mixed",
        "marsh-folk": None,
    }


# ── The library puts the campaign's edition first ────────────────────────────


async def test_the_campaigns_edition_leads_a_name_both_editions_have(
    gm_client: AsyncClient, db: AsyncSession, dnd5e_campaign: Campaign
):
    for key, document, name in (
        ("srd-new", "srd-2024", "Tallowwood Club"),
        ("srd-old", "srd-2014", "Old Tallowwood Club"),
    ):
        pack = await make_pack(db, key=key, name=key)
        entry = await make_entry(
            db, pack, slug="tallowwood-club", name=name, kind="item"
        )
        entry.extra = {"document_key": document}
    await db.flush()

    async def first(rules: str) -> str:
        dnd5e_campaign.dnd5e_rules = rules
        await db.flush()
        resp = await gm_client.get(
            "/api/game-systems/dnd5e/reference",
            params={"q": "tallowwood", "campaign_id": str(dnd5e_campaign.id)},
        )
        assert resp.status_code == 200, resp.text
        rows = resp.json()
        assert len(rows) == 2, rows
        return rows[0]["source"]["pack_name"]

    assert await first("2014") == "srd-old"
    assert await first("2024") == "srd-new"
