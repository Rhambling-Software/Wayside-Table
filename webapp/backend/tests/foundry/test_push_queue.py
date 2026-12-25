"""The queue and its delivery through the socket.

Service-level tests give ``now`` explicitly; socket tests drive real
``FoundrySession`` objects over the fakes (``ClockedRedis``, ``FakeSocket``) with
a clock the test moves.
"""

import asyncio
import json
import logging
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.models.foundry import FoundryCommand, FoundryLink, FoundryWorld
from app.services import foundry_link, foundry_push
from app.services.foundry_link import FoundrySession
from tests.foundry.conftest import FAST, QUIET, until
from tests.foundry.conftest import hello, pair

T0 = datetime(2026, 11, 7, 12, 0, tzinfo=timezone.utc)  # Env.now() at offset 0


async def ensure_world(db, campaign):
    world = (
        await db.execute(
            select(FoundryWorld).where(FoundryWorld.campaign_id == campaign.id)
        )
    ).scalar_one_or_none()
    if world is None:
        world = FoundryWorld(
            campaign_id=campaign.id,
            world_id="w1",
            world_title="W",
            system_id="pf2e",
            system_version="8",
            core_version="14",
            module_version="4",
        )
        db.add(world)
        await db.flush()
    return world


async def add(db, campaign, label="n", *, status="queued", age=0, **kw):
    await ensure_world(db, campaign)
    cmd = FoundryCommand(
        campaign_id=campaign.id,
        kind=kw.pop("kind", "create_actor"),
        payload=kw.pop("payload", {"document": {"name": label}, "compendium": None}),
        source_type="generation_result",
        source_id=uuid.uuid4(),
        label=label,
        status=status,
        created_at=T0 + timedelta(seconds=age),
        expires_at=kw.pop("expires_at", T0 + timedelta(days=14)),
        **kw,
    )
    db.add(cmd)
    await db.flush()
    return cmd


async def fresh(db, cmd):
    await db.refresh(cmd)
    return cmd


# ── Claim ────────────────────────────────────────────────────────────────────


async def test_claim_moves_oldest_first_and_counts_the_attempt(db, campaign):
    b = await add(db, campaign, "b", age=2)
    a = await add(db, campaign, "a", age=1)
    rows = await foundry_push.claim_commands(db, campaign.id, T0, limit=10)
    assert [r.label for r in rows] == ["a", "b"]
    for cmd in (a, b):
        await fresh(db, cmd)
        assert (cmd.status, cmd.attempts, cmd.sent_at) == ("sent", 1, T0)
    assert await foundry_push.claim_commands(db, campaign.id, T0) == []


async def test_claim_is_campaign_scoped(db, campaign, player_user):
    from app.models.campaign import Campaign

    other = Campaign(name="Other", owner_id=player_user.id)
    db.add(other)
    await db.flush()
    theirs = await add(db, other, "theirs")
    assert await foundry_push.claim_commands(db, campaign.id, T0) == []
    assert (await fresh(db, theirs)).status == "queued"


async def test_at_most_ten_in_flight(db, campaign):
    for n in range(12):
        await add(db, campaign, f"c{n}", age=n)
    first = await foundry_push.claim_commands(db, campaign.id, T0)
    assert len(first) == 10
    assert await foundry_push.claim_commands(db, campaign.id, T0) == []
    done = await fresh(db, await db.get(FoundryCommand, first[0].id))
    done.status = "done"
    await db.flush()
    again = await foundry_push.claim_commands(db, campaign.id, T0)
    assert [r.label for r in again] == ["c10"]


async def test_expired_queued_command_is_not_claimed(db, campaign):
    await add(db, campaign, expires_at=T0 - timedelta(seconds=1))
    assert await foundry_push.claim_commands(db, campaign.id, T0) == []


async def test_two_sessions_claim_disjoint_sets(db, campaign, gm_user, env):
    # A real token, because every drain re-checks it. Its own socket is idle.
    _, _ws, _ = await pair(env, campaign, gm_user, timings=QUIET)
    await until(lambda: "holder" in _ws.types())
    await settle(env.tasks[-1].session)
    token_id = env.tasks[-1].session._ident.token_id
    async with env.reading() as d:
        for n in range(6):
            await add(d, campaign, f"c{n}", age=n)
    ident = foundry_link._Ident(campaign.id, token_id, "Ryan")
    sessions = []
    for _ in range(2):
        ws = _Recorder()
        s = FoundrySession(
            ws, session_factory=env.factory, redis=env.redis, timings=QUIET, now=env.now
        )
        s.is_holder = True
        sessions.append((s, ws))
    await asyncio.gather(*(s._drain(ident) for s, _ in sessions))
    ids = [f["id"] for _, ws in sessions for f in ws.sent]
    assert len(ids) == 6 and len(set(ids)) == 6  # each exactly once


