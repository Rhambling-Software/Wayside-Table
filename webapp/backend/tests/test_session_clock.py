"""Votes that close by themselves, and sessions the clock starts and completes
(#1636, D405)."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select

from app.models.notification import Notification
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.timeslot import TimeSlot
from app.models.vote import Availability, Vote
from app.services import session_clock, session_service
from app.tasks.reminder_tasks import (
    _auto_close_voting_async,
    _auto_complete_sessions_async,
    _send_vote_nonresponders_reminder_async,
)

STATUS = "app.services.bot_pubsub.get_cached_recording_status"


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def _session(db, campaign, gm, status, **fields) -> Session:
    session = Session(
        campaign_id=campaign.id,
        title="Session",
        scheduling_mode=SchedulingMode.direct,
        status=status,
        created_by=gm.id,
        **fields,
    )
    db.add(session)
    await db.flush()
    return session


async def _slots(db, session) -> list[TimeSlot]:
    return list(
        await db.scalars(
            select(TimeSlot)
            .where(TimeSlot.session_id == session.id)
            .order_by(TimeSlot.proposed_time)
        )
    )


async def _undecided(db) -> list[Notification]:
    return list(
        await db.scalars(
            select(Notification).where(Notification.kind == "vote_undecided")
        )
    )


@pytest.fixture
async def closing(db, vote_session):
    """A vote whose time to close has come."""
    vote_session.vote_closes_at = _now() - timedelta(minutes=1)
    await db.flush()
    return vote_session


async def _close(session) -> None:
    await _auto_close_voting_async(session.id)


# ── A vote closing by itself ──────────────────────────────────────────────────


@pytest.mark.parametrize("answer", [None, Availability.no])
async def test_a_vote_with_nobody_free_stays_open_and_tells_the_gm(
    db, campaign_with_player, gm_user, closing, same_task_session, answer
):
    if answer is not None:
        for slot in await _slots(db, closing):
            db.add(Vote(time_slot_id=slot.id, user_id=gm_user.id, availability=answer))
        await db.flush()

    await _close(closing)
    await _close(closing)  # two polls found it

    assert closing.status == SessionStatus.proposed
    assert closing.confirmed_time is None
    told = await _undecided(db)
    assert [n.user_id for n in told] == [gm_user.id]


async def test_an_archived_campaigns_vote_stays_open_quietly(
    db, campaign, closing, same_task_session
):
    campaign.is_archived = True
    await db.flush()

    await _close(closing)

    assert closing.status == SessionStatus.proposed
    assert await _undecided(db) == []


async def test_a_tie_goes_to_the_earliest_time(db, gm_user, closing, same_task_session):
    earliest, later = await _slots(db, closing)
    # Written later-first, so the order rows come back in can't decide it.
    for slot in (later, earliest):
        db.add(
            Vote(
                time_slot_id=slot.id,
                user_id=gm_user.id,
                availability=Availability.yes,
            )
        )
        await db.flush()

    await _close(closing)

    assert closing.status == SessionStatus.confirmed
    assert closing.confirmed_time == earliest.proposed_time


@pytest.mark.parametrize(
    "first, second, winner",
    [
        ([], ["yes"], 1),
        (["maybe"], ["yes"], 1),
        (["yes"], ["yes", "maybe"], 1),
        (["yes"], ["maybe", "maybe"], 0),  # a yes is worth two maybes: a tie
        (["no", "no"], ["maybe"], 1),
    ],
)
async def test_the_time_most_people_can_make_is_confirmed(
    db,
    campaign_with_player,
    gm_user,
    player_user,
    closing,
    same_task_session,
    first,
    second,
    winner,
):
    """#1642: a vote closing by itself is scored, not handed to the first time."""
    slots = await _slots(db, closing)
    for slot, answers in zip(slots, (first, second)):
        for user, answer in zip((gm_user, player_user), answers):
            db.add(
                Vote(
                    time_slot_id=slot.id,
                    user_id=user.id,
                    availability=Availability(answer),
                )
            )
    await db.flush()
    expected = slots[winner].proposed_time

    await _close(closing)

    assert closing.status == SessionStatus.confirmed
    assert closing.confirmed_time == expected


