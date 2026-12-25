"""What Discord and the calendars are told about a session is queued after the
session is saved, and its times always come in one order (#1629)."""

import random
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest
from sqlalchemy import select

from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.timeslot import TimeSlot
from app.schemas.session import SessionCreate
from app.services import session_service

TASKS = "app.tasks.announcement_tasks"
SOON = datetime.now(timezone.utc) + timedelta(days=5)


@pytest.fixture
def order(db, campaign, monkeypatch):
    """ "saved" for each commit and the task's name for each thing queued."""
    campaign.guild_id = "111111111111111111"
    said: list[str] = []
    real = db.commit

    async def commit():
        said.append("saved")
        await real()

    monkeypatch.setattr(db, "commit", commit)
    for name in ("proposed", "confirmed", "cancelled", "completed"):
        task = MagicMock()
        task.delay = lambda *a, _n=name, **k: said.append(_n)
        monkeypatch.setattr(f"{TASKS}.send_session_{name}", task)
    withdraw = MagicMock()
    withdraw.delay = lambda *a, **k: said.append("withdrawn")
    monkeypatch.setattr(f"{TASKS}.withdraw_calendar_invites", withdraw)
    return said


def new(mode, *times) -> SessionCreate:
    return SessionCreate(title="Weir", scheduling_mode=mode, proposed_times=list(times))


async def add(db, campaign, user, status, **kw) -> Session:
    session = Session(
        campaign_id=campaign.id,
        title="Weir",
        scheduling_mode=kw.pop("mode", SchedulingMode.direct),
        status=status,
        created_by=user.id,
        **kw,
    )
    db.add(session)
    await db.flush()
    return session


def after(order: list[str], name: str) -> bool:
    """Queued, with a save before it and none left to come that it waited on."""
    return order.count(name) == 1 and "saved" in order[: order.index(name)]


@pytest.mark.parametrize(
    ("mode", "times", "name"),
    [
        (SchedulingMode.vote, 2, "proposed"),
        (SchedulingMode.direct, 1, "confirmed"),
    ],
)
async def test_a_new_session_is_saved_first(
    db, campaign, gm_user, order, mode, times, name
):
    data = new(mode, *(SOON + timedelta(days=n) for n in range(times)))
    await session_service.create_session(db, campaign.id, gm_user, data)
    assert after(order, name), order


async def test_canceling_playing_and_confirming_are_saved_first(
    db, campaign, gm_user, order
):
    on = await add(db, campaign, gm_user, SessionStatus.confirmed, confirmed_time=SOON)
    await session_service.cancel_session(db, on, by=gm_user)
    assert after(order, "cancelled"), order

    order.clear()
    await session_service.uncancel_session(db, on, actor_id=gm_user.id)
    assert after(order, "confirmed"), order

    order.clear()
    await session_service.reopen_session_for_voting(
        db, on, [SOON, SOON + timedelta(days=1)]
    )
    assert after(order, "proposed") and after(order, "withdrawn"), order

    order.clear()
    slot_id = await db.scalar(select(TimeSlot.id).where(TimeSlot.session_id == on.id))
    await session_service.confirm_session(db, on, slot_id)
    assert after(order, "confirmed"), order

    order.clear()
    await session_service.complete_session(db, on)
    assert after(order, "completed"), order


async def test_nothing_is_announced_when_the_save_fails(
    db, campaign, gm_user, order, monkeypatch
):
    async def refuse():
        raise RuntimeError("no")

    monkeypatch.setattr(db, "commit", refuse)
    with pytest.raises(RuntimeError):
        await session_service.create_session(
            db, campaign.id, gm_user, new(SchedulingMode.direct, SOON)
        )
    assert order == []


async def test_times_made_together_are_always_in_the_order_they_happen(
    db, campaign, gm_user, bot_client
):
    session = await add(
        db, campaign, gm_user, SessionStatus.proposed, mode=SchedulingMode.vote
    )
    times = [SOON + timedelta(days=n) for n in range(5)]
    shuffled = random.Random(4).sample(times, 5)
    assert shuffled != times
    for t in shuffled:
        db.add(TimeSlot(session_id=session.id, proposed_time=t))
        await db.flush()  # one transaction, so one created_at for all
    r = await bot_client.get(f"/api/bot/sessions/{session.id}/timeslots")
    got = [datetime.fromisoformat(s["proposed_time"]) for s in r.json()["slots"]]
    assert got == times
