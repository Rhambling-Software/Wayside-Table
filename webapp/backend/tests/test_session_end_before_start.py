"""A session never ends before it starts (#1159).

The migration's repair, the pencilled move, the readers that ignore a bad end,
and the write that refuses one. Fixture fiction: The Amberwake Accord.
"""

import re
import uuid
from datetime import datetime, time, timedelta, timezone
from importlib import util
from pathlib import Path
from unittest.mock import patch

from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_series import SeriesCadence, SessionSeries
from app.models.timeslot import TimeSlot
from app.models.user import User
from app.services import calendar_service

from .test_scheduling_lane4 import accord, quiet_notices  # noqa: F401

MIGRATION = (
    Path(__file__).resolve().parent.parent
    / "alembic"
    / "versions"
    / "e1159a1b2c3d_repair_end_before_start.py"
)
REFUSAL = {"detail": "A session has to end after it starts."}


def _soon(days: int = 10) -> datetime:
    return (datetime.now(timezone.utc) + timedelta(days=days)).replace(microsecond=0)


def _mk(campaign, gm, **kw) -> Session:
    return Session(
        campaign_id=campaign.id,
        title="The Salt Road",
        created_by=gm.id,
        scheduling_mode=kw.pop("scheduling_mode", SchedulingMode.direct),
        status=kw.pop("status", SessionStatus.confirmed),
        **kw,
    )


# ── The migration's repair ────────────────────────────────────────────────────


async def test_the_repair_gives_a_series_session_its_series_length_and_clears_the_rest(
    db: AsyncSession,
    accord: Campaign,  # noqa: F811
    gm_user: User,
):
    spec = util.spec_from_file_location("e1159a1b2c3d", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)

    start = _soon()
    series = SessionSeries(
        campaign_id=accord.id,
        cadence=SeriesCadence.weekly,
        weekday=0,
        time_of_day=time(19, 0),
        start_date=start.date(),
        default_duration_minutes=150,
    )
    db.add(series)
    await db.flush()

    in_series = _mk(
        accord, gm_user, confirmed_time=start, end_time=start - timedelta(days=20)
    )
    in_series.series_id = series.id
    in_series.series_occurrence_date = start.date()
    loose = _mk(
        accord, gm_user, confirmed_time=start, end_time=start - timedelta(days=20)
    )
    equal = _mk(accord, gm_user, confirmed_time=start, end_time=start)
    fine = _mk(
        accord, gm_user, confirmed_time=start, end_time=start + timedelta(hours=3)
    )
    no_end = _mk(accord, gm_user, confirmed_time=start)
    db.add_all([in_series, loose, equal, fine, no_end])
    await db.flush()

    await db.execute(text(module.REPAIR_FROM_SERIES))
    await db.execute(text(module.REPAIR_THE_REST))
    for row in (in_series, loose, equal, fine, no_end):
        await db.refresh(row)

    assert in_series.end_time == start + timedelta(minutes=150)
    assert loose.end_time is None
    assert equal.end_time is None
    assert fine.end_time == start + timedelta(hours=3)
    assert no_end.end_time is None
    module.downgrade()  # a deliberate no-op: must not raise


# ── The pencilled path ────────────────────────────────────────────────────────


async def test_a_pencilled_session_carries_its_end_when_its_time_changes(
    gm_client: AsyncClient,
    db: AsyncSession,
    accord: Campaign,  # noqa: F811
    gm_user: User,
    quiet_notices,  # noqa: F811
):
    start = _soon()
    s = _mk(
        accord,
        gm_user,
        scheduling_mode=SchedulingMode.tentative,
        status=SessionStatus.proposed,
        end_time=start + timedelta(hours=4),
    )
    db.add(s)
    await db.flush()
    db.add(TimeSlot(session_id=s.id, proposed_time=start))
    await db.flush()

    later = start + timedelta(days=3)
    r = await gm_client.patch(
        f"/api/sessions/{s.id}", json={"proposed_times": [later.isoformat()]}
    )

    assert r.status_code == 200, r.text
    assert datetime.fromisoformat(r.json()["end_time"]) == later + timedelta(hours=4)