class _Recorder:
    def __init__(self):
        self.sent = []

    async def send_text(self, data):
        self.sent.append(json.loads(data))


async def test_only_the_holder_drains(db, campaign, gm_user, env):
    _, _ws, _ = await pair(env, campaign, gm_user, timings=QUIET)
    ident = env.tasks[-1].session._ident
    async with env.reading() as d:
        await add(d, campaign)
    ws = _Recorder()
    s = FoundrySession(
        ws, session_factory=env.factory, redis=env.redis, timings=QUIET, now=env.now
    )
    await s._drain(ident)
    assert ws.sent == []


# ── Retry, attempts, expiry ──────────────────────────────────────────────────


async def test_no_answer_in_60_seconds_requeues(db, campaign):
    cmd = await add(db, campaign)
    await foundry_push.claim_commands(db, campaign.id, T0)
    soon = T0 + timedelta(seconds=59)
    await foundry_push.requeue_commands(
        db, campaign.id, soon, stale_before=soon - timedelta(seconds=60)
    )
    assert (await fresh(db, cmd)).status == "sent"
    late = T0 + timedelta(seconds=61)
    await foundry_push.requeue_commands(
        db, campaign.id, late, stale_before=late - timedelta(seconds=60)
    )
    assert (await fresh(db, cmd)).status == "queued" and cmd.sent_at is None
    await foundry_push.claim_commands(db, campaign.id, late)
    assert (await fresh(db, cmd)).attempts == 2


async def test_five_attempts_then_failed_no_answer(db, campaign):
    cmd = await add(db, campaign)
    now = T0
    for attempt in range(1, 6):
        await foundry_push.claim_commands(db, campaign.id, now)
        assert (await fresh(db, cmd)).attempts == attempt
        now += timedelta(seconds=61)
        await foundry_push.requeue_commands(
            db, campaign.id, now, stale_before=now - timedelta(seconds=60)
        )
    await fresh(db, cmd)
    assert cmd.status == "failed" and cmd.error_code == "no_answer"
    assert cmd.attempts == 5 and cmd.done_at == now and cmd.error


async def test_requeue_by_ids_only_touches_sent_commands_of_that_campaign(db, campaign):
    sent = await add(db, campaign, "sent", status="sent", attempts=1, sent_at=T0)
    done = await add(db, campaign, "done", status="done", attempts=1)
    await foundry_push.requeue_commands(db, campaign.id, T0, ids=[sent.id, done.id])
    assert (await fresh(db, sent)).status == "queued"
    assert (await fresh(db, done)).status == "done"
    assert await foundry_push.requeue_commands(db, campaign.id, T0, ids=[]) == 0


async def test_expiry_fails_queued_and_sent_with_a_reason(db, campaign):
    past = T0 + timedelta(days=15)
    queued = await add(db, campaign, "q", expires_at=T0 + timedelta(days=14))
    sent = await add(
        db, campaign, "s", status="sent", attempts=1, expires_at=T0 + timedelta(days=14)
    )
    live = await add(db, campaign, "l", expires_at=past + timedelta(days=1))
    done = await add(db, campaign, "d", status="done", expires_at=T0)
    assert await foundry_push.expire_commands(db, past) == 2
    for cmd in (queued, sent):
        await fresh(db, cmd)
        assert (cmd.status, cmd.error_code) == ("failed", "expired")
        assert cmd.error == foundry_push.MSG_EXPIRED and cmd.done_at == past
    assert (await fresh(db, live)).status == "queued"
    assert (await fresh(db, done)).status == "done"


def test_the_expiry_is_one_constant_of_14_days():
    assert foundry_push.COMMAND_LIFETIME == timedelta(days=14)


# ── Results ──────────────────────────────────────────────────────────────────


