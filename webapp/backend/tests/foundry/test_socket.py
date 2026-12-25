"""The Foundry socket session, driven by a fake socket and a clocked Redis."""

import asyncio
from datetime import timedelta

from sqlalchemy import select

from app.models.foundry import FoundryToken, FoundryWorld
from app.services import foundry_link
from tests.foundry.conftest import (
    FAST,
    FakeSocket,
    fuser,
    hello,
    pair,
    pair_msg,
    until,
    world,
)


async def _rows(env, model):
    async with env.reading() as db:
        return (
            (await db.execute(select(model).execution_options(populate_existing=True)))
            .scalars()
            .all()
        )


# ── Pairing ──────────────────────────────────────────────────────────────────


async def test_pair_success_creates_world_token_and_is_holder(env, campaign, gm_user):
    task, ws, token = await pair(env, campaign, gm_user)
    await until(lambda: "holder" in ws.types())

    paired = next(m for m in ws.sent if m["type"] == "paired")
    assert paired["campaign"] == {"id": str(campaign.id), "name": campaign.name}
    assert len(token) >= 40

    worlds = await _rows(env, FoundryWorld)
    tokens = await _rows(env, FoundryToken)
    assert [w.world_id for w in worlds] == ["the-amberwake-accord"]
    assert worlds[0].system_id == "pf2e" and worlds[0].paired_by_user_id == gm_user.id
    assert len(tokens) == 1
    # Only the hash is stored.
    assert tokens[0].token_hash == foundry_link.hash_token(token)
    assert token not in tokens[0].token_hash
    assert tokens[0].foundry_user_name == "Ryan"
    assert tokens[0].paired_by_user_id == gm_user.id
    assert ws.closed is None


async def test_code_accepted_lowercase_without_dash(env, campaign, gm_user):
    code, _ = await foundry_link.create_pairing_code(env.redis, campaign.id, gm_user.id)
    ws = FakeSocket()
    env.start(ws)
    ws.feed(pair_msg(code.replace("-", "").lower()))
    await until(lambda: "paired" in ws.types())


async def test_pairing_code_shape_and_ttl(env, campaign, gm_user):
    code, expires = await foundry_link.create_pairing_code(
        env.redis, campaign.id, gm_user.id
    )
    assert len(code) == 9 and code[4] == "-"
    assert set(code.replace("-", "")) <= set(foundry_link.PAIR_ALPHABET)
    key = foundry_link.pair_key(code.replace("-", ""))
    assert env.redis.expires[key] == 600
    # A second code does not cancel the first.
    await foundry_link.create_pairing_code(env.redis, campaign.id, gm_user.id)
    assert await env.redis.get(key) is not None


async def test_bad_code_error_then_4401(env, campaign, gm_user):
    ws = FakeSocket()
    task = env.start(ws)
    ws.feed(pair_msg("ZZZZ-ZZZZ"))
    await task
    assert ws.sent[0]["type"] == "error" and ws.sent[0]["code"] == "bad_code"
    assert (
        ws.sent[0]["message"]
        == "That code didn't work. Make a new one in Wayside Table."
    )
    assert ws.closed[0] == 4401


async def test_used_code_is_refused(env, campaign, gm_user):
    code, _ = await foundry_link.create_pairing_code(env.redis, campaign.id, gm_user.id)
    ws1 = FakeSocket()
    env.start(ws1)
    ws1.feed(pair_msg(code))
    await until(lambda: "paired" in ws1.types())
    ws2 = FakeSocket()
    task = env.start(ws2)
    ws2.feed(pair_msg(code, u=fuser("fu2", "Sam")))
    await task
    assert ws2.sent[0]["code"] == "bad_code" and ws2.closed[0] == 4401


async def test_expired_code_is_refused(env, campaign, gm_user):
    code, _ = await foundry_link.create_pairing_code(env.redis, campaign.id, gm_user.id)
    env.redis.advance(601)
    ws = FakeSocket()
    task = env.start(ws)
    ws.feed(pair_msg(code))
    await task
    assert ws.sent[0]["code"] == "bad_code" and ws.closed[0] == 4401
    assert await _rows(env, FoundryWorld) == []


async def test_code_for_user_no_longer_gm_is_refused(env, campaign, player_user):
    code, _ = await foundry_link.create_pairing_code(
        env.redis, campaign.id, player_user.id
    )
    ws = FakeSocket()
    task = env.start(ws)
    ws.feed(pair_msg(code))
    await task
    assert ws.sent[0]["code"] == "bad_code" and ws.closed[0] == 4401


