"""Foundry member sync: adapter, service, socket, routes, members list (#7, #8).

Contract: docs/design/foundry-members.md.
"""

import asyncio
import json
import uuid
from datetime import datetime, timezone

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.foundry.adapters import adapter_for
from app.models.campaign import CampaignMember, MemberRole
from app.models.campaign_character import CampaignCharacter
from app.models.foundry import FoundryActor
from app.services import foundry_link, foundry_members
from tests.foundry.conftest import fuser, make_world, pair, until

NOW = datetime(2026, 11, 13, 12, 0, tzinfo=timezone.utc)
PF2E = adapter_for("pf2e")
KEYS = {f.key for f in PF2E.member_fields()}


def url(campaign, tail=""):
    return f"/api/campaigns/{campaign.id}/foundry{tail}"


def sent_actor(doc_id="A1", name="Skell Eton", **over):
    return {
        "id": doc_id,
        "name": name,
        "owners": ["Brenna"],
        "values": {
            "level": 8,
            "class": "Investigator",
            "ancestry": "Skeleton",
            "heritage": "Sturdy Skeleton",
            "hp": 106,
            "hp_max": 106,
            "ac": 23,
        },
        **over,
    }


def event(*actors):
    return {"type": "event", "name": "actors", "data": {"actors": list(actors)}}


async def add_character(db, campaign, user, name, **kw):
    c = CampaignCharacter(campaign_id=campaign.id, user_id=user.id, name=name, **kw)
    db.add(c)
    await db.flush()
    return c


