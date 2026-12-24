"""``poll_votes``: a vote closes, and is nudged, from its own row (#1673)."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

import pytest

from app.models.session import SchedulingMode, Session, SessionStatus
from app.tasks import reminder_tasks


@pytest.fixture
async def votes(db, campaign, gm_user, same_task_session):
    """Opens a vote *opened* ago that closes *closes* from now."""
    campaign.guild_id = "g"
    campaign.notification_channel_id = "c"
    now = datetime.now(timezone.utc)

    async def vote(opened=timedelta(hours=1), closes=None, **fields):
        session = Session(
            campaign_id=campaign.id,
            title="Vote",
            scheduling_mode=SchedulingMode.vote,
            status=fields.pop("status", SessionStatus.proposed),
            created_by=gm_user.id,
            voting_opened_at=now - opened,
            vote_closes_at=now + closes if closes is not None else None,
            **fields,
        )
        db.add(session)
        await db.flush()
        return session.id

    return vote


@pytest.fixture
def acted(monkeypatch):
    """The ids the poll closed and nudged, with neither really done."""
    seen = {"closed": [], "nudged": []}

    async def close(session_id):
        seen["closed"].append(session_id)

    async def nudge(session_id):
        seen["nudged"].append(session_id)

    monkeypatch.setattr(reminder_tasks, "_auto_close_voting_async", close)
    monkeypatch.setattr(
        reminder_tasks, "_send_vote_nonresponders_reminder_async", nudge
    )
    return seen


async def test_it_closes_the_votes_whose_time_is_up(votes, acted):
    due = await votes(closes=-timedelta(minutes=1))
    # However late: the poll may have been away for days.
    late = await votes(closes=-timedelta(days=5))
    await votes(closes=timedelta(minutes=1))
    await votes()
    await votes(closes=-timedelta(minutes=1), status=SessionStatus.cancelled)

    await reminder_tasks._poll_votes_async()

    assert set(acted["closed"]) == {due, late}


async def test_it_nudges_once_three_days_after_the_vote_opened(votes, acted):
    ready = await votes(opened=timedelta(days=3, minutes=1))
    await votes(opened=timedelta(days=2, hours=23))
    await votes(opened=timedelta(days=4, minutes=1))
    await votes(
        opened=timedelta(days=3, minutes=1),
        vote_reminder_sent_at=datetime.now(timezone.utc),
    )

    await reminder_tasks._poll_votes_async()

    assert acted["nudged"] == [ready]


@pytest.mark.parametrize("missing", ["guild_id", "notification_channel_id"])
async def test_a_campaign_with_nowhere_to_nudge_is_left_out(
    db, campaign, votes, acted, missing
):
    await votes(opened=timedelta(days=3, minutes=1))
    setattr(campaign, missing, None)
    await db.flush()

    await reminder_tasks._poll_votes_async()

    assert acted["nudged"] == []


async def test_one_that_fails_does_not_stop_the_others(
    votes, acted, monkeypatch, caplog
):
    first = await votes(closes=-timedelta(minutes=2))
    second = await votes(closes=-timedelta(minutes=1))
    tried = []

    async def close(session_id):
        tried.append(session_id)
        if len(tried) == 1:
            raise RuntimeError("no")

    monkeypatch.setattr(reminder_tasks, "_auto_close_voting_async", close)
    with caplog.at_level(logging.ERROR):
        await reminder_tasks._poll_votes_async()

    assert set(tried) == {first, second}
    assert f"skipped session={tried[0]}" in caplog.text
