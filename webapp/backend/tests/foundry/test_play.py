"""The Foundry play record: adapters, service, clock, socket (#1382).

Contract: docs/design/foundry-play-record.md.
"""

import asyncio
import logging
from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.foundry.adapters import adapter_for, generic_play_event
from app.models.foundry import FoundryEvent
from app.models.session import SchedulingMode, Session, SessionStatus
from app.services import foundry_play
from tests.foundry.conftest import fuser, make_world, pair, until

NOW = datetime(2026, 11, 13, 20, 0, tzinfo=timezone.utc)
PF2E = adapter_for("pf2e")
KEYS = {f.key for f in PF2E.play_fields()}


def raw(values=None, *, total=24, d20=(19,), actor="Mira", **over):
    """A validated event, as the adapter sees it."""
    return {
        "id": "chat:m1",
        "kind_hint": "roll",
        "actor": actor,
        "user": "Brenna",
        "flavor": "",
        "text": "",
        "rolls": [{"formula": "1d20+5", "total": total, "d20": list(d20)}]
        if total is not None
        else [],
        "values": values or {},
        **over,
    }


# ── The adapter ──────────────────────────────────────────────────────────────


def test_pf2e_play_fields_are_the_table():
    assert {f.key: f.path for f in PF2E.play_fields()} == {
        "type": "flags.pf2e.context.type",
        "outcome": "flags.pf2e.context.outcome",
        "target": "flags.pf2e.context.target.actor",
        "label": "flags.pf2e.context.title",
        "damage_type": "rolls.0.options.damage.damage.base.0.damageType",
        "applied_damage": "flags.pf2e.appliedDamage",
        "context": "flags.pf2e.context",
    }
    assert all(foundry_play.PATH_RE.match(f.path) for f in PF2E.play_fields())


def test_pf2e_attack_with_its_outcome():
    e = PF2E.play_event(
        raw(
            {
                "type": "attack-roll",
                "outcome": "criticalSuccess",
                "target": "the bandit",
                "label": "Strike: Longsword",
            }
        )
    )
    assert e.kind == "attack"
    assert e.summary == "Mira's Longsword against the bandit: 24, a critical hit"
    assert e.data == {
        "total": 24,
        "d20": [19],
        "outcome": "criticalSuccess",
        "target": "the bandit",
    }


@pytest.mark.parametrize(
    "outcome,words",
    [
        ("success", "a hit"),
        ("failure", "a miss"),
        ("criticalFailure", "a critical miss"),
    ],
)
def test_pf2e_attack_outcome_words(outcome, words):
    e = PF2E.play_event(raw({"type": "attack-roll", "outcome": outcome}))
    assert e.summary == f"Mira's attack: 24, {words}"


def test_pf2e_damage_with_type_and_target():
    e = PF2E.play_event(
        raw(
            {"type": "damage-roll", "target": "the bandit", "damage_type": "slashing"},
            total=13,
            d20=(),
        )
    )
    assert e.kind == "damage"
    assert e.summary == "Mira's damage against the bandit: 13 slashing damage"
    assert e.data == {"total": 13, "target": "the bandit", "damage_type": "slashing"}


def test_pf2e_save_skill_and_perception():
    save = PF2E.play_event(
        raw(
            {
                "type": "saving-throw",
                "outcome": "failure",
                "label": "Saving Throw: Reflex",
            }
        )
    )
    assert (save.kind, save.summary) == ("save", "Mira's Reflex: 24, a failure")
    skill = PF2E.play_event(
        raw(
            {
                "type": "skill-check",
                "outcome": "success",
                "label": "Skill Check: Athletics",
            }
        )
    )
    assert (skill.kind, skill.summary) == ("skill", "Mira's Athletics: 24, a success")
    perception = PF2E.play_event(raw({"type": "perception-check"}))
    assert (perception.kind, perception.summary) == ("skill", "Mira's check: 24")


def test_pf2e_initiative():
    e = PF2E.play_event(raw({"type": "initiative"}, total=17))
    assert (e.kind, e.summary) == ("initiative", "Mira rolled initiative: 17")


def test_pf2e_spell_with_and_without_a_roll():
    cast = PF2E.play_event(raw({"type": "spell-cast", "label": "Fireball"}, total=None))
    assert (cast.kind, cast.summary) == ("spell", "Mira cast Fireball")
    attack = PF2E.play_event(
        raw({"type": "spell-cast", "label": "Spell Cast: Telekinetic Projectile"})
    )
    assert attack.kind == "spell"
    assert attack.summary.startswith("Mira's Telekinetic Projectile: 24")


def test_pf2e_missing_and_bad_values():
    # No outcome, no target, no label.
    assert PF2E.play_event(raw({"type": "attack-roll"})).summary == "Mira's attack: 24"
    # A bad outcome is ignored, a bad type falls back to the generic reading.
    e = PF2E.play_event(raw({"type": "attack-roll", "outcome": "triumph", "target": 5}))
    assert e.summary == "Mira's attack: 24" and "outcome" not in e.data
    g = PF2E.play_event(raw({"type": ["x"]}))
    assert (g.kind, g.summary) == ("roll", "Mira rolled 24")
    # No actor: someone.
    assert PF2E.play_event(
        raw({"type": "initiative"}, actor=None, user=None)
    ).summary == ("Someone rolled initiative: 24")
    for junk in (None, "x", {"values": 3}, {"values": None}):
        assert PF2E.play_event(junk) is None


def test_pf2e_tags_in_a_label_are_removed():
    e = PF2E.play_event(
        raw({"type": "attack-roll", "label": "<b>Strike</b>: <i>Dagger</i>"})
    )
    assert "<" not in e.summary and "Dagger" in e.summary


