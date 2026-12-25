"""A session's recordings are taken one at a time, and a transcription never
replaces a transcript somebody wrote while it ran (#1608)."""

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest

from app.config import settings
from app.models.room_recording import RoomRecordingPart
from app.models.session import (
    AudioProcessingStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.services import room_recording, transcript_versions
from tests.test_hallucination_filter import build_seam

# ── The hand-off ─────────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def audio_root(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "audio_temp_dir", str(tmp_path))
    return tmp_path


@pytest.fixture
def queued():
    with patch("app.routers.bot.enqueue", AsyncMock()) as sent:
        yield sent


async def _session(db, campaign, gm_user, **fields) -> Session:
    campaign.guild_id = "g1"
    session = Session(
        campaign_id=campaign.id,
        title="The Long Night",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.in_progress,
        created_by=gm_user.id,
        **fields,
    )
    db.add(session)
    await db.flush()
    return session


async def _hand_over(bot_client, session, path, **body):
    path.mkdir(exist_ok=True)
    return await bot_client.post(
        f"/api/bot/sessions/{session.id}/audio",
        json={
            "session_dir": str(path),
            "guild_id": "g1",
            "channel_id": "c",
            "duration_seconds": 100,
            **body,
        },
    )


@pytest.mark.parametrize("force", [False, True])
async def test_a_second_take_waits_for_the_first(
    bot_client, db, campaign, gm_user, audio_root, queued, force
):
    session = await _session(db, campaign, gm_user)
    first = audio_root / str(session.id)
    assert (await _hand_over(bot_client, session, first)).status_code == 202

    second = await _hand_over(
        bot_client, session, audio_root / f"{session.id}-take2", force=force
    )

    # Not a 409: that tells the bot this audio is finished with.
    assert second.status_code == 423
    assert "still being processed" in second.json()["detail"]
    assert queued.await_count == 1
    await db.refresh(session)
    assert session.audio_file_path == str(first)


async def test_the_same_recording_sent_twice_is_started_once(
    bot_client, db, campaign, gm_user, audio_root, queued
):
    session = await _session(db, campaign, gm_user)
    path = audio_root / str(session.id)
    for _ in range(2):
        assert (await _hand_over(bot_client, session, path)).status_code == 202
    assert queued.await_count == 1


async def _room_part(db, session, received, **fields):
    db.add(
        RoomRecordingPart(
            session_id=session.id,
            seq=1,
            kind="mic",
            content_type="audio/webm",
            bytes_received=received,
            **fields,
        )
    )
    await db.flush()


LONG_AGO = datetime(2026, 1, 1, tzinfo=timezone.utc)


# Nothing on the session says the room is being recorded until it is finished,
# so these leave ``recording_source`` as the recorder does: NULL.
@pytest.mark.parametrize(
    "received, fields",
    [
        (10, {}),
        (10, {"created_at": LONG_AGO, "closed_at": LONG_AGO}),
        (0, {}),
    ],
    ids=["recording", "stopped, not sent", "just started"],
)
async def test_a_room_recording_under_way_is_not_dropped(
    bot_client, db, campaign, gm_user, audio_root, queued, received, fields
):
    session = await _session(db, campaign, gm_user)
    await _room_part(db, session, received, **fields)

    answer = await _hand_over(bot_client, session, audio_root / "discord", force=True)

    assert answer.status_code == 423
    assert queued.await_count == 0
    await db.refresh(session)
    assert session.audio_file_path is None
    assert session.audio_processing_status is None


async def test_the_recorder_leaves_the_session_as_the_test_above_has_it(
    gm_client, db, campaign, gm_user
):
    session = await _session(db, campaign, gm_user)
    made = await gm_client.post(
        f"/api/sessions/{session.id}/room-recording/parts",
        json={"kind": "mic", "content_type": "audio/webm"},
    )
    assert made.status_code == 201
    await db.refresh(session)
    assert session.recording_source is None
    assert await room_recording.under_way(db, session)


async def test_an_abandoned_empty_room_recording_gives_way(
    bot_client, db, campaign, gm_user, audio_root, queued
):
    session = await _session(db, campaign, gm_user)
    await _room_part(db, session, 0, created_at=LONG_AGO)
    answer = await _hand_over(bot_client, session, audio_root / "discord")
    assert answer.status_code == 202


async def test_a_failed_room_recording_gives_way(
    bot_client, db, campaign, gm_user, audio_root, queued
):
    session = await _session(
        db,
        campaign,
        gm_user,
        recording_source="room",
        audio_processing_status=AudioProcessingStatus.failed,
    )
    await _room_part(db, session, 10)

    answer = await _hand_over(bot_client, session, audio_root / "discord")

    assert answer.status_code == 202
    await db.refresh(session)
    assert session.recording_source is None


# ── The transcript that landed meanwhile ─────────────────────────────────────


@pytest.fixture
def seam(monkeypatch, tmp_path):
    """``process_audio`` on the hallucination filter's stand-in database."""
    seam = build_seam(monkeypatch, tmp_path)
    seam["session"].transcript = None
    seam["session"].transcript_updated_at = None
    seam["session"].transcript_trashed_at = None
    seam["session"].transcript_deletion_warned_at = None
    seam["shown"], seam["behind"] = [], []

    async def _record(db, session, **kw):
        seam["shown"].append(session.transcript)

    async def _record_behind(db, session, *, text, **kw):
        seam["behind"].append(text)

    monkeypatch.setattr(transcript_versions, "record", _record)
    monkeypatch.setattr(transcript_versions, "record_behind", _record_behind)
    return seam


def _writes_while_transcribing(monkeypatch, seam, text):
    from app.services import audio_service

    real = audio_service.transcribe_with_optional_vad

    async def _transcribe(*a, **k):
        seam["session"].transcript = text
        seam["session"].transcript_updated_at = datetime.now(timezone.utc)
        return await real(*a, **k)

    monkeypatch.setattr(audio_service, "transcribe_with_optional_vad", _transcribe)


def _process(seam, **kw):
    from app.tasks.recording_tasks import process_audio

    process_audio.run(seam["session_id"], "/audio/session", "", "", 300, **kw)


def test_a_transcript_written_while_it_ran_is_kept(seam, monkeypatch):
    _writes_while_transcribing(monkeypatch, seam, "The GM's own notes.")
    _process(seam)

    assert seam["session"].transcript == "The GM's own notes."
    assert seam["session"].audio_processing_status == AudioProcessingStatus.ready
    # Summarised from theirs, with the machine's kept to put back.
    assert seam["transcript"] == "The GM's own notes."
    assert seam["shown"] == []
    (behind,) = seam["behind"]
    assert "The ledger was in Halloway all along." in behind


@pytest.mark.parametrize(
    "text, asked", [("", {}), ("An edit.", {"replace_existing": True})]
)
def test_a_cleared_transcript_or_process_again_takes_the_new_one(
    seam, monkeypatch, text, asked
):
    _writes_while_transcribing(monkeypatch, seam, text)
    _process(seam, **asked)

    assert "The ledger was in Halloway all along." in seam["session"].transcript
    assert seam["behind"] == []


async def test_a_version_kept_behind_is_not_the_one_showing(db, confirmed_session):
    session = confirmed_session
    now = datetime.now(timezone.utc)
    session.transcript = "The GM's own notes."
    await transcript_versions.record(
        db, session, source="gm_edit", created_at=now - timedelta(minutes=5)
    )
    await db.flush()

    await transcript_versions.record_behind(
        db, session, text="The machine's.", source="pipeline", created_at=now
    )
    await db.flush()

    showing = await transcript_versions.showing(db, session.id)
    assert showing.text == "The GM's own notes."
    texts = {v.text for v in await transcript_versions.list_for_session(db, session.id)}
    assert texts == {"The GM's own notes.", "The machine's."}


async def test_landed_since(db, confirmed_session):
    session = confirmed_session
    seen = session.transcript_updated_at
    assert not await transcript_versions.landed_since(db, session, seen)

    session.transcript = "Notes."
    session.transcript_updated_at = datetime.now(timezone.utc)
    await db.flush()
    assert await transcript_versions.landed_since(db, session, seen)
    assert not await transcript_versions.landed_since(
        db, session, session.transcript_updated_at
    )

    session.transcript_trashed_at = datetime.now(timezone.utc)
    await db.flush()
    assert not await transcript_versions.landed_since(db, session, seen)

    session.transcript_trashed_at = None
    session.transcript = " "
    await db.flush()
    assert not await transcript_versions.landed_since(db, session, seen)
