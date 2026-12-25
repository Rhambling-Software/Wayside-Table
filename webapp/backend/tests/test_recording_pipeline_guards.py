"""Guards on the way from audio to a saved transcript (#1612): each of these
would take a transcript, a quote board or a recording with it, unnoticed."""

import asyncio
import json
import types
import wave
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import delete
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import settings
from app.models.audit_log import AuditLog
from app.models.campaign import Campaign
from app.models.room_recording import RoomRecordingPart
from app.models.session import AudioProcessingStatus, Session
from app.models.session_highlight import SessionHighlight
from app.models.transcript_segment import TranscriptSegment
from app.models.user import User
from app.routers import room_recording as room_router
from app.services import (
    audio_service,
    highlight_finder,
    provider_slots,
    recorded_tracks,
    session_beat_service,
    speaker_service,
    summary_writer,
    transcript_assembly,
    transcript_versions,
)
from app.services.highlight_finder import HighlightsExtraction
from app.services.summary_writer import SummarisationRecord
from app.services.speaker_service import SpeakerIdentity
from app.tasks.recording_tasks import _persist_summarisation_run, process_audio
from tests.test_hallucination_filter import build_seam
from tests.test_member_erasure_labels import Table

_real_cover = transcript_assembly.check_tracks_cover_session
_real_silent = recorded_tracks.drop_silent_tracks


@pytest.fixture
def seam(monkeypatch, tmp_path):
    """``process_audio`` on stand-ins, with what it writes to the database kept."""
    seam = build_seam(monkeypatch, tmp_path)
    row = seam["session"]
    row.transcript = None
    row.transcript_trashed_at = None
    row.transcript_deletion_warned_at = None
    seam["dir"] = tmp_path / "session"
    seam["added"], seam["ran"], seam["heard"] = [], [], []
    monkeypatch.setattr(transcript_versions, "record", AsyncMock())

    from app import database

    plain = database.task_session

    @asynccontextmanager
    async def _kept():
        async with plain() as db:
            execute = db.execute

            async def _execute(statement, *a, **k):
                seam["ran"].append(str(statement.compile(dialect=postgresql.dialect())))
                return await execute(statement, *a, **k)

            db.add, db.execute = seam["added"].append, _execute
            yield db

    monkeypatch.setattr(database, "task_session", _kept)
    return seam


def _process(seam, duration=300, **kw):
    process_audio.run(seam["session_id"], "/audio/session", "", "", duration, **kw)


def _hears(monkeypatch, seam, says):
    """*says*: ``{owner id: [(start, text)]}``, answered one track at a time."""

    async def _transcribe(tracks, *a, **k):
        seam["heard"].extend(t.owner_id for t in tracks)
        return (
            [
                {
                    "start": start,
                    "end": start + 2,
                    "text": text,
                    "speaker": track.label,
                    "track_owner_id": track.owner_id,
                }
                for track in tracks
                for start, text in says[track.owner_id]
            ],
            None,
            None,
        )

    monkeypatch.setattr(audio_service, "transcribe_with_optional_vad", _transcribe)


def _two_speakers(monkeypatch, seam):
    names = {"111": "Bram", "222": "Kira"}
    for owner in names:
        (seam["dir"] / f"{owner}.wav").write_bytes(b"RIFF")
    (seam["dir"] / "speakers.json").write_text(json.dumps(names))
    people = [
        SpeakerIdentity(owner_id=o, label=n, role="player", display_name=n.lower())
        for o, n in names.items()
    ]
    monkeypatch.setattr(
        speaker_service, "resolve_speakers", AsyncMock(return_value=people)
    )


def _wav(path, seconds, level):
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(16000)
        sample = level.to_bytes(2, "little", signed=True)
        out.writeframes(sample * int(16000 * seconds))


# ── The transcript ───────────────────────────────────────────────────────────


def test_a_transcript_already_there_is_not_replaced(seam, monkeypatch):
    _hears(monkeypatch, seam, {"222": [(1.0, "The machine's.")]})
    row = seam["session"]
    row.transcript = "The GM's own."
    row.transcript_updated_at = datetime.now(timezone.utc)
    row.audio_processing_status = AudioProcessingStatus.ready

    _process(seam)

    assert row.transcript == "The GM's own."
    assert seam["heard"] == []

    _process(seam, replace_existing=True)
    assert "The machine's." in row.transcript


