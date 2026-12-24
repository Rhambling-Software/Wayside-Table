"""Converting a sheet from another system, as a draft (#958, IS-424, D5).

The model is faked **at the wire**: an ``httpx.MockTransport`` answers the
campaign's llama.cpp endpoint, so what is asserted is the request httpx really
sent (system prompt, prompt, ``json_schema``), not the kwargs of a patched
helper. The character is invented: Ossian Vale, a level 5 D&D 5e rogue, moved
into a Pathfinder 2e campaign.

In the discussions tests' Amberwake: Dana and Joss are GMs; Priya plays Ossian
Vale (whose page this is); Marcus plays another character; Kit is not a member.
"""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import func, select

from app.models.content_pack import ContentPack
from app.models.lore_entry import LoreEntry, LoreType
from app.models.loot import XpAward, XpAwardScope
from app.models.reference_entry import ReferenceEntry
from app.models.sheet import CharacterSheet, CharacterSheetVersion
from app.providers.llm import LLMConfig
from app.services import (
    game_system_service,
    sheet_archive,
    sheet_definitions_service,
)
from tests.conformance.stubs import LlmFake, install_transport

CFG = LLMConfig(
    endpoint_url="http://cpu-box.lan:8092",
    api_key="",
    model="qwen-test",
    context_tokens=32768,
    provider="llamacpp",
)

#: What the invented rogue is, on the 5e sheet.
OSSIAN_5E = {
    "name": "Ossian Vale",
    "level": 5,
    "abilities.str.score": 8,
    "abilities.dex.score": 18,
    "abilities.con.score": 14,
    "abilities.int.score": 12,
    "abilities.wis.score": 10,
    "abilities.cha.score": 13,
    "speed.base": 30,
    "alignment": "Chaotic Good",
    "languages": ["Common", "Elvish"],
    "skills.stealth.prof": "expertise",
}

#: What a model answers (a mix the definition accepts and refuses).
ANSWER = {
    "values": [
        {
            "path": "name",
            "value": "Ossian Vale",
            "confidence": "high",
            "note": "Carried over.",
            "from": ["name"],
        },
        {
            "path": "level",
            "value": "5",
            "confidence": "high",
            "note": "Same level.",
            "from": ["level"],
        },
        {
            "path": "abilities.dex.mod",
            "value": "4",
            "confidence": "high",
            "note": "Dexterity 18 is +4.",
            "from": ["abilities.dex.score"],
        },
        {
            "path": "abilities.str.mod",
            "value": "-1",
            "confidence": "medium",
            "note": "Strength 8 is -1.",
            "from": ["abilities.str.score"],
        },
        # Refused by the sheet: a Pathfinder modifier tops out at +7.
        {
            "path": "abilities.con.mod",
            "value": "12",
            "confidence": "low",
            "note": "Guessed.",
            "from": ["abilities.con.score"],
        },
        # Refused: not a rank on the scale.
        {
            "path": "skills.stealth.rank",
            "value": "banana",
            "confidence": "low",
            "note": "Unsure.",
            "from": ["skills.stealth.prof"],
        },
        # Refused: not a number.
        {
            "path": "speak.nothing",
            "value": "x",
            "confidence": "high",
            "note": "",
            "from": [],
        },
        {
            "path": "speed.base",
            "value": "25",
            "confidence": "low",
            "note": "Pathfinder's usual.",
            "from": ["speed.base"],
        },
    ],
    "entries": [
        {
            "field": "feats",
            "kind": "feat",
            "name": "Toughness",
            "confidence": "medium",
            "note": "Nearest to Alert.",
            "from": "Alert",
        },
        {
            "field": "inventory",
            "kind": "item",
            "name": "Corset Knife",
            "confidence": "high",
            "note": "A shortsword's cousin.",
            "from": "Shortsword",
        },
        {
            "field": "spells",
            "kind": "spell",
            "name": "Shadow Step",
            "confidence": "low",
            "note": "",
            "from": "",
        },
    ],
}


@pytest.fixture
def llm():
    with patch(
        "app.services.settings_service.get_llm_config", AsyncMock(return_value=CFG)
    ):
        yield


