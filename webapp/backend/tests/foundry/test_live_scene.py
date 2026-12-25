"""Send to the live scene (#152, D384): ``target: "active_scene"`` on the push
route, who may use it, and what rides on the command."""

import json
from datetime import datetime, timedelta, timezone

import pytest_asyncio
from sqlalchemy import select

from app.models.campaign import Campaign
from app.models.foundry import FoundryCommand
from app.models.lore_entry import LoreType
from app.models.session import SchedulingMode, Session, SessionStatus
from app.services import foundry_link, foundry_push
from tests.foundry.conftest import make_world
from tests.foundry.test_push_routes import (
    finish,
    npc_run,
    only_command,
    page,
    push,
    url,
)


@pytest_asyncio.fixture
async def ready(db, pf2e_campaign, gm_user):
    await make_world(db, pf2e_campaign, gm_user)
    return pf2e_campaign


LIVE = {"target": "active_scene"}


async def play(db, campaign, gm_user, number=14, status=SessionStatus.in_progress):
    s = Session(
        campaign_id=campaign.id,
        number=number,
        title="Fog on the coast",
        scheduling_mode=SchedulingMode.direct,
        status=status,
        confirmed_time=datetime.now(timezone.utc) - timedelta(minutes=30),
        created_by=gm_user.id,
    )
    db.add(s)
    await db.flush()
    return s


async def open_world(env, campaign):
    await env.redis.set(foundry_link.holder_key(campaign.id), json.dumps({"conn": "c"}))


async def commands(db, campaign):
    return (
        (
            await db.execute(
                select(FoundryCommand).where(FoundryCommand.campaign_id == campaign.id)
            )
        )
        .scalars()
        .all()
    )


async def test_the_flag_rides_on_a_create_actor(db, ready, gm_user, gm_client, env):
    await play(db, ready, gm_user)
    await open_world(env, ready)
    run = await npc_run(db, ready)
    r = await push(gm_client, ready, "generation_result", run.id, **LIVE)
    assert r.status_code == 202
    assert r.json()["command"]["kind"] == "create_actor"
    assert r.json()["delivery"] == "now"
    cmd = await only_command(db, ready)
    assert cmd.payload["place_token"] is True
    assert cmd.payload["document"]["name"] == "Aldous Pellow"


async def test_the_flag_rides_on_an_update_actor_and_unchanged_does_not_stop_it(
    db, ready, gm_user, gm_client, env
):
    await play(db, ready, gm_user)
    await open_world(env, ready)
    run = await npc_run(db, ready)
    await push(gm_client, ready, "generation_result", run.id)
    await finish(db, await only_command(db, ready), "actor-1", created=True)
    # Nothing changed, and a directory send would say so ...
    again = await push(gm_client, ready, "generation_result", run.id)
    assert again.json()["delivery"] == "unchanged"
    # ... but a token is new every send.
    r = await push(gm_client, ready, "generation_result", run.id, **LIVE)
    assert r.status_code == 202
    assert r.json()["command"]["kind"] == "update_actor"
    queued = [c for c in await commands(db, ready) if c.status == "queued"]
    assert len(queued) == 1 and queued[0].payload["place_token"] is True
    assert queued[0].payload["document_id"] == "actor-1"


async def test_the_default_target_is_the_directory(db, ready, gm_user, gm_client, env):
    await play(db, ready, gm_user)
    await open_world(env, ready)
    run = await npc_run(db, ready)
    r = await push(gm_client, ready, "generation_result", run.id, target="directory")
    assert r.status_code == 202
    assert "place_token" not in (await only_command(db, ready)).payload


async def test_an_unknown_target_is_422(db, ready, gm_client):
    run = await npc_run(db, ready)
    r = await push(gm_client, ready, "generation_result", run.id, target="everywhere")
    assert r.status_code == 422


async def test_outside_a_live_session_is_409(db, ready, gm_user, gm_client, env):
    await open_world(env, ready)
    await play(db, ready, gm_user, status=SessionStatus.confirmed)
    run = await npc_run(db, ready)
    r = await push(gm_client, ready, "generation_result", run.id, **LIVE)
    assert r.status_code == 409
    assert r.json() == {"detail": foundry_push.MSG_NO_ANSWER}
    assert await commands(db, ready) == []


async def test_with_no_online_holder_is_409(db, ready, gm_user, gm_client):
    await play(db, ready, gm_user)
    run = await npc_run(db, ready)
    r = await push(gm_client, ready, "generation_result", run.id, **LIVE)
    assert r.status_code == 409
    assert r.json() == {"detail": foundry_push.MSG_NO_ANSWER}
    assert await commands(db, ready) == []