def test_a_new_transcript_is_not_in_the_bin(seam):
    row = seam["session"]
    row.transcript = "The old one."
    row.transcript_trashed_at = datetime.now(timezone.utc)
    row.transcript_deletion_warned_at = datetime.now(timezone.utc)

    _process(seam)

    assert "The ledger was in Halloway all along." in row.transcript
    assert row.transcript_trashed_at is None
    assert row.transcript_deletion_warned_at is None


def test_lines_are_numbered_in_the_order_they_were_said(seam, monkeypatch):
    _two_speakers(monkeypatch, seam)
    _hears(
        monkeypatch,
        seam,
        {
            "111": [(1.0, "Who goes there?"), (9.0, "Then come in.")],
            "222": [(5.0, "Only me, and the horse."), (12.0, "Thanks, Bram.")],
        },
    )
    _process(seam)

    rows = [r for r in seam["added"] if isinstance(r, TranscriptSegment)]
    assert [(r.seq, r.start_seconds, r.track_owner_id) for r in rows] == [
        (0, 1.0, "111"),
        (1, 5.0, "222"),
        (2, 9.0, "111"),
        (3, 12.0, "222"),
    ]


# ── The tracks ───────────────────────────────────────────────────────────────


def test_a_track_far_shorter_than_the_session_stops_the_run(seam, monkeypatch):
    monkeypatch.setattr(transcript_assembly, "check_tracks_cover_session", _real_cover)
    _hears(monkeypatch, seam, {"222": [(1.0, "Hello there, everyone.")]})
    _wav(seam["dir"] / "222.wav", 2, 9000)

    with pytest.raises(RuntimeError, match="covers 2s of a 1000s recording"):
        _process(seam, duration=1000)

    assert seam["heard"] == []
    assert seam["session"].audio_processing_status == AudioProcessingStatus.failed


def test_a_silent_track_is_not_transcribed(seam, monkeypatch):
    monkeypatch.setattr(recorded_tracks, "drop_silent_tracks", _real_silent)
    _two_speakers(monkeypatch, seam)
    _wav(seam["dir"] / "111.wav", 1, 0)
    _wav(seam["dir"] / "222.wav", 1, 9000)
    _hears(
        monkeypatch,
        seam,
        {"111": [(1.0, "Invented.")], "222": [(2.0, "Really said this.")]},
    )
    _process(seam)

    assert seam["heard"] == ["222"]
    assert "Invented" not in seam["session"].transcript


# ── What the run says about itself ───────────────────────────────────────────


async def _lossy(real, *a, **k):
    k["losses"].sending([(0.0, 60.0)])
    k["losses"].lost("Kira", 10.0, 14.0)
    return await real(*a, **k)


def test_speech_that_could_not_be_transcribed_is_on_the_run(seam, monkeypatch):
    real = audio_service.transcribe_with_optional_vad
    monkeypatch.setattr(
        audio_service,
        "transcribe_with_optional_vad",
        lambda *a, **k: _lossy(real, *a, **k),
    )
    _process(seam)

    kept = seam["record"].transcription_losses
    assert (kept["clips"], kept["seconds"]) == (1, 4.0)


async def test_the_run_row_keeps_what_was_lost(db):
    table = Table(db)
    await table.person("Gm")
    session = await table.session()
    from app.services.transcription_losses import TranscriptionLosses

    losses = TranscriptionLosses()
    losses.sending([(0.0, 60.0)])
    losses.lost("Kira", 10.0, 14.0)
    await _persist_summarisation_run(
        db,
        session,
        record=SummarisationRecord(transcription_losses=losses.as_record()),
        identities=[],
        model="m",
    )

    run = await session_beat_service.latest_run(db, session.id)
    shown = session_beat_service.to_response(run, transcript="").transcription_losses
    assert (shown.clips, shown.seconds) == (1, 4.0)


@pytest.mark.parametrize("failed_windows", [0, 1])
def test_half_a_quote_board_does_not_replace_a_whole_one(
    seam, monkeypatch, failed_windows
):
    found = HighlightsExtraction(
        highlights=[
            {
                "kind": "quote",
                "speaker": "Kira",
                "text": "Then we ride at first light.",
                "timestamp_ref": "00:00:21",
            }
        ],
        failed_windows=failed_windows,
    )
    monkeypatch.setattr(
        highlight_finder, "extract_highlights", AsyncMock(return_value=found)
    )
    _process(seam)

    replaced = any("DELETE FROM session_highlights" in sql for sql in seam["ran"])
    added = [r for r in seam["added"] if isinstance(r, SessionHighlight)]
    assert (replaced, len(added)) == ((False, 0) if failed_windows else (True, 1))


