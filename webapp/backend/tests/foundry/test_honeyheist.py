"""The Honey Heist Foundry adapter (#1528, D357): NPC actor, members, readiness.

Contract: docs/design/foundry-honeyheist.md.
"""

import pytest

from app.foundry.adapters import (
    GENERIC,
    REGISTRY,
    HoneyHeistAdapter,
    NpcSource,
    adapter_for,
    foundry_system_id,
)
from app.foundry.adapters.honeyheist import MEMBER_FIELDS
from app.services import foundry_members, foundry_push
from tests.foundry.conftest import make_world

adapter = HoneyHeistAdapter()


def actor(**kw):
    doc = adapter.npc_actor(NpcSource(name="Warden Pike", **kw))
    assert doc is not None
    return doc


# ── The registry ─────────────────────────────────────────────────────────────


def test_the_registry_returns_the_adapter_for_honeyheist():
    assert isinstance(adapter_for("honeyheist"), HoneyHeistAdapter)
    assert REGISTRY["honeyheist"].system_key == "honeyheist"
    assert adapter_for("starfinder") is GENERIC


def test_the_foundry_system_id_is_the_systems_not_the_key():
    assert foundry_system_id("honeyheist") == "honey-heist"
    assert foundry_system_id("pf2e") == "pf2e"
    assert foundry_system_id("dnd5e") == "dnd5e"
    assert foundry_system_id("unknown") == "unknown"
    assert foundry_system_id(None) is None


# ── The NPC ──────────────────────────────────────────────────────────────────


def test_an_npc_is_a_character_with_the_generic_journal():
    doc = actor(occupation="Zookeeper", summary_md="Keeps the bears in.")
    assert doc["type"] == "character"
    assert doc["name"] == "Warden Pike"
    assert "system" not in doc
    assert "Zookeeper" in doc["journal"]["html"]
    assert "Keeps the bears in." in doc["journal"]["html"]


def test_an_npc_with_a_bear_carries_both_stats():
    doc = actor(values={"bear": 2})
    assert doc["system"] == {"stats": {"bear": 2, "criminal": 4}}
    assert doc["journal"]["html"]


@pytest.mark.parametrize("bad", [7, -1, "lots", None, True])
def test_an_npc_with_no_usable_bear_has_no_stats(bad):
    assert "system" not in actor(values={"bear": bad})


def test_an_npc_keeps_its_portrait():
    doc = adapter.npc_actor(
        NpcSource(name="Pike", img="https://example.com/pike.png")
    )
    assert doc["img"] == "https://example.com/pike.png"
    assert doc["prototypeToken"] == {"texture": {"src": doc["img"]}}


# ── Members ──────────────────────────────────────────────────────────────────


def test_member_fields_are_bear_and_criminal_and_fit_the_modules_limits():
    fields = adapter.member_fields()
    assert [(f.key, f.path) for f in fields] == [
        ("bear", "system.stats.bear"),
        ("criminal", "system.stats.criminal"),
    ]
    assert tuple(fields) == MEMBER_FIELDS
    import re

    for f in fields:  # members.js KEY_RE and PATH_RE
        assert re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,39}", f.key)
        assert re.fullmatch(r"[A-Za-z][A-Za-z0-9_.]{0,99}", f.path)


def test_a_member_summary_has_bear_and_criminal():
    s = adapter.actor_to_member({"bear": 4, "criminal": 2})
    assert (s.bear, s.criminal) == (4, 2)
    assert foundry_members.summary_out(s) == {"bear": 4, "criminal": 2}


def test_a_member_summary_tolerates_the_wrong_types():
    assert adapter.actor_to_member({"bear": "x", "criminal": 9}) is None
    assert adapter.actor_to_member({}) is None
    assert adapter.actor_to_member(None) is None
    s = adapter.actor_to_member({"bear": "4", "criminal": None})
    assert (s.bear, s.criminal) == (4, None)
    assert foundry_members.summary_out(s) == {"bear": 4}


# ── Readiness ────────────────────────────────────────────────────────────────


async def test_a_honeyheist_campaign_in_a_honey_heist_world_is_ready(
    db, campaign, gm_user, game_systems
):
    campaign.game_system_id = game_systems["honeyheist"].id
    await make_world(db, campaign, gm_user, system_id="honey-heist")
    ready = await foundry_push.readiness(db, campaign.id)
    assert isinstance(ready.adapter, HoneyHeistAdapter)
    assert ready.mismatch is None


@pytest.mark.parametrize("world_system", ["pf2e", "dnd5e", "honeyheist"])
async def test_another_world_is_refused_not_given_the_generic_fallback(
    db, campaign, gm_user, game_systems, world_system
):
    campaign.game_system_id = game_systems["honeyheist"].id
    await make_world(db, campaign, gm_user, system_id=world_system)
    ready = await foundry_push.readiness(db, campaign.id)
    assert isinstance(ready.adapter, HoneyHeistAdapter)
    assert ready.mismatch == {"campaign": "honeyheist", "world": world_system}


async def test_a_honeyheist_npc_push_queues_a_character(
    db, campaign, gm_user, gm_client, game_systems
):
    from tests.foundry.test_push_routes import npc_run, only_command, push

    campaign.game_system_id = game_systems["honeyheist"].id
    await make_world(db, campaign, gm_user, system_id="honey-heist")
    run = await npc_run(db, campaign)
    r = await push(gm_client, campaign, "generation_result", run.id)
    assert r.status_code == 202, r.text
    doc = (await only_command(db, campaign)).payload["document"]
    assert doc["type"] == "character"
    assert doc["journal"]["title"] == "Aldous Pellow"


async def test_a_push_to_the_wrong_world_is_refused(
    db, campaign, gm_user, gm_client, game_systems
):
    from tests.foundry.test_push_routes import npc_run, push

    campaign.game_system_id = game_systems["honeyheist"].id
    await make_world(db, campaign, gm_user, system_id="pf2e")
    run = await npc_run(db, campaign)
    r = await push(gm_client, campaign, "generation_result", run.id)
    assert r.status_code == 409
    assert "Honey Heist" in r.json()["detail"] and "pf2e" in r.json()["detail"]