def test_generic_roll_chat_and_empty():
    assert generic_play_event(raw()).summary == "Mira rolled 24"
    assert (
        generic_play_event(raw(flavor="Stealth")).summary == "Mira rolled 24 (Stealth)"
    )
    chat = generic_play_event(raw(total=None, text="Hello there", kind_hint="chat"))
    assert (chat.kind, chat.summary, chat.data) == (
        "chat",
        "Mira: Hello there",
        {"text": "Hello there"},
    )
    assert generic_play_event(raw(total=None, kind_hint="chat")) is None
    assert generic_play_event(raw(total=24.0)).summary == "Mira rolled 24"


# ── Validation ───────────────────────────────────────────────────────────────


def sent(id="chat:m1", **over):
    return {
        "id": id,
        "kind_hint": "roll",
        "at": 1_000,
        "audience": "public",
        "actor": "Mira",
        "user": "Brenna",
        "flavor": "",
        "rolls": [{"formula": "1d20+5", "total": 24, "d20": [19]}],
        "values": {"type": "attack-roll", "outcome": "success", "extra": "nope"},
        **over,
    }


def test_validate_event_keeps_only_requested_keys_and_cleans():
    e = foundry_play.validate_event(
        sent(
            actor="Mi\x00ra<b>!</b>",
            flavor="<p>Hi &amp; bye</p>" + "x" * 400,
        ),
        KEYS,
    )
    assert e["values"] == {"type": "attack-roll", "outcome": "success"}
    assert "\x00" not in e["actor"]
    assert "<" not in e["actor"] and "<" not in e["flavor"]
    assert e["flavor"].startswith("Hi & bye") and len(e["flavor"]) == 300


def test_validate_event_audience_defaults_to_gm():
    assert (
        foundry_play.validate_event(sent(audience="public"), KEYS)["audience"]
        == "public"
    )
    for odd in ("gm", "everyone", None, 5, ["public"]):
        assert foundry_play.validate_event(sent(audience=odd), KEYS)["audience"] == "gm"


@pytest.mark.parametrize(
    "bad",
    [
        None,
        "x",
        [],
        {},
        sent(id=""),
        sent(id="x" * 101),
        sent(id=5),
        sent(kind_hint="travel"),
    ],
)
def test_validate_event_refuses_the_unusable(bad):
    assert foundry_play.validate_event(bad, KEYS) is None


def test_validate_event_rolls_and_numbers():
    e = foundry_play.validate_event(
        sent(
            rolls=[
                {"total": float("nan")},
                {"total": True},
                {"total": "5"},
                {"total": 10**12},
                {
                    "total": 7,
                    "d20": [1, "x", True, 20] + [3] * 30,
                    "formula": "f" * 300,
                },
                "junk",
            ]
            + [{"total": 1}] * 20,
            round=3,
            turn=-1,
            at=float("inf"),
        ),
        KEYS,
    )
    assert e["rolls"][0]["total"] == 7
    assert e["rolls"][0]["d20"] == [1, 20] + [3] * 6
    assert len(e["rolls"][0]["formula"]) == 100
    assert len(e["rolls"]) <= foundry_play.MAX_ROLLS
    assert (e["round"], e["turn"], e["at"]) == (3, None, None)


def test_validate_batch_caps_and_shape():
    one = sent()
    assert foundry_play.validate_batch({"events": [one] * 20}, KEYS)[0]
    assert foundry_play.validate_batch({"events": [one] * 21}, KEYS) is None
    for bad in (None, "x", {}, {"events": "x"}, {"events": None}):
        assert foundry_play.validate_batch(bad, KEYS) is None
    events, offset = foundry_play.validate_batch(
        {"events": [one, "junk", {"id": 1}], "offset_ms": 12.5}, KEYS
    )
    assert len(events) == 1 and offset == 12.5
    assert foundry_play.validate_batch({"events": [], "offset_ms": "x"}, KEYS) == (
        [],
        None,
    )


def test_request_frame():
    on = foundry_play.request_frame(PF2E, True)
    assert on["type"] == "request" and on["name"] == "events"
    assert on["chat"][0] == {"key": "type", "path": "flags.pf2e.context.type"}
    assert foundry_play.request_frame(PF2E, False) == {
        "type": "request",
        "name": "events_off",
    }
    # No adapter: the generic reading needs no paths.
    assert foundry_play.request_frame(None, True)["chat"] == []

    class Bad:
        def play_fields(self):
            from app.foundry.adapters import PlayField

            return [PlayField("a", "a b"), PlayField("b", "ok.path")]

    assert foundry_play.request_frame(Bad(), True)["chat"] == [
        {"key": "b", "path": "ok.path"}
    ]


# ── The clock ────────────────────────────────────────────────────────────────


def ms(dt):
    return dt.timestamp() * 1000


def test_event_time_uses_at_plus_offset_inside_the_span():
    start = NOW - timedelta(hours=1)
    at = NOW - timedelta(minutes=10)
    got = foundry_play.event_time(ms(at) - 250, 250, NOW, start)
    assert got == at


@pytest.mark.parametrize(
    "at_ms,offset",
    [
        (None, 0),  # no stamp
        (1, None),  # no offset measured yet
        (ms(NOW - timedelta(hours=3)), 0),  # before the session began
        (ms(NOW + timedelta(minutes=5)), 0),  # from the future
        (float("1e30"), 0),  # unrepresentable
    ],
)
def test_event_time_falls_back_to_when_it_arrived(at_ms, offset):
    assert foundry_play.event_time(at_ms, offset, NOW, NOW - timedelta(hours=1)) == NOW