def _fake(monkeypatch, answer=ANSWER, **kw) -> LlmFake:
    fake = LlmFake(provider="llamacpp", text=json.dumps(answer), **kw)
    install_transport(monkeypatch, fake.handler)
    return fake


async def _world(db, world, api):
    systems = await game_system_service.ensure_builtin_systems(db)
    await sheet_definitions_service.ensure_builtin(db)
    world.campaign.game_system_id = systems["dnd5e"].id
    page = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=LoreType.player_character,
        title="Ossian Vale",
        body="",
    )
    db.add(page)
    await db.flush()
    world.characters["Ossian Vale"].lore_entry_id = page.id
    pack = ContentPack(
        scope="instance",
        system_id=systems["pf2e"].id,
        key="convert-test-rules",
        name="Test rules",
        format="questboard",
        status="active",
        licence={"id": "orc", "notice": "Test."},
    )
    db.add(pack)
    await db.flush()
    for kind, name in [("feat", "Toughness"), ("item", "Corset Knife")]:
        db.add(
            ReferenceEntry(
                pack_id=pack.id,
                system_id=systems["pf2e"].id,
                kind=kind,
                slug=name.lower().replace(" ", "-"),
                name=name,
                fields={},
            )
        )
    await db.flush()
    r = await api(
        "priya",
        "POST",
        f"/api/campaigns/{world.campaign.id}/lore/{page.id}/sheet",
        json={
            "data": OSSIAN_5E,
            "entries": [
                {"field": "feats", "kind": "feat", "name": "Alert"},
                {
                    "field": "inventory",
                    "kind": "item",
                    "name": "Shortsword",
                    "fields": {"qty": 1},
                },
            ],
        },
    )
    assert r.status_code == 201, r.text
    # The campaign moves to Pathfinder 2e: the sheet is for another system.
    world.campaign.game_system_id = systems["pf2e"].id
    await db.flush()
    return page, systems


def _url(world, page, tail="") -> str:
    return f"/api/campaigns/{world.campaign.id}/lore/{page.id}/sheet/convert{tail}"


async def _row(db, page):
    return await db.scalar(
        select(CharacterSheet)
        .where(CharacterSheet.lore_entry_id == page.id)
        .execution_options(populate_existing=True)
    )


async def _versions(db, sheet_id) -> int:
    return await db.scalar(
        select(func.count())
        .select_from(CharacterSheetVersion)
        .where(CharacterSheetVersion.sheet_id == sheet_id)
    )


async def _draft(api, world, page, who="priya"):
    return await api(who, "POST", _url(world, page, "/draft"))


# ── Where it is offered ──────────────────────────────────────────────────────


async def test_a_sheet_for_another_system_is_offered_the_conversion(
    api, world, db, llm
):
    page, _ = await _world(db, world, api)
    r = await api("priya", "GET", _url(world, page))
    out = r.json()
    assert out["offered"] is True and out["ai_configured"] is True
    assert out["from"]["key"] == "dnd5e" and out["to"]["key"] == "pf2e"
    sheet = await api(
        "priya", "GET", f"/api/campaigns/{world.campaign.id}/lore/{page.id}/sheet"
    )
    assert sheet.json()["other_system"]["campaign_system"]["key"] == "pf2e"
    # The sheet still reads as it was saved: its own system.
    assert sheet.json()["system"]["key"] == "dnd5e"


async def test_without_an_ai_the_offer_says_so_and_the_draft_is_refused(api, world, db):
    page, _ = await _world(db, world, api)
    with patch(
        "app.services.settings_service.get_llm_config", AsyncMock(return_value=None)
    ):
        offer = (await api("priya", "GET", _url(world, page))).json()
        r = await _draft(api, world, page)
    assert offer["offered"] is True and offer["ai_configured"] is False
    assert "needs the campaign's AI" in offer["detail"]
    assert r.status_code == 422 and "needs the campaign's AI" in r.json()["detail"]