def test_the_transcribers_slot_is_free_before_the_summary(seam, monkeypatch):
    order = []
    release, summarise = provider_slots.release, summary_writer.summarise

    async def _release(lease):
        if lease is not None:
            order.append("slot freed")
        return await release(lease)

    async def _summarise(*a, **k):
        order.append("summary")
        return await summarise(*a, **k)

    monkeypatch.setattr(provider_slots, "release", _release)
    monkeypatch.setattr(summary_writer, "summarise", _summarise)
    _process(seam)

    assert order[:2] == ["slot freed", "summary"]


# ── Two requests at once ─────────────────────────────────────────────────────


@pytest.fixture
async def at_the_table(engine, tmp_path, monkeypatch):
    """A room recording committed for real, so two connections can meet on it."""
    monkeypatch.setattr(settings, "audio_temp_dir", str(tmp_path))
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as db:
        table = Table(db)
        gm = await table.person("Gm")
        session = await table.session()
        db.add(
            RoomRecordingPart(
                session_id=session.id, seq=1, kind="mic", content_type="audio/webm"
            )
        )
        await db.commit()
    yield types.SimpleNamespace(factory=factory, id=session.id, root=tmp_path)
    async with factory() as db:
        campaign_id = table.campaign.id
        await db.execute(delete(AuditLog).where(AuditLog.campaign_id == campaign_id))
        await db.execute(delete(Campaign).where(Campaign.id == campaign_id))
        await db.execute(delete(User).where(User.id == gm.id))
        await db.commit()


async def test_the_same_piece_sent_twice_at_once_is_kept_once(at_the_table):
    piece = b"\x1a\x45\xdf\xa3" + b"a" * 96

    async def stream():
        await asyncio.sleep(0.3)
        yield piece

    async def send():
        async with at_the_table.factory() as db:
            answer = await room_router.append_chunk(
                request=types.SimpleNamespace(headers={}, stream=stream),
                seq=1,
                offset=0,
                seconds=None,
                session=await db.get(Session, at_the_table.id),
                db=db,
            )
            return getattr(answer, "status_code", 200)

    assert sorted(await asyncio.gather(send(), send())) == [200, 409]
    stored = at_the_table.root / str(at_the_table.id) / "room" / "part-001.webm"
    assert stored.read_bytes() == piece


async def test_finishing_twice_at_once_starts_one_transcription(
    at_the_table, monkeypatch
):
    async with at_the_table.factory() as db:
        part = await db.get(
            RoomRecordingPart,
            (await room_router.rr.list_parts(db, at_the_table.id))[0].id,
        )
        part.bytes_received = 100
        await db.commit()
    real = room_router.rr.list_parts

    async def slow(*a, **k):
        await asyncio.sleep(0.3)
        return await real(*a, **k)

    monkeypatch.setattr(room_router.rr, "list_parts", slow)

    async def finish():
        async with at_the_table.factory() as db:
            return await room_router.finish_recording(
                room_router.FinishIn(),
                session=await db.get(Session, at_the_table.id),
                db=db,
            )

    with patch("app.routers.room_recording.enqueue", AsyncMock()) as queued:
        answers = await asyncio.gather(finish(), finish())

    assert answers == [{"status": "processing"}] * 2
    assert queued.await_count == 1


async def test_what_a_dead_write_left_behind_is_not_kept(at_the_table):
    """The file is longer than the server's count: the count is what is true."""

    async def send(offset, piece):
        async def stream():
            yield piece

        async with at_the_table.factory() as db:
            return await room_router.append_chunk(
                request=types.SimpleNamespace(headers={}, stream=stream),
                seq=1,
                offset=offset,
                seconds=None,
                session=await db.get(Session, at_the_table.id),
                db=db,
            )

    first = b"\x1a\x45\xdf\xa3" + b"a" * 96
    await send(0, first)
    stored = at_the_table.root / str(at_the_table.id) / "room" / "part-001.webm"
    stored.write_bytes(first + b"junk" * 40)

    await send(100, b"b" * 50)
    assert stored.read_bytes() == first + b"b" * 50
