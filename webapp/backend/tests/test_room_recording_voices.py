"""Naming the voices of a room recording, and erasing a member from them (#1541)."""

from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.config import settings
from app.models.platform_link import PlatformLink, PlatformType
from app.models.room_recording import SessionVoice
from app.models.session import (
    AudioProcessingStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.session_highlight import HighlightKind, SessionHighlight
from app.models.session_summary_version import SessionSummaryVersion  # noqa: F401
from app.models.session_transcript_version import SessionTranscriptVersion
from app.models.transcript_segment import TranscriptSegment
from app.services import room_recording as rr
from app.services import transcript_versions
from app.tasks.erasure_tasks import count_member_erasure, run_member_erasure

DISCORD_ID = "555000111"


@pytest.fixture(autouse=True)
def audio_root(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "audio_temp_dir", str(tmp_path))
    return tmp_path


@pytest.fixture
def queued():
    with patch("app.routers.room_recording.enqueue", new=AsyncMock()) as mock:
        yield mock


def row(session, seq, voice, start, end, text):
    return TranscriptSegment(
        session_id=session.id,
        seq=seq,
        track_owner_id=f"voice-{voice}",
        speaker_label=f"Voice {voice}",
        start_seconds=start,
        end_seconds=end,
        text=text,
        voice_number=voice,
    )


@pytest_asyncio.fixture
async def named_session(db, campaign_with_player, gm_user, player_user) -> Session:
    """A transcribed room recording, four voices, nothing named."""
    s = Session(
        campaign_id=campaign_with_player.id,
        title="Room",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        recording_source="room",
        audio_processing_status=AudioProcessingStatus.ready,
        transcript="placeholder",
        transcript_updated_at=datetime.now(timezone.utc),
    )
    db.add(s)
    await db.flush()
    db.add_all(
        [
            row(s, 0, 1, 0, 4, "You enter the cave"),
            row(s, 1, 2, 5, 8, "secret plan words"),
            row(s, 2, 1, 9, 12, "A bat flies out"),
            row(s, 3, 3, 13, 14, "cough cough"),
            row(s, 4, 4, 15, 18, "we argue loudly"),
            row(s, 5, 4, 19, 22, "second argument"),
        ]
    )
    for n, text in (
        (1, "You enter the cave"),
        (2, "secret plan words"),
        (3, "cough"),
        (4, "we argue loudly"),
    ):
        db.add(
            SessionVoice(
                session_id=s.id,
                number=n,
                label=f"SPEAKER_0{n}",
                seconds=10.0 - n,
                turns=2,
                spread=0.5 if n == 4 else 0.1,
                may_be_several=n == 4,
                clips=[{"start": 5.0, "end": 8.0, "text": text}],
            )
        )
    await db.flush()
    return s


def voices_url(s):
    return f"/api/sessions/{s.id}/voices"


async def lines(db, s):
    return {
        r.seq: (r.speaker_label, r.track_owner_id, r.text)
        for r in (
            await db.execute(
                select(TranscriptSegment).where(TranscriptSegment.session_id == s.id)
            )
        ).scalars()
    }


async def test_get_lists_the_voices_without_a_name(gm_client, named_session):
    r = await gm_client.get(voices_url(named_session))
    assert r.status_code == 200
    body = r.json()
    assert [v["number"] for v in body["voices"]] == [1, 2, 3, 4]
    assert body["voices"][3]["may_be_several"] is True
    assert body["voices"][0]["assignment"] is None
    assert body["named_at"] is None and body["can_write"] is True


async def test_save_for_later_stores_names_and_changes_no_line(
    gm_client, named_session, player_user, db
):
    r = await gm_client.put(
        voices_url(named_session),
        json={
            "voices": [
                {"number": 2, "assignment": "member", "user_id": str(player_user.id)}
            ]
        },
    )
    assert r.status_code == 200
    assert r.json()["voices"][1]["user_id"] == str(player_user.id)
    assert (await lines(db, named_session))[1][0] == "Voice 2"


async def test_a_member_must_belong_to_the_campaign_and_only_members_have_a_user(
    gm_client, named_session, admin_user
):
    bad = await gm_client.put(
        voices_url(named_session),
        json={
            "voices": [
                {"number": 1, "assignment": "member", "user_id": str(admin_user.id)}
            ]
        },
    )
    assert bad.status_code == 422
    bad = await gm_client.put(
        voices_url(named_session),
        json={
            "voices": [
                {"number": 1, "assignment": "guest", "user_id": str(admin_user.id)}
            ]
        },
    )
    assert bad.status_code == 422
    bad = await gm_client.put(
        voices_url(named_session),
        json={"voices": [{"number": 9, "assignment": "guest"}]},
    )
    assert bad.status_code == 422


async def test_write_summary_applies_the_names_rebuilds_the_transcript_and_queues(
    gm_client, named_session, player_user, gm_user, db, queued
):
    payload = {
        "voices": [
            {"number": 1, "assignment": "member", "user_id": str(gm_user.id)},
            {"number": 2, "assignment": "member", "user_id": str(player_user.id)},
            {"number": 3, "assignment": "noise"},
            {"number": 4, "assignment": "several"},
        ]
    }
    r = await gm_client.post(f"{voices_url(named_session)}/write-summary", json=payload)
    assert r.status_code == 202 and r.json() == {"status": "summarising"}
    queued.assert_awaited_once()

    got = await lines(db, named_session)
    assert got[0][0] == "GM" and got[2][0] == "GM"
    assert got[1][0] == player_user.display_name  # no character: the account's name
    assert not any("cough" in v[2] for v in got.values())  # noise removed
    assert got[3][0] == "Voice 4" and got[4][0] == "Voice 4"  # several keep Voice N

    await db.refresh(named_session)
    assert named_session.voices_named_at is not None
    assert named_session.audio_processing_status == AudioProcessingStatus.processing
    assert "GM: You enter the cave" in named_session.transcript
    assert "cough" not in named_session.transcript
    versions = (
        (
            await db.execute(
                select(SessionTranscriptVersion).where(
                    SessionTranscriptVersion.session_id == named_session.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert [v.source for v in versions] == ["gm_edit"]
    # Another write while the summary is being written is refused.
    again = await gm_client.post(
        f"{voices_url(named_session)}/write-summary", json=payload
    )
    assert again.status_code == 409


async def test_a_guest_is_called_guest(gm_client, named_session, db, queued):
    await gm_client.post(
        f"{voices_url(named_session)}/write-summary",
        json={"voices": [{"number": 2, "assignment": "guest"}]},
    )
    got = await lines(db, named_session)
    assert got[1][0] == "Guest" and got[1][1] == "guest"
    # A voice not named keeps its number.
    assert got[0][0] == "Voice 1"


async def test_naming_again_after_noise_brings_the_lines_back(
    gm_client, named_session, db, queued
):
    await gm_client.post(
        f"{voices_url(named_session)}/write-summary",
        json={"voices": [{"number": 3, "assignment": "noise"}]},
    )
    assert not any("cough" in v[2] for v in (await lines(db, named_session)).values())
    named_session.audio_processing_status = AudioProcessingStatus.ready
    await db.flush()
    await gm_client.post(
        f"{voices_url(named_session)}/write-summary",
        json={"voices": [{"number": 3, "assignment": "guest"}]},
    )
    assert any(
        v[0] == "Guest" and v[2] == "cough cough"
        for v in (await lines(db, named_session)).values()
    )


async def test_no_names_after_approval(gm_client, named_session, db, queued):
    named_session.content_approved_at = datetime.now(timezone.utc)
    await db.flush()
    assert (
        await gm_client.put(voices_url(named_session), json={"voices": []})
    ).status_code == 409
    r = await gm_client.post(
        f"{voices_url(named_session)}/write-summary", json={"voices": []}
    )
    assert r.status_code == 409
    queued.assert_not_awaited()


async def test_a_line_of_a_several_voice_can_be_named_on_its_own(
    gm_client, named_session, player_user, db, queued
):
    await gm_client.post(
        f"{voices_url(named_session)}/write-summary",
        json={"voices": [{"number": 4, "assignment": "several"}]},
    )
    named_session.audio_processing_status = AudioProcessingStatus.ready
    await db.flush()
    r = await gm_client.patch(
        f"/api/sessions/{named_session.id}/transcript-segments/4",
        json={"assignment": "member", "user_id": str(player_user.id)},
    )
    assert r.status_code == 200, r.text
    assert r.json()["speaker"] == player_user.display_name
    await db.refresh(named_session)
    assert f"{player_user.display_name}: we argue loudly" in named_session.transcript
    assert "Voice 4: second argument" in named_session.transcript
    # Saving again with the voice still "several" keeps what was named by hand.
    await gm_client.post(
        f"{voices_url(named_session)}/write-summary",
        json={"voices": [{"number": 4, "assignment": "several"}]},
    )
    assert (await lines(db, named_session))[4][0] == player_user.display_name
    # A line of a voice that is not several is refused.
    bad = await gm_client.patch(
        f"/api/sessions/{named_session.id}/transcript-segments/0",
        json={"assignment": "guest"},
    )
    assert bad.status_code == 409


async def test_a_line_cant_be_named_as_an_erased_member(
    gm_client, named_session, player_user, db, queued
):
    await gm_client.post(
        f"{voices_url(named_session)}/write-summary",
        json={"voices": [{"number": 4, "assignment": "several"}]},
    )
    named_session.audio_processing_status = AudioProcessingStatus.ready
    named_session.erasure_notes = [{"member_user_id": str(player_user.id)}]
    await db.flush()
    r = await gm_client.patch(
        f"/api/sessions/{named_session.id}/transcript-segments/4",
        json={"assignment": "member", "user_id": str(player_user.id)},
    )
    assert r.status_code == 409
    assert "erased" in r.json()["detail"]
    assert (await lines(db, named_session))[4][0] == "Voice 4"


async def test_a_clip_is_cut_from_the_joined_wav(gm_client, named_session, audio_root):
    joined = rr.joined_path(named_session.id)
    joined.parent.mkdir(parents=True)
    joined.write_bytes(b"RIFF")
    with patch.object(rr, "cut_clip", return_value=b"MP3DATA") as cut:
        r = await gm_client.get(f"{voices_url(named_session)}/2/clips/0")
    assert r.status_code == 200
    assert r.headers["content-type"] == "audio/mpeg" and r.content == b"MP3DATA"
    assert cut.call_args.args[1:] == (5.0, 8.0)
    missing = await gm_client.get(f"{voices_url(named_session)}/2/clips/5")
    assert missing.status_code == 404


async def test_a_clip_is_404_when_the_audio_is_gone(gm_client, named_session):
    r = await gm_client.get(f"{voices_url(named_session)}/1/clips/0")
    assert r.status_code == 404
    assert "gone" in r.json()["detail"]


@pytest.mark.skipif(__import__("shutil").which("ffmpeg") is None, reason="needs ffmpeg")
def test_ffmpeg_joins_and_cuts(tmp_path):
    import subprocess

    a, b = tmp_path / "a.wav", tmp_path / "b.wav"
    for path, freq in ((a, 440), (b, 880)):
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-y",
                "-f",
                "lavfi",
                "-i",
                f"sine=frequency={freq}:duration=2",
                str(path),
            ],
            capture_output=True,
            check=True,
        )
    out = tmp_path / "room.wav"
    rr.join_parts([a, b], out)
    from app.providers.asr import audio_duration_seconds

    assert 3.9 < audio_duration_seconds(out) < 4.1
    assert len(rr.cut_clip(out, 1.0, 3.0)) > 100


# ── Erasing a member from the voices (D94) ───────────────────────────────────


async def _linked(db, player_user):
    db.add(
        PlatformLink(
            user_id=player_user.id,
            platform=PlatformType.discord,
            platform_user_id=DISCORD_ID,
            verified_at=datetime.now(timezone.utc),
        )
    )
    await db.flush()


async def test_an_erased_members_stashed_lines_and_clips_do_not_come_back(
    gm_client, named_session, player_user, db, queued, campaign_with_player
):
    await _linked(db, player_user)
    member = {"number": 2, "assignment": "member", "user_id": str(player_user.id)}
    await gm_client.post(
        f"{voices_url(named_session)}/write-summary", json={"voices": [member]}
    )
    assert (await lines(db, named_session))[1][1] == DISCORD_ID

    # The GM then calls that voice noise: its lines are put aside.
    named_session.audio_processing_status = AudioProcessingStatus.ready
    await db.flush()
    await gm_client.post(
        f"{voices_url(named_session)}/write-summary",
        json={"voices": [{"number": 2, "assignment": "noise"}]},
    )
    voice = await db.scalar(
        select(SessionVoice).where(
            SessionVoice.session_id == named_session.id, SessionVoice.number == 2
        )
    )
    assert voice.removed_lines[0]["text"] == "secret plan words"
    assert voice.removed_lines[0]["track_owner_id"] == DISCORD_ID

    await run_member_erasure(db, campaign_with_player.id, player_user.id)

    await db.refresh(voice)
    assert "secret" not in str(voice.removed_lines)
    assert voice.clips == []  # the clip's text is their words, its audio their voice
    await db.refresh(named_session)
    assert named_session.erasure_notes

    # Renaming the voice cannot bring their words back.
    named_session.audio_processing_status = AudioProcessingStatus.ready
    await db.flush()
    await gm_client.post(
        f"{voices_url(named_session)}/write-summary",
        json={"voices": [{"number": 2, "assignment": "guest"}]},
    )
    await db.refresh(named_session)
    assert "secret" not in (named_session.transcript or "")
    assert all("secret" not in v[2] for v in (await lines(db, named_session)).values())
    await db.refresh(voice)
    assert voice.removed_lines is None


async def test_an_erased_members_clip_text_is_gone_while_their_voice_is_named(
    gm_client, named_session, player_user, db, queued, campaign_with_player
):
    await _linked(db, player_user)
    await gm_client.post(
        f"{voices_url(named_session)}/write-summary",
        json={
            "voices": [
                {"number": 2, "assignment": "member", "user_id": str(player_user.id)}
            ]
        },
    )
    await run_member_erasure(db, campaign_with_player.id, player_user.id)
    got = (await gm_client.get(voices_url(named_session))).json()
    voice2 = next(v for v in got["voices"] if v["number"] == 2)
    assert voice2["clips"] == []
    assert "secret" not in str(got)
    rows = await lines(db, named_session)
    assert rows[1][2] == "[removed]"


async def test_erasing_a_member_named_in_a_room_recording_deletes_its_audio(
    gm_client, named_session, player_user, db, queued, campaign_with_player, audio_root
):
    """One mixed track can't lose one voice, so the recording's audio goes,
    as the member's own track would for Discord. The transcript stays."""
    await _linked(db, player_user)
    await gm_client.post(
        f"{voices_url(named_session)}/write-summary",
        json={
            "voices": [
                {"number": 2, "assignment": "member", "user_id": str(player_user.id)}
            ]
        },
    )
    folder = rr.room_dir(named_session.id)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "part-001.webm").write_bytes(b"x")
    (folder / "room.wav").write_bytes(b"x")

    counts = await run_member_erasure(db, campaign_with_player.id, player_user.id)

    assert counts["wavs_deleted"] == 2
    assert list(folder.iterdir()) == []
    await db.refresh(named_session)
    assert named_session.transcript


@pytest.mark.parametrize("linked", [True, False])
async def test_the_rooms_audio_is_counted_and_the_session_says_it_has_gone(
    linked,
    gm_client,
    named_session,
    player_user,
    db,
    queued,
    campaign_with_player,
    audio_root,
):
    """The whole table's recording goes for one voice in it, so the count says
    so first, and the session stops offering a recording it no longer has
    (#1584). A player without Discord is found by the voice alone, and so are
    their quotes and their words in earlier versions (#1583)."""
    if linked:
        await _linked(db, player_user)
    await gm_client.post(
        f"{voices_url(named_session)}/write-summary",
        json={
            "voices": [
                {"number": 2, "assignment": "member", "user_id": str(player_user.id)}
            ]
        },
    )
    folder = rr.room_dir(named_session.id)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "room.wav").write_bytes(b"x")
    named_session.audio_processing_status = AudioProcessingStatus.ready
    named_session.audio_file_path = str(folder)
    await db.flush()
    label = (await lines(db, named_session))[1][0]
    await transcript_versions.record(
        db,
        named_session,
        source="gm_edit",
        text=f"[00:00:05] {label}: secret plan words",
    )
    quote = SessionHighlight(
        session_id=named_session.id,
        campaign_id=campaign_with_player.id,
        kind=HighlightKind.quote,
        speaker=label,
        text="secret plan words",
    )
    db.add(quote)
    await db.flush()
    args = (db, campaign_with_player.id, player_user.id)

    count = await count_member_erasure(*args)
    result = await run_member_erasure(*args)

    assert count["room_recordings"] == 1 and count["quotes"] == 1
    assert result["wavs_deleted"] == 1
    await db.refresh(named_session)
    assert named_session.audio_processing_status == AudioProcessingStatus.approved
    assert named_session.audio_deleted_at and named_session.audio_file_path is None
    assert "secret" not in named_session.transcript
    for version in await transcript_versions.list_for_session(db, named_session.id):
        assert "secret" not in version.text
    assert (
        await db.scalar(
            select(SessionHighlight.id).where(
                SessionHighlight.session_id == named_session.id
            )
        )
        is None
    )
    assert (await count_member_erasure(*args))["room_recordings"] == 0


async def test_erasing_a_member_not_in_a_room_recording_keeps_its_audio(
    gm_client, named_session, player_user, db, queued, campaign_with_player, gm_user
):
    """Voice 2 is the GM's; erasing the player leaves the recording alone."""
    await gm_client.post(
        f"{voices_url(named_session)}/write-summary",
        json={
            "voices": [
                {"number": 2, "assignment": "member", "user_id": str(gm_user.id)}
            ]
        },
    )
    folder = rr.room_dir(named_session.id)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "room.wav").write_bytes(b"x")
    await run_member_erasure(db, campaign_with_player.id, player_user.id)
    assert (folder / "room.wav").exists()


