"""A scene and its Foundry map (#689, D383, D386).

The world's maps arrive over the socket and are stored; the GM pairs a scene
with one (one map, one scene); opening a paired scene at the table queues a
``view_scene`` for the GM's Foundry (never an activation); a map Foundry
activates is offered to the GM's table, never switched to.
"""

import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.foundry import FoundryCommand, FoundryLink, FoundryWorld
from app.models.scene import Scene
from app.models.session import SchedulingMode, Session, SessionStatus
from app.services import foundry_link, foundry_push, foundry_scenes
from tests.foundry.conftest import make_world, until
from tests.foundry.test_members import pair

MAPS = [
    {"id": "Map1coast", "name": "Coast road - fog"},
    {"id": "Map2yard", "name": "Kettlebridge - assay yard"},
    {"id": "Map3halls", "name": "Drowned Halls - upper"},
]
NOW = datetime(2026, 12, 17, 20, 0, tzinfo=timezone.utc)


def scenes_url(campaign, tail=""):
    return f"/api/campaigns/{campaign.id}/scenes{tail}"


def maps_url(campaign):
    return f"/api/campaigns/{campaign.id}/foundry/maps"


def offer_url(session):
    return f"/api/sessions/{session.id}/foundry/scene-offer"


def view_url(session):
    return f"/api/sessions/{session.id}/foundry/view-scene"


async def make_scene(db, campaign, name, **kw) -> Scene:
    scene = Scene(campaign_id=campaign.id, name=name, **kw)
    db.add(scene)
    await db.flush()
    return scene


async def make_session(db, campaign, gm_user) -> Session:
    s = Session(
        campaign_id=campaign.id,
        title="Session 14",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.in_progress,
        confirmed_time=NOW,
        created_by=gm_user.id,
    )
    db.add(s)
    await db.flush()
    return s


def open_world(env, campaign) -> None:
    """A holder is connected for the campaign (the Redis key is all that is read)."""
    env.redis.strings[foundry_link.holder_key(campaign.id)] = json.dumps({"conn": "x"})


@pytest_asyncio.fixture
async def world_open(db, env, campaign, gm_user):
    """An open world that has reported three maps."""
    world = await make_world(db, campaign, gm_user)
    world.scenes = list(MAPS)
    await db.flush()
    open_world(env, campaign)
    return world


# ── What the module reports ──────────────────────────────────────────────────


def test_validate_scenes_keeps_good_entries_only():
    data = {
        "scenes": [
            {"id": "ok1", "name": "  Coast  "},
            {"id": "ok1", "name": "dup"},
            {"id": "bad id", "name": "x"},
            {"id": 5, "name": "x"},
            "nope",
            {"id": "ok2"},
        ]
    }
    assert foundry_scenes.validate_scenes(data) == [
        {"id": "ok1", "name": "Coast"},
        {"id": "ok2", "name": "Untitled map"},
    ]
    assert foundry_scenes.validate_scenes({"scenes": "x"}) is None
    assert foundry_scenes.validate_scenes("x") is None


def scenes_event(*maps):
    return {"type": "event", "name": "scenes", "data": {"scenes": list(maps)}}


def activated(map_id, name):
    return {
        "type": "event",
        "name": "scene_activated",
        "data": {"id": map_id, "name": name},
    }