async def test_a_sheet_already_for_the_campaigns_system_is_refused(api, world, db, llm):
    page, systems = await _world(db, world, api)
    world.campaign.game_system_id = systems["dnd5e"].id
    await db.flush()
    offer = (await api("priya", "GET", _url(world, page))).json()
    assert offer["offered"] is False and offer["reason"] == "same_system"
    r = await _draft(api, world, page)
    assert (
        r.status_code == 422
        and r.json()["detail"] == "This sheet is already for D&D 5e."
    )
    sheet = await api(
        "priya", "GET", f"/api/campaigns/{world.campaign.id}/lore/{page.id}/sheet"
    )
    assert sheet.json()["other_system"] is None


async def test_a_campaign_with_no_system_has_nothing_to_convert_into(
    api, world, db, llm
):
    page, _ = await _world(db, world, api)
    world.campaign.game_system_id = None
    await db.flush()
    offer = (await api("priya", "GET", _url(world, page))).json()
    assert offer["reason"] == "no_system"
    assert (await _draft(api, world, page)).status_code == 422


async def test_only_a_gm_or_the_characters_player_may(api, world, db, llm):
    page, _ = await _world(db, world, api)
    for who in ("marcus", "tomas"):
        r = await _draft(api, world, page, who)
        assert r.status_code == 403, (who, r.text)
        assert (await api(who, "GET", _url(world, page))).json()[
            "reason"
        ] == "not_allowed"
    assert (await _draft(api, world, page, "kit")).status_code in (403, 404)
    assert (
        await api(
            "marcus",
            "POST",
            _url(world, page, "/apply"),
            json={"data": {}, "expected_version": 1, "replace": True},
        )
    ).status_code == 403


# ── The draft ────────────────────────────────────────────────────────────────


async def test_the_model_is_asked_with_the_old_sheet_the_new_fields_and_a_schema(
    api, world, db, llm, monkeypatch
):
    page, _ = await _world(db, world, api)
    fake = _fake(monkeypatch)
    r = await _draft(api, world, page)
    assert r.status_code == 200, r.text
    assert len(fake.requests) == 1
    body = fake.last_body
    system, user = body["messages"][0], body["messages"][1]
    assert system["role"] == "system" and "convert" in system["content"].lower()
    assert "Never invent" in system["content"]
    prompt = user["content"]
    # The old sheet, with labels from its own definition…
    assert "abilities.dex.score — Dexterity: 18" in prompt
    assert "Old game: D&D 5e" in prompt and "New game: PF2e" in prompt
    assert "Alert" in prompt and "Shortsword" in prompt
    # …the numbers it worked out, the new fields with what they take…
    assert "abilities.dex.mod" in prompt and "perception.rank" in prompt
    assert "0 is Untrained" in prompt and "4 is Legendary" in prompt
    assert "whole number" in prompt
    # …and nothing the new sheet works out for itself.
    assert "saves.fortitude.total" not in prompt.split("New sheet's fields")[1]
    # The schema is on the wire, in both spellings llama.cpp servers read.
    fmt = body["response_format"]
    schema = fmt["json_schema"]["schema"]
    assert fmt["schema"] == schema and fmt["json_schema"]["strict"] is True
    path_enum = schema["properties"]["values"]["items"]["properties"]["path"]["enum"]
    assert "abilities.dex.mod" in path_enum and "level" in path_enum
    assert "saves.fortitude.total" not in path_enum
    assert set(
        schema["properties"]["entries"]["items"]["properties"]["field"]["enum"]
    ) == {
        "feats",
        "class_features",
        "inventory",
        "spells",
        "cantrips",
        "focus_spells",
        "innate_spells",
        "rituals",
    }
    assert schema["additionalProperties"] is False