async def test_a_voices_lines_are_listed_with_who_each_is_named_as(
    gm_client, named_session, player_user, db, queued
):
    """The transcript's per-line picker (#1541): a several voice's lines, in
    order, each with its own naming, and null puts one back to Voice N."""
    await gm_client.post(
        f"{voices_url(named_session)}/write-summary",
        json={"voices": [{"number": 4, "assignment": "several"}]},
    )
    named_session.audio_processing_status = AudioProcessingStatus.ready
    await db.flush()
    seg_url = f"/api/sessions/{named_session.id}/transcript-segments"
    await gm_client.patch(
        f"{seg_url}/4", json={"assignment": "member", "user_id": str(player_user.id)}
    )
    listed = await gm_client.get(seg_url, params={"voice": 4})
    assert listed.status_code == 200, listed.text
    segs = listed.json()["segments"]
    assert [s["seq"] for s in segs] == sorted(s["seq"] for s in segs)
    first = next(s for s in segs if s["seq"] == 4)
    assert first["assignment"] == "member" and first["user_id"] == str(player_user.id)
    assert all(s["assignment"] is None for s in segs if s["seq"] != 4)

    back = await gm_client.patch(f"{seg_url}/4", json={"assignment": None})
    assert back.status_code == 200, back.text
    assert back.json()["speaker"] == "Voice 4"
    again = (await gm_client.get(seg_url, params={"voice": 4})).json()["segments"]
    assert next(s for s in again if s["seq"] == 4)["assignment"] is None