async def test_results_commit_command_and_link(db, pf2e_campaign, gm_user):
    from tests.foundry.conftest import make_world

    world = await make_world(db, pf2e_campaign, gm_user)
    cmd = await add(db, pf2e_campaign, status="sent", attempts=1, sent_at=T0)
    cmd.payload = {
        "document": {"name": "x", "flags": {"quest-board": {"link": str(uuid.uuid4())}}}
    }
    await db.flush()
    done = await foundry_push.apply_result(
        db,
        pf2e_campaign.id,
        cmd.id,
        {"ok": True, "result": {"document_id": "A1", "duplicate": True, "bogus": 1}},
        T0,
    )
    assert done.status == "done"
    assert done.result == {
        "document_id": "A1",
        "duplicate": True,
        "created": False,
        "from_compendium": False,
    }
    link = (await db.execute(select(FoundryLink))).scalar_one()
    assert (link.world_id, link.document_id, link.document_type) == (
        world.id,
        "A1",
        "Actor",
    )


async def test_failed_result_records_code_and_trimmed_error(db, campaign):
    cmd = await add(db, campaign, status="sent", attempts=1)
    await foundry_push.apply_result(
        db,
        campaign.id,
        cmd.id,
        {"ok": False, "error_code": "invalid", "error": "e" * 900},
        T0,
    )
    assert (cmd.status, cmd.error_code) == ("failed", "invalid")
    assert len(cmd.error) == 500
    assert (await db.execute(select(FoundryLink))).first() is None


async def test_unknown_error_code_becomes_foundry_error(db, campaign):
    cmd = await add(db, campaign, status="sent", attempts=1)
    await foundry_push.apply_result(
        db, campaign.id, cmd.id, {"ok": False, "error_code": "weird"}, T0
    )
    assert cmd.error_code == "foundry_error" and cmd.error is None


async def test_ok_without_a_document_id_fails(db, campaign):
    cmd = await add(db, campaign, status="sent", attempts=1)
    await foundry_push.apply_result(
        db, campaign.id, cmd.id, {"ok": True, "result": {}}, T0
    )
    assert (cmd.status, cmd.error_code) == ("failed", "invalid")


async def test_result_for_a_finished_or_foreign_command_is_ignored(db, campaign):
    done = await add(db, campaign, status="done")
    assert (
        await foundry_push.apply_result(
            db, campaign.id, done.id, {"ok": True, "result": {"document_id": "x"}}, T0
        )
        is None
    )
    assert (
        await foundry_push.apply_result(db, uuid.uuid4(), done.id, {"ok": False}, T0)
        is None
    )


# ── Through the socket ───────────────────────────────────────────────────────


async def holder_socket(env, campaign, gm_user, timings=QUIET):
    task, ws, token = await pair(env, campaign, gm_user, timings=timings)
    await until(lambda: "holder" in ws.types())
    await settle(env.tasks[-1].session)
    return task, ws, token


async def settle(session):
    """Becoming holder drains once. Let that finish, so a command queued next
    is delivered by the nudge or heartbeat under test, not by that first drain."""
    await until(lambda: not session._wake.is_set() and not session._pending)


async def queue(env, campaign, label="Aldous"):
    async with env.reading() as db:
        cmd = await add(db, campaign, label)
        await db.commit()
        return cmd.id


async def state(env, command_id):
    async with env.reading() as db:
        cmd = await db.get(FoundryCommand, command_id)
        await db.refresh(cmd)
        return cmd.status, cmd.attempts, cmd.error_code


def commands(ws):
    return [m for m in ws.sent if m["type"] == "command"]


async def test_a_nudge_delivers_without_waiting_for_the_heartbeat(
    env, campaign, gm_user
):
    _, ws, _ = await holder_socket(env, campaign, gm_user)  # heartbeat: 60 s
    cid = await queue(env, campaign)
    assert not commands(ws)
    assert foundry_push.HUB.wake(str(campaign.id)) == 1
    await until(lambda: commands(ws))
    frame = commands(ws)[0]
    assert frame["id"] == str(cid) and frame["kind"] == "create_actor"
    assert frame["label"] == "Aldous"
    assert frame["payload"] == {"document": {"name": "Aldous"}, "compendium": None}
    assert datetime.fromisoformat(frame["created_at"]) == T0
    assert await state(env, cid) == ("sent", 1, None)


async def test_the_heartbeat_delivers_a_lost_nudge(env, campaign, gm_user):
    timings = type(FAST)(
        **{**FAST.__dict__, "heartbeat": 0.05, "takeover_poll": 60.0, "ping": 600.0}
    )
    _, ws, _ = await holder_socket(env, campaign, gm_user, timings)
    await queue(env, campaign)  # no nudge at all
    await until(lambda: commands(ws))