async def test_a_time_already_past_is_not_confirmed(
    db, gm_user, closing, same_task_session
):
    past, _ = await _slots(db, closing)
    past.proposed_time = _now() - timedelta(days=1)
    db.add(
        Vote(time_slot_id=past.id, user_id=gm_user.id, availability=Availability.yes)
    )
    await db.flush()

    await _close(closing)

    assert closing.status == SessionStatus.proposed


async def test_a_restarted_vote_is_left_to_its_own_time(
    db, campaign, gm_user, closing, same_task_session
):
    """The poll read the first vote's time just before the GM started again."""
    campaign.vote_auto_close_hours = 48
    times = [_now() + timedelta(days=9), _now() + timedelta(days=10)]
    await session_service.reopen_session_for_voting(db, closing, times)
    slot = (await _slots(db, closing))[0]
    db.add(
        Vote(time_slot_id=slot.id, user_id=gm_user.id, availability=Availability.yes)
    )
    await db.flush()

    await _close(closing)

    assert closing.status == SessionStatus.proposed


async def test_a_restarted_vote_gets_its_three_days_before_the_nudge(
    db, campaign_with_player, vote_session, same_task_session
):
    campaign_with_player.guild_id = "g"
    campaign_with_player.notification_channel_id = "c"
    vote_session.created_at = _now() - timedelta(days=3, minutes=1)
    await db.flush()
    await session_service.reopen_session_for_voting(
        db, vote_session, [_now() + timedelta(days=9), _now() + timedelta(days=10)]
    )

    with patch("app.tasks.reminder_tasks.publish_bot_event"):
        sent = await _send_vote_nonresponders_reminder_async(vote_session.id)

    assert sent is False


async def test_closes_at_is_kept_from_when_the_vote_opened(db, campaign, vote_session):
    campaign.vote_auto_close_hours = 48
    times = [_now() + timedelta(days=9), _now() + timedelta(days=10)]
    await session_service.reopen_session_for_voting(db, vote_session, times)
    due = vote_session.voting_opened_at + timedelta(hours=48)
    assert session_clock.vote_closes_at(vote_session) == due

    # The setting is for the next vote: this one's time has been announced.
    campaign.vote_auto_close_hours = 2
    assert session_clock.vote_closes_at(vote_session) == due

    # Past its time and still open: nobody was free, so it closes at no time.
    vote_session.vote_closes_at = _now() - timedelta(seconds=1)
    assert session_clock.vote_closes_at(vote_session) is None
    vote_session.vote_closes_at = None
    assert session_clock.vote_closes_at(vote_session) is None


# ── Sessions the clock completes ──────────────────────────────────────────────


@pytest.fixture
def quiet():
    """No server is recording, and nothing is posted."""
    with patch(STATUS, new=AsyncMock(return_value=None)) as status, patch(
        "app.tasks.reminder_tasks.send_session_completed"
    ) as post:
        yield SimpleNamespace(status=status, post=post)


async def test_a_session_moved_to_a_later_day_has_not_been_played(
    db, gm_client, campaign, gm_user, same_task_session, quiet
):
    session = await _session(
        db,
        campaign,
        gm_user,
        SessionStatus.in_progress,
        confirmed_time=_now() - timedelta(hours=9),
        started_at=_now() - timedelta(hours=9),
    )
    later = _now() + timedelta(days=7)

    with patch("app.services.foundry_play.nudge", new=AsyncMock()) as nudge:
        r = await gm_client.patch(
            f"/api/sessions/{session.id}", json={"reschedule_time": later.isoformat()}
        )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "confirmed"
    nudge.assert_awaited()

    await _auto_complete_sessions_async()

    await db.refresh(session)
    assert session.status == SessionStatus.confirmed
    assert session.started_at is None