async def world_row(env, campaign):
    async with env.reading() as s:
        return (
            await s.execute(
                select(FoundryWorld)
                .where(FoundryWorld.campaign_id == campaign.id)
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()


async def test_the_holders_scene_list_is_stored(env, db, pf2e_campaign, gm_user):
    _task, ws, _ = await pair(env, pf2e_campaign, gm_user)
    await until(lambda: "holder" in ws.types())
    ws.feed(scenes_event(*MAPS))

    async def stored():
        row = await world_row(env, pf2e_campaign)
        return row.scenes if row else None

    for _ in range(200):
        if await stored() == MAPS:
            break
        await asyncio.sleep(0.01)
    assert await stored() == MAPS
    assert ws.closed is None


async def test_a_rename_in_foundry_refreshes_the_paired_scenes_last_seen_name(
    env, db, pf2e_campaign, gm_user
):
    scene = await make_scene(
        db,
        pf2e_campaign,
        "The coast road",
        foundry_scene_id="Map1coast",
        foundry_scene_name="Coast road - fog",
    )
    _task, ws, _ = await pair(env, pf2e_campaign, gm_user)
    await until(lambda: "holder" in ws.types())
    ws.feed(scenes_event({"id": "Map1coast", "name": "Coast road - clear"}))
    for _ in range(200):
        async with env.reading() as s:
            await s.refresh(scene)
            if scene.foundry_scene_name == "Coast road - clear":
                break
        await asyncio.sleep(0.01)
    assert scene.foundry_scene_name == "Coast road - clear"
    # Still paired: a deleted map is not a rename.
    ws.feed(scenes_event())
    await asyncio.sleep(0.15)
    async with env.reading() as s:
        await s.refresh(scene)
        assert scene.foundry_scene_id == "Map1coast"
        assert scene.foundry_scene_name == "Coast road - clear"


async def test_a_scene_list_from_a_non_holder_is_ignored(
    env, db, pf2e_campaign, gm_user, other_gm
):
    _t1, ws1, _ = await pair(env, pf2e_campaign, gm_user)
    await until(lambda: "holder" in ws1.types())
    _t2, ws2, _ = await pair(
        env, pf2e_campaign, other_gm, u={"id": "fu2", "name": "Other", "role": 4}
    )
    await until(lambda: "standby" in ws2.types())
    ws2.feed(scenes_event(*MAPS))
    ws2.feed(activated("Map1coast", "Coast road - fog"))
    await asyncio.sleep(0.2)
    row = await world_row(env, pf2e_campaign)
    assert row.scenes is None and row.active_scene is None
    assert ws2.closed is None


@pytest.mark.parametrize(
    "bad",
    [
        {"type": "event", "name": "scenes", "data": "nope"},
        {"type": "event", "name": "scenes", "data": {"scenes": "x"}},
        {"type": "event", "name": "scenes"},
        {
            "type": "event",
            "name": "scene_activated",
            "data": {"id": "bad id", "name": "x"},
        },
        {"type": "event", "name": "scene_activated", "data": {"name": "x"}},
    ],
)
async def test_a_malformed_frame_stores_nothing_and_keeps_the_socket(
    env, db, pf2e_campaign, gm_user, bad
):
    _task, ws, _ = await pair(env, pf2e_campaign, gm_user)
    await until(lambda: "holder" in ws.types())
    ws.feed(bad)
    await asyncio.sleep(0.2)
    row = await world_row(env, pf2e_campaign)
    assert row.scenes is None and row.active_scene is None
    assert ws.closed is None


async def test_an_activation_is_remembered_with_its_time(
    env, db, pf2e_campaign, gm_user
):
    _task, ws, _ = await pair(env, pf2e_campaign, gm_user)
    await until(lambda: "holder" in ws.types())
    ws.feed(activated("Map1coast", "Coast road - fog"))
    for _ in range(200):
        row = await world_row(env, pf2e_campaign)
        if row.active_scene:
            break
        await asyncio.sleep(0.01)
    assert row.active_scene["id"] == "Map1coast"
    assert row.active_scene["name"] == "Coast road - fog"
    assert datetime.fromisoformat(row.active_scene["at"]).tzinfo is not None


# ── Auth: every new route is the GM's, and the campaign's own ────────────────


async def test_every_new_route_refuses_a_player(
    db, campaign_with_player, gm_user, player_client, world_open
):
    scene = await make_scene(db, campaign_with_player, "The coast road")
    session = await make_session(db, campaign_with_player, gm_user)
    calls = [
        ("GET", maps_url(campaign_with_player), None),
        (
            "PUT",
            scenes_url(campaign_with_player, f"/{scene.id}/foundry-map"),
            {"map_id": "Map1coast"},
        ),
        ("DELETE", scenes_url(campaign_with_player, f"/{scene.id}/foundry-map"), None),
        ("GET", offer_url(session), None),
        ("POST", view_url(session), {"scene_id": str(scene.id)}),
    ]
    for method, url, body in calls:
        r = await player_client.request(method, url, json=body)
        assert r.status_code == 403, (method, url)
    await db.refresh(scene)
    assert scene.foundry_scene_id is None
    assert (await db.scalar(select(FoundryCommand.id))) is None


async def test_every_new_route_refuses_the_signed_out(
    db, campaign, gm_user, anon_client
):
    scene = await make_scene(db, campaign, "The coast road")
    session = await make_session(db, campaign, gm_user)
    for method, url, body in [
        ("GET", maps_url(campaign), None),
        ("PUT", scenes_url(campaign, f"/{scene.id}/foundry-map"), {"map_id": "x"}),
        ("DELETE", scenes_url(campaign, f"/{scene.id}/foundry-map"), None),
        ("GET", offer_url(session), None),
        ("POST", view_url(session), {"scene_id": str(scene.id)}),
    ]:
        assert (await anon_client.request(method, url, json=body)).status_code == 401


async def test_a_gm_of_another_campaign_reaches_nothing_here(
    db, env, campaign, gm_user, player_user, player_client, world_open
):
    scene = await make_scene(
        db, campaign, "The coast road", foundry_scene_id="Map1coast"
    )
    session = await make_session(db, campaign, gm_user)
    other = Campaign(name="Elsewhere", owner_id=player_user.id)
    db.add(other)
    await db.flush()
    db.add(
        CampaignMember(campaign_id=other.id, user_id=player_user.id, role=MemberRole.gm)
    )
    await db.flush()
    for method, url, body in [
        ("GET", maps_url(campaign), None),
        (
            "PUT",
            scenes_url(campaign, f"/{scene.id}/foundry-map"),
            {"map_id": "Map2yard"},
        ),
        ("DELETE", scenes_url(campaign, f"/{scene.id}/foundry-map"), None),
        ("GET", offer_url(session), None),
        ("POST", view_url(session), {"scene_id": str(scene.id)}),
    ]:
        assert (await player_client.request(method, url, json=body)).status_code == 403
    # Their own campaign has no world: nothing of ours leaks through the path.
    assert (await player_client.get(maps_url(other))).json() == {
        "connected": False,
        "world": None,
        "maps": [],
    }
    # Our scene through their campaign's path is not found.
    r = await player_client.put(
        scenes_url(other, f"/{scene.id}/foundry-map"), json={"map_id": "Map2yard"}
    )
    assert r.status_code in (404, 409)
    await db.refresh(scene)
    assert scene.foundry_scene_id == "Map1coast"


# ── The chooser's list ───────────────────────────────────────────────────────


async def test_with_no_world_the_list_says_not_connected(gm_client, campaign):
    r = await gm_client.get(maps_url(campaign))
    assert r.status_code == 200
    assert r.json() == {"connected": False, "world": None, "maps": []}


async def test_a_world_that_is_closed_is_not_connected(
    db, env, gm_client, campaign, gm_user
):
    world = await make_world(db, campaign, gm_user)
    world.scenes = list(MAPS)
    await db.flush()  # no holder key
    assert (await gm_client.get(maps_url(campaign))).json()["connected"] is False


async def test_a_world_that_has_reported_nothing_is_not_connected(
    db, env, gm_client, campaign, gm_user
):
    await make_world(db, campaign, gm_user)
    open_world(env, campaign)
    assert (await gm_client.get(maps_url(campaign))).json()["connected"] is False


async def test_the_list_names_the_world_and_where_each_map_is_paired(
    db, gm_client, campaign, world_open
):
    scene = await make_scene(
        db,
        campaign,
        "The coast road",
        foundry_scene_id="Map1coast",
        foundry_scene_name="Coast road - fog",
    )
    body = (await gm_client.get(maps_url(campaign))).json()
    assert body["connected"] is True
    assert body["world"] == "The Amberwake Accord"
    by_id = {m["id"]: m for m in body["maps"]}
    assert by_id["Map1coast"] == {
        "id": "Map1coast",
        "name": "Coast road - fog",
        "scene_id": str(scene.id),
        "scene_name": "The coast road",
    }
    assert by_id["Map2yard"]["scene_id"] is None


async def test_a_deleted_scene_does_not_hold_its_map_in_the_list(
    db, gm_client, campaign, world_open
):
    await make_scene(db, campaign, "Old", foundry_scene_id="Map1coast", deleted_at=NOW)
    by_id = {
        m["id"]: m for m in (await gm_client.get(maps_url(campaign))).json()["maps"]
    }
    assert by_id["Map1coast"]["scene_id"] is None


# ── Pairing ──────────────────────────────────────────────────────────────────


async def test_a_scene_pairs_with_a_map_and_unpairs(
    db, gm_client, campaign, world_open
):
    scene = await make_scene(db, campaign, "The coast road")
    r = await gm_client.put(
        scenes_url(campaign, f"/{scene.id}/foundry-map"), json={"map_id": "Map1coast"}
    )
    assert r.status_code == 200
    assert r.json()["foundry_scene_id"] == "Map1coast"
    assert r.json()["foundry_scene_name"] == "Coast road - fog"
    listed = (await gm_client.get(scenes_url(campaign))).json()
    assert listed[0]["foundry_scene_id"] == "Map1coast"

    r = await gm_client.delete(scenes_url(campaign, f"/{scene.id}/foundry-map"))
    assert r.status_code == 200
    assert (
        r.json()["foundry_scene_id"] is None and r.json()["foundry_scene_name"] is None
    )


async def test_choosing_a_map_paired_elsewhere_moves_it(
    db, gm_client, campaign, world_open
):
    coast = await make_scene(db, campaign, "The coast road")
    ferry = await make_scene(db, campaign, "Sallow Reach ferry")
    for scene in (coast, ferry):
        r = await gm_client.put(
            scenes_url(campaign, f"/{scene.id}/foundry-map"),
            json={"map_id": "Map1coast"},
        )
        assert r.status_code == 200
    await db.refresh(coast)
    await db.refresh(ferry)
    assert ferry.foundry_scene_id == "Map1coast"
    assert coast.foundry_scene_id is None and coast.foundry_scene_name is None


async def test_re_pairing_the_same_map_is_a_no_op(db, gm_client, campaign, world_open):
    scene = await make_scene(db, campaign, "The coast road")
    for _ in range(2):
        r = await gm_client.put(
            scenes_url(campaign, f"/{scene.id}/foundry-map"),
            json={"map_id": "Map1coast"},
        )
        assert r.status_code == 200
    await db.refresh(scene)
    assert scene.foundry_scene_id == "Map1coast"


async def test_a_map_the_world_does_not_have_is_404(
    db, gm_client, campaign, world_open
):
    scene = await make_scene(db, campaign, "The coast road")
    r = await gm_client.put(
        scenes_url(campaign, f"/{scene.id}/foundry-map"), json={"map_id": "Nope"}
    )
    assert r.status_code == 404
    assert "detail" in r.json()
    await db.refresh(scene)
    assert scene.foundry_scene_id is None


async def test_pairing_needs_an_open_world(db, gm_client, campaign):
    scene = await make_scene(db, campaign, "The coast road")
    r = await gm_client.put(
        scenes_url(campaign, f"/{scene.id}/foundry-map"), json={"map_id": "Map1coast"}
    )
    assert r.status_code == 409
    assert r.json()["detail"] == "Pair a Foundry world in Settings first."


async def test_unpairing_works_with_no_world_open(db, gm_client, campaign):
    scene = await make_scene(
        db,
        campaign,
        "The coast road",
        foundry_scene_id="Map1coast",
        foundry_scene_name="Coast road - fog",
    )
    r = await gm_client.delete(scenes_url(campaign, f"/{scene.id}/foundry-map"))
    assert r.status_code == 200
    assert r.json()["foundry_scene_id"] is None


async def test_the_index_refuses_one_map_on_two_live_scenes(db, campaign):
    await make_scene(db, campaign, "A", foundry_scene_id="Map1coast")
    async with db.begin_nested():
        db.add(Scene(campaign_id=campaign.id, name="B", foundry_scene_id="Map1coast"))
        with pytest.raises(IntegrityError):
            await db.flush()


async def test_the_index_ignores_deleted_unpaired_and_other_campaigns(
    db, campaign, gm_user
):
    await make_scene(db, campaign, "A", foundry_scene_id="Map1coast")
    await make_scene(db, campaign, "B", foundry_scene_id="Map1coast", deleted_at=NOW)
    await make_scene(db, campaign, "C")
    await make_scene(db, campaign, "D")
    other = Campaign(name="Elsewhere", owner_id=gm_user.id)
    db.add(other)
    await db.flush()
    await make_scene(db, other, "E", foundry_scene_id="Map1coast")


async def test_a_restored_scene_comes_back_unpaired_when_its_map_was_taken(
    db, gm_client, campaign, world_open
):
    old = await make_scene(
        db,
        campaign,
        "The coast road",
        foundry_scene_id="Map1coast",
        foundry_scene_name="Coast road - fog",
    )
    r = await gm_client.delete(scenes_url(campaign, f"/{old.id}"))
    assert r.status_code == 200
    # A deleted scene keeps its pairing, so undo gets it back untouched.
    assert r.json()["foundry_scene_id"] == "Map1coast"
    new = await make_scene(db, campaign, "Coast, again")
    assert (
        await gm_client.put(
            scenes_url(campaign, f"/{new.id}/foundry-map"), json={"map_id": "Map1coast"}
        )
    ).status_code == 200
    r = await gm_client.post(scenes_url(campaign, f"/{old.id}/restore"))
    assert r.status_code == 200
    assert r.json()["foundry_scene_id"] is None
    await db.refresh(new)
    assert new.foundry_scene_id == "Map1coast"


async def test_a_restored_scene_keeps_its_map_when_nobody_took_it(
    db, gm_client, campaign
):
    old = await make_scene(db, campaign, "The coast road", foundry_scene_id="Map1coast")
    await gm_client.delete(scenes_url(campaign, f"/{old.id}"))
    r = await gm_client.post(scenes_url(campaign, f"/{old.id}/restore"))
    assert r.json()["foundry_scene_id"] == "Map1coast"


# ── The offer ────────────────────────────────────────────────────────────────


async def activate(db, world, map_id, name, at=NOW):
    world.active_scene = {"id": map_id, "name": name, "at": at.isoformat()}
    await db.flush()


async def test_a_paired_activation_is_offered(
    db, gm_client, campaign, gm_user, world_open
):
    scene = await make_scene(
        db, campaign, "The coast road", foundry_scene_id="Map1coast"
    )
    session = await make_session(db, campaign, gm_user)
    await activate(
        db, world_open, "Map1coast", "Coast road - fog", datetime.now(timezone.utc)
    )
    body = (await gm_client.get(offer_url(session))).json()
    assert body["offer"]["scene_id"] == str(scene.id)
    assert body["offer"]["scene_name"] == "The coast road"
    assert body["offer"]["map_name"] == "Coast road - fog"
    assert body["offer"]["map_id"] == "Map1coast"
    assert body["offer"]["at"]


async def test_an_unpaired_activation_offers_nothing(
    db, gm_client, campaign, gm_user, world_open
):
    await make_scene(db, campaign, "The coast road", foundry_scene_id="Map1coast")
    session = await make_session(db, campaign, gm_user)
    await activate(
        db, world_open, "Map3halls", "Drowned Halls - upper", datetime.now(timezone.utc)
    )
    assert (await gm_client.get(offer_url(session))).json() == {"offer": None}


async def test_no_activation_offers_nothing(
    db, gm_client, campaign, gm_user, world_open
):
    await make_scene(db, campaign, "The coast road", foundry_scene_id="Map1coast")
    session = await make_session(db, campaign, gm_user)
    assert (await gm_client.get(offer_url(session))).json() == {"offer": None}


async def test_a_stale_activation_is_not_offered(
    db, gm_client, campaign, gm_user, world_open
):
    await make_scene(db, campaign, "The coast road", foundry_scene_id="Map1coast")
    session = await make_session(db, campaign, gm_user)
    old = (
        datetime.now(timezone.utc)
        - foundry_scenes.OFFER_LIFETIME
        - timedelta(minutes=1)
    )
    await activate(db, world_open, "Map1coast", "Coast road - fog", old)
    assert (await gm_client.get(offer_url(session))).json() == {"offer": None}


async def test_a_deleted_scene_is_not_offered(
    db, gm_client, campaign, gm_user, world_open
):
    await make_scene(db, campaign, "Old", foundry_scene_id="Map1coast", deleted_at=NOW)
    session = await make_session(db, campaign, gm_user)
    await activate(
        db, world_open, "Map1coast", "Coast road - fog", datetime.now(timezone.utc)
    )
    assert (await gm_client.get(offer_url(session))).json() == {"offer": None}


async def test_nothing_is_offered_while_the_world_is_closed(
    db, env, gm_client, campaign, gm_user, world_open
):
    await make_scene(db, campaign, "The coast road", foundry_scene_id="Map1coast")
    session = await make_session(db, campaign, gm_user)
    await activate(
        db, world_open, "Map1coast", "Coast road - fog", datetime.now(timezone.utc)
    )
    env.redis.strings.clear()
    assert (await gm_client.get(offer_url(session))).json() == {"offer": None}


# ── Showing the map to the GM ────────────────────────────────────────────────


async def commands(db, campaign):
    return list(
        (
            await db.execute(
                select(FoundryCommand)
                .where(FoundryCommand.campaign_id == campaign.id)
                .order_by(FoundryCommand.created_at)
            )
        ).scalars()
    )


async def test_opening_a_paired_scene_queues_a_view(
    db, env, gm_client, campaign, gm_user, world_open
):
    scene = await make_scene(
        db, campaign, "The coast road", foundry_scene_id="Map1coast"
    )
    session = await make_session(db, campaign, gm_user)
    r = await gm_client.post(view_url(session), json={"scene_id": str(scene.id)})
    assert r.status_code == 200
    assert r.json() == {"queued": True}
    [cmd] = await commands(db, campaign)
    assert cmd.kind == "view_scene"
    assert cmd.payload == {"scene_id": "Map1coast"}
    assert (cmd.source_type, cmd.source_id, cmd.status) == ("scene", scene.id, "queued")
    assert cmd.created_by_user_id == gm_user.id
    # It is a moment's work, not a fortnight's.
    assert cmd.expires_at - cmd.created_at <= timedelta(minutes=5)
    assert env.redis.published  # the holder is woken


async def test_an_unpaired_scene_queues_nothing(
    db, gm_client, campaign, gm_user, world_open
):
    scene = await make_scene(db, campaign, "The coast road")
    session = await make_session(db, campaign, gm_user)
    r = await gm_client.post(view_url(session), json={"scene_id": str(scene.id)})
    assert r.status_code == 200
    assert r.json() == {"queued": False}
    assert await commands(db, campaign) == []


async def test_with_no_world_nothing_is_queued_and_nothing_fails(
    db, gm_client, campaign, gm_user
):
    scene = await make_scene(
        db, campaign, "The coast road", foundry_scene_id="Map1coast"
    )
    session = await make_session(db, campaign, gm_user)
    r = await gm_client.post(view_url(session), json={"scene_id": str(scene.id)})
    assert r.status_code == 200
    assert r.json() == {"queued": False}
    assert await commands(db, campaign) == []


async def test_with_a_closed_world_nothing_is_queued(
    db, env, gm_client, campaign, gm_user, world_open
):
    scene = await make_scene(
        db, campaign, "The coast road", foundry_scene_id="Map1coast"
    )
    session = await make_session(db, campaign, gm_user)
    env.redis.strings.clear()
    r = await gm_client.post(view_url(session), json={"scene_id": str(scene.id)})
    assert r.json() == {"queued": False}
    assert await commands(db, campaign) == []


async def test_another_campaigns_scene_is_not_found(
    db, gm_client, campaign, gm_user, world_open
):
    other = Campaign(name="Elsewhere", owner_id=gm_user.id)
    db.add(other)
    await db.flush()
    db.add(CampaignMember(campaign_id=other.id, user_id=gm_user.id, role=MemberRole.gm))
    await db.flush()
    foreign = await make_scene(db, other, "Theirs", foundry_scene_id="Map1coast")
    session = await make_session(db, campaign, gm_user)
    r = await gm_client.post(view_url(session), json={"scene_id": str(foreign.id)})
    assert r.status_code == 404
    assert r.json() == {
        "detail": "Wayside Table can't find that scene. Check the link and try again."
    }
    assert await commands(db, campaign) == []
    assert await commands(db, other) == []


async def test_a_deleted_scene_is_not_found(
    db, gm_client, campaign, gm_user, world_open
):
    scene = await make_scene(
        db, campaign, "Old", foundry_scene_id="Map1coast", deleted_at=NOW
    )
    session = await make_session(db, campaign, gm_user)
    r = await gm_client.post(view_url(session), json={"scene_id": str(scene.id)})
    assert r.status_code == 404


async def test_a_newer_view_replaces_one_still_waiting(
    db, gm_client, campaign, gm_user, world_open
):
    a = await make_scene(db, campaign, "The coast road", foundry_scene_id="Map1coast")
    b = await make_scene(db, campaign, "Kettlebridge", foundry_scene_id="Map2yard")
    session = await make_session(db, campaign, gm_user)
    await gm_client.post(view_url(session), json={"scene_id": str(a.id)})
    await gm_client.post(view_url(session), json={"scene_id": str(b.id)})
    rows = await commands(db, campaign)
    assert [(c.payload["scene_id"], c.status) for c in rows] == [
        ("Map1coast", "cancelled"),
        ("Map2yard", "queued"),
    ]


async def test_the_same_scene_twice_is_one_command(
    db, gm_client, campaign, gm_user, world_open
):
    a = await make_scene(db, campaign, "The coast road", foundry_scene_id="Map1coast")
    session = await make_session(db, campaign, gm_user)
    for _ in range(2):
        r = await gm_client.post(view_url(session), json={"scene_id": str(a.id)})
        assert r.json() == {"queued": True}
    assert len([c for c in await commands(db, campaign) if c.status == "queued"]) == 1


async def test_the_command_reaches_this_campaigns_holder_only(
    db, gm_client, campaign, gm_user, world_open
):
    """A claim for another campaign never hands this campaign's command out."""
    a = await make_scene(db, campaign, "The coast road", foundry_scene_id="Map1coast")
    session = await make_session(db, campaign, gm_user)
    await gm_client.post(view_url(session), json={"scene_id": str(a.id)})
    other = Campaign(name="Elsewhere", owner_id=gm_user.id)
    db.add(other)
    await db.flush()
    claimed = await foundry_push.claim_commands(
        db, other.id, datetime.now(timezone.utc)
    )
    assert claimed == []
    mine = await foundry_push.claim_commands(
        db, campaign.id, datetime.now(timezone.utc)
    )
    assert [r.kind for r in mine] == ["view_scene"]


async def test_a_finished_view_makes_no_link(
    db, gm_client, campaign, gm_user, world_open
):
    a = await make_scene(db, campaign, "The coast road", foundry_scene_id="Map1coast")
    session = await make_session(db, campaign, gm_user)
    await gm_client.post(view_url(session), json={"scene_id": str(a.id)})
    [cmd] = await commands(db, campaign)
    now = datetime.now(timezone.utc)
    claimed = await foundry_push.claim_commands(db, campaign.id, now)
    assert len(claimed) == 1
    done = await foundry_push.apply_result(
        db,
        campaign.id,
        cmd.id,
        {"ok": True, "result": {"document_id": "Map1coast"}},
        now,
    )
    assert done.status == "done"
    assert (await db.scalar(select(FoundryLink.id))) is None


async def test_unpairing_the_world_forgets_its_maps(db, campaign, world_open):
    """The next world has none of them (#1776)."""
    scene = await make_scene(
        db,
        campaign,
        "The coast road",
        foundry_scene_id="Map1coast",
        foundry_scene_name="Coast",
    )
    await foundry_link.unpair_world(db, campaign.id)
    await db.refresh(scene)
    assert (scene.foundry_scene_id, scene.foundry_scene_name) == (None, None)


async def test_two_gms_opening_a_scene_at_once_is_no_error(
    db, env, campaign, gm_user, world_open, monkeypatch
):
    scene = await make_scene(
        db, campaign, "The coast road", foundry_scene_id="Map1coast"
    )
    args = (db, env.redis, campaign.id, scene, gm_user.id)

    async def none(*a, **k):
        return None

    async def beaten():
        raise IntegrityError("insert", {}, Exception("uq_foundry_commands_active"))

    monkeypatch.setattr(foundry_push, "_active_command", none)
    monkeypatch.setattr(db, "commit", beaten)
    rolled = []

    async def rollback():
        rolled.append(1)

    monkeypatch.setattr(db, "rollback", rollback)
    assert await foundry_scenes.queue_view(*args) is True
    assert rolled
