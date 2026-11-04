"""The Names drawer's routes and memory (#1257, D330, D331)."""

import json
import random
from unittest.mock import AsyncMock, patch

from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.lore_entry import LoreEntry, LoreEntryAlias, LoreType
from app.models.name_offer import NameOffer
from app.models.session import Session
from app.models.user import User
from app.names import generate, name_key
from app.providers.llm import LLMConfig
from app.services import game_system_service, name_service

_LLM_CFG = LLMConfig(
    endpoint_url="https://api.openai.com/v1/chat/completions",
    api_key="test-key",
    model="gpt-4o-mini",
    context_tokens=128_000,
    provider="",
)
_GET_CFG = "app.services.settings_service.get_llm_config"
_HUMANS = ["hearth", "sun", "north"]


def _ids(resp):
    return [s["id"] for s in resp.json()["styles"]]


# ── GET …/names/styles ───────────────────────────────────────────────────────


async def test_styles_list_a_kind_with_labels_and_blurbs(
    gm_client: AsyncClient, campaign: Campaign
):
    with patch(_GET_CFG, new=AsyncMock(return_value=None)):
        resp = await gm_client.get(
            f"/api/campaigns/{campaign.id}/names/styles", params={"kind": "settlement"}
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["kind"] == "settlement"
    assert body["ai_configured"] is False
    assert _ids(resp) == ["village", "towns", "city", "street", "temple"]
    assert body["styles"][0] == {
        "id": "village",
        "label": "Hamlets & villages",
        "blurb": body["styles"][0]["blurb"],
    }
    assert body["styles"][0]["blurb"]


async def test_styles_say_whether_the_campaign_has_an_ai(
    gm_client: AsyncClient, campaign: Campaign
):
    with patch(_GET_CFG, new=AsyncMock(return_value=_LLM_CFG)):
        resp = await gm_client.get(
            f"/api/campaigns/{campaign.id}/names/styles", params={"kind": "creature"}
        )
    assert resp.json()["ai_configured"] is True


async def test_people_styles_lead_with_a_5e_campaigns_peoples(
    gm_client: AsyncClient, dnd5e_campaign: Campaign
):
    resp = await gm_client.get(
        f"/api/campaigns/{dnd5e_campaign.id}/names/styles", params={"kind": "npc"}
    )
    assert _ids(resp)[:5] == _HUMANS + ["dragonborn", "tiefling"]


async def test_people_styles_lead_with_a_pf2e_campaigns_peoples(
    gm_client: AsyncClient, db: AsyncSession, gm_user: User
):
    await game_system_service.ensure_builtin_systems(db)
    c = Campaign(
        name="Pathfinder",
        game_system="Pathfinder 2e",
        game_system_id=game_system_service.PF2E_SYSTEM_ID,
        owner_id=gm_user.id,
    )
    db.add(c)
    await db.flush()
    db.add(CampaignMember(campaign_id=c.id, user_id=gm_user.id, role=MemberRole.gm))
    await db.flush()
    resp = await gm_client.get(
        f"/api/campaigns/{c.id}/names/styles", params={"kind": "player_character"}
    )
    assert _ids(resp)[:9] == _HUMANS + [
        "kobold",
        "leshy",
        "catfolk",
        "ratfolk",
        "kitsune",
        "tengu",
    ]


async def test_a_deity_offers_deities_first_then_the_peoples(
    gm_client: AsyncClient, campaign: Campaign
):
    resp = await gm_client.get(
        f"/api/campaigns/{campaign.id}/names/styles", params={"kind": "deity"}
    )
    ids = _ids(resp)
    assert ids[0] == "deity" and ids[1:4] == _HUMANS


async def test_concept_and_quest_have_no_styles(
    gm_client: AsyncClient, campaign: Campaign
):
    for kind in ("concept", "quest"):
        resp = await gm_client.get(
            f"/api/campaigns/{campaign.id}/names/styles", params={"kind": kind}
        )
        assert resp.status_code == 200
        assert resp.json()["styles"] == []


async def test_an_unknown_kind_is_a_400(gm_client: AsyncClient, campaign: Campaign):
    resp = await gm_client.get(
        f"/api/campaigns/{campaign.id}/names/styles", params={"kind": "nonesuch"}
    )
    assert resp.status_code == 400
    assert "detail" in resp.json()


async def test_styles_are_for_gms_only(
    player_client: AsyncClient, campaign_with_player: Campaign
):
    resp = await player_client.get(
        f"/api/campaigns/{campaign_with_player.id}/names/styles",
        params={"kind": "npc"},
    )
    assert resp.status_code == 403


# ── A names run: no model, and a memory ──────────────────────────────────────


def _no_llm():
    boom = AsyncMock(side_effect=AssertionError("a names run called the LLM"))
    return (
        patch("app.services.llm_service.generate_structured_text", new=boom),
        patch("app.services.audio_service.generate_structured_text", new=boom),
        patch("app.services.generation_service.generate_structured_text", new=boom),
    )


async def _run(client, campaign, style="hearth", kind="npc", **extra):
    return await client.post(
        f"/api/campaigns/{campaign.id}/workbench/names/generate",
        json={"kind": kind, "style": style, **extra},
    )


async def test_a_run_makes_ten_and_never_calls_the_llm(
    gm_client: AsyncClient, campaign: Campaign
):
    p1, p2, p3 = _no_llm()
    with p1, p2, p3, patch(_GET_CFG, new=AsyncMock(return_value=_LLM_CFG)):
        resp = await _run(gm_client, campaign)
    assert resp.status_code == 200
    assert len(resp.json()["output"]["options"]) == 10


async def test_a_campaign_is_never_offered_a_name_twice(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    seen = set()
    for _ in range(5):
        resp = await _run(gm_client, campaign, "animal", "creature")
        for o in resp.json()["output"]["options"]:
            assert name_key(o["name"]) not in seen, o["name"]
            seen.add(name_key(o["name"]))
    assert len(seen) == 50
    recorded = set(
        await db.scalars(
            select(NameOffer.name_key).where(NameOffer.campaign_id == campaign.id)
        )
    )
    assert recorded == seen


async def test_the_memory_is_not_shared_between_campaigns(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    other = Campaign(name="Elsewhere", game_system="D&D 5e", owner_id=gm_user.id)
    db.add(other)
    await db.flush()

    a = await name_service.draw(db, campaign.id, "hearth", rng=random.Random(9))
    # The same seed in another campaign draws the same set: nothing of the
    # first campaign's memory reaches it.
    b = await name_service.draw(db, other.id, "hearth", rng=random.Random(9))
    assert [o["name"] for o in a] == [o["name"] for o in b]

    # But a second draw in the first campaign does not repeat the first.
    again = await name_service.draw(db, campaign.id, "hearth", rng=random.Random(9))
    assert not ({o["name"] for o in a} & {o["name"] for o in again})
    counts = {
        cid: await db.scalar(
            select(func.count())
            .select_from(NameOffer)
            .where(NameOffer.campaign_id == cid)
        )
        for cid in (campaign.id, other.id)
    }
    assert counts == {campaign.id: 20, other.id: 10}


async def test_a_draw_leaves_out_the_wikis_titles_and_aliases(
    db: AsyncSession, campaign: Campaign
):
    expected = generate("hearth", 10, rng=random.Random(3))
    # Titles in the wrong case, and an alias with stray spacing and punctuation.
    for name in expected[:6]:
        db.add(
            LoreEntry(
                campaign_id=campaign.id,
                entry_type=LoreType.npc,
                title=name.upper(),
                body="",
            )
        )
    await db.flush()
    holder = LoreEntry(
        campaign_id=campaign.id, entry_type=LoreType.npc, title="Someone", body=""
    )
    db.add(holder)
    await db.flush()
    for name in expected[6:8]:
        db.add(LoreEntryAlias(lore_entry_id=holder.id, alias=f" {name.lower()}. "))
    # A page in the bin no longer holds its name.
    from datetime import datetime, timezone

    db.add(
        LoreEntry(
            campaign_id=campaign.id,
            entry_type=LoreType.npc,
            title=expected[9],
            body="",
            deleted_at=datetime.now(timezone.utc),
        )
    )
    await db.flush()

    drawn = await name_service.draw(db, campaign.id, "hearth", rng=random.Random(3))
    names = {o["name"] for o in drawn}
    assert len(drawn) == 10
    assert not (names & set(expected[:8]))
    keys = await name_service.excluded_keys(db, campaign.id)
    assert name_key(expected[0]) in keys
    assert name_key(expected[7]) in keys


async def test_the_bin_does_not_hold_a_name(db: AsyncSession, campaign: Campaign):
    from datetime import datetime, timezone

    db.add(
        LoreEntry(
            campaign_id=campaign.id,
            entry_type=LoreType.npc,
            title="Binned Person",
            body="",
            deleted_at=datetime.now(timezone.utc),
        )
    )
    await db.flush()
    assert "binned person" not in await name_service.excluded_keys(db, campaign.id)


async def test_the_place_is_carried_to_the_names(
    gm_client: AsyncClient, campaign: Campaign
):
    seats = set()
    for _ in range(4):
        resp = await _run(
            gm_client, campaign, "house", "organization", place="Hollowford"
        )
        assert resp.json()["params"]["place"] == "Hollowford"
        seats |= {o["name"] for o in resp.json()["output"]["options"]}
    assert any("of Hollowford" in n for n in seats)


async def test_a_run_validates_its_params(gm_client: AsyncClient, campaign: Campaign):
    for body in (
        {"kind": "npc", "style": "nonesuch"},
        {"kind": "nonesuch", "style": "elf"},
        {"kind": "npc", "style": "elf", "count": 0},
        {"kind": "npc", "style": "elf", "count": 11},
    ):
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/workbench/names/generate", json=body
        )
        assert resp.status_code == 422, body


async def test_a_run_is_for_gms_only(
    player_client: AsyncClient, campaign_with_player: Campaign
):
    resp = await _run(player_client, campaign_with_player)
    assert resp.status_code == 403


async def test_the_session_route_is_for_gms_only_and_draws_without_an_ai(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    confirmed_session: Session,
):
    resp = await player_client.post(
        f"/api/sessions/{confirmed_session.id}/name-options/generate",
        json={"kind": "npc", "style": "elf"},
    )
    assert resp.status_code == 403


async def test_the_session_route_draws_with_no_llm_configured(
    gm_client: AsyncClient, confirmed_session: Session
):
    p1, p2, p3 = _no_llm()
    with p1, p2, p3, patch(_GET_CFG, new=AsyncMock(return_value=None)):
        resp = await gm_client.post(
            f"/api/sessions/{confirmed_session.id}/name-options/generate",
            json={"kind": "business", "style": "tavern", "count": 4},
        )
    assert resp.status_code == 200
    assert len(resp.json()["options"]) == 4


# ── Describe ─────────────────────────────────────────────────────────────────


async def test_describe_asks_the_campaigns_ai_for_one_line(
    gm_client: AsyncClient, campaign: Campaign
):
    transport = AsyncMock(
        return_value=json.dumps({"description": "A cove where nets are mended."})
    )
    with (
        patch(_GET_CFG, new=AsyncMock(return_value=_LLM_CFG)),
        patch("app.services.llm_service.generate_structured_text", new=transport),
    ):
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/names/describe",
            json={"kind": "settlement", "style": "coast", "name": "Gull Point"},
        )
    assert resp.status_code == 200
    assert resp.json() == {"description": "A cove where nets are mended."}
    prompt = transport.call_args.args[0]
    assert "Gull Point" in prompt
    assert "Coasts & seas" in prompt
    assert "settlement" in prompt


async def test_describe_without_an_ai_is_a_409_with_the_sentence(
    gm_client: AsyncClient, campaign: Campaign
):
    boom = AsyncMock(side_effect=AssertionError("no AI, no call"))
    with (
        patch(_GET_CFG, new=AsyncMock(return_value=None)),
        patch("app.services.llm_service.generate_structured_text", new=boom),
    ):
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/names/describe",
            json={"kind": "npc", "style": "elf", "name": "Aelin Sorathil"},
        )
    assert resp.status_code == 409
    assert resp.json() == {
        "detail": "No AI is set up for this campaign, so names come without a description."
    }