# ── Readers ignore an end that is not after the start ─────────────────────────


def test_the_calendar_falls_back_to_the_default_length_for_a_bad_end():
    start = _soon()
    s = Session(
        id=uuid.uuid4(),
        number=1,
        confirmed_time=start,
        end_time=start - timedelta(days=20),
        updated_at=start,
        status=SessionStatus.confirmed,
    )
    ics = calendar_service._build_vevent(s, "The Amberwake Accord")
    dtend = re.search(r"DTEND:(\S+)", ics).group(1)
    expected = (start + calendar_service._DEFAULT_DURATION).strftime("%Y%m%dT%H%M%SZ")
    assert dtend == expected


async def test_the_poller_only_completes_on_an_end_after_the_start(
    db: AsyncSession,
    accord: Campaign,  # noqa: F811
    gm_user: User,
    same_task_session,
):
    from app.tasks.reminder_tasks import _auto_complete_sessions_async

    now = datetime.now(timezone.utc)
    bad = _mk(
        accord,
        gm_user,
        status=SessionStatus.in_progress,
        confirmed_time=now - timedelta(hours=1),
        end_time=now - timedelta(days=20),
    )
    good = _mk(
        accord,
        gm_user,
        status=SessionStatus.in_progress,
        confirmed_time=now - timedelta(hours=3),
        end_time=now - timedelta(minutes=5),
    )
    db.add_all([bad, good])
    await db.flush()

    with patch("app.tasks.reminder_tasks.send_session_completed"):
        await _auto_complete_sessions_async()

    assert good.status == SessionStatus.completed
    assert bad.status == SessionStatus.in_progress


# ── Refused on write ──────────────────────────────────────────────────────────


async def test_creating_a_session_that_ends_before_it_starts_is_refused(
    gm_client: AsyncClient,
    accord: Campaign,  # noqa: F811
    quiet_notices,  # noqa: F811
):
    start = _soon()
    r = await gm_client.post(
        f"/api/campaigns/{accord.id}/sessions",
        json={
            "scheduling_mode": "direct",
            "proposed_times": [start.isoformat()],
            "end_time": (start - timedelta(hours=1)).isoformat(),
        },
    )
    assert r.status_code == 422, r.text
    assert r.json() == REFUSAL


async def test_updating_only_the_end_checks_it_against_the_stored_start(
    gm_client: AsyncClient,
    db: AsyncSession,
    accord: Campaign,  # noqa: F811
    gm_user: User,
):
    start = _soon()
    s = _mk(accord, gm_user, confirmed_time=start, end_time=start + timedelta(hours=4))
    db.add(s)
    await db.flush()

    bad = await gm_client.patch(
        f"/api/sessions/{s.id}", json={"end_time": start.isoformat()}
    )
    assert bad.status_code == 422, bad.text
    assert bad.json() == REFUSAL

    ok = await gm_client.patch(
        f"/api/sessions/{s.id}",
        json={"end_time": (start + timedelta(hours=2)).isoformat()},
    )
    assert ok.status_code == 200, ok.text


async def test_moving_a_session_with_an_end_before_the_new_start_is_refused(
    gm_client: AsyncClient,
    db: AsyncSession,
    accord: Campaign,  # noqa: F811
    gm_user: User,
    quiet_notices,  # noqa: F811
):
    start = _soon()
    s = _mk(accord, gm_user, confirmed_time=start, end_time=start + timedelta(hours=4))
    db.add(s)
    await db.flush()
    later = start + timedelta(days=5)

    r = await gm_client.patch(
        f"/api/sessions/{s.id}",
        json={
            "reschedule_time": later.isoformat(),
            "end_time": (start + timedelta(hours=4)).isoformat(),
        },
    )
    assert r.status_code == 422, r.text
    await db.refresh(s)
    assert s.confirmed_time == start
