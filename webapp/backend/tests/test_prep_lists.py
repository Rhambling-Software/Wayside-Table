"""Prep's tools that need no AI (#1858): the lists, and the routes over them."""

import random
import re
import uuid
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.campaign_table import CampaignTable
from app.models.generation_result import GenerationResult
from app.models.lore_entry import LoreEntry, LoreType
from app.names.pronouns import HE, SHE, THEY, XE, custom_set
from app.prep_lists import draw
from app.prep_lists.tables import TABLES
from app.services import prep_lists_service as svc

_ALL = {**draw.NPC_LINES, **draw.VOICE_LINES}


@pytest.fixture(autouse=True)
def no_model():
    """Nothing here may reach a model."""
    with patch(
        "app.services.generation_service.generate_structured_text",
        new=AsyncMock(side_effect=AssertionError("a model was called")),
    ):
        yield


# ── The lists ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("name", sorted(_ALL))
def test_a_list_is_clean(name):
    options = _ALL[name]
    assert len(options) >= 40
    assert len(set(options)) == len(options)
    for line in options:
        assert len(line) <= 90
        # Every slot is one the draw fills, for every kind of pronoun set.
        for who in (SHE, THEY, XE):
            assert "{" not in draw.fill(line, who)
        # A verb in the present would be wrong for she or for they.
        for verb in re.findall(r"\{they\} ([a-z’]+)", line):
            assert verb not in {"is", "are", "has", "have", "does", "do", "was", "were"}
        assert "'" not in line and '"' not in line


def test_every_table_is_a_dozen_different_results():
    assert len({t.id for t in TABLES}) == len(TABLES)
    for t in TABLES:
        assert len(t.results) == len(set(t.results)) == 12
        # An id is never mistaken for one of a campaign's own.
        with pytest.raises(ValueError):
            uuid.UUID(t.id)


def test_change_never_gives_the_same_line():
    rng = random.Random(1)
    now = draw.line(("a", "b"), THEY, rng)
    for _ in range(20):
        new = draw.line(("a", "b"), THEY, rng, instead_of=now)
        assert new != now
        now = new


@pytest.mark.parametrize(
    ("label", "who"),
    [
        ("she/her", SHE),
        ("He/Him", HE),
        ("xe/xem", XE),
        ("she/her/hers", SHE),
        ("ey/em/eir/eirs/emself", custom_set(["ey", "em", "eir", "eirs", "emself"])),
        ("any", THEY),
        (None, THEY),
        ("///", THEY),
    ],
)
def test_a_pages_pronouns_are_read(label, who):
    assert svc.pronouns_of(label) == who


# ── An NPC ───────────────────────────────────────────────────────────────────