async def test_the_session_says_where_its_recording_came_from(
    gm_client, named_session, db, queued
):
    body = (await gm_client.get(f"/api/sessions/{named_session.id}")).json()
    assert body["recording_source"] == "room"
    assert body["voices_named_at"] is None
    await gm_client.post(
        f"{voices_url(named_session)}/write-summary",
        json={"voices": [{"number": 2, "assignment": "guest"}]},
    )
    body = (await gm_client.get(f"/api/sessions/{named_session.id}")).json()
    assert body["voices_named_at"] is not None


async def test_erasure_takes_the_members_name_off_their_voice(
    gm_client, named_session, player_user, db, queued, campaign_with_player
):
    await _linked(db, player_user)
    await gm_client.post(
        f"{voices_url(named_session)}/write-summary",
        json={
            "voices": [
                {"number": 2, "assignment": "member", "user_id": str(player_user.id)}
            ]
        },
    )
    await run_member_erasure(db, campaign_with_player.id, player_user.id)
    got = (await gm_client.get(voices_url(named_session))).json()
    voice2 = next(v for v in got["voices"] if v["number"] == 2)
    assert voice2["assignment"] is None and voice2["user_id"] is None


async def test_voices_and_clips_are_held_back_while_the_transcript_is_in_the_bin(
    gm_client, named_session, db
):
    named_session.transcript_trashed_at = datetime.now(timezone.utc)
    await db.flush()
    assert (await gm_client.get(voices_url(named_session))).status_code == 409
    assert (
        await gm_client.get(f"{voices_url(named_session)}/1/clips/0")
    ).status_code == 404