async def test_non_gm_foundry_user_closes_4403_and_keeps_code(env, campaign, gm_user):
    code, _ = await foundry_link.create_pairing_code(env.redis, campaign.id, gm_user.id)
    ws = FakeSocket()
    task = env.start(ws)
    ws.feed(pair_msg(code, u=fuser(role=1)))
    await task
    assert ws.closed == (
        4403,
        "Only a Gamemaster can connect this world to Wayside Table.",
    )
    assert ws.sent == []
    # The player's attempt did not spend the code.
    assert await env.redis.get(foundry_link.pair_key(code.replace("-", ""))) is not None


async def test_other_world_is_4409_with_title(env, campaign, gm_user):
    await pair(env, campaign, gm_user)
    code, _ = await foundry_link.create_pairing_code(env.redis, campaign.id, gm_user.id)
    ws = FakeSocket()
    task = env.start(ws)
    ws.feed(pair_msg(code, w=world("another", "Elsewhere")))
    await task
    err = ws.sent[0]
    assert err["code"] == "other_world"
    assert err["message"] == (
        "This campaign is paired with another world (The Amberwake Accord). "
        "Its owner can unpair it in Wayside Table."
    )
    assert ws.closed[0] == 4409


async def test_second_gm_adds_a_token_and_same_user_replaces_theirs(
    env, campaign, gm_user
):
    _, _, first = await pair(env, campaign, gm_user)
    await pair(env, campaign, gm_user, u=fuser("fu2", "Sam"))
    assert len(await _rows(env, FoundryToken)) == 2
    _, _, again = await pair(env, campaign, gm_user)  # Ryan again
    tokens = await _rows(env, FoundryToken)
    assert len(tokens) == 2
    hashes = {t.token_hash for t in tokens}
    assert foundry_link.hash_token(first) not in hashes
    assert foundry_link.hash_token(again) in hashes


# ── Hello ────────────────────────────────────────────────────────────────────


async def test_hello_with_good_token_updates_versions(env, campaign, gm_user):
    _, ws0, token = await pair(env, campaign, gm_user)
    ws0.hang_up()
    w = world()
    w["title"] = "Renamed"
    w["system_version"] = "9.0.0"
    task, ws = await hello(env, token, w=w, u=fuser(name="Ryan B"))
    await until(lambda: "holder" in ws.types())
    assert "paired" not in ws.types()
    worlds = await _rows(env, FoundryWorld)
    assert worlds[0].world_title == "Renamed" and worlds[0].system_version == "9.0.0"
    assert (await _rows(env, FoundryToken))[0].foundry_user_name == "Ryan B"


async def test_hello_with_unknown_token(env, campaign):
    task, ws = await hello(env, "nope")
    await task
    assert ws.sent[0]["code"] == "unpaired" and ws.closed[0] == 4401


async def test_hello_with_revoked_token(env, campaign, gm_user):
    _, ws0, token = await pair(env, campaign, gm_user)
    ws0.hang_up()
    tok = (await _rows(env, FoundryToken))[0]
    async with env.reading():
        await foundry_link.revoke_token(env.db, tok)
    task, ws = await hello(env, token)
    await task
    assert ws.sent[0]["code"] == "unpaired" and ws.closed[0] == 4401


async def test_hello_for_another_world_is_4409(env, campaign, gm_user):
    _, ws0, token = await pair(env, campaign, gm_user)
    ws0.hang_up()
    task, ws = await hello(env, token, w=world("other", "Other"))
    # A world let in waits for frames for ever: fail, don't hang (#1774).
    done, _ = await asyncio.wait({task}, timeout=10)
    assert done, "the other world was not turned away"
    assert ws.sent[0]["code"] == "other_world" and ws.closed[0] == 4409


# ── Protocol ─────────────────────────────────────────────────────────────────


async def test_oversized_frame_closes_1009(env):
    ws = FakeSocket()
    task = env.start(ws)
    ws.feed("x" * (64 * 1024 + 1))
    await task
    assert ws.closed[0] == 1009


async def test_frame_at_the_limit_is_not_too_big(env):
    ws = FakeSocket()
    task = env.start(ws)
    ws.feed("x" * (64 * 1024))
    await task
    assert ws.closed[0] == 4400  # read, then rejected as not JSON