async def test_a_standby_never_delivers(env, campaign, gm_user, other_gm):
    _, ws1, _ = await holder_socket(env, campaign, gm_user)
    # A second GM's connection is a standby behind the first.
    task2, ws2 = await hello_for_second(env, campaign, other_gm)
    await until(lambda: "standby" in ws2.types())
    await queue(env, campaign)
    foundry_push.HUB.wake(str(campaign.id))
    await until(lambda: commands(ws1))
    assert not commands(ws2)


async def hello_for_second(env, campaign, other_gm):
    from tests.foundry.conftest import fuser

    _, ws, _ = await pair(env, campaign, other_gm, u=fuser("fu2", "Sam"), timings=QUIET)
    return _, ws


async def test_a_result_completes_the_command(env, campaign, gm_user):
    _, ws, _ = await holder_socket(env, campaign, gm_user)
    cid = await queue(env, campaign)
    foundry_push.HUB.wake(str(campaign.id))
    await until(lambda: commands(ws))
    ws.feed(
        {
            "type": "result",
            "id": str(cid),
            "ok": True,
            "result": {"document_id": "X", "created": True},
        }
    )
    await until_state(env, cid, "done")


async def until_state(env, cid, status, timeout=2.0):
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        if (await state(env, cid))[0] == status:
            return
        await asyncio.sleep(0.01)
    raise AssertionError(f"never {status}: {await state(env, cid)}")


async def test_a_result_for_an_unsent_command_is_ignored(
    env, campaign, gm_user, caplog
):
    _, ws, _ = await holder_socket(env, campaign, gm_user)
    async with env.reading() as d:  # sent by some other session
        cid = (await add(d, campaign, status="sent", attempts=1, sent_at=T0)).id
    with caplog.at_level(logging.DEBUG, logger="app.services.foundry_link"):
        ws.feed(
            {
                "type": "result",
                "id": str(cid),
                "ok": True,
                "result": {"document_id": "X"},
            }
        )
        ws.feed({"type": "result", "id": "not-a-uuid", "ok": True})
        ws.feed({"type": "result", "ok": True})
        await until(
            lambda: any("result ignored" in r.getMessage() for r in caplog.records)
        )
    assert (await state(env, cid))[0] == "sent"


async def test_a_result_from_a_non_holder_is_ignored(env, campaign, gm_user, other_gm):
    _, ws1, _ = await holder_socket(env, campaign, gm_user)
    task2, ws2 = await hello_for_second(env, campaign, other_gm)
    await until(lambda: "standby" in ws2.types())
    cid = await queue(env, campaign)
    foundry_push.HUB.wake(str(campaign.id))
    await until(lambda: commands(ws1))
    ws2.feed(
        {"type": "result", "id": str(cid), "ok": True, "result": {"document_id": "X"}}
    )
    await asyncio.sleep(0.1)
    assert (await state(env, cid))[0] == "sent"
    ws1.feed(
        {"type": "result", "id": str(cid), "ok": True, "result": {"document_id": "X"}}
    )
    await until_state(env, cid, "done")


async def test_holder_close_requeues_what_it_was_sent(env, campaign, gm_user):
    task, ws, _ = await holder_socket(env, campaign, gm_user)
    cid = await queue(env, campaign)
    foundry_push.HUB.wake(str(campaign.id))
    await until(lambda: commands(ws))
    ws.hang_up()
    await asyncio.wait_for(task, 2)
    assert await state(env, cid) == ("queued", 1, None)


async def test_a_new_holder_receives_the_requeued_command(env, campaign, gm_user):
    task, ws, token = await holder_socket(env, campaign, gm_user)
    cid = await queue(env, campaign)
    foundry_push.HUB.wake(str(campaign.id))
    await until(lambda: commands(ws))
    ws.hang_up()
    await asyncio.wait_for(task, 2)
    _, ws2 = await hello(env, token, timings=QUIET)
    await until(lambda: commands(ws2))  # becoming holder drains
    assert commands(ws2)[0]["id"] == str(cid)
    assert (await state(env, cid))[1] == 2


async def test_the_timeout_requeue_and_five_attempts_through_a_session(
    env, campaign, gm_user
):
    _, ws, _ = await holder_socket(env, campaign, gm_user)
    cid = await queue(env, campaign)
    session = env.tasks[-1].session
    ident = session._ident
    for attempt in range(1, 6):
        await session._drain(ident)
        assert (await state(env, cid)) == ("sent", attempt, None)
        assert len(commands(ws)) == attempt
        env.clock_offset += 61
    await session._drain(ident)  # the fifth answer never came
    assert await state(env, cid) == ("failed", 5, "no_answer")
    assert len(commands(ws)) == 5