async def test_a_journal_is_409(db, ready, gm_user, gm_client, env):
    await play(db, ready, gm_user)
    await open_world(env, ready)
    place = await page(db, ready, title="Kettlebridge")
    place.entry_type = LoreType.settlement
    await db.flush()
    r = await push(gm_client, ready, "lore_entry", place.id, **LIVE)
    assert r.status_code == 409
    assert r.json() == {"detail": foundry_push.MSG_CANT}
    assert await commands(db, ready) == []


async def test_a_session_of_another_campaign_does_not_count(
    db, ready, gm_user, gm_client, env
):
    other = Campaign(name="Elsewhere", owner_id=gm_user.id)
    db.add(other)
    await db.flush()
    await play(db, other, gm_user)
    await open_world(env, ready)
    run = await npc_run(db, ready)
    r = await push(gm_client, ready, "generation_result", run.id, **LIVE)
    assert r.status_code == 409


async def test_a_player_may_not(db, ready, player_client, gm_user, env):
    await play(db, ready, gm_user)
    await open_world(env, ready)
    run = await npc_run(db, ready)
    r = await push(player_client, ready, "generation_result", run.id, **LIVE)
    assert r.status_code == 403


async def test_the_status_says_which_session_is_live(
    db, ready, gm_user, gm_client, env
):
    body = (await gm_client.get(url(ready))).json()
    assert body["live_session"] is None
    await play(db, ready, gm_user, number=14)
    assert (await gm_client.get(url(ready))).json()["live_session"] is None  # offline
    await open_world(env, ready)
    assert (await gm_client.get(url(ready))).json()["live_session"] == {"number": 14}


async def test_the_result_names_the_map(db, ready, gm_user, gm_client, env):
    await play(db, ready, gm_user)
    await open_world(env, ready)
    run = await npc_run(db, ready)
    await push(gm_client, ready, "generation_result", run.id, **LIVE)
    cmd = await only_command(db, ready)
    await finish(
        db,
        cmd,
        "actor-1",
        created=True,
        placed=True,
        scene_id="S1",
        scene_name="Coast road — fog",
    )
    q = f"/push-status?source_type=generation_result&source_id={run.id}&source_index=0"
    body = (await gm_client.get(url(ready, q))).json()
    assert body["command"]["status"] == "done"
    assert body["command"]["placement"] == {
        "placed": True,
        "scene_id": "S1",
        "scene_name": "Coast road — fog",
    }


async def test_no_map_open_is_placed_false(db, ready, gm_user, gm_client, env):
    await play(db, ready, gm_user)
    await open_world(env, ready)
    run = await npc_run(db, ready)
    await push(gm_client, ready, "generation_result", run.id, **LIVE)
    await finish(
        db, await only_command(db, ready), "actor-1", created=True, placed=False
    )
    q = f"/push-status?source_type=generation_result&source_id={run.id}&source_index=0"
    body = (await gm_client.get(url(ready, q))).json()
    assert body["command"]["placement"] == {
        "placed": False,
        "scene_id": None,
        "scene_name": None,
    }


async def test_a_directory_send_has_no_placement(db, ready, gm_client):
    run = await npc_run(db, ready)
    await push(gm_client, ready, "generation_result", run.id)
    await finish(
        db,
        await only_command(db, ready),
        "actor-1",
        created=True,
        placed=True,
        scene_id="S1",
        scene_name="x",
    )
    q = f"/push-status?source_type=generation_result&source_id={run.id}&source_index=0"
    assert "placement" not in (await gm_client.get(url(ready, q))).json()["command"]


async def test_a_claimed_placement_without_a_scene_is_not_believed(
    db, ready, gm_user, gm_client, env
):
    await play(db, ready, gm_user)
    await open_world(env, ready)
    run = await npc_run(db, ready)
    await push(gm_client, ready, "generation_result", run.id, **LIVE)
    done = await finish(db, await only_command(db, ready), "actor-1", placed=True)
    assert done.result["placed"] is False
    assert "scene_id" not in done.result


async def test_a_send_already_with_foundry_is_not_said_to_be_on_the_map(
    db, ready, gm_user, gm_client, env
):
    """It went out without the token, and the module knows it by its id (#1776)."""
    await play(db, ready, gm_user)
    await open_world(env, ready)
    run = await npc_run(db, ready)
    await push(gm_client, ready, "generation_result", run.id)
    cmd = await only_command(db, ready)
    for status in ("sent", "queued"):  # and one that came back unanswered
        cmd.status, cmd.attempts = status, 1
        await db.flush()
        r = await push(gm_client, ready, "generation_result", run.id, **LIVE)
        assert r.status_code == 409
        assert r.json() == {"detail": foundry_push.MSG_STILL_ADDING}
    cmd.attempts = 0
    await db.flush()
    r = await push(gm_client, ready, "generation_result", run.id, **LIVE)
    assert r.status_code == 200
    await db.refresh(cmd)
    assert cmd.payload["place_token"] is True
