"""``process_room_audio``: join, diarize, number the voices, no summary (#1541)."""

from dataclasses import replace
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.config import settings
from app.models.notification import Notification, NotificationKind
from app.models.room_recording import RoomRecordingPart, SessionVoice
from app.models.session import (
    AudioProcessingStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.transcript_segment import TranscriptSegment
from app.providers.asr import (
    AsrCapabilities,
    AsrJob,
    Segment,
    TranscriptionResult,
    Word,
)
from app.services import room_recording as rr
from app.services.settings_service import WhisperConfig


def w(text, start, end, speaker):
    return Word(text=text, start=start, end=end, confidence=0.9, speaker=speaker)


def seg(words, speaker=None):
    return Segment(
        start=words[0].start,
        end=words[-1].end,
        text=" ".join(x.text for x in words),
        words=tuple(words),
        speaker=speaker or words[0].speaker,
    )


def diarized_result():
    # SPEAKER_01 talks most (so it becomes Voice 1); the last segment changes
    # speaker halfway through.
    segments = (
        seg(
            [
                w("Welcome", 0.0, 0.6, "SPEAKER_01"),
                w("back", 0.6, 1.2, "SPEAKER_01"),
                w("everyone", 1.2, 2.4, "SPEAKER_01"),
            ]
        ),
        seg([w("Hello", 3.0, 3.5, "SPEAKER_00"), w("there", 3.5, 4.0, "SPEAKER_00")]),
        seg(
            [
                w("The", 5.0, 5.4, "SPEAKER_01"),
                w("door", 5.4, 5.9, "SPEAKER_01"),
                w("creaks", 5.9, 7.6, "SPEAKER_01"),
            ]
        ),
        seg(
            [
                w("Yes", 9.0, 9.4, "SPEAKER_01"),
                w("I", 9.4, 9.6, "SPEAKER_00"),
                w("open", 9.6, 10.2, "SPEAKER_00"),
                w("it", 10.2, 10.5, "SPEAKER_00"),
            ],
            speaker="SPEAKER_01",
        ),
    )
    return TranscriptionResult(
        track_id="room",
        words=tuple(x for s in segments for x in s.words),
        segments=segments,
        language="en",
        speakers=(
            {"speaker": "SPEAKER_00", "seconds": 3.0, "turns": 2, "spread": 0.2},
            {"speaker": "SPEAKER_01", "seconds": 9.0, "turns": 3, "spread": 0.47},
        ),
    )


class StubProvider:
    endpoint_url = "http://whisper:9000"

    def __init__(self, diarization=True):
        self.capabilities = AsrCapabilities(
            name="stub", word_timestamps=True, diarization=diarization
        )
        self.calls = []

    async def discover_capabilities(self):
        return self.capabilities

    async def submit(
        self, *, track_id, audio_path, language=None, vocabulary=(), diarize=False
    ):
        self.calls.append({"diarize": diarize, "track_id": track_id})
        return AsrJob(track_id=track_id, provider="stub", result=diarized_result())

    async def poll(self, job):
        return job.result


@pytest.fixture(autouse=True)
def audio_root(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "audio_temp_dir", str(tmp_path))
    return tmp_path


@pytest_asyncio.fixture
async def rollback_to_the_start_of_the_run(db, finished_session, monkeypatch):
    """The test session never really commits, so a real ``rollback`` would take
    the fixtures with it. This one undoes only what the run itself wrote,
    which is what a worker's rollback does to its own uncommitted work."""
    savepoint = await db.begin_nested()

    async def rollback():
        await savepoint.rollback()

    monkeypatch.setattr(db, "rollback", rollback)


@pytest_asyncio.fixture
async def finished_session(db, campaign, gm_user, audio_root) -> Session:
    s = Session(
        campaign_id=campaign.id,
        title="Room",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        recording_source="room",
        audio_processing_status=AudioProcessingStatus.processing,
        audio_file_path=str(audio_root / "x"),
    )
    db.add(s)
    await db.flush()
    db.add(
        RoomRecordingPart(
            session_id=s.id,
            seq=1,
            kind="mic",
            content_type="audio/webm",
            bytes_received=10,
            closed_at=datetime.now(timezone.utc),
        )
    )
    path = rr.part_path(s.id, RoomRecordingPart(seq=1, content_type="audio/webm"))
    path.parent.mkdir(parents=True)
    path.write_bytes(b"x" * 10)
    await db.flush()
    return s


def run_worker(session, provider, db, same_task_session, retries=0):
    from app.tasks import room_tasks

    def fake_join(inputs, output):
        output.write_bytes(b"RIFF")

    cfg = WhisperConfig(
        endpoint_url="http://asr.invalid", api_key="", provider="local_whisper"
    )
    task = SimpleNamespace(
        request=SimpleNamespace(retries=retries, called_directly=False), max_retries=2
    )
    patches = [
        patch.object(rr, "join_parts", fake_join),
        patch("app.providers.registry.resolve_asr_provider", lambda *a, **k: provider),
        patch(
            "app.services.settings_service.get_whisper_config",
            AsyncMock(return_value=cfg),
        ),
        patch(
            "app.tasks.recording_tasks.resolve_asr_vocabulary",
            AsyncMock(return_value=()),
        ),
        patch(
            "app.services.provider_slots.acquire_now", AsyncMock(return_value=object())
        ),
        patch("app.services.provider_slots.release", AsyncMock()),
    ]
    return patches, room_tasks._run_process_room_audio(task, str(session.id))


async def run(session, provider, db, same_task_session, retries=0):
    patches, coro = run_worker(session, provider, db, same_task_session, retries)
    for p in patches:
        p.start()
    try:
        await coro
    finally:
        for p in patches:
            p.stop()


async def test_voices_are_numbered_by_talk_time_and_split_where_the_speaker_changes(
    db, finished_session, same_task_session, rollback_to_the_start_of_the_run
):
    provider = StubProvider()
    await run(finished_session, provider, db, same_task_session)
    assert provider.calls == [{"diarize": True, "track_id": "room"}]

    voices = (
        (
            await db.execute(
                select(SessionVoice)
                .where(SessionVoice.session_id == finished_session.id)
                .order_by(SessionVoice.number)
            )
        )
        .scalars()
        .all()
    )
    assert [v.number for v in voices] == [1, 2]
    assert voices[0].label == "SPEAKER_01"
    assert voices[0].seconds > voices[1].seconds
    # Spread decides "may be several": 0.47 is over the 0.30 threshold, 0.2 not.
    assert voices[0].may_be_several is True
    assert voices[1].may_be_several is False

    rows = (
        (
            await db.execute(
                select(TranscriptSegment)
                .where(TranscriptSegment.session_id == finished_session.id)
                .order_by(TranscriptSegment.seq)
            )
        )
        .scalars()
        .all()
    )
    texts = [(r.speaker_label, r.text) for r in rows]
    assert ("Voice 1", "Yes") in texts
    assert ("Voice 2", "I open it") in texts
    assert all(r.track_owner_id.startswith("voice-") for r in rows)
    assert {r.voice_number for r in rows} == {1, 2}


async def test_clips_are_the_longest_lines_from_different_halves(
    db, finished_session, same_task_session, rollback_to_the_start_of_the_run
):
    await run(finished_session, StubProvider(), db, same_task_session)
    voice1 = await db.scalar(
        select(SessionVoice).where(
            SessionVoice.session_id == finished_session.id, SessionVoice.number == 1
        )
    )
    # Voice 1's lines of 1.5 s or more: "Welcome back everyone" (2.4 s, first half)
    # and "The door creaks" (2.6 s, second half). Both are picked.
    assert len(voice1.clips) == 2
    assert [c["start"] for c in voice1.clips] == [0.0, 5.0]
    assert voice1.clips[0]["text"] == "Welcome back everyone"
    assert all(c["end"] - c["start"] <= rr.CLIP_MAX_SECONDS for c in voice1.clips)


async def test_there_is_a_transcript_but_no_summary_and_the_gms_are_told(
    db, finished_session, gm_user, same_task_session, rollback_to_the_start_of_the_run
):
    await run(finished_session, StubProvider(), db, same_task_session)
    await db.refresh(finished_session)
    assert finished_session.summary is None
    assert "Voice 1: Welcome back everyone" in finished_session.transcript
    assert finished_session.audio_processing_status == AudioProcessingStatus.ready
    assert finished_session.transcript_updated_at is not None
    assert finished_session.audio_processed_at is not None
    assert finished_session.voices_named_at is None
    assert rr.joined_path(finished_session.id).exists()
    note = (
        (
            await db.execute(
                select(Notification).where(
                    Notification.kind == NotificationKind.voices_to_name.value
                )
            )
        )
        .scalars()
        .all()
    )
    assert [n.user_id for n in note] == [gm_user.id]


async def test_an_erasure_waits_from_before_the_typed_chat_is_read(
    db, finished_session, same_task_session
):
    """The run reads typed chat and saves it as lines: with no lock taken first,
    an erasure in between would leave the erased person's lines saved after it."""
    from app.services import member_erasure, play_evidence

    order = []
    real_lock, real_load = member_erasure.lock, play_evidence.load

    async def lock(*args, **kwargs):
        order.append("lock")
        return await real_lock(*args, **kwargs)

    async def load(*args, **kwargs):
        order.append("read")
        return await real_load(*args, **kwargs)

    with (
        patch.object(member_erasure, "lock", lock),
        patch.object(play_evidence, "load", load),
    ):
        await run(finished_session, StubProvider(), db, same_task_session)
    assert order == ["lock", "read"]


async def test_a_server_that_cannot_separate_voices_fails_the_run_plainly(
    db, finished_session, same_task_session, rollback_to_the_start_of_the_run
):
    with pytest.raises(RuntimeError):
        await run(
            finished_session, StubProvider(diarization=False), db, same_task_session
        )
    await db.refresh(finished_session)
    assert finished_session.audio_processing_status == AudioProcessingStatus.failed
    assert finished_session.audio_processing_error == (
        "The transcription server can't separate voices. An administrator can update it."
    )
    failed = (
        (
            await db.execute(
                select(Notification).where(
                    Notification.kind == NotificationKind.transcript_failed.value
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(failed) == 1


@pytest.mark.parametrize("retries", [0, 2])
async def test_a_server_that_does_not_answer_is_waited_for(
    db,
    finished_session,
    same_task_session,
    rollback_to_the_start_of_the_run,
    retries,
):
    """However many tries were used up, and the page says what it waits for."""
    from app.services import recording_runs
    from app.tasks.recording_tasks import _AsrShouldRequeue

    provider = StubProvider(diarization=False)
    provider.capabilities = replace(provider.capabilities, answered=False)
    with (
        patch("app.services.provider_slots.record_session_wait", AsyncMock()) as noted,
        pytest.raises(_AsrShouldRequeue) as waits,
    ):
        await run(finished_session, provider, db, same_task_session, retries=retries)
    assert waits.value.countdown == recording_runs.OFF_RETRY_SECONDS
    assert noted.await_args.kwargs["unanswered"] is True
    await db.refresh(finished_session)
    assert finished_session.audio_processing_status == AudioProcessingStatus.processing
    assert finished_session.audio_processing_error is None


def test_pick_clips_skips_short_lines():
    lines = [
        {"start": 0, "end": 1.0, "text": "yes"},
        {"start": 10, "end": 14, "text": "a long one"},
    ]
    clips = rr.pick_clips(lines, 20)
    assert [c["text"] for c in clips] == ["a long one"]
    assert rr.pick_clips([{"start": 0, "end": 1.4, "text": "no"}], 20) == []


def test_pick_clips_cuts_to_eight_seconds():
    clips = rr.pick_clips([{"start": 2, "end": 30, "text": "monologue"}], 40)
    assert clips[0]["end"] - clips[0]["start"] == 8


async def test_a_failure_after_the_segment_writes_leaves_no_segments_or_voices(
    db, finished_session, same_task_session, rollback_to_the_start_of_the_run
):
    """Rows, voices and a transcript written before the failure are rolled
    back; the session is marked failed and says why."""
    boom = AsyncMock(side_effect=RuntimeError("the database went away"))
    with patch("app.services.transcript_versions.record", boom):
        with pytest.raises(RuntimeError, match="the database went away"):
            await run(finished_session, StubProvider(), db, same_task_session)
    boom.assert_awaited()  # it got as far as the writes

    segments = (
        (
            await db.execute(
                select(TranscriptSegment).where(
                    TranscriptSegment.session_id == finished_session.id
                )
            )
        )
        .scalars()
        .all()
    )
    voices = (
        (
            await db.execute(
                select(SessionVoice).where(
                    SessionVoice.session_id == finished_session.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert segments == [] and voices == []
    session = await db.get(Session, finished_session.id)
    assert session.audio_processing_status == AudioProcessingStatus.failed
    assert session.audio_processing_error == "the database went away"
    assert session.transcript is None and session.transcript_updated_at is None


class WrittenMeanwhile(StubProvider):
    """Somebody saves the session's transcript while this transcribes."""

    def __init__(self, db, session, status):
        super().__init__()
        self.db, self.session, self.status = db, session, status

    async def submit(self, **kw):
        self.session.transcript = "Somebody else's words."
        self.session.transcript_updated_at = datetime.now(timezone.utc)
        self.session.audio_processing_status = self.status
        await self.db.flush()
        return await super().submit(**kw)


async def _voices_and_versions(db, session):
    from app.services import transcript_versions

    return (
        await rr.list_voices(db, session.id),
        await transcript_versions.list_for_session(db, session.id),
    )


async def test_a_second_run_leaves_what_the_first_one_saved(
    db, finished_session, same_task_session, rollback_to_the_start_of_the_run
):
    """Delivered twice, both past the check at the start (#1608, #1612)."""
    provider = WrittenMeanwhile(db, finished_session, AudioProcessingStatus.ready)
    await run(finished_session, provider, db, same_task_session)

    assert finished_session.transcript == "Somebody else's words."
    assert await _voices_and_versions(db, finished_session) == ([], [])


async def test_a_transcript_the_gm_wrote_meanwhile_is_kept(
    db, finished_session, same_task_session, rollback_to_the_start_of_the_run
):
    provider = WrittenMeanwhile(db, finished_session, AudioProcessingStatus.processing)
    await run(finished_session, provider, db, same_task_session)

    assert finished_session.transcript == "Somebody else's words."
    assert finished_session.audio_processing_status == AudioProcessingStatus.ready
    voices, (version,) = await _voices_and_versions(db, finished_session)
    assert len(voices) == 2
    assert "Welcome back everyone" in version.text


async def test_run_twice_it_transcribes_once(
    db, finished_session, same_task_session, rollback_to_the_start_of_the_run
):
    provider = StubProvider()
    await run(finished_session, provider, db, same_task_session)
    saved = finished_session.transcript
    await run(finished_session, provider, db, same_task_session)

    assert len(provider.calls) == 1
    assert finished_session.transcript == saved


async def test_who_owned_it_when_the_run_began_is_told(
    db, finished_session, campaign, player_user, same_task_session, monkeypatch
):
    """An add-on asked about them, so a new owner doesn't pay for it."""
    before = campaign.owner_id

    class HandedOver(StubProvider):
        async def submit(self, **asked):
            campaign.owner_id = player_user.id
            await db.flush()
            return await super().submit(**asked)

    used = AsyncMock()
    monkeypatch.setattr("app.services.usage_service.record_session_usage", used)
    await run(finished_session, HandedOver(), db, same_task_session)
    assert campaign.owner_id == player_user.id
    assert used.await_args.kwargs["owner_id"] == before