async def test_an_npc_needs_no_ai(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    campaign.ai_enabled = False
    await db.commit()
    resp = await gm_client.post(f"/api/campaigns/{campaign.id}/prep-lists/npc")
    assert resp.status_code == 200, resp.text
    run = resp.json()
    assert (run["tool_id"], run["status"]) == ("instant_npc", "ready")
    (npc,) = run["output"]["npcs"]
    assert set(npc) == {"name", "pronouns", *draw.NPC_LINES}
    assert all(npc.values())
    row = await db.get(GenerationResult, uuid.UUID(run["id"]))
    assert row.token_usage is None


async def test_change_replaces_one_line_in_the_run(
    gm_client: AsyncClient, campaign: Campaign
):
    base = f"/api/campaigns/{campaign.id}/prep-lists"
    run = (await gm_client.post(f"{base}/npc")).json()
    before = run["output"]["npcs"][0]
    resp = await gm_client.post(
        f"{base}/runs/{run['id']}/change", json={"field": "want"}
    )
    assert resp.status_code == 200, resp.text
    after = resp.json()["output"]["npcs"][0]
    assert after.pop("want") != before.pop("want")
    assert after == before
    # It is the run that changed, so what is kept is what is on the page.
    again = await gm_client.get(
        f"/api/campaigns/{campaign.id}/workbench/history/{run['id']}"
    )
    assert again.json()["output"] == resp.json()["output"]


async def test_change_refuses_what_it_has_no_list_for(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    base = f"/api/campaigns/{campaign.id}/prep-lists"
    run = (await gm_client.post(f"{base}/npc")).json()
    bad = await gm_client.post(
        f"{base}/runs/{run['id']}/change", json={"field": "name"}
    )
    assert bad.status_code == 422
    gone = await gm_client.post(
        f"{base}/runs/{uuid.uuid4()}/change", json={"field": "want"}
    )
    assert gone.status_code == 404
    other = GenerationResult(
        campaign_id=campaign.id, tool_id="rumor", status="ready", output={"rumors": []}
    )
    db.add(other)
    await db.commit()
    wrong = await gm_client.post(
        f"{base}/runs/{other.id}/change", json={"field": "want"}
    )
    assert wrong.status_code == 422


# ── A voice ──────────────────────────────────────────────────────────────────


async def test_a_voice_uses_the_pages_pronouns_and_reads_as_cues(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    oda = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Oda Fenn",
        pronouns="she/her",
        body="",
    )
    place = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.settlement,
        title="Saltmere",
        body="",
    )
    db.add_all([oda, place])
    await db.commit()
    base = f"/api/campaigns/{campaign.id}/prep-lists"
    resp = await gm_client.post(f"{base}/voice", json={"entry_id": str(oda.id)})
    assert resp.status_code == 200, resp.text
    run = resp.json()
    out = run["output"]
    assert run["tool_id"] == "npc_voice"
    assert out["cues"] == [
        f"Speech: {out['speech']}",
        f"Habit: {out['habit']}",
        f"Says: “{out['says']}”",
    ]
    assert run["params"]["pronouns"] == "she/her"

    changed = (
        await gm_client.post(f"{base}/runs/{run['id']}/change", json={"field": "habit"})
    ).json()["output"]
    assert changed["habit"] != out["habit"]
    assert changed["cues"][1] == f"Habit: {changed['habit']}"
    assert changed["speech"] == out["speech"]

    wrong = await gm_client.post(f"{base}/voice", json={"entry_id": str(place.id)})
    assert wrong.status_code == 422


# ── Tables ───────────────────────────────────────────────────────────────────


async def test_a_gms_own_table_from_start_to_finish(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    base = f"/api/campaigns/{campaign.id}/prep-lists/tables"
    made = await gm_client.post(
        base, json={"name": " Trouble  in Saltmere ", "results": ["A bell", " ", "B"]}
    )
    assert made.status_code == 201, made.text
    table = made.json()
    assert table["name"] == "Trouble in Saltmere"
    assert table["results"] == ["A bell", "B"]

    listed = (await gm_client.get(base)).json()
    assert listed["own"] == [table]
    assert [t["id"] for t in listed["written"]] == [t.id for t in TABLES]

    saved = await gm_client.put(
        f"{base}/{table['id']}", json={"name": "Trouble", "results": ["C"]}
    )
    assert saved.json() == {"id": table["id"], "name": "Trouble", "results": ["C"]}

    kept = (await gm_client.post(f"{base}/{table['id']}/keep")).json()
    assert kept["tool_id"] == "random_table"
    assert kept["output"] == {"die_size": 1, "entries": [{"roll": 1, "text": "C"}]}

    assert (await gm_client.delete(f"{base}/{table['id']}")).status_code == 204
    assert (await gm_client.delete(f"{base}/{table['id']}")).status_code == 404
    assert await db.scalar(select(func.count()).select_from(CampaignTable)) == 0


async def test_a_table_that_comes_with_the_app_can_be_kept(
    gm_client: AsyncClient, campaign: Campaign
):
    base = f"/api/campaigns/{campaign.id}/prep-lists/tables"
    kept = (await gm_client.post(f"{base}/road/keep")).json()
    assert kept["params"]["prompt"] == "On the road"
    assert len(kept["output"]["entries"]) == 12
    assert (await gm_client.post(f"{base}/nope/keep")).status_code == 404


@pytest.mark.parametrize(
    ("body", "says"),
    [
        ({"name": " ", "results": ["A"]}, "Name the table."),
        ({"name": "T", "results": [" "]}, "Add at least 1 result."),
        ({"name": "T" * 121, "results": ["A"]}, "up to 120 characters"),
        ({"name": "T", "results": ["A"] * 201}, "up to 200 results"),
        ({"name": "T", "results": ["A" * 301]}, "up to 300 characters"),
    ],
)
async def test_a_table_says_what_is_wrong_with_it(
    gm_client: AsyncClient, campaign: Campaign, body, says
):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/prep-lists/tables", json=body
    )
    assert resp.status_code == 422
    assert says in resp.json()["detail"]


async def test_another_campaigns_table_is_not_found(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    other = Campaign(name="Elsewhere", owner_id=campaign.owner_id)
    db.add(other)
    await db.flush()
    theirs = CampaignTable(campaign_id=other.id, name="Secret", results=["A"])
    db.add(theirs)
    await db.commit()
    url = f"/api/campaigns/{campaign.id}/prep-lists/tables/{theirs.id}"
    assert (await gm_client.delete(url)).status_code == 404
    assert (await gm_client.post(f"{url}/keep")).status_code == 404
    put = await gm_client.put(url, json={"name": "Mine", "results": ["B"]})
    assert put.status_code == 404


async def test_the_lists_are_for_gms(player_client: AsyncClient, campaign: Campaign):
    base = f"/api/campaigns/{campaign.id}/prep-lists"
    assert (await player_client.get(f"{base}/tables")).status_code == 403
    assert (await player_client.post(f"{base}/npc")).status_code == 403
    body = {"name": "T", "results": ["A"]}
    assert (await player_client.post(f"{base}/tables", json=body)).status_code == 403


def test_a_files_tables_are_read_and_a_bad_one_is_left_out():
    rows = svc.rows_from_file(
        uuid.uuid4(),
        [{"name": "Good", "results": ["A", 3, "B"]}, {"name": "No results"}, "x"],
    )
    assert [(r.name, r.results) for r in rows] == [("Good", ["A", "B"])]