async def test_the_draft_says_what_converted_what_did_not_and_changes_nothing(
    api, world, db, llm, monkeypatch
):
    page, _ = await _world(db, world, api)
    before = await _row(db, page)
    before_state = (before.version, before.definition_id, dict(before.data))
    before_versions = await _versions(db, before.id)
    _fake(monkeypatch)
    out = (await _draft(api, world, page)).json()

    assert (
        out["from"]["system"]["key"] == "dnd5e" and out["to"]["system"]["key"] == "pf2e"
    )
    assert out["needs_confirmation"] is True and out["committed"] is False
    assert out["version"] == before.version
    report = out["report"]
    got = {c["path"]: c for c in report["converted"]}
    assert got["abilities.dex.mod"]["value"] == 4
    assert got["abilities.dex.mod"]["confidence"] == "high"
    assert got["abilities.dex.mod"]["note"] == "Dexterity 18 is +4."
    assert got["abilities.dex.mod"]["from"] == ["Dexterity"]
    assert got["abilities.str.mod"]["value"] == -1
    assert got["speed.base"]["confidence"] == "low"
    assert got["level"]["spec"]["type"] == "int"
    # Refused by the new sheet, each with its reason, never silently saved.
    for path in ("abilities.con.mod", "skills.stealth.rank", "speak.nothing"):
        assert path not in got
    reasons = {r["source"]: r["reason"] for r in report["not_converted"]}
    assert "at most 7" in reasons["Constitution"]
    assert "Doesn't fit" in reasons["Stealth proficiency"] or any(
        "rank" in r for r in reasons.values()
    )
    # What the old sheet had and nothing took is said too.
    assert "Nothing on the PF2e sheet took this." in reasons["Intelligence"]
    # Entries: matched to the new rules by name, or kept as text.
    by_name = {e["name"]: e for e in report["entries"]}
    assert by_name["Toughness"]["status"] == "matched"
    assert by_name["Toughness"]["match"]["name"] == "Toughness"
    assert by_name["Corset Knife"]["status"] == "matched"
    assert by_name["Corset Knife"]["fields"] == {"qty": 1}
    assert by_name["Shadow Step"]["status"] == "text"
    assert by_name["Shadow Step"]["confidence"] == "low"
    assert report["counts"]["matched"] == 2 and report["counts"]["text"] == 1
    # AI use is counted.
    assert out["usage"]["calls"] == 1
    assert (
        out["usage"]["prompt_tokens"] == 900 and out["usage"]["completion_tokens"] == 40
    )

    # And nothing was saved.
    after = await _row(db, page)
    assert (after.version, after.definition_id, dict(after.data)) == before_state
    assert await _versions(db, after.id) == before_versions
    assert after.entries == before.entries


async def test_a_model_that_is_down_is_a_503_and_nothing_changes(
    api, world, db, llm, monkeypatch
):
    page, _ = await _world(db, world, api)
    _fake(monkeypatch, status_code=500)
    r = await _draft(api, world, page)
    assert r.status_code == 503
    assert r.json() == {
        "detail": "The AI could not convert this sheet. Nothing has changed. Try again."
    }
    assert (await _row(db, page)).system_id == (await _row(db, page)).system_id


async def test_an_answer_that_cannot_be_read_is_asked_for_again_then_a_503(
    api, world, db, llm, monkeypatch
):
    page, _ = await _world(db, world, api)
    fake = LlmFake(
        provider="llamacpp", text=json.dumps({"values": "no", "entries": []})
    )
    install_transport(monkeypatch, fake.handler)
    r = await _draft(api, world, page)
    assert r.status_code == 503 and "could not be read" in r.json()["detail"]
    assert len(fake.requests) == 2
    assert "previous answer was rejected" in fake.last_body["messages"][1]["content"]


async def test_a_value_the_model_gets_wrong_for_the_field_never_lands(
    api, world, db, llm, monkeypatch
):
    page, _ = await _world(db, world, api)
    bad = {
        "values": [
            {
                "path": "level",
                "value": "five",
                "confidence": "high",
                "note": "",
                "from": [],
            },
            {
                "path": "abilities.dex.mod",
                "value": "99",
                "confidence": "high",
                "note": "",
                "from": [],
            },
        ],
        "entries": [
            {
                "field": "feats",
                "kind": "item",
                "name": "Rope",
                "confidence": "low",
                "note": "",
                "from": "",
            },
        ],
    }
    _fake(monkeypatch, bad)
    out = (await _draft(api, world, page)).json()
    assert out["report"]["converted"] == [] and out["report"]["entries"] == []
    reasons = [r["reason"] for r in out["report"]["not_converted"]]
    assert "The answer wasn't a number." in reasons
    assert any("at most 7" in r for r in reasons)
    assert any("takes feat" in r for r in reasons)


