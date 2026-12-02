"""The campaign's pronoun mix (#1376, D378), set by a GM and used by Fill it in."""

from __future__ import annotations

import re
import uuid
from unittest.mock import AsyncMock, patch

import pytest

from app.models.campaign import Campaign
from app.models.lore_entry import LoreEntry
from app.names.pronouns import DEFAULT_MIX
from tests.fill.test_routes import ENQUEUE, _bundle, _company, _roll, _save

XE_ONLY = {
    "weights": {"she": 0, "he": 0, "they": 0, "more": 10},
    "neopronouns": ["xe"],
    "custom": [],
}


def _campaign_url(world) -> str:
    return f"/api/campaigns/{world.campaign.id}"


async def test_a_campaign_starts_with_the_default_mix_and_stores_nothing(
    api, world, db
):
    resp = await api("dana", "GET", _campaign_url(world))
    assert resp.status_code == 200
    assert resp.json()["pronoun_mix"] == DEFAULT_MIX.to_json()
    campaign = await db.get(Campaign, world.campaign.id)
    assert campaign.pronoun_mix is None


async def test_a_gm_sets_the_mix_and_null_puts_the_default_back(api, world, db):
    resp = await api(
        "dana", "PATCH", _campaign_url(world), json={"pronoun_mix": XE_ONLY}
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["pronoun_mix"]["neopronouns"] == ["xe"]
    campaign = await db.get(Campaign, world.campaign.id)
    await db.refresh(campaign)
    assert campaign.pronoun_mix["weights"]["more"] == 10

    resp = await api("dana", "PATCH", _campaign_url(world), json={"pronoun_mix": None})
    assert resp.status_code == 200, resp.text
    assert resp.json()["pronoun_mix"] == DEFAULT_MIX.to_json()
    await db.refresh(campaign)
    assert campaign.pronoun_mix is None


@pytest.mark.parametrize(
    "bad",
    [
        {"weights": {"she": 0, "he": 0, "they": 0, "more": 0}},
        {"weights": {"she": -5}},
        {"neopronouns": ["qq"]},
        {"custom": [["xe", "xem", "xyr"]]},
    ],
)
async def test_a_mix_that_cannot_be_rolled_is_a_422(api, world, bad):
    resp = await api("dana", "PATCH", _campaign_url(world), json={"pronoun_mix": bad})
    assert resp.status_code == 422
    assert isinstance(resp.json()["detail"], (str, list))


async def test_a_player_cannot_set_the_mix(api, world):
    resp = await api(
        "priya", "PATCH", _campaign_url(world), json={"pronoun_mix": XE_ONLY}
    )
    assert resp.status_code == 403


async def test_a_company_rolls_its_people_from_the_campaigns_mix_and_saves_them(
    api, world, db
):
    resp = await api(
        "dana", "PATCH", _campaign_url(world), json={"pronoun_mix": XE_ONLY}
    )
    assert resp.status_code == 200, resp.text
    got = await _company(api, world, size="medium", trade="smithy")
    people = [p for p in got["pages"] if p["entry_type"] == "npc"]
    assert people
    assert {p["pronouns"] for p in people} == {"xe/xem/xyr/xyrs/xemself"}
    # Nobody with xe/xem is anyone's daughter or son, nor a "boy".
    gendered = re.compile(
        r"\b(daughter|son|sister|brother|wife|husband|niece|nephew|boy|girl)\b"
    )
    for p in people:
        for f in p["facts"]:
            if f["label"] in ("Relation", "Role"):
                assert not gendered.search(f["value"]), f
    with patch(ENQUEUE, new=AsyncMock()):
        saved = await _save(api, world, _bundle(got))
    made = {m["key"]: m for m in saved["made"]}
    for p in people:
        entry = await db.get(LoreEntry, uuid.UUID(made[p["key"]]["id"]))
        assert entry.pronouns == "xe/xem/xyr/xyrs/xemself"
    # The settlement takes no pronouns.
    town = got["pages"][-1]
    entry = await db.get(LoreEntry, uuid.UUID(made[town["key"]]["id"]))
    assert entry.pronouns is None


async def test_a_rolled_new_person_page_has_pronouns(api, world):
    resp = await api(
        "dana", "PATCH", _campaign_url(world), json={"pronoun_mix": XE_ONLY}
    )
    assert resp.status_code == 200, resp.text
    got = await _roll(api, world, entry_type="business", fact="Owner")
    new = got["facts"][0]["new"]
    assert new["entry_type"] == "npc"
    assert new["pronouns"] == "xe/xem/xyr/xyrs/xemself"