# ── Naming the voices again (#1610) ──────────────────────────────────────────


async def write(client, db, session, voices):
    """ "Write the summary" with *voices*, as if the last run had finished."""
    session.audio_processing_status = AudioProcessingStatus.ready
    await db.flush()
    r = await client.post(
        f"{voices_url(session)}/write-summary", json={"voices": voices}
    )
    assert r.status_code in (200, 202), r.text
    await db.refresh(session)


async def name_line(client, db, session, seq, body):
    session.audio_processing_status = AudioProcessingStatus.ready
    await db.flush()
    r = await client.patch(
        f"/api/sessions/{session.id}/transcript-segments/{seq}", json=body
    )
    assert r.status_code == 200, r.text
    await db.refresh(session)


async def test_a_line_taken_out_as_noise_stays_out_when_the_voices_are_named_again(
    gm_client, db, named_session, queued
):
    several = [{"number": 4, "assignment": "several"}]
    await write(gm_client, db, named_session, several)
    await name_line(gm_client, db, named_session, 5, {"assignment": "noise"})
    assert "second argument" not in named_session.transcript

    await write(gm_client, db, named_session, several)
    assert "second argument" not in named_session.transcript
    assert "we argue loudly" in named_session.transcript


async def test_a_voice_that_turns_out_to_be_several_people_loses_its_old_name(
    gm_client, db, named_session, queued, player_user
):
    member = {"number": 4, "assignment": "member", "user_id": str(player_user.id)}
    await write(gm_client, db, named_session, [member])
    old_name = (await lines(db, named_session))[4][0]
    assert old_name != "Voice 4"

    several = [{"number": 4, "assignment": "several"}]
    named_session.audio_processing_status = AudioProcessingStatus.ready
    await db.flush()
    r = await gm_client.put(voices_url(named_session), json={"voices": several})
    assert r.status_code == 200, r.text
    await write(gm_client, db, named_session, several)

    now = await lines(db, named_session)
    assert old_name not in {now[4][0], now[5][0]}