# ── Applying it ──────────────────────────────────────────────────────────────


async def _accept(api, world, page, monkeypatch, who="priya", answer=ANSWER, **changes):
    _fake(monkeypatch, answer)
    draft = (await _draft(api, world, page, who)).json()
    data = {c["path"]: c["value"] for c in draft["report"]["converted"]}
    entries = [
        {k: e[k] for k in ("field", "kind", "name", "fields", "from_keys")}
        for e in draft["report"]["entries"]
    ]
    body = {
        "data": data,
        "sources": {c["path"]: c["from_keys"] for c in draft["report"]["converted"]},
        "entries": entries,
        "expected_version": draft["version"],
        "replace": True,
    }
    body.update(changes)
    return draft, await api(who, "POST", _url(world, page, "/apply"), json=body)


async def test_applying_converts_the_sheet_and_keeps_the_old_one_in_history(
    api, world, db, llm, monkeypatch
):
    page, systems = await _world(db, world, api)
    before = await _row(db, page)
    sheet_id, before_version = before.id, before.version
    old_versions = await _versions(db, sheet_id)
    draft, r = await _accept(api, world, page, monkeypatch)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["committed"] is True
    sheet = out["sheet"]
    assert sheet["system"]["key"] == "pf2e" and sheet["other_system"] is None
    assert sheet["id"] == str(sheet_id)
    assert sheet["data"]["abilities.dex.mod"] == 4 and sheet["data"]["level"] == 5
    assert "abilities.dex.score" not in sheet["data"]
    assert sorted(e["name"] for e in sheet["entries"]) == [
        "Corset Knife",
        "Shadow Step",
        "Toughness",
    ]
    assert {e["name"]: bool(e["ref"]) for e in sheet["entries"]}["Shadow Step"] is False
    # Table state of the old game starts clean.
    assert sheet["resources"] == {} and sheet["version"] == before_version + 1

    row = await _row(db, page)
    assert row.system_id == systems["pf2e"].id
    assert row.source_ref["converted_from"]["system"] == "dnd5e"
    assert row.source_ref["converted_from"]["sheet_version"] == before_version

    # The old sheet is kept: a version of it, then the new one's first.
    versions = (
        await db.scalars(
            select(CharacterSheetVersion)
            .where(CharacterSheetVersion.sheet_id == sheet_id)
            .order_by(CharacterSheetVersion.number)
        )
    ).all()
    assert len(versions) == old_versions + 2
    pre, post = versions[-2], versions[-1]
    assert (pre.kind, post.kind) == ("conversion", "conversion")
    assert pre.system_id == systems["dnd5e"].id and post.system_id == systems["pf2e"].id
    assert (
        pre.data["abilities.dex.score"] == 18
        and pre.summary == "Before converting to PF2e"
    )
    assert post.summary == "Converted from D&D 5e"

    # Listed, labelled with its system, and not to be put back.
    listing = (
        await api(
            "priya",
            "GET",
            f"/api/campaigns/{world.campaign.id}/sheets/{sheet_id}/versions",
        )
    ).json()
    old = [v for v in listing if v["system"]]
    assert old and all(v["restorable"] is False for v in old)
    assert old[0]["system"]["short_name"] == "D&D 5e"
    r = await api(
        "priya",
        "POST",
        f"/api/campaigns/{world.campaign.id}/sheets/{sheet_id}/versions/{pre.id}/restore",
        json={"expected_version": sheet["version"]},
    )
    assert r.status_code == 409 and "can't be put back" in r.json()["detail"]
    # A version of the new system still can be.
    assert listing[0]["restorable"] is True


async def test_applying_wants_the_say_so_and_the_version_looked_at(
    api, world, db, llm, monkeypatch
):
    page, _ = await _world(db, world, api)
    _, r = await _accept(api, world, page, monkeypatch, replace=False)
    assert r.status_code == 409 and "Confirm to go on" in r.json()["detail"]
    assert (await _row(db, page)).source_ref == {}
    _, r = await _accept(api, world, page, monkeypatch, expected_version=99)
    assert r.status_code == 409
    assert r.json()["current"]["system"]["key"] == "dnd5e"
    assert (await _row(db, page)).system_id is not None
    sheet = await _row(db, page)
    assert sheet.definition_version and "converted_from" not in sheet.source_ref


