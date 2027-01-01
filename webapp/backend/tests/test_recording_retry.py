"""A recording that failed: shown as failed, and Try again runs what is left.

#1605 (a failure that never reached the session), #1606 (Try again on a room
recording) and #1607 (a failed summary threw the transcript away).
"""

import asyncio
import os
import uuid
import wave
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import settings
from app.models.audit_log import AuditLog
from app.models.campaign import Campaign
from app.models.session import (
    AudioProcessingStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.session_transcript_version import (
    SOURCE_GM_EDIT,
    SOURCE_PIPELINE,
    SessionTranscriptVersion,
)
from app.models.user import User
from tests.test_hallucination_filter import FAKE_SEGMENTS, build_seam

PROCESSING = AudioProcessingStatus.processing
FAILED = AudioProcessingStatus.failed
READY = AudioProcessingStatus.ready


@pytest.fixture(autouse=True)
def audio_root(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "audio_temp_dir", str(tmp_path))
    return tmp_path


def _count_asr(monkeypatch) -> list:
    from app.services import audio_service

    runs: list = []

    async def _transcribe(tracks, *a, **k):
        runs.append(1)
        return (
            [dict(s, speaker="Kira", track_owner_id="222") for s in FAKE_SEGMENTS[:1]],
            None,
            None,
        )

    monkeypatch.setattr(audio_service, "transcribe_with_optional_vad", _transcribe)
    return runs


# ── The pipeline, without a database ──────────────────────────────────────────


@pytest.fixture
def seam(monkeypatch, tmp_path):
    s = build_seam(monkeypatch, tmp_path)
    from app.tasks import recording_tasks

    s["notices"] = []

    async def _notice(db, session):
        s["notices"].append(session.audio_processing_status)

    monkeypatch.setattr(recording_tasks, "_notify_gms_processing_failed", _notice)
    s["session"].audio_processing_status = PROCESSING
    s["dir"] = tmp_path / "session"
    return s


def _run(seam, **kwargs):
    from app.tasks.recording_tasks import process_audio

    process_audio.run(seam["session_id"], "/audio/session", "", "", 300, **kwargs)


@pytest.mark.parametrize("case", ["silent", "short", "badjson", "listjson", "nowav"])
def test_an_early_failure_is_shown_as_failed(seam, monkeypatch, case):
    from app.services import recorded_tracks, transcript_assembly

    if case == "silent":
        monkeypatch.setattr(recorded_tracks, "drop_silent_tracks", lambda t: ([], t))
    elif case == "short":

        def _short(*a, **k):
            raise RuntimeError("Track durations do not cover the session")

        monkeypatch.setattr(transcript_assembly, "check_tracks_cover_session", _short)
    elif case == "badjson":
        (seam["dir"] / "speakers.json").write_text("{trunc")
    elif case == "listjson":
        (seam["dir"] / "speakers.json").write_text("[1, 2]")
    else:
        for track in seam["dir"].glob("*.wav"):
            track.unlink()
    with pytest.raises(Exception):
        _run(seam)
    assert seam["session"].audio_processing_status == FAILED
    assert seam["session"].audio_processing_error
    assert seam["notices"] == [FAILED]


def test_a_failed_summary_keeps_the_transcript(seam, monkeypatch):
    from app.services import summary_writer

    _count_asr(monkeypatch)
    monkeypatch.setattr(
        summary_writer, "summarise", AsyncMock(side_effect=RuntimeError("no memory"))
    )
    with pytest.raises(RuntimeError):
        _run(seam)
    assert seam["session"].transcript
    assert seam["session"].audio_processing_status == FAILED


@pytest.mark.parametrize("again", [False, True])
def test_a_recording_waits_for_a_server_that_is_off(seam, monkeypatch, again):
    """It was transcribed in vain a few times, and then shown as failed."""
    from app.services import provider_slots, recording_runs

    runs = _count_asr(monkeypatch)
    lease = object()
    taken = AsyncMock(return_value=lease)
    released = AsyncMock()
    noted = AsyncMock()
    monkeypatch.setattr(provider_slots, "acquire_now", taken)
    monkeypatch.setattr(provider_slots, "release", released)
    monkeypatch.setattr(provider_slots, "record_session_wait", noted)
    monkeypatch.setattr(recording_runs, "server_is_off", AsyncMock(return_value=True))
    monkeypatch.setattr(recording_runs, "was_off", AsyncMock(return_value=again))
    asked: list = []

    def waits(task, session_id, reason, countdown):
        asked.append((reason, countdown))
        return True

    monkeypatch.setattr(recording_runs, "wait_turn", waits)
    _run(seam)
    assert asked == [(recording_runs.OFF, recording_runs.OFF_RETRY_SECONDS)]
    assert runs == [] and seam["notices"] == []
    assert seam["session"].audio_processing_status == PROCESSING
    assert noted.await_args.kwargs["unanswered"] is True
    # Asking again takes no turn, so the page's note stays.
    assert taken.await_count == (0 if again else 1)
    if not again:
        assert released.await_args_list[0].args == (lease,)


def test_a_database_error_is_not_quoted_to_the_gms():
    from sqlalchemy.exc import DataError

    from app.tasks.recording_tasks import failure_message

    exc = DataError("UPDATE sessions", {"t": "Kira: a secret"}, Exception("bad"))
    assert "secret" in str(exc)
    said = failure_message(exc)
    assert "secret" not in said and "UPDATE" not in said


# ── The pipeline, on a real database ──────────────────────────────────────────


@pytest.fixture
def worker(engine, monkeypatch, tmp_path):
    """The seam's fakes for ASR and the LLM, over sessions a worker opens."""
    seam = build_seam(monkeypatch, tmp_path)
    from app.tasks import recording_tasks

    @asynccontextmanager
    async def _task_session():
        own = create_async_engine(os.environ["TEST_DATABASE_URL"], poolclass=NullPool)
        async with AsyncSession(own, expire_on_commit=False) as db:
            seam["db"] = db
            yield db
        await own.dispose()

    monkeypatch.setattr("app.database.task_session", _task_session)
    monkeypatch.setattr(
        recording_tasks, "_persist_summarisation_run", AsyncMock(return_value=None)
    )
    notices: list = []

    async def _notice(db, session):
        notices.append(session.audio_processing_status)

    monkeypatch.setattr(recording_tasks, "_notify_gms_processing_failed", _notice)
    ids: dict = {}

    async def _make():
        async with _task_session() as db:
            user = User(
                display_name="g",
                email=f"{uuid.uuid4()}@x.invalid",
                oidc_sub=str(uuid.uuid4()),
                oidc_issuer="http://x",
            )
            db.add(user)
            await db.flush()
            campaign = Campaign(name="C", owner_id=user.id)
            db.add(campaign)
            await db.flush()
            session = Session(
                campaign_id=campaign.id,
                title="S",
                scheduling_mode=SchedulingMode.direct,
                status=SessionStatus.completed,
                created_by=user.id,
                audio_processing_status=PROCESSING,
                audio_processing_started_at=datetime.now(timezone.utc),
            )
            db.add(session)
            await db.commit()
            ids.update(user=user.id, campaign=campaign.id, session=session.id)

    async def _clean():
        async with _task_session() as db:
            await db.execute(
                text("delete from campaigns where id = :i"), {"i": ids["campaign"]}
            )
            await db.execute(
                text("delete from users where id = :i"), {"i": ids["user"]}
            )
            await db.commit()

    async def _read():
        async with _task_session() as db:
            return await db.get(Session, ids["session"])

    async def _change(**values):
        async with _task_session() as db:
            session = await db.get(Session, ids["session"])
            for key, value in values.items():
                setattr(session, key, value)
            await db.commit()

    asyncio.run(_make())
    seam.update(
        id=str(ids["session"]),
        owner_id=str(ids["user"]),
        notices=notices,
        task_session=_task_session,
        read=lambda: asyncio.run(_read()),
        change=_change,
    )
    yield seam
    asyncio.run(_clean())


@pytest.mark.parametrize("how", ["connection", "statement"])
def test_a_database_error_still_marks_the_session_failed(worker, monkeypatch, how):
    from app.services import summary_writer
    from app.tasks.recording_tasks import process_audio

    async def _break(*a, **k):
        db = worker["db"]
        if how == "statement":
            await db.execute(text("select 1/0"))
        pid = (await db.execute(text("select pg_backend_pid()"))).scalar()
        own = create_async_engine(os.environ["TEST_DATABASE_URL"], poolclass=NullPool)
        async with own.begin() as other:
            await other.execute(text("select pg_terminate_backend(:p)"), {"p": pid})
        await own.dispose()
        await asyncio.sleep(0.2)
        await db.execute(text("select 1"))

    monkeypatch.setattr(summary_writer, "summarise", _break)
    with pytest.raises(Exception):
        process_audio.run(worker["id"], "/audio/session", "", "", 300)
    session = worker["read"]()
    assert session.audio_processing_status == FAILED
    assert session.transcript
    assert worker["notices"] == [FAILED]


def test_an_llm_blip_does_not_transcribe_again_or_cry_failure(worker, monkeypatch):
    from app.services import summary_writer
    from app.tasks.recording_tasks import process_audio

    runs = _count_asr(monkeypatch)
    monkeypatch.setattr(
        summary_writer, "summarise", AsyncMock(side_effect=httpx.ConnectError("down"))
    )
    process_audio.apply(args=(worker["id"], "/audio/session", "", "", 300))
    assert len(runs) == 1
    assert worker["notices"] == [FAILED]


def test_an_addon_hears_that_a_failed_run_kept_its_transcript(worker, monkeypatch):
    """Its transcription was paid for, and the GMs have it."""
    from app.services import summary_writer, usage_service
    from app.tasks.recording_tasks import process_audio

    used = AsyncMock()
    monkeypatch.setattr(usage_service, "record_session_usage", used)
    _count_asr(monkeypatch)
    monkeypatch.setattr(
        summary_writer, "summarise", AsyncMock(side_effect=RuntimeError("no memory"))
    )
    process_audio.apply(args=(worker["id"], "/audio/session", "", "", 300))
    told = used.await_args.kwargs
    assert told["status"] == "failed" and told["transcript_saved"]
    assert str(told["owner_id"]) == worker["owner_id"]


def test_a_retry_keeps_the_edit_a_gm_made_meanwhile(worker, monkeypatch):
    from app.services import summary_writer
    from app.tasks.recording_tasks import process_audio

    runs = _count_asr(monkeypatch)
    tries: list = []

    async def _summary(transcript, *a, **k):
        tries.append(transcript)
        if len(tries) == 1:
            await worker["change"](
                transcript="Kira: as the GM corrected it",
                transcript_updated_at=datetime.now(timezone.utc),
            )
            raise httpx.ConnectError("down")
        return "the summary"

    monkeypatch.setattr(summary_writer, "summarise", _summary)
    process_audio.apply(args=(worker["id"], "/audio/session", "", "", 300))
    session = worker["read"]()
    assert len(runs) == 1
    assert len(tries) == 2
    assert session.audio_processing_status == READY
    assert session.transcript == "Kira: as the GM corrected it"
    assert session.summary == "the summary"
    assert worker["notices"] == []


@pytest.mark.parametrize("gm_wrote_one", [False, True])
def test_a_summary_written_on_a_retry_still_says_what_was_lost(
    worker, monkeypatch, gm_wrote_one
):
    """The transcription is not done again, so what it found is read back (#1794)."""
    from app.services import audio_service, summary_writer
    from app.tasks import recording_tasks
    from app.tasks.recording_tasks import process_audio

    runs = _count_asr(monkeypatch)
    counted = audio_service.transcribe_with_optional_vad

    async def _one_clip_lost(tracks, *a, losses, **k):
        losses.sending([(0.0, 600.0), (700.0, 712.5)])
        losses.lost("Kira", 700.0, 712.5)
        if gm_wrote_one:
            await worker["change"](
                transcript="Kira: as the GM wrote it",
                transcript_updated_at=datetime.now(timezone.utc),
            )
        return await counted(tracks)

    monkeypatch.setattr(audio_service, "transcribe_with_optional_vad", _one_clip_lost)
    monkeypatch.setattr(
        summary_writer,
        "summarise",
        AsyncMock(side_effect=[httpx.ConnectError("down"), "the summary"]),
    )
    kept: list = []

    async def _persist(db, session, *, record, identities, model):
        kept.append(record)

    monkeypatch.setattr(recording_tasks, "_persist_summarisation_run", _persist)
    process_audio.apply(args=(worker["id"], "/audio/session", "", "", 300))
    assert len(runs) == 1
    assert worker["read"]().audio_processing_status == READY
    (record,) = kept
    assert record.transcription_losses == {
        "clips": 1,
        "seconds": 12.5,
        "speech_seconds": 612.5,
        "spans": [[700.0, 712.5]],
    }
    assert record.hallucination_drops is not None
    assert record.name_snaps is not None
    assert record.vocabulary_style


async def test_only_the_newest_transcription_is_read_back(
    db, campaign, gm_user, audio_root
):
    from app.services import transcript_versions

    session = await _session(db, campaign, gm_user, audio_root)
    assert await transcript_versions.latest_findings(db, session.id) == {}
    now = datetime.now(timezone.utc)
    for minutes, source, findings in (
        (30, SOURCE_PIPELINE, {"losses": {"clips": 9}}),
        (20, SOURCE_PIPELINE, {"losses": {"clips": 1}}),
        (10, SOURCE_GM_EDIT, None),
    ):
        db.add(
            SessionTranscriptVersion(
                session_id=session.id,
                text="A: hi",
                source=source,
                created_at=now - timedelta(minutes=minutes),
                findings=findings,
            )
        )
    await db.flush()
    found = await transcript_versions.latest_findings(db, session.id)
    assert found == {"losses": {"clips": 1}}


def test_a_finished_run_delivered_twice_does_not_write_its_summary_again(
    worker, monkeypatch
):
    from app.services import summary_writer
    from app.tasks.recording_tasks import process_audio

    _count_asr(monkeypatch)
    summary = AsyncMock(return_value="the summary")
    monkeypatch.setattr(summary_writer, "summarise", summary)
    process_audio.run(worker["id"], "/audio/session", "", "", 300)
    assert worker["read"]().audio_processing_status == READY
    calls = summary.await_count
    process_audio.run(worker["id"], "/audio/session", "", "", 300)
    assert summary.await_count == calls


# ── Try again ─────────────────────────────────────────────────────────────────


def _wav(path, seconds=2):
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(100)
        out.writeframes(bytes(200 * seconds))


async def _session(db, campaign, gm_user, root, **values) -> Session:
    values.setdefault("audio_processing_status", FAILED)
    folder = root / uuid.uuid4().hex
    folder.mkdir()
    _wav(folder / "1.wav")
    session = Session(
        campaign_id=campaign.id,
        title="S",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        audio_file_path=str(folder),
        **values,
    )
    db.add(session)
    await db.flush()
    return session


async def _try_again(client, session):
    """Press Try again; what was queued, as (task, args, kwargs)."""
    sent: list = []

    async def _enqueue(task, *args, **kwargs):
        sent.append((task.name.rsplit(".", 1)[-1], args, kwargs))

    with patch("app.routers.sessions.enqueue", _enqueue):
        r = await client.post(f"/api/sessions/{session.id}/audio/retry")
    return r, sent


@pytest.mark.parametrize(
    "transcribed, task",
    [(False, "process_room_audio"), (True, "summarise_session")],
)
async def test_a_room_recording_is_retried_by_its_own_task(
    gm_client, db, campaign, gm_user, audio_root, transcribed, task
):
    values = (
        {"transcript": "A: hi", "transcript_updated_at": datetime.now(timezone.utc)}
        if transcribed
        else {}
    )
    session = await _session(
        db, campaign, gm_user, audio_root, recording_source="room", **values
    )
    r, sent = await _try_again(gm_client, session)
    assert r.status_code == 202, r.text
    run = session.audio_processing_started_at.isoformat()
    assert sent == [(task, (str(session.id),), {"run": run})]


async def test_a_room_recording_with_its_transcript_in_the_bin_is_refused(
    gm_client, db, campaign, gm_user, audio_root
):
    now = datetime.now(timezone.utc)
    session = await _session(
        db,
        campaign,
        gm_user,
        audio_root,
        recording_source="room",
        transcript="A: hi",
        transcript_updated_at=now,
        transcript_trashed_at=now,
    )
    r, sent = await _try_again(gm_client, session)
    assert r.status_code == 409
    assert sent == []


@pytest.mark.parametrize("saved_by_this_run", [True, False])
async def test_only_a_transcript_this_run_saved_is_kept(
    gm_client, db, campaign, gm_user, audio_root, saved_by_this_run
):
    """A GM's edit after a failed re-run moves the transcript's own date, and
    must not pass for the re-run having got that far."""
    now = datetime.now(timezone.utc)
    session = await _session(
        db,
        campaign,
        gm_user,
        audio_root,
        transcript="A: hi",
        transcript_updated_at=now,
        audio_processing_started_at=now - timedelta(hours=1),
    )
    made = now - timedelta(minutes=30 if saved_by_this_run else 300)
    db.add_all(
        [
            SessionTranscriptVersion(
                session_id=session.id,
                text="A: hi",
                source=SOURCE_PIPELINE,
                created_at=made,
            ),
            SessionTranscriptVersion(
                session_id=session.id, text="A: hi", source=SOURCE_GM_EDIT
            ),
        ]
    )
    await db.flush()
    r, sent = await _try_again(gm_client, session)
    assert r.status_code == 202, r.text
    [(task, args, kwargs)] = sent
    assert task == "process_audio"
    assert kwargs.pop("run")
    assert kwargs == ({"from_transcript": True} if saved_by_this_run else {})


async def _refused_while_the_queue_is_down(client, db, session, module, path):
    with patch(
        f"app.routers.{module}.enqueue", AsyncMock(side_effect=OSError("redis"))
    ):
        r = await client.post(f"{path}/sessions/{session.id}/audio/retry")
    assert r.status_code == 503
    assert "redis" not in r.text
    await db.refresh(session)
    assert session.audio_processing_status == FAILED
    assert session.audio_processing_error == "ASR down"


async def test_try_again_with_the_queue_down_can_be_pressed_again(
    gm_client, db, campaign, gm_user, audio_root
):
    session = await _session(
        db, campaign, gm_user, audio_root, audio_processing_error="ASR down"
    )
    await _refused_while_the_queue_is_down(gm_client, db, session, "sessions", "/api")


async def test_an_admin_try_again_with_the_queue_down_can_be_pressed_again(
    admin_client, db, campaign, gm_user, audio_root
):
    session = await _session(
        db, campaign, gm_user, audio_root, audio_processing_error="ASR down"
    )
    await _refused_while_the_queue_is_down(
        admin_client, db, session, "admin", "/api/admin"
    )


async def test_try_again_with_an_empty_track_file(
    gm_client, db, campaign, gm_user, audio_root
):
    session = await _session(db, campaign, gm_user, audio_root)
    from pathlib import Path

    (Path(session.audio_file_path) / "2.wav").write_bytes(b"")
    r, sent = await _try_again(gm_client, session)
    assert r.status_code == 202
    assert len(sent) == 1


async def test_a_handoff_with_the_queue_down_leaves_try_again(
    bot_client, db, campaign, gm_user, audio_root
):
    campaign.guild_id = "1"
    session = await _session(
        db, campaign, gm_user, audio_root, audio_processing_status=None
    )
    with patch("app.routers.bot.enqueue", AsyncMock(side_effect=OSError("redis"))):
        r = await bot_client.post(
            f"/api/bot/sessions/{session.id}/audio",
            json={
                "session_dir": session.audio_file_path,
                "duration_seconds": 2,
                "guild_id": "1",
                "channel_id": "2",
            },
        )
    assert r.status_code == 503, r.text
    await db.refresh(session)
    assert session.audio_processing_status == FAILED


# ── The sweep and the queue timeout ───────────────────────────────────────────


async def test_an_edit_does_not_postpone_the_stuck_sweep(
    db, campaign, gm_user, audio_root, same_task_session, monkeypatch
):
    from app.tasks import cleanup_tasks

    notice = AsyncMock()
    monkeypatch.setattr(cleanup_tasks, "_notify_gms_processing_failed", notice)
    # updated_at is now, as if someone had just changed the title.
    session = await _session(
        db,
        campaign,
        gm_user,
        audio_root,
        audio_processing_status=PROCESSING,
        audio_processing_started_at=datetime.now(timezone.utc) - timedelta(hours=30),
        audio_processing_progress_at=datetime.now(timezone.utc) - timedelta(hours=30),
    )
    await cleanup_tasks._unstick_lost_tasks_async()
    await db.refresh(session)
    assert session.audio_processing_status == FAILED
    notice.assert_awaited_once()


async def test_a_late_queue_timeout_leaves_a_finished_session_alone(
    db, campaign, gm_user, audio_root, same_task_session
):
    from app.tasks.recording_tasks import _record_audio_queue_timeout

    session = await _session(
        db, campaign, gm_user, audio_root, audio_processing_status=READY
    )
    await _record_audio_queue_timeout(str(session.id), "full")
    await db.refresh(session)
    assert session.audio_processing_status == READY


@pytest.mark.parametrize("field", ["content_approved_at", "transcript_trashed_at"])
async def test_try_again_keeps_process_agains_guards(
    gm_client, db, campaign, gm_user, audio_root, field
):
    session = await _session(
        db, campaign, gm_user, audio_root, **{field: datetime.now(timezone.utc)}
    )
    r, sent = await _try_again(gm_client, session)
    assert r.status_code == 409, r.text
    assert sent == []


async def test_a_gms_try_again_is_audited(gm_client, db, campaign, gm_user, audio_root):
    session = await _session(db, campaign, gm_user, audio_root)
    r, _sent = await _try_again(gm_client, session)
    assert r.status_code == 202, r.text
    row = await db.scalar(
        select(AuditLog).where(AuditLog.event == "session.audio.retry_queued")
    )
    assert row.actor_id == gm_user.id and row.target_id == str(session.id)


@pytest.mark.parametrize("stage", ["queued", "transcribing", "summarizing"])
@pytest.mark.parametrize("then", ["stopped", "started again"])
@pytest.mark.parametrize("ends", ["well", "badly"])
def test_a_run_that_was_stopped_changes_nothing_more(
    worker, monkeypatch, stage, then, ends
):
    """An administrator stopped it, or put another in its place (#1396)."""
    from app.services import audio_service, summary_writer
    from app.tasks.recording_tasks import process_audio

    run = worker["read"]().audio_processing_started_at.isoformat()
    runs = _count_asr(monkeypatch)
    transcribe = audio_service.transcribe_with_optional_vad

    async def _stop():
        await worker["change"](
            **(
                {"audio_processing_status": FAILED, "audio_processing_error": "S."}
                if then == "stopped"
                else {"audio_processing_started_at": datetime.now(timezone.utc)}
            )
        )
        if ends == "badly":
            raise RuntimeError("no memory")

    async def _transcribe(tracks, *a, **k):
        if stage == "transcribing":
            await _stop()
        return await transcribe(tracks)

    async def _summary(*a, **k):
        assert stage == "summarizing"
        await _stop()
        return "the summary"

    monkeypatch.setattr(audio_service, "transcribe_with_optional_vad", _transcribe)
    monkeypatch.setattr(summary_writer, "summarise", _summary)
    if stage == "queued":
        ends = "well"
        asyncio.run(_stop())
    process_audio.apply(
        args=(worker["id"], "/audio/session", "", "", 300), kwargs={"run": run}
    )
    session = worker["read"]()
    if stage == "queued":
        assert runs == []
    assert session.summary is None
    assert bool(session.transcript) == (stage == "summarizing")
    if then == "stopped":
        assert session.audio_processing_status == FAILED
        assert session.audio_processing_error == "S."
    else:
        assert session.audio_processing_status == PROCESSING
        assert session.audio_processing_error is None
    assert worker["notices"] == []