async def test_a_correction_to_the_transcript_outlives_naming_the_voices_again(
    gm_client, db, named_session, queued
):
    guest = [{"number": 1, "assignment": "guest"}]
    await write(gm_client, db, named_session, guest)
    r = await gm_client.patch(
        f"/api/sessions/{named_session.id}",
        json={"transcript": named_session.transcript.replace("bat", "wyvern")},
    )
    assert r.status_code == 200, r.text

    await write(gm_client, db, named_session, guest)
    assert "A wyvern flies out" in named_session.transcript


async def test_naming_lines_one_by_one_does_not_push_out_the_original_transcript(
    gm_client, db, named_session, queued, gm_user
):
    """Only five versions are kept, and each line named used to take one."""
    named_session.transcript = "[00:00:00] Voice 1: ORIGINAL"
    await transcript_versions.record(db, named_session, source="pipeline")
    await write(gm_client, db, named_session, [{"number": 4, "assignment": "several"}])
    guest = {"assignment": "guest"}
    member = {"assignment": "member", "user_id": str(gm_user.id)}
    for body in (guest, member, guest):
        for seq in (4, 5):
            await name_line(gm_client, db, named_session, seq, body)

    kept = await db.scalars(
        select(SessionTranscriptVersion.text).where(
            SessionTranscriptVersion.session_id == named_session.id
        )
    )
    assert any("ORIGINAL" in text for text in kept)


async def test_a_read_only_campaign_lets_the_voices_be_named_once(
    gm_client, db, named_session, queued
):
    """Naming them finishes the recording; naming them again is a change (#1143)."""
    from app.services import campaign_access

    await campaign_access.set_read_only(db, named_session.campaign_id, "Read-only.")
    several = [{"number": 4, "assignment": "several"}]
    await write(gm_client, db, named_session, several)

    named_session.audio_processing_status = AudioProcessingStatus.ready
    await db.flush()
    url = voices_url(named_session)
    again = [
        await gm_client.post(f"{url}/write-summary", json={"voices": several}),
        await gm_client.put(url, json={"voices": several}),
        await gm_client.patch(
            f"/api/sessions/{named_session.id}/transcript-segments/3",
            json={"assignment": "guest"},
        ),
    ]
    assert [r.status_code for r in again] == [403, 403, 403], [r.text for r in again]

    # A summary that failed hasn't been written yet.
    named_session.audio_processing_status = AudioProcessingStatus.failed
    await db.flush()
    r = await gm_client.post(f"{url}/write-summary", json={"voices": several})
    assert r.status_code == 202, r.text