async def test_a_session_moved_back_from_completed_stays_there(
    db, gm_client, campaign, gm_user, same_task_session, quiet
):
    campaign.guild_id = "g"
    session = await _session(
        db,
        campaign,
        gm_user,
        SessionStatus.completed,
        confirmed_time=_now() - timedelta(hours=9),
        started_at=_now() - timedelta(hours=9),
    )
    r = await gm_client.post(f"/api/sessions/{session.id}/uncomplete")
    assert r.status_code == 200, r.text

    await _auto_complete_sessions_async()
    await _auto_complete_sessions_async()

    await db.refresh(session)
    assert session.status == SessionStatus.confirmed
    quiet.post.delay.assert_not_called()


async def test_a_session_completed_early_by_mistake_carries_on(
    db, gm_client, campaign, gm_user, same_task_session, quiet
):
    """Its time isn't up, so the clock still has it."""
    session = await _session(
        db,
        campaign,
        gm_user,
        SessionStatus.completed,
        confirmed_time=_now() - timedelta(hours=1),
    )
    await gm_client.post(f"/api/sessions/{session.id}/uncomplete")

    await _auto_complete_sessions_async()

    await db.refresh(session)
    assert session.status == SessionStatus.in_progress


async def test_recording_a_session_moved_back_starts_its_clock_afresh(
    db, campaign, gm_user, same_task_session, quiet
):
    session = await _session(
        db,
        campaign,
        gm_user,
        SessionStatus.confirmed,
        confirmed_time=_now() - timedelta(hours=20),
        started_at=_now() - timedelta(hours=20),
        auto_complete_skipped_at=_now(),
    )
    await session_service.start_by_recording(db, session.id)
    await _auto_complete_sessions_async()

    await db.refresh(session)
    assert session.status == SessionStatus.in_progress
    assert session.started_at > _now() - timedelta(minutes=5)
    assert session.auto_complete_skipped_at is None


async def test_one_session_that_fails_does_not_hold_up_the_rest(
    db, campaign, gm_user, same_task_session, quiet
):
    from app.services import shelf_service

    first, second = [
        await _session(
            db,
            campaign,
            gm_user,
            SessionStatus.in_progress,
            confirmed_time=_now() - timedelta(hours=hours),
            started_at=_now() - timedelta(hours=hours),
        )
        for hours in (12, 10)
    ]
    first_id = first.id
    harvest = shelf_service.harvest_notes_on_complete

    async def fails_for_the_first(db, session):
        if session.id == first_id:
            raise RuntimeError("no")
        return await harvest(db, session)

    with patch.object(shelf_service, "harvest_notes_on_complete", fails_for_the_first):
        await _auto_complete_sessions_async()

    await db.refresh(first)
    await db.refresh(second)
    assert first.status == SessionStatus.in_progress
    assert second.status == SessionStatus.completed


@pytest.mark.parametrize("case", ["this", "another", "test", "redis_down"])
async def test_only_its_own_discord_recording_holds_a_session_open(
    db, campaign, gm_user, same_task_session, quiet, case
):
    campaign.guild_id = "g"
    session = await _session(
        db,
        campaign,
        gm_user,
        SessionStatus.in_progress,
        confirmed_time=_now() - timedelta(hours=9),
        started_at=_now() - timedelta(hours=9),
    )
    if case == "redis_down":
        quiet.status.side_effect = ConnectionError("down")
    else:
        quiet.status.return_value = {
            "this": {"active": True, "session_id": str(session.id)},
            "another": {"active": True, "session_id": "another"},
            "test": {"active": True, "test_id": str(session.id)},
        }[case]

    await _auto_complete_sessions_async()

    await db.refresh(session)
    assert session.status == (
        SessionStatus.in_progress if case == "this" else SessionStatus.completed
    )