async def test_an_edited_draft_is_checked_again_not_trusted(
    api, world, db, llm, monkeypatch
):
    page, _ = await _world(db, world, api)
    draft, r = await _accept(
        api, world, page, monkeypatch, data={"abilities.dex.mod": 40}
    )
    assert r.status_code == 422
    assert r.json()["errors"][0]["message"].endswith("at most 7.")
    # An edit that fits is taken as the person left it.
    _, r = await _accept(
        api, world, page, monkeypatch, data={"abilities.dex.mod": 3, "level": 5}
    )
    assert r.status_code == 200
    assert r.json()["sheet"]["data"]["abilities.dex.mod"] == 3
    # Apply never asks the model: two drafts above, no third request.


async def test_applying_asks_the_model_nothing(api, world, db, llm, monkeypatch):
    page, _ = await _world(db, world, api)
    fake = _fake(monkeypatch)
    draft = (await _draft(api, world, page)).json()
    assert len(fake.requests) == 1
    r = await api(
        "priya",
        "POST",
        _url(world, page, "/apply"),
        json={
            "data": {"level": 5},
            "entries": [],
            "expected_version": draft["version"],
            "replace": True,
        },
    )
    assert r.status_code == 200 and len(fake.requests) == 1


async def test_a_draft_with_nothing_on_it_is_refused(api, world, db, llm):
    page, _ = await _world(db, world, api)
    sheet = await _row(db, page)
    r = await api(
        "priya",
        "POST",
        _url(world, page, "/apply"),
        json={
            "data": {},
            "entries": [],
            "expected_version": sheet.version,
            "replace": True,
        },
    )
    assert (
        r.status_code == 422 and "Nothing from the old sheet fit" in r.json()["detail"]
    )


# ── The GM's locks ───────────────────────────────────────────────────────────


async def test_what_the_gm_locked_stays_for_a_player_and_the_models_word_is_not_taken(
    api, world, db, llm, monkeypatch
):
    page, _ = await _world(db, world, api)
    sheet = await _row(db, page)
    r = await api(
        "dana",
        "PATCH",
        f"/api/campaigns/{world.campaign.id}/sheets/{sheet.id}",
        json={
            "expected_version": sheet.version,
            "locks": {"level": True, "name": True},
        },
    )
    assert r.status_code == 200, r.text
    _fake(
        monkeypatch,
        {
            "values": [
                {
                    "path": "level",
                    "value": "9",
                    "confidence": "high",
                    "note": "",
                    "from": ["level"],
                },
                {
                    "path": "abilities.dex.mod",
                    "value": "4",
                    "confidence": "high",
                    "note": "",
                    "from": [],
                },
            ],
            "entries": [],
        },
    )
    out = (await _draft(api, world, page)).json()
    paths = [c["path"] for c in out["report"]["converted"]]
    assert paths == ["abilities.dex.mod"]
    assert any(
        r["reason"] == "This is locked on the sheet."
        for r in out["report"]["not_converted"]
    )
    assert {k["path"]: k["value"] for k in out["report"]["kept"]} == {
        "level": 5,
        "name": "Ossian Vale",
    }
    r = await api(
        "priya",
        "POST",
        _url(world, page, "/apply"),
        json={
            "data": {"abilities.dex.mod": 4},
            "entries": [],
            "expected_version": out["version"],
            "replace": True,
        },
    )
    assert r.status_code == 200, r.text
    data = r.json()["sheet"]["data"]
    assert data["level"] == 5 and data["name"] == "Ossian Vale"
    assert set((await _row(db, page)).locked_paths) == {"level", "name"}
    # …and a player may not smuggle the locked value in through the apply.
    sheet = await _row(db, page)
    r = await api(
        "priya",
        "POST",
        _url(world, page, "/apply"),
        json={
            "data": {"level": 9},
            "entries": [],
            "expected_version": sheet.version,
            "replace": True,
        },
    )
    assert r.status_code in (409, 422)