async def test_a_drain_expires_what_waited_too_long(env, campaign, gm_user):
    _, ws, _ = await holder_socket(env, campaign, gm_user)
    cid = await queue(env, campaign)
    env.clock_offset += 15 * 86400
    session = env.tasks[-1].session
    await session._drain(session._ident)
    assert await state(env, cid) == ("failed", 0, "expired")
    assert not commands(ws)


async def test_events_log_their_name_only(env, campaign, gm_user, caplog):
    _, ws, _ = await holder_socket(env, campaign, gm_user)
    with caplog.at_level(logging.INFO, logger="app.services.foundry_link"):
        ws.feed(
            {
                "type": "event",
                "name": "scene_activated",
                "data": {"id": "SECRET-SCENE-ID"},
            }
        )
        await until(
            lambda: any("scene_activated" in r.getMessage() for r in caplog.records)
        )
    assert "SECRET-SCENE-ID" not in caplog.text


async def test_nothing_about_a_command_is_logged(env, campaign, gm_user, caplog):
    with caplog.at_level(logging.DEBUG):
        _, ws, _ = await holder_socket(env, campaign, gm_user)
        cid = await queue(env, campaign, "Very Secret Label")
        foundry_push.HUB.wake(str(campaign.id))
        await until(lambda: commands(ws))
        ws.feed(
            {
                "type": "result",
                "id": str(cid),
                "ok": False,
                "error": "Private failure text",
            }
        )
        await until_state(env, cid, "failed")
    assert "Very Secret Label" not in caplog.text
    assert "Private failure text" not in caplog.text


async def test_paired_notice_goes_to_the_holder_once(env, campaign, gm_user):
    _, ws, _ = await holder_socket(env, campaign, gm_user)
    notices = [m for m in ws.sent if m["type"] == "notice"]
    assert notices == [
        {"type": "notice", "kind": "paired", "data": {"campaign": campaign.name}}
    ]


# ── The nudge ────────────────────────────────────────────────────────────────


async def test_run_nudge_subscriber_wakes_the_matching_sessions():
    class Woken:
        def __init__(self):
            self.n = 0

        def wake(self):
            self.n += 1

    class PubSub:
        def __init__(self):
            self.queue = asyncio.Queue()
            self.subscribed = None

        async def subscribe(self, channel):
            self.subscribed = channel

        async def get_message(self, ignore_subscribe_messages=False, timeout=None):
            try:
                return await asyncio.wait_for(self.queue.get(), timeout or 0.05)
            except asyncio.TimeoutError:
                return None

        async def aclose(self):
            pass

    pubsub = PubSub()
    hub = foundry_push.NudgeHub()
    mine, other = Woken(), Woken()
    cid = uuid.uuid4()
    hub.register(cid, mine)
    hub.register(uuid.uuid4(), other)
    client = type("C", (), {"pubsub": lambda self: pubsub})()
    task = asyncio.create_task(
        foundry_push.run_nudge_subscriber(
            client_factory=lambda: client, hub=hub, poll_seconds=0.05
        )
    )
    await pubsub.queue.put({"type": "message", "data": str(cid)})
    await until(lambda: mine.n == 1)
    assert pubsub.subscribed == foundry_push.NUDGE_CHANNEL and other.n == 0
    hub.unregister(cid, mine)
    await pubsub.queue.put({"type": "message", "data": str(cid)})
    await asyncio.sleep(0.1)
    assert mine.n == 1
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


async def test_subscriber_survives_a_lost_connection():
    attempts = []

    class Broken:
        def pubsub(self):
            attempts.append(1)
            raise ConnectionError("down")

    task = asyncio.create_task(
        foundry_push.run_nudge_subscriber(client_factory=Broken, retry_seconds=0.01)
    )
    await until(lambda: len(attempts) >= 3)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


async def test_the_nudge_channel_is_on_the_apps_own_redis():
    from app import redis_pool

    # Redis DB 0 only; DB 1 and 2 are Celery's.
    assert (
        redis_pool.settings.redis_url.rstrip("/").endswith(("/0", "6379"))
        or "/1" not in redis_pool.settings.redis_url
    )
    assert foundry_push.NUDGE_CHANNEL == "qb:foundry:nudge"