def test_event_time_clamps_small_skew_and_has_no_lower_bound_without_a_start():
    assert foundry_play.event_time(ms(NOW) + 2000, 0, NOW, None) == NOW
    old = NOW - timedelta(days=2)
    assert foundry_play.event_time(ms(old), 0, NOW, None) == old


def make_session(campaign, gm_user, **kw):
    return Session(
        campaign_id=campaign.id,
        title="Play",
        scheduling_mode=SchedulingMode.direct,
        status=kw.pop("status", SessionStatus.in_progress),
        created_by=gm_user.id,
        **kw,
    )


def test_timeline_offset_counts_from_t0_else_started_at():
    s = Session(
        started_at=NOW - timedelta(hours=1), recording_t0=NOW - timedelta(seconds=3000)
    )
    at = NOW - timedelta(seconds=2000)
    assert foundry_play.timeline_offset(at, s) == 1000
    s.recording_t0 = None
    assert foundry_play.timeline_offset(at, s) == 1600
    s.started_at = None
    assert foundry_play.timeline_offset(at, s) is None


def test_span_starts_at_the_earlier_of_started_at_and_t0():
    s = Session(started_at=NOW, recording_t0=NOW - timedelta(minutes=2))
    assert foundry_play.span_start(s) == NOW - timedelta(minutes=2)
    assert foundry_play.span_start(Session()) is None


# ── The service ──────────────────────────────────────────────────────────────


@pytest_asyncio.fixture
async def world_row(db, pf2e_campaign, gm_user):
    return await make_world(db, pf2e_campaign, gm_user)


@pytest_asyncio.fixture
async def playing(db, pf2e_campaign, gm_user):
    s = make_session(pf2e_campaign, gm_user, started_at=NOW - timedelta(hours=1))
    db.add(s)
    await db.flush()
    return s


async def store(db, campaign, world, events, offset=None, adapter=PF2E, at=NOW):
    data = {"events": events}
    if offset is not None:
        data["offset_ms"] = offset
    result = await foundry_play.store_events(
        db, campaign.id, world.id, adapter, data, at
    )
    await db.flush()
    return result