async def test_first_message_timeout_closes_4400(env):
    ws = FakeSocket()
    task = env.start(ws)
    await asyncio.wait_for(task, 2)
    assert ws.closed[0] == 4400


async def test_first_message_must_be_pair_or_hello(env):
    ws = FakeSocket()
    task = env.start(ws)
    ws.feed({"type": "pong"})
    await task
    assert ws.closed[0] == 4400


async def test_oversized_frame_after_hello_closes_1009(env, campaign, gm_user):
    _, ws0, token = await pair(env, campaign, gm_user)
    ws0.feed("y" * (64 * 1024 + 1))
    await until(lambda: ws0.closed is not None)
    assert ws0.closed[0] == 1009


async def test_reserved_frames_are_ignored_and_pings_come(env, campaign, gm_user):
    _, ws, _ = await pair(env, campaign, gm_user)
    ws.feed({"type": "result", "id": "1", "ok": True, "result": {}})
    ws.feed({"type": "pong"})
    await until(lambda: "ping" in ws.types())
    assert ws.closed is None


async def test_frame_contents_are_not_logged(env, campaign, gm_user, caplog):
    import logging

    caplog.set_level(logging.DEBUG)
    code, _ = await foundry_link.create_pairing_code(env.redis, campaign.id, gm_user.id)
    ws = FakeSocket()
    env.start(ws)
    ws.feed(pair_msg(code))
    await until(lambda: "paired" in ws.types())
    token = next(m for m in ws.sent if m["type"] == "paired")["token"]
    ws.feed({"type": "event", "name": "x", "data": {"secret": "hunter2-secret"}})
    await asyncio.sleep(0.1)
    text = caplog.text
    assert token not in text and "hunter2-secret" not in text
    assert code not in text and code.replace("-", "") not in text


# ── Unpair, revoke, last_seen ────────────────────────────────────────────────


async def test_unpair_closes_within_a_heartbeat(env, campaign, gm_user):
    _, ws, _ = await pair(env, campaign, gm_user)
    async with env.reading():
        await foundry_link.unpair_world(env.db, campaign.id)
    await until(lambda: ws.closed is not None, timeout=FAST.heartbeat * 5)
    assert ws.closed[0] == 4401
    assert ws.sent[-1]["code"] == "unpaired"


async def test_revoking_one_gm_closes_only_their_socket(env, campaign, gm_user):
    _, ws_a, _ = await pair(env, campaign, gm_user)
    _, ws_b, _ = await pair(env, campaign, gm_user, u=fuser("fu2", "Sam"))
    sam = next(
        t for t in await _rows(env, FoundryToken) if t.foundry_user_name == "Sam"
    )
    async with env.reading():
        await foundry_link.revoke_token(env.db, sam)
    await until(lambda: ws_b.closed is not None)
    assert ws_b.closed[0] == 4401 and ws_a.closed is None


async def test_last_seen_is_throttled_to_once_a_minute(
    env, campaign, gm_user, monkeypatch
):
    beats = []
    real = foundry_link.FoundrySession._token_still_good

    async def counted(self, ident):
        good = await real(self, ident)
        beats.append(env.clock_offset)
        return good

    monkeypatch.setattr(foundry_link.FoundrySession, "_token_still_good", counted)
    timings = FAST.__class__(**{**FAST.__dict__, "touch_interval": 60.0})
    _, ws, _ = await pair(env, campaign, gm_user, timings=timings)
    first = (await _rows(env, FoundryToken))[0].last_seen_at
    assert first is not None

    # Waits for heartbeats that ran, not for a length of time: a busy machine
    # is slow to start them (#1774). Two, so one began at the new time.
    env.clock_offset = 30
    await until(lambda: beats.count(30) >= 2)
    assert (await _rows(env, FoundryToken))[0].last_seen_at == first

    env.clock_offset = 61
    await until(lambda: beats.count(61) >= 2)
    later = (await _rows(env, FoundryToken))[0].last_seen_at
    assert later == first + timedelta(seconds=61)
    assert (await _rows(env, FoundryWorld))[0].last_seen_at == later


async def test_paired_frame_carries_the_campaign_name(env, campaign, gm_user):
    _, ws, _ = await pair(env, campaign, gm_user)
    paired = next(m for m in ws.sent if m["type"] == "paired")
    assert paired["campaign"]["name"] == "Test Campaign"
