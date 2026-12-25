"""The upload side of recording the room (#1541): parts, chunks, finish."""

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.config import settings
from app.models.room_recording import RoomRecordingPart
from app.models.session import (
    AudioProcessingStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.services import room_recording as rr
from app.services.foundry_play import timeline_offset

# 4 bytes of an MP3 frame header plus padding: libmagic calls it audio.
EBML = b"\x1a\x45\xdf\xa3"  # a WebM/Matroska header: the light check on a mic part
MP3 = b"ID3\x03\x00\x00\x00\x00\x00\x00" + b"\xff\xfb\x90\x00" + b"\x00" * 400


@pytest.fixture(autouse=True)
def audio_root(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "audio_temp_dir", str(tmp_path))
    return tmp_path


@pytest.fixture
def queued():
    with patch("app.routers.room_recording.enqueue", new=AsyncMock()) as mock:
        yield mock


@pytest_asyncio.fixture
async def mic_session(db, campaign, gm_user) -> Session:
    s = Session(
        campaign_id=campaign.id,
        title="Room",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.in_progress,
        created_by=gm_user.id,
    )
    db.add(s)
    await db.flush()
    return s


def base(session):
    return f"/api/sessions/{session.id}/room-recording"


async def new_part(client, session, kind="mic", ct="audio/webm;codecs=opus", **extra):
    return await client.post(
        f"{base(session)}/parts",
        json={"kind": kind, "content_type": ct, **extra},
    )


async def put(client, session, seq, offset, data, seconds=None):
    url = f"{base(session)}/parts/{seq}?offset={offset}"
    if seconds is not None:
        url += f"&seconds={seconds}"
    return await client.put(
        url, content=data, headers={"content-type": "application/octet-stream"}
    )


async def test_a_part_is_created_and_listed(gm_client, mic_session):
    r = await new_part(gm_client, mic_session)
    assert r.status_code == 201, r.text
    body = r.json()
    assert (
        body["seq"] == 1 and body["bytes_received"] == 0 and body["closed_at"] is None
    )
    listing = (await gm_client.get(base(mic_session))).json()
    assert listing["open_seq"] == 1
    assert listing["chunk_bytes"] == 8 * 1024 * 1024
    assert listing["max_bytes"] == 2 * 1024 * 1024 * 1024


async def test_chunks_append_at_the_servers_count_and_a_repeat_is_refused(
    gm_client, mic_session, audio_root
):
    await new_part(gm_client, mic_session)
    first = await put(gm_client, mic_session, 1, 0, EBML + b"a" * 96, seconds=5)
    assert first.status_code == 200
    assert first.json()["bytes_received"] == 100
    assert first.json()["seconds_received"] == 5
    again = await put(gm_client, mic_session, 1, 0, EBML + b"a" * 96)
    assert again.status_code == 409
    assert (
        again.json()["detail"]
        == "Wayside Table has 100 bytes of this part. Send from 100."
    )
    assert again.json()["part"]["bytes_received"] == 100
    ahead = await put(gm_client, mic_session, 1, 150, b"b")
    assert ahead.status_code == 409
    second = await put(gm_client, mic_session, 1, 100, b"b" * 50)
    assert second.json()["bytes_received"] == 150
    stored = audio_root / str(mic_session.id) / "room" / "part-001.webm"
    assert stored.read_bytes() == EBML + b"a" * 96 + b"b" * 50


async def test_only_one_part_is_open_at_a_time(gm_client, mic_session):
    await new_part(gm_client, mic_session)
    r = await new_part(gm_client, mic_session)
    assert r.status_code == 409
    closed = await gm_client.post(f"{base(mic_session)}/parts/1/close")
    assert closed.status_code == 200 and closed.json()["closed_at"]
    r = await new_part(gm_client, mic_session)
    assert r.status_code == 201 and r.json()["seq"] == 2


async def test_a_closed_part_takes_no_more(gm_client, mic_session):
    await new_part(gm_client, mic_session)
    await gm_client.post(f"{base(mic_session)}/parts/1/close")
    r = await put(gm_client, mic_session, 1, 0, b"x")
    assert r.status_code == 409
    # The device still sending learns that it was closed, not that it is behind (#1728).
    assert r.json()["part"]["closed_at"] is not None
    assert r.json()["part"]["bytes_received"] == 0


async def test_a_recording_is_live_while_a_microphone_feeds_it(
    gm_client, mic_session, db
):
    """#1728: another device can tell "recording now" from "it stopped"."""

    async def live():
        return (await gm_client.get(base(mic_session))).json()["live"]

    assert await live() is False
    await new_part(gm_client, mic_session)
    assert await live() is True

    # Started an hour ago and fed to the start only: that device has gone.
    part = (await db.execute(select(RoomRecordingPart))).scalars().one()
    part.created_at = datetime.now(timezone.utc) - timedelta(hours=1)
    await db.flush()
    assert await live() is False
    await put(gm_client, mic_session, 1, 0, EBML + b"x" * 6, seconds=3595)
    assert await live() is True

    await gm_client.post(f"{base(mic_session)}/parts/1/close")
    assert await live() is False


async def test_a_file_going_up_is_not_live(gm_client, mic_session):
    await new_part(gm_client, mic_session, kind="file", ct="audio/mpeg")
    assert (await gm_client.get(base(mic_session))).json()["live"] is False


async def test_a_chunk_over_the_limit_is_413(gm_client, mic_session, monkeypatch):
    monkeypatch.setattr(rr, "CHUNK_BYTES", 64)
    await new_part(gm_client, mic_session)
    r = await put(gm_client, mic_session, 1, 0, b"x" * 65)
    assert r.status_code == 413


async def test_the_whole_recording_over_the_limit_is_413(
    gm_client, mic_session, monkeypatch
):
    monkeypatch.setattr(rr, "MAX_BYTES", 100)
    monkeypatch.setattr(rr, "CHUNK_BYTES", 80)
    await new_part(gm_client, mic_session)
    assert (
        await put(gm_client, mic_session, 1, 0, EBML + b"x" * 76)
    ).status_code == 200
    assert (await put(gm_client, mic_session, 1, 80, b"x" * 30)).status_code == 413
    big = await new_part(gm_client, mic_session, kind="file", ct="audio/mpeg", size=101)
    assert big.status_code == 413


async def test_a_file_with_the_wrong_name_or_type_is_415(gm_client, mic_session):
    wrong = (
        "Wayside Table can't use this file. Choose an .mp3, .m4a, .wav or .opus file."
    )
    r = await new_part(
        gm_client, mic_session, kind="file", ct="audio/mpeg", filename="notes.pdf"
    )
    assert r.status_code == 415 and r.json()["detail"] == wrong
    r = await new_part(
        gm_client, mic_session, kind="file", ct="application/pdf", filename="a.mp3"
    )
    assert r.status_code == 415


async def test_a_file_that_is_not_audio_is_refused_on_its_first_chunk(
    gm_client, mic_session, db
):
    r = await new_part(
        gm_client, mic_session, kind="file", ct="audio/mpeg", filename="a.mp3"
    )
    assert r.status_code == 201
    bad = await put(gm_client, mic_session, 1, 0, b"%PDF-1.4\n" + b"x" * 400)
    assert bad.status_code == 415
    left = (
        (
            await db.execute(
                select(RoomRecordingPart).where(
                    RoomRecordingPart.session_id == mic_session.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert left == []


async def test_a_mic_part_must_look_like_audio_too(gm_client, mic_session):
    await new_part(gm_client, mic_session)
    r = await put(
        gm_client,
        mic_session,
        1,
        0,
        b"#EXTM3U\n#EXT-X-VERSION:3\nhttp://169.254.169.254/\n",
    )
    assert r.status_code == 415
    assert (await gm_client.get(base(mic_session))).json()["parts"] == []


async def test_an_audio_file_is_taken(gm_client, mic_session):
    await new_part(
        gm_client, mic_session, kind="file", ct="audio/mpeg", filename="a.mp3"
    )
    r = await put(gm_client, mic_session, 1, 0, MP3)
    assert r.status_code == 200 and r.json()["bytes_received"] == len(MP3)


async def test_a_microphone_needs_a_confirmed_or_started_session(
    gm_client, mic_session, db
):
    mic_session.status = SessionStatus.completed
    await db.flush()
    assert (await new_part(gm_client, mic_session)).status_code == 409
    # A file can be added to a played session.
    r = await new_part(
        gm_client, mic_session, kind="file", ct="audio/mpeg", filename="a.mp3"
    )
    assert r.status_code == 201


async def test_a_session_with_a_transcript_takes_no_recording(
    gm_client, mic_session, db
):
    mic_session.transcript = "[00:00:01] GM: hi"
    mic_session.transcript_updated_at = datetime.now(timezone.utc)
    await db.flush()
    assert (await new_part(gm_client, mic_session)).status_code == 409


async def test_a_player_cannot_record(player_client, campaign_with_player, mic_session):
    r = await new_part(player_client, mic_session)
    assert r.status_code == 403


async def test_finish_needs_something_recorded(gm_client, mic_session, queued):
    await new_part(gm_client, mic_session)
    r = await gm_client.post(f"{base(mic_session)}/finish", json={"end_session": False})
    assert r.status_code == 409
    queued.assert_not_awaited()


async def test_finish_closes_the_part_marks_the_session_and_queues_the_task(
    gm_client, mic_session, queued, db
):
    await new_part(gm_client, mic_session)
    await put(gm_client, mic_session, 1, 0, EBML + b"x" * 6)
    r = await gm_client.post(f"{base(mic_session)}/finish", json={"end_session": True})
    assert r.status_code == 202 and r.json() == {"status": "processing"}
    await db.refresh(mic_session)
    assert mic_session.recording_source == "room"
    assert mic_session.audio_processing_status == AudioProcessingStatus.processing
    assert mic_session.audio_file_path.endswith(str(mic_session.id))
    assert mic_session.audio_received_at is not None
    assert mic_session.status == SessionStatus.completed
    part = (await db.execute(select(RoomRecordingPart))).scalars().one()
    assert part.closed_at is not None
    queued.assert_awaited_once()
    assert queued.await_args.args[1] == str(mic_session.id)
    # Sent: no more parts. A second finish is the first one asked again, its
    # answer having been lost, and nothing is started twice (#1728).
    assert (await new_part(gm_client, mic_session)).status_code == 409
    again = await gm_client.post(
        f"{base(mic_session)}/finish", json={"end_session": False}
    )
    assert again.status_code == 202 and again.json() == {"status": "processing"}
    queued.assert_awaited_once()


async def test_discard_removes_an_unfinished_recording(
    gm_client, mic_session, audio_root, db
):
    await new_part(gm_client, mic_session)
    await put(gm_client, mic_session, 1, 0, EBML + b"x" * 6)
    r = await gm_client.delete(base(mic_session))
    assert r.status_code == 204
    assert not (audio_root / str(mic_session.id) / "room").exists()
    assert (await gm_client.get(base(mic_session))).json()["parts"] == []


async def test_a_files_size_is_kept_and_given_back(gm_client, mic_session):
    made = await new_part(
        gm_client, mic_session, kind="file", ct="audio/mpeg", filename="a.mp3", size=900
    )
    assert made.json()["size"] == 900
    listing = (await gm_client.get(base(mic_session))).json()
    assert listing["parts"][0]["size"] == 900


async def test_discarding_one_part_keeps_the_others(
    gm_client, mic_session, audio_root, db
):
    await new_part(gm_client, mic_session)
    await put(gm_client, mic_session, 1, 0, EBML + b"a" * 96)
    await gm_client.post(f"{base(mic_session)}/parts/1/close")
    await new_part(
        gm_client, mic_session, kind="file", ct="audio/mpeg", filename="a.mp3"
    )
    await put(gm_client, mic_session, 2, 0, MP3)
    room = audio_root / str(mic_session.id) / "room"
    assert len(list(room.iterdir())) == 2

    r = await gm_client.delete(f"{base(mic_session)}/parts/2")
    assert r.status_code == 204, r.text
    assert [p.name for p in room.iterdir()] == ["part-001.webm"]
    assert (room / "part-001.webm").read_bytes() == EBML + b"a" * 96
    rows = (await db.scalars(select(RoomRecordingPart))).all()
    assert [(p.seq, p.kind) for p in rows] == [(1, "mic")]

    # Its number is free again, and the next part starts from nothing.
    again = await new_part(
        gm_client, mic_session, kind="file", ct="audio/mpeg", filename="b.mp3"
    )
    assert again.json()["seq"] == 2 and again.json()["bytes_received"] == 0


async def test_discarding_a_part_that_is_not_there_is_404(gm_client, mic_session):
    r = await gm_client.delete(f"{base(mic_session)}/parts/4")
    assert r.status_code == 404


async def test_a_part_already_sent_cannot_be_discarded(
    gm_client, mic_session, queued, audio_root
):
    await new_part(gm_client, mic_session)
    await put(gm_client, mic_session, 1, 0, EBML + b"a" * 96)
    sent = await gm_client.post(
        f"{base(mic_session)}/finish", json={"end_session": False}
    )
    assert sent.status_code == 202
    r = await gm_client.delete(f"{base(mic_session)}/parts/1")
    assert r.status_code == 409
    assert (audio_root / str(mic_session.id) / "room" / "part-001.webm").exists()


async def test_a_player_cannot_discard_a_part(
    player_client, campaign_with_player, mic_session, db
):
    db.add(
        RoomRecordingPart(
            session_id=mic_session.id, seq=1, kind="mic", content_type="audio/webm"
        )
    )
    await db.flush()
    r = await player_client.delete(f"{base(mic_session)}/parts/1")
    assert r.status_code == 403
    assert await db.scalar(select(RoomRecordingPart.seq)) == 1


async def test_a_failed_discord_recording_cant_be_discarded_or_taken_over(
    gm_client, mic_session, db, queued, audio_root
):
    """Its WAVs are only found by retention through ``audio_file_path``:
    clearing it here would leave real people's audio on disk for good."""
    folder = audio_root / str(mic_session.id)
    folder.mkdir(parents=True)
    (folder / "111.wav").write_bytes(b"RIFF")
    mic_session.recording_source = None  # a Discord-era row
    mic_session.audio_file_path = str(folder)
    mic_session.audio_processing_status = AudioProcessingStatus.failed
    await db.flush()

    r = await gm_client.delete(base(mic_session))
    assert r.status_code == 409 and "Discord" in r.json()["detail"]
    r = await gm_client.post(f"{base(mic_session)}/finish", json={"end_session": False})
    assert r.status_code == 409
    await db.refresh(mic_session)
    assert mic_session.audio_file_path == str(folder)
    assert (folder / "111.wav").exists()
    queued.assert_not_awaited()


def test_a_room_recording_cant_be_processed_again_through_the_discord_path():
    from app.services import reprocess_service

    s = Session(title="x", recording_source="room")
    s.audio_processing_status = AudioProcessingStatus.ready
    s.audio_file_path = "/tmp/questboard-audio/x"
    assert reprocess_service.refusal(s) == reprocess_service.ROOM


@pytest.mark.parametrize("seconds", ["nan", "inf", "-1"])
async def test_seconds_that_are_not_a_length_are_refused(
    gm_client, mic_session, db, seconds
):
    """The poller does date arithmetic with this for every session at once, so
    one row holding NaN would stop it for everyone (#1726)."""
    await new_part(gm_client, mic_session)
    r = await put(gm_client, mic_session, 1, 0, EBML, seconds=seconds)
    assert r.status_code == 422
    assert await db.scalar(select(RoomRecordingPart.seconds_received)) is None


# ── When the recording started (#1611) ───────────────────────────────────────


async def finished(client, db, session):
    r = await client.post(f"{base(session)}/finish", json={})
    assert r.status_code in (200, 202), r.text
    await db.refresh(session)


async def test_a_recording_made_after_a_discarded_one_has_its_own_start(
    gm_client, db, mic_session, queued
):
    await new_part(gm_client, mic_session)
    await put(gm_client, mic_session, 1, 0, EBML + b"a" * 96, seconds=60)
    await finished(gm_client, db, mic_session)
    first = mic_session.recording_t0
    mic_session.audio_processing_status = AudioProcessingStatus.failed
    mic_session.recording_t0 = first - timedelta(hours=2)
    await db.flush()

    r = await gm_client.delete(base(mic_session))
    assert r.status_code in (200, 204), r.text
    await db.refresh(mic_session)
    assert mic_session.recording_t0 is None
    assert mic_session.audio_received_at is None

    await new_part(gm_client, mic_session)
    await put(gm_client, mic_session, 1, 0, EBML + b"a" * 96, seconds=60)
    await finished(gm_client, db, mic_session)
    assert abs(mic_session.recording_t0 - first) < timedelta(minutes=10)


async def test_an_uploaded_file_did_not_start_when_it_was_uploaded(
    gm_client, db, mic_session, queued
):
    """The upload can be days after the game. Dating the recording from it puts
    everything Foundry saw before the first word."""
    mic_session.started_at = datetime.now(timezone.utc) - timedelta(days=1)
    mic_session.status = SessionStatus.completed
    await db.flush()
    r = await new_part(
        gm_client, mic_session, kind="file", ct="audio/mpeg", file_name="game.mp3"
    )
    assert r.status_code == 201, r.text
    await put(gm_client, mic_session, 1, 0, MP3)
    await finished(gm_client, db, mic_session)

    assert mic_session.recording_t0 is None
    half_an_hour_in = mic_session.started_at + timedelta(minutes=30)
    assert timeline_offset(half_an_hour_in, mic_session) >= 0