async def rows(db):
    return list(
        (
            await db.execute(
                select(FoundryEvent)
                .order_by(FoundryEvent.at, FoundryEvent.source_id)
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )


async def test_an_in_progress_session_gets_the_events(
    db, pf2e_campaign, world_row, playing
):
    r = await store(
        db,
        pf2e_campaign,
        world_row,
        [
            sent("chat:a"),
            sent(
                "chat:b",
                values={"type": "damage-roll", "damage_type": "fire", "target": "x"},
                audience="gm",
            ),
            {"id": "combat:c1:start", "kind_hint": "combat_start", "round": 1},
            {"id": "combat:c1:r2", "kind_hint": "round", "round": 2},
            {
                "id": "combat:c1:r2t1",
                "kind_hint": "turn",
                "round": 2,
                "turn": 1,
                "actor": "Mira",
            },
            {"id": "combat:c1:end", "kind_hint": "combat_end", "round": 2},
            {
                "id": "bookmark:z",
                "kind_hint": "bookmark",
                "text": "The vault opens",
                "user": "Ryan",
            },
            {
                "id": "chat:t",
                "kind_hint": "chat",
                "actor": "Mira",
                "text": "Hello <b>all</b>",
            },
        ],
    )
    assert (r.received, r.stored) == (8, 8)
    got = {e.source_id: e for e in await rows(db)}
    assert {e.session_id for e in got.values()} == {playing.id}
    assert {e.campaign_id for e in got.values()} == {pf2e_campaign.id}
    assert {e.world_id for e in got.values()} == {world_row.id}
    assert got["chat:a"].kind == "attack" and got["chat:a"].audience == "public"
    assert got["chat:a"].data["total"] == 24 and got["chat:a"].data["d20"] == [19]
    assert got["chat:b"].kind == "damage" and got["chat:b"].audience == "gm"
    assert got["combat:c1:start"].summary == "Combat began"
    assert got["combat:c1:r2"].summary == "Round 2 began"
    assert got["combat:c1:r2t1"].summary == "Mira's turn (round 2)"
    assert got["combat:c1:r2t1"].data == {"round": 2, "turn": 1}
    assert got["combat:c1:end"].kind == "combat_end"
    assert got["bookmark:z"].summary == "Bookmark: The vault opens"
    assert got["bookmark:z"].user_name == "Ryan"
    assert got["chat:t"].kind == "chat"
    assert got["chat:t"].data == {"text": "Hello all"}
    assert got["chat:t"].summary == "Mira: Hello all"


async def test_events_with_no_session_in_progress_are_dropped(
    db, pf2e_campaign, world_row, gm_user
):
    for status in (SessionStatus.confirmed, SessionStatus.completed):
        db.add(make_session(pf2e_campaign, gm_user, status=status))
    await db.flush()
    r = await store(db, pf2e_campaign, world_row, [sent()])
    assert (r.received, r.stored) == (1, 0)
    assert await rows(db) == []


async def test_another_campaigns_session_does_not_count(
    db, pf2e_campaign, world_row, gm_user, playing
):
    from app.models.campaign import Campaign

    other = Campaign(name="Elsewhere", owner_id=gm_user.id)
    db.add(other)
    await db.flush()
    s = make_session(other, gm_user)
    db.add(s)
    await db.flush()
    await store(db, pf2e_campaign, world_row, [sent()])
    assert [e.session_id for e in await rows(db)] == [playing.id]


async def test_a_resent_event_is_a_no_op(db, pf2e_campaign, world_row, playing):
    first = await store(db, pf2e_campaign, world_row, [sent("chat:a"), sent("chat:b")])
    again = await store(
        db,
        pf2e_campaign,
        world_row,
        [sent("chat:a", values={"type": "initiative"}), sent("chat:c")],
    )
    assert (first.stored, again.stored) == (2, 1)
    got = {e.source_id: e for e in await rows(db)}
    assert set(got) == {"chat:a", "chat:b", "chat:c"}
    assert got["chat:a"].kind == "attack"  # the first one stands
    # The same id twice in one batch keeps one.
    both = await store(db, pf2e_campaign, world_row, [sent("chat:d"), sent("chat:d")])
    assert both.stored == 1


async def test_caps_and_a_bad_batch_store_nothing(
    db, pf2e_campaign, world_row, playing
):
    assert (
        await store(
            db, pf2e_campaign, world_row, [sent(f"chat:{i}") for i in range(21)]
        )
        is None
    )
    r = await foundry_play.store_events(
        db, pf2e_campaign.id, world_row.id, PF2E, "nope", NOW
    )
    assert r is None
    assert await rows(db) == []


async def test_text_and_data_are_capped(db, pf2e_campaign, world_row, playing):
    await store(
        db,
        pf2e_campaign,
        world_row,
        [
            {
                "id": "chat:long",
                "kind_hint": "chat",
                "actor": "A" * 500,
                "user": "U" * 500,
                "text": "word " * 200,
            }
        ],
    )
    (e,) = await rows(db)
    assert len(e.actor_name) == 100 and len(e.user_name) == 100
    assert len(e.summary) <= 300 and 299 <= len(e.data["text"]) <= 300


async def test_nul_and_surrogates_are_stripped_before_storing(
    db, pf2e_campaign, world_row, playing
):
    await store(
        db,
        pf2e_campaign,
        world_row,
        [
            {
                "id": "chat:nul",
                "kind_hint": "chat",
                "actor": "Mi\x00ra\ud800",
                "user": "Bre\x00nna",
                "text": "he\x00llo\udfff there",
            },
            sent(
                "chat:nul2",
                flavor="a\x00b",
                values={"type": "attack-roll", "label": "x\x00y"},
            ),
        ],
    )
    got = await rows(db)
    assert len(got) == 2
    for e in got:
        assert "\x00" not in (e.actor_name or "") + e.summary + str(e.data)
    assert {e.actor_name for e in got} == {"Mira"}


async def test_an_adapter_that_fails_costs_only_its_reading(
    db, pf2e_campaign, world_row, playing
):
    class Broken:
        def play_fields(self):
            return []

        def play_event(self, raw):
            raise RuntimeError("boom")

    r = await store(db, pf2e_campaign, world_row, [sent()], adapter=Broken())
    assert r.stored == 1
    assert (await rows(db))[0].kind == "roll"  # the generic reading


async def test_no_adapter_reads_generically(db, campaign, gm_user):
    world = await make_world(db, campaign, gm_user)
    db.add(make_session(campaign, gm_user, started_at=NOW - timedelta(hours=1)))
    await db.flush()
    await store(
        db,
        campaign,
        world,
        [
            sent("chat:r"),
            {"id": "chat:t", "kind_hint": "chat", "actor": "Mira", "text": "Hi"},
        ],
        adapter=None,
    )
    got = {e.source_id: e for e in await rows(db)}
    assert (got["chat:r"].kind, got["chat:r"].summary) == ("roll", "Mira rolled 24")
    assert got["chat:t"].kind == "chat"


async def test_audience_is_kept_and_defaults_to_gm(
    db, pf2e_campaign, world_row, playing
):
    await store(
        db,
        pf2e_campaign,
        world_row,
        [
            sent("chat:p", audience="public"),
            sent("chat:g", audience="gm"),
            sent("chat:x", audience="everyone"),
            sent("chat:n", audience=None),
        ],
    )
    assert {e.source_id: e.audience for e in await rows(db)} == {
        "chat:p": "public",
        "chat:g": "gm",
        "chat:x": "gm",
        "chat:n": "gm",
    }


async def test_clock_with_a_buffered_at_and_an_offset(
    db, pf2e_campaign, world_row, playing
):
    happened = NOW - timedelta(minutes=7)
    # The module's clock ran 400 ms behind the server's.
    await store(
        db,
        pf2e_campaign,
        world_row,
        [sent("chat:old", at=ms(happened) - 400), sent("chat:live", at=None)],
        offset=400,
    )
    got = {e.source_id: e.at for e in await rows(db)}
    assert got["chat:old"] == happened
    assert got["chat:live"] == NOW
    # No offset yet: when it arrived.
    await store(db, pf2e_campaign, world_row, [sent("chat:noofs", at=ms(happened))])
    assert {e.source_id: e.at for e in await rows(db)}["chat:noofs"] == NOW


async def test_clock_against_t0_and_started_at(db, pf2e_campaign, world_row, playing):
    playing.recording_t0 = NOW - timedelta(minutes=70)
    await db.flush()
    # 65 minutes ago is inside the span only because the recording began earlier
    # than started_at (60 minutes ago).
    at = NOW - timedelta(minutes=65)
    await store(db, pf2e_campaign, world_row, [sent("chat:early", at=ms(at))], offset=0)
    (e,) = await rows(db)
    assert e.at == at
    assert foundry_play.timeline_offset(e.at, playing) == 300
    playing.recording_t0 = None
    assert foundry_play.timeline_offset(e.at, playing) == -300


async def test_nothing_is_logged_but_counts(
    db, pf2e_campaign, world_row, playing, caplog
):
    caplog.set_level(logging.DEBUG)
    await store(
        db,
        pf2e_campaign,
        world_row,
        [
            {
                "id": "chat:s",
                "kind_hint": "chat",
                "actor": "SECRET-NAME",
                "text": "SECRET-TEXT",
            }
        ],
    )
    assert "SECRET" not in caplog.text


# ── The nudge ────────────────────────────────────────────────────────────────


async def test_nudge_needs_a_paired_world(env, db, pf2e_campaign):
    await foundry_play.nudge(db, pf2e_campaign.id)
    assert env.redis.strings == {} and env.redis.published == []


async def test_nudge_leaves_the_key_and_wakes_the_holder(
    env, db, pf2e_campaign, world_row
):
    await foundry_play.nudge(db, pf2e_campaign.id)
    key = foundry_play.play_key(pf2e_campaign.id)
    assert key == f"qb:foundry:play:{pf2e_campaign.id}"
    assert env.redis.strings[key] == "1" and env.redis.published
    assert await foundry_play.take_nudge(env.redis, pf2e_campaign.id) is True
    assert await foundry_play.take_nudge(env.redis, pf2e_campaign.id) is False


async def test_nudge_never_raises(env, db, pf2e_campaign, world_row, monkeypatch):
    async def boom(*a, **k):
        raise RuntimeError("redis down")

    monkeypatch.setattr(env.redis, "set", boom)
    await foundry_play.nudge(db, pf2e_campaign.id)


# ── The socket ───────────────────────────────────────────────────────────────


def requests_named(ws, name):
    return [m for m in ws.sent if m["type"] == "request" and m["name"] == name]


def play_batch(*events, offset_ms=None):
    data = {"events": list(events)}
    if offset_ms is not None:
        data["offset_ms"] = offset_ms
    return {"type": "event", "name": "play", "data": data}


async def set_status(env, db, session, status):
    async with env.reading() as s:
        session.status = status
        await s.flush()


async def stored_ids(env):
    async with env.reading() as s:
        return sorted((await s.execute(select(FoundryEvent.source_id))).scalars().all())


async def wait_stored(env, expected):
    for _ in range(300):
        if await stored_ids(env) == expected:
            return
        await asyncio.sleep(0.01)
    assert await stored_ids(env) == expected


async def test_events_are_requested_on_becoming_holder_while_playing(
    env, db, pf2e_campaign, gm_user, playing
):
    task, ws, _ = await pair(env, pf2e_campaign, gm_user)
    await until(lambda: requests_named(ws, "events"))
    req = requests_named(ws, "events")[0]
    assert req["chat"][0] == {"key": "type", "path": "flags.pf2e.context.type"}
    assert ws.types().index("holder") < ws.types().index("request")
    await asyncio.sleep(0.2)
    assert len(requests_named(ws, "events")) == 1  # once, not on every tick
    assert requests_named(ws, "events_off") == []


async def test_nothing_is_requested_with_no_session_in_progress(
    env, db, pf2e_campaign, gm_user
):
    task, ws, _ = await pair(env, pf2e_campaign, gm_user)
    await until(lambda: "holder" in ws.types())
    await asyncio.sleep(0.2)
    assert requests_named(ws, "events") == [] and requests_named(ws, "events_off") == []


async def test_events_follow_the_session_starting_and_stopping(
    env, db, pf2e_campaign, gm_user
):
    s = make_session(pf2e_campaign, gm_user, status=SessionStatus.confirmed)
    db.add(s)
    await db.flush()
    task, ws, _ = await pair(env, pf2e_campaign, gm_user)
    await until(lambda: "holder" in ws.types())
    await asyncio.sleep(0.1)
    assert requests_named(ws, "events") == []

    await set_status(env, db, s, SessionStatus.in_progress)
    async with env.reading() as sdb:
        await foundry_play.nudge(sdb, pf2e_campaign.id)
    task.session.wake()
    await until(lambda: requests_named(ws, "events"))
    assert len(requests_named(ws, "events")) == 1

    await set_status(env, db, s, SessionStatus.completed)
    async with env.reading() as sdb:
        await foundry_play.nudge(sdb, pf2e_campaign.id)
    task.session.wake()
    await until(lambda: requests_named(ws, "events_off"))
    assert requests_named(ws, "events_off")[0] == {
        "type": "request",
        "name": "events_off",
    }
    await asyncio.sleep(0.2)
    assert len(requests_named(ws, "events_off")) == 1
    assert ws.closed is None


async def test_a_transition_nobody_nudged_is_found_on_the_next_tick(
    env, db, pf2e_campaign, gm_user, playing
):
    task, ws, _ = await pair(env, pf2e_campaign, gm_user)
    await until(lambda: requests_named(ws, "events"))
    await set_status(env, db, playing, SessionStatus.cancelled)
    await until(lambda: requests_named(ws, "events_off"))


async def test_standby_is_not_asked(env, db, pf2e_campaign, gm_user, other_gm, playing):
    _t1, ws1, _ = await pair(env, pf2e_campaign, gm_user)
    await until(lambda: requests_named(ws1, "events"))
    _t2, ws2, _ = await pair(env, pf2e_campaign, other_gm, u=fuser("fu2", "Other"))
    await until(lambda: "standby" in ws2.types())
    await asyncio.sleep(0.2)
    assert requests_named(ws2, "events") == []


async def test_the_ping_carries_the_servers_clock(env, db, pf2e_campaign, gm_user):
    task, ws, _ = await pair(env, pf2e_campaign, gm_user)
    await until(lambda: "ping" in ws.types())
    ping = next(m for m in ws.sent if m["type"] == "ping")
    assert ping["t"] == int(env.now().timestamp() * 1000)


async def test_a_play_batch_from_the_holder_is_stored(
    env, db, pf2e_campaign, gm_user, playing
):
    task, ws, _ = await pair(env, pf2e_campaign, gm_user)
    await until(lambda: requests_named(ws, "events"))
    ws.feed(play_batch(sent("chat:a"), sent("chat:b"), offset_ms=0))
    await wait_stored(env, ["chat:a", "chat:b"])
    ws.feed(play_batch(sent("chat:a"), sent("chat:c")))  # a resend
    await wait_stored(env, ["chat:a", "chat:b", "chat:c"])
    assert ws.closed is None


async def test_a_play_batch_from_a_non_holder_is_ignored(
    env, db, pf2e_campaign, gm_user, other_gm, playing
):
    _t1, ws1, _ = await pair(env, pf2e_campaign, gm_user)
    await until(lambda: requests_named(ws1, "events"))
    _t2, ws2, _ = await pair(env, pf2e_campaign, other_gm, u=fuser("fu2", "Other"))
    await until(lambda: "standby" in ws2.types())
    ws2.feed(play_batch(sent("chat:a")))
    await asyncio.sleep(0.2)
    assert await stored_ids(env) == []
    assert ws2.closed is None


async def test_a_play_batch_with_no_session_stores_nothing(
    env, db, pf2e_campaign, gm_user
):
    task, ws, _ = await pair(env, pf2e_campaign, gm_user)
    await until(lambda: "holder" in ws.types())
    ws.feed(play_batch(sent("chat:a")))
    await asyncio.sleep(0.2)
    assert await stored_ids(env) == []
    assert ws.closed is None


@pytest.mark.parametrize(
    "bad",
    [
        {"type": "event", "name": "play", "data": "nope"},
        {"type": "event", "name": "play", "data": {"events": "x"}},
        {"type": "event", "name": "play"},
        {
            "type": "event",
            "name": "play",
            "data": {"events": [sent(f"chat:{i}") for i in range(21)]},
        },
        {
            "type": "event",
            "name": "play",
            "data": {"events": [None, 5, "x", {"id": {}}]},
        },
    ],
)
async def test_a_bad_batch_keeps_the_socket_and_the_earlier_events(
    env, db, pf2e_campaign, gm_user, playing, bad
):
    task, ws, _ = await pair(env, pf2e_campaign, gm_user)
    await until(lambda: requests_named(ws, "events"))
    ws.feed(play_batch(sent("chat:keep")))
    await wait_stored(env, ["chat:keep"])
    ws.feed(bad)
    await asyncio.sleep(0.2)
    assert await stored_ids(env) == ["chat:keep"]
    assert ws.closed is None
    # And the link still works afterwards.
    ws.feed(play_batch(sent("chat:after")))
    await wait_stored(env, ["chat:after", "chat:keep"])


async def test_a_store_that_raises_does_not_drop_the_socket(
    env, db, pf2e_campaign, gm_user, playing, monkeypatch
):
    async def boom(*a, **k):
        raise RuntimeError("database says no")

    task, ws, _ = await pair(env, pf2e_campaign, gm_user)
    await until(lambda: requests_named(ws, "events"))
    monkeypatch.setattr(foundry_play, "store_events", boom)
    ws.feed(play_batch(sent("chat:a")))
    await asyncio.sleep(0.2)
    assert ws.closed is None and not task.done()


async def test_the_log_has_counts_only(
    env, db, pf2e_campaign, gm_user, playing, caplog
):
    caplog.set_level(logging.DEBUG)
    task, ws, _ = await pair(env, pf2e_campaign, gm_user)
    await until(lambda: requests_named(ws, "events"))
    ws.feed(
        play_batch(
            sent("chat:s", actor="SECRET-ACTOR", flavor="SECRET-FLAVOR"),
        )
    )
    await wait_stored(env, ["chat:s"])
    assert "SECRET" not in caplog.text
    assert "received=1 stored=1" in caplog.text


# ── Bookmark limits ──────────────────────────────────────────────────────────


def mark(i):
    return {
        "id": f"bookmark:{i}",
        "kind_hint": "bookmark",
        "text": f"m{i}",
        "user": "Ryan",
    }


def test_a_batch_keeps_at_most_ten_bookmarks_and_all_other_events():
    batch = [mark(i) for i in range(15)] + [sent(f"chat:{i}") for i in range(5)]
    events, _ = foundry_play.validate_batch({"events": batch}, KEYS)
    kinds = [e["kind_hint"] for e in events]
    assert kinds.count("bookmark") == foundry_play.MAX_BOOKMARKS_PER_BATCH == 10
    assert kinds.count("roll") == 5


async def test_a_session_takes_at_most_sixty_bookmarks(
    db, pf2e_campaign, world_row, playing
):
    # Seven people, ten each: the seventh meets the session-wide backstop.
    for k in range(7):
        await store(
            db,
            pf2e_campaign,
            world_row,
            [{**mark(k * 10 + i), "user": f"P{k}"} for i in range(10)],
        )
    marks = [e for e in await rows(db) if e.kind == "bookmark"]
    assert len(marks) == foundry_play.MAX_BOOKMARKS_PER_SESSION == 60
    # Other events still get in once bookmarks are full.
    r = await store(
        db, pf2e_campaign, world_row, [{**mark(99), "user": "P9"}, sent("chat:real")]
    )
    assert r.stored == 1
    assert "chat:real" in {e.source_id for e in await rows(db)}


async def test_a_resent_bookmark_does_not_use_up_the_session_cap(
    db, pf2e_campaign, world_row, playing
):
    await store(db, pf2e_campaign, world_row, [mark(1)])
    await store(db, pf2e_campaign, world_row, [mark(1)])
    assert len([e for e in await rows(db) if e.kind == "bookmark"]) == 1


# ── Per-person bookmark allowance ────────────────────────────────────────────


def by(user, i, gm=False):
    return {**mark(i), "user": user, "by_gm": gm}


async def test_one_person_stops_at_fifteen_while_another_can_still_bookmark(
    db, pf2e_campaign, world_row, playing
):
    for start in (0, 10, 20):
        await store(
            db,
            pf2e_campaign,
            world_row,
            [by("Brenna", i) for i in range(start, start + 10)],
        )
    got = [e for e in await rows(db) if e.kind == "bookmark"]
    assert len(got) == foundry_play.MAX_BOOKMARKS_PER_PERSON == 15
    r = await store(db, pf2e_campaign, world_row, [by("Skell", 100)])
    assert r.stored == 1


async def test_a_gm_is_not_stopped_at_fifteen_but_a_missing_flag_is_a_player(
    db, pf2e_campaign, world_row, playing
):
    for start in (0, 10, 20):
        await store(
            db,
            pf2e_campaign,
            world_row,
            [by("Ryan", i, gm=True) for i in range(start, start + 10)],
        )
    assert len([e for e in await rows(db) if e.user_name == "Ryan"]) == 30
    plain_ = [{**by("Ryan", 100 + i), "by_gm": "yes"} for i in range(3)]
    assert foundry_play.validate_event(plain_[0], KEYS)["by_gm"] is False
    assert foundry_play.validate_event(mark(1), KEYS)["by_gm"] is False


async def test_the_backstop_stops_everyone_at_sixty_gm_included(
    db, pf2e_campaign, world_row, playing
):
    n = 0
    for who in ("A", "B", "C", "D"):
        for start in (0, 10):
            await store(
                db, pf2e_campaign, world_row, [by(who, n + i) for i in range(10)]
            )
            n += 10
    assert len([e for e in await rows(db) if e.kind == "bookmark"]) == 60
    r = await store(
        db, pf2e_campaign, world_row, [by("E", 900), by("Ryan", 901, gm=True)]
    )
    assert r.stored == 0


# ── A creature the players can't see (D366, #1415) ───────────────────────────


def chat_raw(values, text="hello", **over):
    return {
        **raw(values, total=None, kind_hint="chat", text=text),
        "hidden_names": [],
        **over,
    }


def test_a_system_message_is_not_chat():
    system = chat_raw({"applied_damage": True}, "Mira takes 4 damage.")
    assert PF2E.is_system_message(system) is True
    assert foundry_play.read_event(PF2E, system) is None
    # A context card with no roll is the game's too.
    card = chat_raw({"context": True}, "Spell card")
    assert PF2E.is_system_message(card) is True
    assert foundry_play.read_event(PF2E, card) is None
    # A roll carrying the context is a roll; a person's line has neither marker.
    rolled = raw({"context": True, "type": "attack-roll"})
    assert PF2E.is_system_message(rolled) is False
    typed = chat_raw({}, "we should leave")
    assert PF2E.is_system_message(typed) is False
    assert foundry_play.read_event(PF2E, typed).kind == "chat"


def test_the_generic_adapter_has_no_markers():
    generic = adapter_for("generic")
    assert not hasattr(generic, "is_system_message")
    line = chat_raw({"applied_damage": True}, "Mira takes 4 damage.")
    assert foundry_play.read_event(generic, line).kind == "chat"


def test_hidden_names_are_checked_against_the_adapters_keys():
    e = foundry_play.validate_event(
        sent(hidden_names=["actor", "target", "target", "bogus", 7]), KEYS
    )
    assert e["hidden_names"] == ["actor", "target"]
    odd = foundry_play.validate_event(sent(hidden_names="actor"), KEYS)
    assert odd["hidden_names"] == []


async def test_a_system_message_is_dropped_on_store(
    db, pf2e_campaign, world_row, playing
):
    r = await store(
        db,
        pf2e_campaign,
        world_row,
        [
            sent(
                "chat:s",
                kind_hint="chat",
                rolls=[],
                text="Mira takes 4 damage.",
                values={"applied_damage": True},
            ),
            sent("chat:p", kind_hint="chat", rolls=[], text="hello", values={}),
        ],
    )
    assert r.stored == 1
    assert [x.source_id for x in await rows(db)] == ["chat:p"]


def named(id, hidden, target="the goblin", actor="Mira", **over):
    return sent(
        id,
        actor=actor,
        hidden_names=hidden,
        values={"type": "attack-roll", "outcome": "success", "target": target},
        **over,
    )


async def test_a_hidden_target_keeps_the_event_public_and_names_a_creature(
    db, pf2e_campaign, world_row, playing
):
    await store(db, pf2e_campaign, world_row, [named("chat:t", ["target"])])
    [row] = await rows(db)
    assert row.audience == "public"
    assert "the goblin" in row.summary
    assert "against a creature" in row.public_summary
    assert "goblin" not in row.public_summary
    assert row.public_actor_name == "Mira"
    assert row.public_data["target"] == "a creature"
    assert row.data["target"] == "the goblin"


@pytest.mark.parametrize("whispered", [False, True])
async def test_an_event_with_no_readable_public_form_is_the_gms_alone(
    db, pf2e_campaign, world_row, playing, monkeypatch, whispered
):
    """The safety net under the hidden names (#1775): when the version without
    them can't be made, nobody but a GM reads the one that has them."""
    real, seen = foundry_play.read_event, []

    def read(adapter, raw):
        seen.append(raw)
        return real(adapter, raw) if len(seen) == 1 else None

    monkeypatch.setattr(foundry_play, "read_event", read)
    extra = {"audience": "gm", "whisper_ids": ["FP"]} if whispered else {}
    await store(db, pf2e_campaign, world_row, [named("chat:t", ["target"], **extra)])
    [row] = await rows(db)
    assert len(seen) == 2
    assert row.audience == "gm"
    assert row.public_summary is None
    assert not row.party_member_ids


async def test_a_hidden_speaker_reads_a_creature_with_a_capital(
    db, pf2e_campaign, world_row, playing
):
    await store(
        db, pf2e_campaign, world_row, [named("chat:s", ["actor"], actor="Goblin")]
    )
    [row] = await rows(db)
    assert row.audience == "public"
    assert row.summary.startswith("Goblin's")
    assert row.public_summary.startswith("A creature's")
    assert "against the goblin" in row.public_summary
    assert row.public_actor_name == "A creature"


async def test_both_hidden(db, pf2e_campaign, world_row, playing):
    await store(
        db,
        pf2e_campaign,
        world_row,
        [named("chat:b", ["actor", "target"], actor="Goblin")],
    )
    [row] = await rows(db)
    assert row.public_summary.startswith("A creature's")
    assert "against a creature" in row.public_summary
    assert "oblin" not in row.public_summary


async def test_an_event_that_hides_nothing_has_no_public_form(
    db, pf2e_campaign, world_row, playing
):
    await store(db, pf2e_campaign, world_row, [named("chat:v", [])])
    [row] = await rows(db)
    assert row.public_summary is None and row.public_data is None


async def test_a_gm_only_event_gets_no_public_form(
    db, pf2e_campaign, world_row, playing
):
    await store(
        db, pf2e_campaign, world_row, [named("chat:g", ["target"], audience="gm")]
    )
    [row] = await rows(db)
    assert row.audience == "gm" and row.public_summary is None


async def test_a_hidden_token_turn_stays_gm_and_a_nameless_visible_one_is_public(
    db, pf2e_campaign, world_row, playing
):
    await store(
        db,
        pf2e_campaign,
        world_row,
        [
            {
                "id": "combat:c:r1t0",
                "kind_hint": "turn",
                "at": 1,
                "audience": "gm",
                "actor": "The mayor",
                "round": 1,
                "turn": 0,
            },
            {
                "id": "combat:c:r1t1",
                "kind_hint": "turn",
                "at": 2,
                "audience": "public",
                "actor": "Shade",
                "round": 1,
                "turn": 1,
                "hidden_names": ["actor"],
            },
        ],
    )
    gm_turn, public_turn = await rows(db)
    assert (gm_turn.audience, gm_turn.public_summary) == ("gm", None)
    assert public_turn.audience == "public"
    assert public_turn.summary == "Shade's turn (round 1)"
    assert public_turn.public_summary == "A creature's turn (round 1)"


# ── A hidden creature named in typed words (D366) ────────────────────────────


@pytest.mark.parametrize(
    "text, expected",
    [
        ("I attack the Goblin Boss!", "I attack a creature!"),
        ("goblin boss laughs. ", "A creature laughs. "),
        ("The Goblin Boss's blade gleams", "A creature's blade gleams"),
        ("Vex the Unseen, or just Vex", "A creature, or just a creature"),
        ("Breathe Vex out", "Breathe a creature out"),
        ("Goblins and Vexing words", "Goblins and Vexing words"),
        ("(Vex) waves", "(A creature) waves"),
    ],
)
def test_scrub_names(text, expected):
    names = ["Goblin Boss", "Vex", "Vex the Unseen"]
    assert foundry_play.scrub_names(text, names) == expected


def test_scrub_names_treats_names_as_plain_text():
    assert foundry_play.scrub_names("a.b and axb", ["a.b"]) == "A creature and axb"


def test_hidden_words_are_cleaned_and_capped():
    e = foundry_play.validate_event(
        sent(hidden_words=["Vex", "vex", "x", 7, "<b>Goblin Boss</b>"]), KEYS
    )
    assert e["hidden_words"] == ["Vex", "Goblin Boss"]
    many = foundry_play.validate_event(
        sent(hidden_words=[f"Name {i}" for i in range(60)]), KEYS
    )
    assert len(many["hidden_words"]) == foundry_play.MAX_HIDDEN_WORDS
    assert (
        foundry_play.validate_event(sent(hidden_words="Vex"), KEYS)["hidden_words"]
        == []
    )


async def test_a_hidden_name_in_typed_chat_is_a_creature_to_players(
    db, pf2e_campaign, world_row, playing
):
    await store(
        db,
        pf2e_campaign,
        world_row,
        [
            sent(
                "chat:w",
                kind_hint="chat",
                rolls=[],
                values={},
                actor="Ryan",
                text="Vex steps out of the shadows",
                hidden_words=["Vex"],
            )
        ],
    )
    [row] = await rows(db)
    assert row.audience == "public"
    assert "Vex" in row.summary and row.data["text"].startswith("Vex")
    assert "Vex" not in row.public_summary
    assert row.public_data["text"] == "A creature steps out of the shadows"
    assert row.public_actor_name == "Ryan"


async def test_a_hidden_name_in_a_rolls_flavor_is_a_creature_to_players(
    db, pf2e_campaign, world_row, playing
):
    # The generic reading shows a roll's flavor in its summary.
    await store(
        db,
        pf2e_campaign,
        world_row,
        [sent("chat:f", values={}, flavor="Strike against Vex", hidden_words=["Vex"])],
        adapter=adapter_for("generic"),
    )
    [row] = await rows(db)
    assert "Vex" in row.summary
    assert row.public_summary is not None
    assert "Vex" not in row.public_summary
    assert "against a creature" in row.public_summary


async def test_hidden_words_absent_from_the_text_need_no_public_form(
    db, pf2e_campaign, world_row, playing
):
    await store(
        db,
        pf2e_campaign,
        world_row,
        [
            sent(
                "chat:n",
                kind_hint="chat",
                rolls=[],
                values={},
                text="nothing to hide",
                hidden_words=["Vex"],
            )
        ],
    )
    [row] = await rows(db)
    assert row.public_summary is None