async def actors_in(db):
    return (
        (
            await db.execute(
                select(FoundryActor)
                .order_by(FoundryActor.document_id)
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )


async def reload(db, character):
    await db.refresh(character)
    return character


@pytest_asyncio.fixture
async def world_row(db, pf2e_campaign, gm_user):
    return await make_world(db, pf2e_campaign, gm_user)


async def store(db, campaign, world, *actors):
    clean = foundry_members.validate_snapshot({"actors": list(actors)}, KEYS)
    assert clean is not None
    linked = await foundry_members.store_snapshot(db, campaign.id, world.id, clean, NOW)
    await db.flush()
    return linked


# ── The adapter ──────────────────────────────────────────────────────────────


def test_pf2e_member_fields_are_the_table():
    assert {f.key: f.path for f in PF2E.member_fields()} == {
        "level": "system.details.level.value",
        "class": "class.name",
        "ancestry": "ancestry.name",
        "heritage": "heritage.name",
        "hp": "system.attributes.hp.value",
        "hp_max": "system.attributes.hp.max",
        "ac": "system.attributes.ac.value",
    }
    assert all(foundry_members.PATH_RE.match(f.path) for f in PF2E.member_fields())


def test_actor_to_member_full_values():
    s = PF2E.actor_to_member(sent_actor()["values"])
    assert (s.level, s.class_name, s.ancestry, s.heritage, s.hp, s.ac) == (
        8,
        "Investigator",
        "Skeleton",
        "Sturdy Skeleton",
        (106, 106),
        23,
    )


def test_actor_to_member_missing_values_are_left_out():
    s = PF2E.actor_to_member({"level": 3, "class": "Fighter"})
    assert s.level == 3 and s.class_name == "Fighter"
    assert s.ancestry is None and s.heritage is None and s.hp is None and s.ac is None
    # HP needs both halves.
    assert PF2E.actor_to_member({"hp": 5}) is None
    assert PF2E.actor_to_member({"hp": 5, "level": 1}).hp is None


def test_actor_to_member_wrong_types_are_left_out_never_an_error():
    s = PF2E.actor_to_member(
        {
            "level": [8],
            "class": 12,
            "ancestry": None,
            "heritage": {"a": 1},
            "hp": True,
            "hp_max": float("nan"),
            "ac": "high",
        }
    )
    assert s is None
    assert PF2E.actor_to_member({}) is None
    assert PF2E.actor_to_member("nope") is None


def test_actor_to_member_numbers_as_strings():
    s = PF2E.actor_to_member({"level": "8", "hp": " 10 ", "hp_max": "12.0", "ac": "23"})
    assert s.level == 8 and s.hp == (10, 12) and s.ac == 23


# ── Validation ───────────────────────────────────────────────────────────────


def test_validate_caps_and_types():
    long = "x" * 500
    out = foundry_members.validate_snapshot(
        {
            "actors": [
                {
                    "id": "A1",
                    "name": long,
                    "owners": [long] + [f"o{i}" for i in range(20)] + [7, None],
                    "values": {
                        "level": 5,
                        "class": long,
                        "hp": True,
                        "ac": float("inf"),
                        "bogus": "not a field",
                        "ancestry": None,
                    },
                },
                {"id": "x" * 65, "name": "Too long id", "owners": []},
                {"id": "A2", "name": "  ", "owners": []},
                {"id": "A1", "name": "Duplicate", "owners": []},
                "junk",
                {"id": 5, "name": "Int id"},
            ]
        },
        KEYS,
    )
    assert len(out) == 1
    a = out[0]
    assert len(a["name"]) == 200
    assert len(a["owners"]) == 10 and len(a["owners"][0]) == 100
    assert a["values"] == {"level": 5, "class": "x" * 200, "ancestry": None}


@pytest.mark.parametrize(
    "data",
    [
        None,
        [],
        {},
        {"actors": "no"},
        {"actors": [{"id": f"A{i}", "name": "n"} for i in range(51)]},
    ],
)
def test_validate_refuses_a_malformed_or_oversize_event(data):
    assert foundry_members.validate_snapshot(data, KEYS) is None


def test_request_frame_checks_its_paths():
    assert foundry_members.request_frame(PF2E.member_fields())["fields"][0] == {
        "key": "level",
        "path": "system.details.level.value",
    }
    from app.foundry.adapters import MemberField

    assert foundry_members.request_frame([MemberField("a", "bad path")]) is None
    assert foundry_members.request_frame([]) is None
    many = [MemberField(f"k{i}", f"p{i}") for i in range(21)]
    assert foundry_members.request_frame(many) is None


# ── The snapshot and the links ───────────────────────────────────────────────


async def test_snapshot_replaces_and_upserts(db, pf2e_campaign, world_row):
    await store(
        db, pf2e_campaign, world_row, sent_actor("A1"), sent_actor("A2", "Brenna")
    )
    assert [a.document_id for a in await actors_in(db)] == ["A1", "A2"]
    await store(
        db,
        pf2e_campaign,
        world_row,
        sent_actor("A2", "Brenna Renamed", owners=["Skell"]),
        sent_actor("A3", "Newcomer"),
    )
    rows = {a.document_id: a for a in await actors_in(db)}
    assert set(rows) == {"A2", "A3"}  # A1 was not sent again: gone
    assert rows["A2"].name == "Brenna Renamed" and rows["A2"].owners == ["Skell"]
    await store(db, pf2e_campaign, world_row)
    assert await actors_in(db) == []


async def test_nul_and_lone_surrogates_are_stripped_before_storing(
    db, pf2e_campaign, world_row
):
    """A player can put a NUL in their actor's name; PostgreSQL refuses it in
    TEXT and JSONB, and a raise in the socket loop would drop the campaign's
    link over and over (the review of #1398)."""
    bad = sent_actor("A\x001", "Bren\x00na\ud800", owners=["Sk\x00ell", "\x00"])
    bad["values"] = {"class": "Inves\x00tigator", "level": 3}
    await store(db, pf2e_campaign, world_row, bad)
    (row,) = await actors_in(db)
    assert row.document_id == "A1" and row.name == "Brenna"
    assert row.owners == ["Skell"]
    assert row.values["class"] == "Investigator"


def test_clean_text():
    from app.foundry.text import clean_text

    assert clean_text("a\x00b\udc00c") == "abc"
    assert clean_text("Brenna") == "Brenna"


async def test_auto_link_exact_case_and_spaces(db, pf2e_campaign, world_row, gm_user):
    skell = await add_character(db, pf2e_campaign, gm_user, "Skell Eton")
    other = await add_character(db, pf2e_campaign, gm_user, "Brenna", is_active=False)
    n = await store(
        db,
        pf2e_campaign,
        world_row,
        sent_actor("A1", "  skell ETON "),
        sent_actor("A2", "Nobody Known"),
    )
    assert n == 1
    await reload(db, skell)
    assert (skell.foundry_document_id, skell.foundry_link_source) == ("A1", "auto")
    await reload(db, other)
    assert other.foundry_document_id is None


async def test_auto_link_by_heard_as(db, pf2e_campaign, world_row, gm_user):
    c = await add_character(db, pf2e_campaign, gm_user, "Viquilonto", heard_as=["Vic"])
    await store(db, pf2e_campaign, world_row, sent_actor("A9", "vic"))
    await reload(db, c)
    assert c.foundry_document_id == "A9"


async def test_two_matches_means_no_link(db, pf2e_campaign, world_row, gm_user):
    a = await add_character(db, pf2e_campaign, gm_user, "Skell")
    b = await add_character(
        db, pf2e_campaign, gm_user, "Other", heard_as=["skell"], is_active=False
    )
    await store(db, pf2e_campaign, world_row, sent_actor("A1", "Skell"))
    for c in (a, b):
        await reload(db, c)
        assert c.foundry_document_id is None
    # And two actors for one character: neither links.
    solo = await add_character(db, pf2e_campaign, gm_user, "Twin", is_active=False)
    await store(
        db, pf2e_campaign, world_row, sent_actor("T1", "Twin"), sent_actor("T2", "twin")
    )
    await reload(db, solo)
    assert solo.foundry_document_id is None


async def test_auto_link_never_overrides_a_gm_link(
    db, pf2e_campaign, world_row, gm_user
):
    mine = await add_character(
        db,
        pf2e_campaign,
        gm_user,
        "Elsewhere",
        foundry_document_id="A1",
        foundry_link_source="gm",
    )
    same_name = await add_character(
        db, pf2e_campaign, gm_user, "Skell", is_active=False
    )
    await store(db, pf2e_campaign, world_row, sent_actor("A1", "Skell"))
    await reload(db, mine)
    await reload(db, same_name)
    assert (mine.foundry_document_id, mine.foundry_link_source) == ("A1", "gm")
    assert same_name.foundry_document_id is None  # A1 is taken


async def test_a_snapshot_never_removes_a_link(db, pf2e_campaign, world_row, gm_user):
    c = await add_character(db, pf2e_campaign, gm_user, "Skell")
    await store(db, pf2e_campaign, world_row, sent_actor("A1", "Skell"))
    await store(db, pf2e_campaign, world_row)  # the actor is gone from the world
    await reload(db, c)
    assert c.foundry_document_id == "A1"


async def test_unpair_clears_links_and_rows(db, pf2e_campaign, world_row, gm_user):
    c = await add_character(db, pf2e_campaign, gm_user, "Skell")
    await store(db, pf2e_campaign, world_row, sent_actor("A1", "Skell"))
    await reload(db, c)
    assert c.foundry_document_id == "A1"
    await foundry_link.unpair_world(db, pf2e_campaign.id)
    await db.flush()
    await reload(db, c)
    assert c.foundry_document_id is None and c.foundry_link_source is None
    assert await actors_in(db) == []


# ── Routes ───────────────────────────────────────────────────────────────────


async def test_actors_route_shape(db, pf2e_campaign, world_row, gm_user, gm_client):
    c = await add_character(db, pf2e_campaign, gm_user, "Skell Eton")
    await store(
        db, pf2e_campaign, world_row, sent_actor("A1"), sent_actor("A2", "Brenna")
    )
    r = await gm_client.get(url(pf2e_campaign, "/actors"))
    assert r.status_code == 200
    body = r.json()
    assert (
        body["synced_at"] and body["connected"] is False and body["supported"] is True
    )
    second, first = body["actors"]  # by name: Brenna, then Skell Eton
    assert first == {
        "document_id": "A1",
        "name": "Skell Eton",
        "owners": ["Brenna"],
        "summary": {
            "level": 8,
            "class": "Investigator",
            "ancestry": "Skeleton",
            "heritage": "Sturdy Skeleton",
            "hp": {"value": 106, "max": 106},
            "ac": 23,
        },
        "character_id": str(c.id),
    }
    assert second["character_id"] is None


async def test_actors_route_unsupported_without_a_world(campaign, gm_client):
    r = await gm_client.get(url(campaign, "/actors"))
    assert r.json() == {
        "synced_at": None,
        "connected": False,
        "supported": False,
        "users": [],
        "actors": [],
    }


async def test_actors_route_unsupported_for_a_system_without_an_adapter(
    db, campaign, gm_user, gm_client
):
    await make_world(db, campaign, gm_user)
    r = await gm_client.get(url(campaign, "/actors"))
    assert r.json()["supported"] is False


@pytest.mark.parametrize(
    "method,tail,body",
    [
        ("get", "/actors", None),
        ("post", "/actors/refresh", None),
    ],
)
async def test_actor_routes_refuse_a_player(
    method, tail, body, campaign_with_player, player_client
):
    r = await player_client.request(method.upper(), url(campaign_with_player, tail))
    assert r.status_code == 403


async def test_link_route_refuses_a_player(campaign_with_player, player_client):
    r = await player_client.put(
        f"/api/campaigns/{campaign_with_player.id}/characters/{uuid.uuid4()}/foundry",
        json={"document_id": None},
    )
    assert r.status_code == 403


async def test_actor_routes_refuse_signed_out(campaign, anon_client):
    assert (await anon_client.get(url(campaign, "/actors"))).status_code == 401
    assert (await anon_client.post(url(campaign, "/actors/refresh"))).status_code == 401


async def test_refresh_409_when_the_world_is_not_open(
    pf2e_campaign, world_row, gm_client
):
    r = await gm_client.post(url(pf2e_campaign, "/actors/refresh"))
    assert r.status_code == 409
    assert r.json() == {"detail": foundry_members.MSG_NOT_OPEN}


async def test_refresh_409_when_the_adapter_has_no_member_fields(
    db, campaign, gm_user, gm_client, env
):
    await make_world(db, campaign, gm_user)
    await env.redis.set(foundry_link.holder_key(campaign.id), json.dumps({"conn": "x"}))
    r = await gm_client.post(url(campaign, "/actors/refresh"))
    assert r.status_code == 409
    assert r.json()["detail"] == foundry_members.MSG_UNSUPPORTED
    assert foundry_members.want_actors_key(campaign.id) not in env.redis.strings


async def test_refresh_202_sets_the_key_and_nudges(
    pf2e_campaign, world_row, gm_client, env
):
    await env.redis.set(
        foundry_link.holder_key(pf2e_campaign.id), json.dumps({"conn": "x"})
    )
    r = await gm_client.post(url(pf2e_campaign, "/actors/refresh"))
    assert r.status_code == 202
    assert r.json() == {
        "detail": "Wayside Table asked the Foundry world for its characters."
    }
    key = foundry_members.want_actors_key(pf2e_campaign.id)
    assert key in env.redis.strings and env.redis.expires[key] == 300
    assert any(m == str(pf2e_campaign.id) for _, m in env.redis.published)


async def test_link_and_unlink_routes(db, pf2e_campaign, world_row, gm_user, gm_client):
    a = await add_character(db, pf2e_campaign, gm_user, "Alpha")
    b = await add_character(db, pf2e_campaign, gm_user, "Beta", is_active=False)
    await store(db, pf2e_campaign, world_row, sent_actor("A1", "Someone"))
    base = f"/api/campaigns/{pf2e_campaign.id}/characters"

    r = await gm_client.put(f"{base}/{a.id}/foundry", json={"document_id": "A1"})
    assert r.status_code == 200
    body = r.json()
    assert body["unlinked_character_id"] is None
    assert (
        body["foundry"]["document_id"] == "A1" and body["foundry"]["in_world"] is True
    )
    assert body["foundry"]["summary"]["level"] == 8
    await reload(db, a)
    assert (a.foundry_document_id, a.foundry_link_source) == ("A1", "gm")

    # One actor, one character: linking it to b unlinks a.
    r = await gm_client.put(f"{base}/{b.id}/foundry", json={"document_id": "A1"})
    assert r.status_code == 200 and r.json()["unlinked_character_id"] == str(a.id)
    await reload(db, a)
    await reload(db, b)
    assert a.foundry_document_id is None and b.foundry_document_id == "A1"

    r = await gm_client.put(f"{base}/{b.id}/foundry", json={"document_id": None})
    assert r.status_code == 200 and r.json()["foundry"] is None
    await reload(db, b)
    assert b.foundry_document_id is None and b.foundry_link_source is None


async def test_link_route_errors(db, pf2e_campaign, world_row, gm_user, gm_client):
    a = await add_character(db, pf2e_campaign, gm_user, "Alpha")
    await store(db, pf2e_campaign, world_row, sent_actor("A1", "Someone"))
    base = f"/api/campaigns/{pf2e_campaign.id}/characters"
    r = await gm_client.put(f"{base}/{a.id}/foundry", json={"document_id": "NOPE"})
    assert r.status_code == 422 and "detail" in r.json()
    r = await gm_client.put(
        f"{base}/{uuid.uuid4()}/foundry", json={"document_id": "A1"}
    )
    assert r.status_code == 404


async def test_link_route_404_for_a_character_of_another_campaign(
    db, pf2e_campaign, world_row, gm_user, gm_client
):
    from app.models.campaign import Campaign

    other = Campaign(name="Elsewhere", game_system="x", owner_id=gm_user.id)
    db.add(other)
    await db.flush()
    db.add(CampaignMember(campaign_id=other.id, user_id=gm_user.id, role=MemberRole.gm))
    await db.flush()
    foreign = await add_character(db, other, gm_user, "Foreigner")
    await store(db, pf2e_campaign, world_row, sent_actor("A1", "Someone"))
    r = await gm_client.put(
        f"/api/campaigns/{pf2e_campaign.id}/characters/{foreign.id}/foundry",
        json={"document_id": "A1"},
    )
    assert r.status_code == 404
    await reload(db, foreign)
    assert foreign.foundry_document_id is None


# ── The members list: [FM1] ──────────────────────────────────────────────────


@pytest_asyncio.fixture
async def linked_players(db, pf2e_campaign, world_row, gm_user, player_user):
    db.add(
        CampaignMember(
            campaign_id=pf2e_campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    await db.flush()
    mine = await add_character(db, pf2e_campaign, player_user, "Skell Eton")
    gms = await add_character(db, pf2e_campaign, gm_user, "Brenna")
    await store(
        db, pf2e_campaign, world_row, sent_actor("A1"), sent_actor("A2", "Brenna")
    )
    return mine, gms


def characters_by_name(rows):
    return {c["name"]: c for m in rows for c in m["characters"]}


async def test_members_foundry_field_for_a_gm(pf2e_campaign, linked_players, gm_client):
    r = await gm_client.get(f"/api/campaigns/{pf2e_campaign.id}/members")
    chars = characters_by_name(r.json())
    f = chars["Skell Eton"]["foundry"]
    assert f["document_id"] == "A1" and f["in_world"] is True
    assert f["summary"]["class"] == "Investigator" and f["synced_at"]
    assert chars["Brenna"]["foundry"]["document_id"] == "A2"


async def test_members_foundry_field_for_the_characters_own_player(
    pf2e_campaign, linked_players, player_client
):
    r = await player_client.get(f"/api/campaigns/{pf2e_campaign.id}/members")
    chars = characters_by_name(r.json())
    assert chars["Skell Eton"]["foundry"]["document_id"] == "A1"
    # Another member's character: nothing, enforced here and not in the frontend.
    assert chars["Brenna"]["foundry"] is None


async def test_members_foundry_field_is_null_for_a_player_with_no_link(
    db, pf2e_campaign, linked_players, player_client, gm_user
):
    mine, _ = linked_players
    await reload(db, mine)
    mine.foundry_document_id = mine.foundry_link_source = None
    await db.flush()
    r = await player_client.get(f"/api/campaigns/{pf2e_campaign.id}/members")
    assert characters_by_name(r.json())["Skell Eton"]["foundry"] is None


async def test_members_foundry_field_for_an_actor_not_in_the_world(
    db, pf2e_campaign, world_row, linked_players, gm_client
):
    await store(db, pf2e_campaign, world_row)  # the world sent nobody
    r = await gm_client.get(f"/api/campaigns/{pf2e_campaign.id}/members")
    f = characters_by_name(r.json())["Skell Eton"]["foundry"]
    assert f["document_id"] == "A1" and f["in_world"] is False and f["summary"] is None


# ── The socket ───────────────────────────────────────────────────────────────


def requests_of(ws):
    return [m for m in ws.sent if m["type"] == "request"]


async def test_request_is_sent_on_becoming_holder(env, pf2e_campaign, gm_user):
    task, ws, _ = await pair(env, pf2e_campaign, gm_user)
    await until(lambda: requests_of(ws))
    req = requests_of(ws)[0]
    assert req["name"] == "actors" and len(req["fields"]) == 7
    assert req["fields"][0] == {"key": "level", "path": "system.details.level.value"}
    assert ws.types().index("holder") < ws.types().index("request")


async def test_no_request_for_a_campaign_without_member_fields(env, campaign, gm_user):
    task, ws, _ = await pair(env, campaign, gm_user)
    await until(lambda: "holder" in ws.types())
    await asyncio.sleep(0.15)
    assert requests_of(ws) == []


async def test_a_refresh_sends_the_request_once_and_the_key_is_gone(
    env, pf2e_campaign, gm_user
):
    task, ws, _ = await pair(env, pf2e_campaign, gm_user)
    await until(lambda: len(requests_of(ws)) == 1)
    await foundry_members.ask_for_actors(env.redis, pf2e_campaign.id)
    key = foundry_members.want_actors_key(pf2e_campaign.id)
    assert key in env.redis.strings
    task.session.wake()
    await until(lambda: len(requests_of(ws)) == 2)
    assert key not in env.redis.strings
    await asyncio.sleep(0.15)
    assert len(requests_of(ws)) == 2


async def test_standby_does_not_take_the_refresh(env, pf2e_campaign, gm_user, other_gm):
    _t1, ws1, _ = await pair(env, pf2e_campaign, gm_user)
    await until(lambda: len(requests_of(ws1)) == 1)
    _t2, ws2, _ = await pair(env, pf2e_campaign, other_gm, u=fuser("fu2", "Other"))
    await until(lambda: "standby" in ws2.types())
    await foundry_members.ask_for_actors(env.redis, pf2e_campaign.id)
    await until(lambda: len(requests_of(ws1)) == 2)
    assert requests_of(ws2) == []


async def test_actors_event_from_the_holder_is_stored_and_linked(
    env, db, pf2e_campaign, gm_user
):
    c = await add_character(db, pf2e_campaign, gm_user, "Skell Eton")
    task, ws, _ = await pair(env, pf2e_campaign, gm_user)
    await until(lambda: requests_of(ws))
    ws.feed(event(sent_actor("A1"), sent_actor("A2", "Brenna")))

    async def stored():
        async with env.reading() as s:
            return len((await s.execute(select(FoundryActor.id))).scalars().all())

    for _ in range(200):
        if await stored() == 2:
            break
        await asyncio.sleep(0.01)
    assert await stored() == 2
    async with env.reading() as s:
        await s.refresh(c)
        assert (c.foundry_document_id, c.foundry_link_source) == ("A1", "auto")
        rows = (await s.execute(select(FoundryActor))).scalars().all()
        assert all(r.campaign_id == pf2e_campaign.id for r in rows)
        assert all(r.owners == ["Brenna"] for r in rows)
    assert ws.closed is None


async def test_actors_event_from_a_non_holder_is_ignored(
    env, db, pf2e_campaign, gm_user, other_gm
):
    _t1, ws1, _ = await pair(env, pf2e_campaign, gm_user)
    await until(lambda: requests_of(ws1))
    _t2, ws2, _ = await pair(env, pf2e_campaign, other_gm, u=fuser("fu2", "Other"))
    await until(lambda: "standby" in ws2.types())
    ws2.feed(event(sent_actor("A1")))
    await asyncio.sleep(0.2)
    async with env.reading() as s:
        assert (await s.execute(select(FoundryActor))).scalars().all() == []
    assert ws2.closed is None


@pytest.mark.parametrize(
    "bad",
    [
        {"type": "event", "name": "actors", "data": "nope"},
        {"type": "event", "name": "actors", "data": {"actors": "x"}},
        {"type": "event", "name": "actors"},
        event(*[sent_actor(f"A{i}", f"N{i}") for i in range(51)]),
    ],
)
async def test_malformed_or_oversize_events_are_refused_without_storing(
    env, db, pf2e_campaign, gm_user, bad
):
    task, ws, _ = await pair(env, pf2e_campaign, gm_user)
    await until(lambda: requests_of(ws))
    # An earlier good snapshot must survive a bad one.
    ws.feed(event(sent_actor("KEEP", "Keeper")))
    for _ in range(200):
        async with env.reading() as s:
            if (await s.execute(select(FoundryActor))).scalars().all():
                break
        await asyncio.sleep(0.01)
    ws.feed(bad)
    await asyncio.sleep(0.2)
    async with env.reading() as s:
        rows = (await s.execute(select(FoundryActor))).scalars().all()
    assert [r.document_id for r in rows] == ["KEEP"]
    assert ws.closed is None


async def test_nothing_from_an_event_is_logged_but_counts(
    env, pf2e_campaign, gm_user, caplog
):
    import logging

    caplog.set_level(logging.DEBUG)
    task, ws, _ = await pair(env, pf2e_campaign, gm_user)
    await until(lambda: requests_of(ws))
    ws.feed(event(sent_actor("A1", "SECRET-ACTOR-NAME", owners=["SECRET-OWNER"])))
    await asyncio.sleep(0.3)
    text = caplog.text
    assert "SECRET-ACTOR-NAME" not in text and "SECRET-OWNER" not in text
    assert "count=1" in text
