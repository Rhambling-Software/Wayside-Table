"""Foundry's combat becomes the session's turn order (#1553, D398).

The holder's module reports the active combat as a ``combat`` event; the
backend writes it into ``session_fights`` with ``source = foundry`` for the
session being played, and a report of no combat ends it.
"""

import asyncio

from sqlalchemy import select

from app.models.session import SessionStatus
from app.models.session_fight import SessionFight
from tests.foundry.conftest import make_world, until
from tests.foundry.test_clock_handouts import make_session, wait_for
from tests.foundry.test_members import pair


def combat_event(**data):
    body = {
        "combat_id": "cmb1",
        "round": 2,
        "turn": 1,
        "combatants": [
            {
                "id": "c1",
                "name": "Ossian Vale",
                "initiative": 18,
                "hidden": False,
                "defeated": False,
            },
            {
                "id": "c2",
                "name": "Ambusher",
                "initiative": 14,
                "hidden": True,
                "defeated": False,
            },
        ],
    }
    body.update(data)
    return {"type": "event", "name": "combat", "data": body}


async def fight_of(env, session):
    async with env.reading() as s:
        return (
            await s.execute(
                select(SessionFight)
                .where(SessionFight.session_id == session.id)
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()


async def _fight_is(env, session, check):
    f = await fight_of(env, session)
    return f is not None and check(f)


async def test_the_holders_combat_is_applied_then_ended(
    env, db, pf2e_campaign, gm_user
):
    await make_world(db, pf2e_campaign, gm_user)
    session = await make_session(db, pf2e_campaign, gm_user)
    await db.commit()
    _task, ws, _ = await pair(env, pf2e_campaign, gm_user)
    await until(lambda: "holder" in ws.types())

    ws.feed(combat_event())

    async def applied():
        return await _fight_is(env, session, lambda f: f.round == 2)

    assert await wait_for(applied)
    fight = await fight_of(env, session)
    assert fight.source == "foundry" and fight.foundry_combat_id == "cmb1"
    assert fight.current == "c2"
    assert [e["name"] for e in fight.entries] == ["Ossian Vale", "Ambusher"]
    assert fight.entries[1]["hidden"] is True

    ws.feed(combat_event(round=3, turn=0))
    assert await wait_for(lambda: _fight_is(env, session, lambda f: f.round == 3))

    ws.feed(
        {
            "type": "event",
            "name": "combat",
            "data": {"combat_id": None, "round": 1, "turn": None, "combatants": []},
        }
    )

    async def gone():
        return await fight_of(env, session) is None

    assert await wait_for(gone)
    assert ws.closed is None


async def test_a_combat_from_a_non_holder_or_a_bad_frame_changes_nothing(
    env, db, pf2e_campaign, gm_user, other_gm
):
    await make_world(db, pf2e_campaign, gm_user)
    session = await make_session(db, pf2e_campaign, gm_user)
    await db.commit()
    _t1, ws1, _ = await pair(env, pf2e_campaign, gm_user)
    await until(lambda: "holder" in ws1.types())
    _t2, ws2, _ = await pair(
        env, pf2e_campaign, other_gm, u={"id": "fu2", "name": "Other", "role": 4}
    )
    await until(lambda: "standby" in ws2.types())
    ws2.feed(combat_event())
    ws1.feed({"type": "event", "name": "combat", "data": {"combat_id": 7}})
    ws1.feed({"type": "event", "name": "combat"})
    await asyncio.sleep(0.2)
    assert await fight_of(env, session) is None
    assert ws1.closed is None and ws2.closed is None


async def test_a_combat_with_no_session_being_played_is_not_stored(
    env, db, pf2e_campaign, gm_user
):
    await make_world(db, pf2e_campaign, gm_user)
    session = await make_session(
        db, pf2e_campaign, gm_user, status=SessionStatus.confirmed
    )
    await db.commit()
    _task, ws, _ = await pair(env, pf2e_campaign, gm_user)
    await until(lambda: "holder" in ws.types())
    ws.feed(combat_event())
    await asyncio.sleep(0.2)
    assert await fight_of(env, session) is None
    assert ws.closed is None
