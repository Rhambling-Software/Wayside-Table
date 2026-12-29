"""Recordings have a worker of their own, and wait for as long as it takes (#1150)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from celery import Celery
from celery.exceptions import Retry

from app.models.session import (
    AudioProcessingStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.services import provider_slots, recording_runs
from app.tasks.celery_app import LONG_TASKS, RECORDINGS, celery_app

LONG_AGO = datetime.now(timezone.utc) - timedelta(hours=3)


# ── The two queues ────────────────────────────────────────────────────────────


def _queue_of(task: str) -> str:
    return celery_app.amqp.router.route({}, task)["queue"].name


def test_the_long_tasks_go_to_the_recordings_worker():
    celery_app.loader.import_default_modules()
    assert set(LONG_TASKS) <= set(celery_app.tasks), "a name nothing answers to"
    assert {_queue_of(task) for task in LONG_TASKS} == {RECORDINGS}
    # Somebody waits for these, or they are short.
    for task in (
        "poll_session_reminders",
        "process_recording_test",
        "send_recap_email",
    ):
        assert _queue_of(f"app.tasks.reminder_tasks.{task}") == "celery"


def test_each_message_goes_to_one_queue_and_a_plain_worker_takes_both():
    app = Celery("t", broker="memory://", backend="cache+memory://")
    for key in ("task_default_queue", "task_queues", "task_routes"):
        app.conf[key] = celery_app.conf[key]
    assert set(app.amqp.queues.consume_from) == {"celery", RECORDINGS}

    with app.connection_for_write() as connection:
        channel = connection.default_channel
        for queue in app.amqp.queues.values():
            queue(channel).declare()
            queue(channel).purge()  # the other tests' messages
        app.send_task(LONG_TASKS[0], connection=connection)
        app.send_task("app.tasks.reminder_tasks.poll_votes", connection=connection)
        held = {
            name: [
                message.headers["task"]
                for message in iter(lambda: queue(channel).get(no_ack=True), None)
            ]
            for name, queue in app.amqp.queues.items()
        }
    assert held == {
        "celery": ["app.tasks.reminder_tasks.poll_votes"],
        RECORDINGS: [LONG_TASKS[0]],
    }


# ── Waiting ───────────────────────────────────────────────────────────────────


async def _recording(db, campaign, user, **values) -> Session:
    session = Session(
        campaign_id=campaign.id,
        title="Long night",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=user.id,
        audio_processing_status=AudioProcessingStatus.processing,
        audio_processing_started_at=values.pop("started", LONG_AGO),
    )
    session.audio_processing_progress_at = LONG_AGO
    for name, value in values.items():
        setattr(session, name, value)
    db.add(session)
    await db.commit()
    return session


async def test_a_worker_shows_life_for_the_recordings_behind_its_own(
    db, same_task_session, campaign, gm_user
):
    mine = await _recording(db, campaign, gm_user)
    behind = await _recording(db, campaign, gm_user)
    # Picked up once, and its worker was lost.
    lost = await _recording(db, campaign, gm_user, audio_processing_waiting=False)
    assert mine.audio_processing_waiting is True, "it starts in the queue"

    await recording_runs._beat(str(mine.id))
    for session in (mine, behind, lost):
        await db.refresh(session)
    assert [recording_runs.is_stuck(s) for s in (mine, behind, lost)] == [
        False,
        False,
        True,
    ]
    assert (mine.audio_processing_waiting, behind.audio_processing_waiting) == (
        False,
        True,
    )

    assert await recording_runs._back_in_line(str(mine.id)) is True
    await db.refresh(mine)
    assert mine.audio_processing_waiting is True

    # One that should have given up long ago has lost its message.
    behind.audio_processing_started_at -= provider_slots.ASR_QUEUE_MAX_WAIT
    behind.audio_processing_progress_at = LONG_AGO
    await db.commit()
    await recording_runs._beat(str(mine.id))
    await db.refresh(behind)
    assert recording_runs.is_stuck(behind)

    mine.audio_processing_status = AudioProcessingStatus.failed
    assert mine.audio_processing_waiting is False


async def test_it_waits_a_day_and_no_longer(db, same_task_session, campaign, gm_user):
    limit = provider_slots.ASR_QUEUE_MAX_WAIT
    now = datetime.now(timezone.utc)
    for waited, goes_on in (
        (limit - timedelta(minutes=5), True),
        (limit + timedelta(minutes=5), False),
    ):
        session = await _recording(db, campaign, gm_user, started=now - waited)
        assert await recording_runs._back_in_line(str(session.id)) is goes_on
    assert await recording_runs._back_in_line(str(uuid.uuid4())) is True


@pytest.mark.parametrize(
    "asked, low, high",
    [
        (
            None,
            provider_slots.ASR_RETRY_MIN_SECONDS,
            provider_slots.ASR_RETRY_MAX_SECONDS,
        ),
        (7, 7, 7),
        (86400, *[provider_slots.ASR_RETRY_AFTER_MAX_SECONDS] * 2),
    ],
)
def test_the_same_message_goes_back_in_the_queue(monkeypatch, asked, low, high):
    """With the tries it had left, which waiting doesn't use up."""
    sent: list[dict] = []
    task = SimpleNamespace(
        request=SimpleNamespace(args=["s"], kwargs={"run": "r"}, id="t", retries=1),
        apply_async=lambda **kwargs: sent.append(kwargs),
    )

    async def line(_session_id):
        return True

    monkeypatch.setattr(recording_runs, "_back_in_line", line)
    with pytest.raises(Retry):
        recording_runs.wait_turn(task, "s", "full", asked)
    (message,) = sent
    assert low <= message.pop("countdown") <= high
    assert message == {
        "args": ["s"],
        "kwargs": {"run": "r"},
        "task_id": "t",
        "retries": 1,
    }

    def broken(**_kwargs):
        raise OSError("no broker")

    task.apply_async = broken
    assert recording_runs.wait_turn(task, "s", "full", asked) is False

    async def too_long(_session_id):
        return False

    monkeypatch.setattr(recording_runs, "_back_in_line", too_long)
    assert recording_runs.wait_turn(task, "s", "full", asked) is False
    assert len(sent) == 1


def test_the_two_services_share_the_work_between_them():
    import re
    from pathlib import Path

    text = (Path(__file__).resolve().parents[3] / "docker-compose.yml").read_text()
    commands = re.findall(r"command: celery \S+ \S+ worker .*-Q (\S+)", text)
    assert sorted(commands) == ["celery", RECORDINGS]
