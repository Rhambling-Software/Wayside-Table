"""Holder election: one holder per campaign, standbys, takeover."""

import json

from app.services import foundry_link
from tests.foundry.conftest import FAST, fuser, hello, pair, until


async def _two(env, campaign, gm_user):
    task_a, ws_a, _ = await pair(env, campaign, gm_user)
    await until(lambda: "holder" in ws_a.types())
    task_b, ws_b, _ = await pair(env, campaign, gm_user, u=fuser("fu2", "Sam"))
    await until(lambda: "standby" in ws_b.types())
    return task_a, ws_a, task_b, ws_b


async def test_first_is_holder_second_is_standby(env, campaign, gm_user):
    _, ws_a, _, ws_b = await _two(env, campaign, gm_user)
    assert "standby" not in ws_a.types()
    standby = next(m for m in ws_b.sent if m["type"] == "standby")
    assert standby["held_by"] == "Ryan"
    assert "holder" not in ws_b.types()

    value = json.loads(await env.redis.get(foundry_link.holder_key(campaign.id)))
    assert set(value) == {"conn", "token_id", "foundry_user_name", "since"}
    assert value["foundry_user_name"] == "Ryan"
    assert await env.redis.scard(foundry_link.standby_key(campaign.id)) == 1


async def test_takeover_after_clean_close(env, campaign, gm_user):
    task_a, ws_a, _, ws_b = await _two(env, campaign, gm_user)
    ws_a.hang_up()
    await task_a
    # Released at once, not left to expire: Ryan's record is gone. The standby
    # may already have taken the key (the release nudges it), so the key is
    # either empty or Sam's, never Ryan's.
    raw = await env.redis.get(foundry_link.holder_key(campaign.id))
    assert raw is None or json.loads(raw)["foundry_user_name"] == "Sam"
    await until(lambda: "holder" in ws_b.types())
    value = json.loads(await env.redis.get(foundry_link.holder_key(campaign.id)))
    assert value["foundry_user_name"] == "Sam"
    assert await env.redis.scard(foundry_link.standby_key(campaign.id)) == 0


async def test_takeover_after_ttl_expiry(env, campaign, gm_user):
    task_a, ws_a, _, ws_b = await _two(env, campaign, gm_user)
    # Simulate a crashed holder: its connection stops refreshing.
    task_a.cancel()
    env.redis.advance(foundry_link.Timings().holder_ttl + 1)
    await until(lambda: "holder" in ws_b.types())


async def test_holder_refresh_extends_the_key(env, campaign, gm_user):
    _, ws_a, _ = await pair(env, campaign, gm_user)
    key = foundry_link.holder_key(campaign.id)
    first = env.redis.expires[key]
    env.redis.advance(20)
    await until(lambda: env.redis.expires[key] > first)


async def test_release_only_deletes_own_key(env, campaign, gm_user):
    """Compare-and-delete: a stale holder cannot remove its successor's key."""
    key = foundry_link.holder_key(campaign.id)
    await env.redis.set(key, json.dumps({"conn": "mine"}), nx=True, ex=30)
    assert await env.redis.eval(foundry_link.RELEASE_SCRIPT, 1, key, "other") == 0
    assert await env.redis.get(key) is not None
    assert await env.redis.eval(foundry_link.RELEASE_SCRIPT, 1, key, "mine") == 1
    assert await env.redis.get(key) is None


async def test_refresh_only_extends_own_key(env, campaign):
    key = foundry_link.holder_key(campaign.id)
    await env.redis.set(key, json.dumps({"conn": "mine"}), nx=True, ex=30)
    assert await env.redis.eval(foundry_link.REFRESH_SCRIPT, 1, key, "other", 30) == 0
    assert await env.redis.eval(foundry_link.REFRESH_SCRIPT, 1, key, "mine", 30) == 1


async def test_holder_that_lost_its_key_steps_down(env, campaign, gm_user):
    _, ws_a, _ = await pair(env, campaign, gm_user)
    key = foundry_link.holder_key(campaign.id)
    # Someone else now holds it.
    await env.redis.delete(key)
    await env.redis.set(
        key, json.dumps({"conn": "usurper", "foundry_user_name": "Zed"})
    )
    await until(lambda: "standby" in ws_a.types())
    assert [m for m in ws_a.sent if m["type"] == "standby"][-1]["held_by"] == "Zed"


async def test_hello_reconnect_after_close_is_holder_again(env, campaign, gm_user):
    task_a, ws_a, token = await pair(env, campaign, gm_user)
    ws_a.hang_up()
    await task_a
    _, ws = await hello(env, token)
    await until(lambda: "holder" in ws.types())
    assert FAST.holder_ttl


async def test_a_takeover_does_all_a_new_holder_does(env, campaign, gm_user):
    """A browser that takes the link from a crashed one is a new holder like any
    other: the recap goes, as it does on connecting (#1776)."""
    task_a, _, task_b, ws_b = await _two(env, campaign, gm_user)
    asked = []
    session = env.tasks[-1].session

    async def recap(ident):
        asked.append(ident.campaign_id)

    session._queue_recap = recap
    task_a.cancel()
    env.redis.advance(foundry_link.Timings().holder_ttl + 1)
    await until(lambda: "holder" in ws_b.types())
    await until(lambda: asked == [campaign.id])