# ── A revoked or unpaired socket is sent nothing ─────────────────────────────


async def test_claim_needs_the_world_row(db, campaign):
    world = await ensure_world(db, campaign)
    cmd = await add(db, campaign)
    # An unpair that lands between the picking and the claim.
    await db.delete(world)
    await db.flush()
    assert (
        await foundry_push.claim_commands(db, campaign.id, T0, world_id=world.id) == []
    )
    assert (await fresh(db, cmd)).status == "queued"


async def test_claim_needs_the_sessions_own_world(db, campaign):
    await ensure_world(db, campaign)
    cmd = await add(db, campaign)
    assert (
        await foundry_push.claim_commands(db, campaign.id, T0, world_id=uuid.uuid4())
        == []
    )
    assert (await fresh(db, cmd)).status == "queued"


async def test_revoke_then_nudge_claims_nothing_and_closes_4401(env, campaign, gm_user):
    task, ws, _ = await holder_socket(env, campaign, gm_user)
    session = env.tasks[-1].session
    cid = await queue(env, campaign)
    async with env.reading() as db:
        tok = await db.get(foundry_link.FoundryToken, session._ident.token_id)
        await foundry_link.revoke_token(db, tok)
        await db.commit()
    foundry_push.HUB.wake(str(campaign.id))  # well inside one heartbeat (60 s)
    await asyncio.wait_for(task, 2)
    assert ws.closed[0] == 4401
    assert not commands(ws)
    assert any(m.get("code") == "unpaired" for m in ws.sent)
    assert await state(env, cid) == ("queued", 0, None)


async def test_unpair_then_nudge_claims_nothing_and_closes_4401(env, campaign, gm_user):
    task, ws, _ = await holder_socket(env, campaign, gm_user)
    cid = await queue(env, campaign)
    async with env.reading() as db:
        await db.execute(FoundryWorld.__table__.delete())  # the world, not the commands
        await db.commit()
    foundry_push.HUB.wake(str(campaign.id))
    await asyncio.wait_for(task, 2)
    assert ws.closed[0] == 4401 and not commands(ws)
    assert (await state(env, cid))[:2] == ("queued", 0)


async def test_ending_the_link_clears_the_holder_key_and_nudges(env, campaign):
    await env.redis.set(foundry_link.holder_key(campaign.id), json.dumps({"conn": "c"}))
    await foundry_push.end_holder(env.redis, campaign.id)
    assert await env.redis.get(foundry_link.holder_key(campaign.id)) is None
    assert env.redis.published == [(foundry_push.NUDGE_CHANNEL, str(campaign.id))]


# ── #1443: a command still being applied, and a late answer ─────────────────


async def test_progress_restarts_the_wait_so_a_long_apply_is_not_resent(db, campaign):
    cmd = await add(db, campaign)
    await foundry_push.claim_commands(db, campaign.id, T0)
    t1 = T0 + timedelta(seconds=45)
    assert await foundry_push.touch_command(db, campaign.id, cmd.id, t1)
    late = T0 + timedelta(seconds=90)
    await foundry_push.requeue_commands(
        db, campaign.id, late, stale_before=late - timedelta(seconds=60)
    )
    assert (await fresh(db, cmd)).status == "sent" and cmd.attempts == 1
    # Only a sent command of this campaign is touched.
    done = await add(db, campaign, "done", status="done", attempts=1)
    assert not await foundry_push.touch_command(db, campaign.id, done.id, late)
    assert not await foundry_push.touch_command(db, uuid.uuid4(), cmd.id, late)


async def test_a_late_answer_to_a_no_answer_failure_is_taken(db, campaign):
    await ensure_world(db, campaign)
    cmd = await add(db, campaign, status="failed", attempts=5)
    cmd.error_code, cmd.error = "no_answer", "No answer."
    await db.flush()
    got = await foundry_push.apply_result(
        db,
        campaign.id,
        cmd.id,
        {"ok": True, "result": {"document_id": "A1", "created": True}},
        T0,
    )
    assert got is not None and got.status == "done" and got.error_code is None
    other = await add(db, campaign, "x", status="failed", attempts=1)
    other.error_code = "foundry_error"
    await db.flush()
    assert (
        await foundry_push.apply_result(
            db, campaign.id, other.id, {"ok": True, "result": {"document_id": "A2"}}, T0
        )
        is None
    )