async def test_a_gm_is_never_locked_out_of_a_conversion(
    api, world, db, llm, monkeypatch
):
    page, _ = await _world(db, world, api)
    sheet = await _row(db, page)
    await api(
        "dana",
        "PATCH",
        f"/api/campaigns/{world.campaign.id}/sheets/{sheet.id}",
        json={"expected_version": sheet.version, "locks": {"level": True}},
    )
    _fake(monkeypatch)
    draft, r = await _accept(api, world, page, monkeypatch, who="dana")
    assert "level" in {c["path"] for c in draft["report"]["converted"]}
    assert r.status_code == 200, r.text


# ── What was hidden stays hidden (#1704) ─────────────────────────────────────

ONLY_ME = {"kind": "mine"}
SECRET = "412, not the 30 on the papers"


async def _hide(api, world, db, page, visibility, data=None):
    row = await _row(db, page)
    r = await api(
        "priya",
        "PATCH",
        f"/api/campaigns/{world.campaign.id}/sheets/{row.id}",
        json={
            "expected_version": row.version,
            "data": data or {},
            "visibility": visibility,
        },
    )
    assert r.status_code == 200, r.text


def _with_age(cited) -> dict:
    age = {
        "path": "origin.age",
        "value": SECRET,
        "confidence": "high",
        "note": "",
        "from": cited,
    }
    return {**ANSWER, "values": [*ANSWER["values"], age]}


async def _sheet_as(api, world, page, who) -> str:
    r = await api(who, "GET", _url(world, page).removesuffix("/convert"))
    assert r.status_code == 200, r.text
    return r.text


async def test_a_hidden_value_stays_hidden_under_its_new_name(
    api, world, db, llm, monkeypatch
):
    page, _ = await _world(db, world, api)
    await _hide(api, world, db, page, {"age": ONLY_ME}, {"age": SECRET})
    assert SECRET not in await _sheet_as(api, world, page, "marcus")
    draft, r = await _accept(api, world, page, monkeypatch, answer=_with_age(["age"]))
    assert r.status_code == 200, r.text
    # The spell nobody could place counts as made from anything, the age too.
    assert draft["report"]["hidden"] == ["Age", "Spells"]
    visibility = (await _row(db, page)).field_visibility
    assert {k: v["kind"] for k, v in visibility.items()} == {
        "origin.age": "mine",
        "spells": "mine",
    }
    assert SECRET not in await _sheet_as(api, world, page, "marcus")
    # Its player and the GM read it, and the rest is open as before.
    assert SECRET in await _sheet_as(api, world, page, "priya")
    assert SECRET in await _sheet_as(api, world, page, "dana")
    assert "Ossian Vale" in await _sheet_as(api, world, page, "marcus")


@pytest.mark.parametrize("cited", [[], ["nothing.here"], ["age", "nothing.here"], 5])
async def test_a_value_from_who_knows_where_counts_as_from_what_was_hidden(
    api, world, db, llm, monkeypatch, cited
):
    page, _ = await _world(db, world, api)
    await _hide(api, world, db, page, {"age": ONLY_ME}, {"age": SECRET})
    _, r = await _accept(api, world, page, monkeypatch, answer=_with_age(cited))
    assert r.status_code == 200, r.text
    assert SECRET not in await _sheet_as(api, world, page, "marcus")


async def test_a_client_that_sends_no_sources_opens_nothing(
    api, world, db, llm, monkeypatch
):
    page, _ = await _world(db, world, api)
    await _hide(api, world, db, page, {"age": ONLY_ME}, {"age": SECRET})
    _, r = await _accept(
        api, world, page, monkeypatch, answer=_with_age(["age"]), sources={}
    )
    assert r.status_code == 200, r.text
    assert SECRET not in await _sheet_as(api, world, page, "marcus")