async def test_describe_failure_is_a_503_not_a_stack_trace(
    gm_client: AsyncClient, campaign: Campaign
):
    with (
        patch(_GET_CFG, new=AsyncMock(return_value=_LLM_CFG)),
        patch(
            "app.services.llm_service.generate_structured_text",
            new=AsyncMock(side_effect=RuntimeError("endpoint exploded")),
        ),
    ):
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/names/describe",
            json={"kind": "npc", "style": "elf", "name": "Aelin Sorathil"},
        )
    assert resp.status_code == 503
    assert "exploded" not in resp.text


async def test_describe_validates_and_is_for_gms_only(
    gm_client: AsyncClient, campaign: Campaign
):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/names/describe",
        json={"kind": "npc", "style": "nonesuch", "name": "X"},
    )
    assert resp.status_code == 422


async def test_describe_is_for_gms_only(
    player_client: AsyncClient, campaign_with_player: Campaign
):
    resp = await player_client.post(
        f"/api/campaigns/{campaign_with_player.id}/names/describe",
        json={"kind": "npc", "style": "elf", "name": "Aelin Sorathil"},
    )
    assert resp.status_code == 403


# ── The sheet's canonical-name save sends no prompt ──────────────────────────


async def test_canonical_name_save_accepts_a_null_prompt(
    gm_client: AsyncClient, confirmed_session: Session
):
    resp = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/canonical-names",
        json={
            "category": "npc",
            "prompt": None,
            "selected_name": "Aelin Sorathil",
            "selected_description": "",
            "options": [{"name": "Aelin Sorathil", "description": ""}],
        },
    )
    assert resp.status_code == 200, resp.text