async def test_a_value_of_two_hidden_ones_is_as_private_as_both(
    api, world, db, llm, monkeypatch
):
    """Shown to Marcus only and shown to Tomas only: neither may read both."""
    page, _ = await _world(db, world, api)
    chosen = {
        who: {"kind": "chosen", "people": [{"user_id": str(world.id(who))}]}
        for who in ("marcus", "tomas")
    }
    await _hide(
        api,
        world,
        db,
        page,
        {"age": chosen["marcus"], "alignment": chosen["tomas"]},
        {"age": SECRET},
    )
    _, r = await _accept(
        api, world, page, monkeypatch, answer=_with_age(["age", "alignment"])
    )
    assert r.status_code == 200, r.text
    assert (await _row(db, page)).field_visibility["origin.age"] == {"kind": "gm"}


async def test_a_hidden_list_stays_hidden_whatever_list_it_lands_in(
    api, world, db, llm, monkeypatch
):
    page, _ = await _world(db, world, api)
    await _hide(api, world, db, page, {"feats": ONLY_ME})
    # The old feat becomes an item, among items anyone may see.
    moved = {**ANSWER["entries"][1], "from": "Alert"}
    _, r = await _accept(
        api,
        world,
        page,
        monkeypatch,
        answer={**ANSWER, "entries": [moved]},
    )
    assert r.status_code == 200, r.text
    visibility = (await _row(db, page)).field_visibility
    assert visibility["inventory"]["kind"] == "mine"
    assert "Corset Knife" not in await _sheet_as(api, world, page, "marcus")


async def test_a_hidden_column_hides_what_is_made_from_its_list(
    api, world, db, llm, monkeypatch
):
    """The list is open and one column of it isn't: the model read them both."""
    page, _ = await _world(db, world, api)
    await _hide(
        api,
        world,
        db,
        page,
        {"features[*].text": ONLY_ME},
        {"features": [{"name": "Old scar", "text": SECRET}]},
    )
    assert SECRET not in await _sheet_as(api, world, page, "marcus")
    _, r = await _accept(api, world, page, monkeypatch, answer=_with_age(["features"]))
    assert r.status_code == 200, r.text
    visibility = (await _row(db, page)).field_visibility
    assert visibility["origin.age"]["kind"] == "mine"
    assert SECRET not in await _sheet_as(api, world, page, "marcus")


async def test_a_locked_value_is_as_open_as_it_was(api, world, db, llm, monkeypatch):
    """It is the old value under its old name, so nothing about it is in doubt."""
    page, _ = await _world(db, world, api)
    await _hide(api, world, db, page, {"age": ONLY_ME}, {"age": SECRET})
    sheet = await _row(db, page)
    r = await api(
        "dana",
        "PATCH",
        f"/api/campaigns/{world.campaign.id}/sheets/{sheet.id}",
        json={"expected_version": sheet.version, "locks": {"level": True}},
    )
    assert r.status_code == 200, r.text
    draft, r = await _accept(api, world, page, monkeypatch, answer=_with_age(["age"]))
    assert r.status_code == 200, r.text
    assert [k["path"] for k in draft["report"]["kept"]] == ["level"]
    visibility = (await _row(db, page)).field_visibility
    assert "level" not in visibility and "origin.age" in visibility


async def test_a_sheet_that_hid_nothing_hides_nothing_after(
    api, world, db, llm, monkeypatch
):
    page, _ = await _world(db, world, api)
    draft, r = await _accept(api, world, page, monkeypatch, answer=_with_age([]))
    assert r.status_code == 200, r.text
    assert draft["report"]["hidden"] == []
    assert (await _row(db, page)).field_visibility == {}


async def test_xp_that_waits_for_its_player_survives_a_conversion(
    api, world, db, llm, monkeypatch
):
    page, _ = await _world(db, world, api)
    award = XpAward(
        campaign_id=world.campaign.id, amount=500, scope=XpAwardScope.member, note="x"
    )
    db.add(award)
    await db.flush()
    row = await _row(db, page)
    row.source_ref = {sheet_archive.AWARDS_WAITING: [str(award.id)]}
    await db.flush()
    _, r = await _accept(api, world, page, monkeypatch)
    assert r.status_code == 200, r.text
    moved = await sheet_archive.claim_awards(
        db,
        world.campaign.id,
        page.id,
        world.characters["Ossian Vale"].id,
        world.id("priya"),
    )
    assert moved == 1
