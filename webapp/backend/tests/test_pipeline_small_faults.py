"""Smaller faults in the recording pipeline (#1628)."""

import json
import wave
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from sqlalchemy import select

from app.models.session import (
    AudioProcessingStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.session_highlight import SessionHighlight
from app.providers.llm import LLMConfig
from app.services import (
    ask_service,
    audio_service,
    highlight_finder,
    lore_writer,
    summary_writer,
    transcription_losses,
)
from app.services import room_recording as rr
from app.services.highlight_finder import HighlightsExtraction
from app.services.recorded_tracks import Track


def _llm(provider: str = "openai", url: str = "http://llm.invalid") -> LLMConfig:
    return LLMConfig(
        endpoint_url=url,
        api_key="k",
        model="m",
        context_tokens=8192,
        provider=provider,
    )


# ── Key moments that can't be read ───────────────────────────────────────────

_TRANSCRIPT = "[00:00:05] Alice: I rolled a natural twenty on the door."


async def _extract(monkeypatch, answer: str) -> HighlightsExtraction:
    monkeypatch.setattr(
        highlight_finder, "generate_structured_text", AsyncMock(return_value=answer)
    )
    return await highlight_finder.extract_highlights(_TRANSCRIPT, "C", None, _llm())


@pytest.mark.parametrize("answer", ["I'm sorry, I can't do that.", ""])
async def test_a_window_that_cannot_be_read_counts_as_failed(monkeypatch, answer):
    result = await _extract(monkeypatch, answer)
    assert (result.highlights, result.failed_windows) == ([], 1)


@pytest.mark.parametrize("answer", ["{}", '{"quotes": [], "moments": []}'])
async def test_a_window_with_nothing_in_it_does_not(monkeypatch, answer):
    result = await _extract(monkeypatch, answer)
    assert (result.highlights, result.failed_windows) == ([], 0)


# ── A long recording with silence trimming off ───────────────────────────────


def _wav(tmp_path, owner: str, seconds: int) -> Track:
    path = tmp_path / f"{owner}.wav"
    with wave.open(str(path), "wb") as out:
        # Eight samples a second: only the length matters here.
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(8)
        out.writeframes(b"\x01\x00" * 8 * seconds)
    return Track(path=path, label=owner.title(), owner_id=owner)


@pytest.fixture
def speech_server(monkeypatch):
    """Every request answered with one line at its start; what was cut is kept."""
    seen = SimpleNamespace(cuts=[], sent=[], silent=set(), refused=set())

    def _cut(src, cuts):
        for start, end, dst in cuts:
            seen.cuts.append((start, end))
            dst.write_bytes(b"x")

    async def _transcribe(track, *args, return_language=False, **kwargs):
        seen.sent.append(track.path.name)
        if track.path.name in seen.refused:
            raise RuntimeError("no")
        segments = (
            []
            if track.owner_id in seen.silent
            else [
                {
                    "start": 5.0,
                    "end": 6.0,
                    "text": "hello",
                    "speaker": track.label,
                    "track_owner_id": track.owner_id,
                }
            ]
        )
        return (segments, "en") if return_language else segments

    monkeypatch.setattr(audio_service, "_cut_segments_batch", _cut)
    monkeypatch.setattr(
        audio_service, "_cut_segment", lambda s, a, b, d: _cut(s, [(a, b, d)])
    )
    monkeypatch.setattr(audio_service, "transcribe_track", _transcribe)
    monkeypatch.setattr(audio_service, "_SPAN_RETRY_BACKOFF_SECONDS", 0)
    return seen


async def test_a_long_track_is_sent_in_windows_that_cover_all_of_it(
    tmp_path, speech_server
):
    track = _wav(tmp_path, "alice", 4000)
    segments = await audio_service.transcribe_session([track], "http://asr.lan")

    cuts = sorted(speech_server.cuts)
    assert cuts == [(0.0, 1800.0), (1798.0, 3598.0), (3596.0, 4000.0)]
    assert [s["start"] for s in segments] == [5.0, 1803.0, 3601.0]
    assert {s["track_owner_id"] for s in segments} == {"alice"}


async def test_a_short_track_is_still_one_request(tmp_path, speech_server):
    track = _wav(tmp_path, "alice", 1800)
    await audio_service.transcribe_session([track], "http://asr.lan")
    assert (speech_server.cuts, speech_server.sent) == ([], ["alice.wav"])


async def test_a_window_that_was_left_out_is_reported(tmp_path, speech_server):
    speech_server.refused = {"alice_2.wav"}
    losses = transcription_losses.TranscriptionLosses()
    vad_off = SimpleNamespace(enabled=False)
    with patch.object(
        audio_service,
        "resolve_asr_provider",
        lambda *a, **k: SimpleNamespace(
            capabilities=SimpleNamespace(
                max_bytes=None, max_audio_seconds=None, needs_chunking=False
            )
        ),
    ):
        segments, *_ = await audio_service.transcribe_with_optional_vad(
            [_wav(tmp_path, "alice", 4000)],
            "http://asr.lan",
            "",
            vad_off,
            losses=losses,
        )
    assert len(segments) == 2
    assert losses.as_record()["spans"] == [[3596.0, 4000.0]]


async def test_too_much_left_out_still_ends_the_run(tmp_path, speech_server):
    speech_server.refused = {"alice_1.wav", "alice_2.wav"}
    with pytest.raises(RuntimeError, match="2 of 3"):
        await audio_service.transcribe_session(
            [_wav(tmp_path, "alice", 4000)], "http://asr.lan"
        )


async def test_a_nearly_silent_player_does_not_fail_everyone(
    tmp_path, speech_server, monkeypatch
):
    """One cough keeps a track; the server finding no words in it is right."""
    speech_server.silent = {"bob"}
    tracks = [_wav(tmp_path, "alice", 100), _wav(tmp_path, "bob", 100)]
    monkeypatch.setattr(
        audio_service,
        "_run_silencedetect",
        lambda *a: "silence_start: 0\nsilence_end: 97 | silence_duration: 97\n",
    )
    segments = await audio_service.transcribe_session(tracks, "http://asr.lan")
    assert {s["track_owner_id"] for s in segments} == {"alice"}


@pytest.mark.parametrize("scan", ["", OSError("no ffmpeg")])
async def test_a_player_who_did_speak_and_came_back_empty_still_does(
    tmp_path, speech_server, monkeypatch, scan
):
    """Leaving them out would credit what they did to someone else (#343)."""
    speech_server.silent = {"bob"}
    tracks = [_wav(tmp_path, "alice", 100), _wav(tmp_path, "bob", 100)]
    monkeypatch.setattr(
        audio_service,
        "_run_silencedetect",
        MagicMock(side_effect=[scan]),
    )
    with pytest.raises(RuntimeError, match="'Bob'"):
        await audio_service.transcribe_session(tracks, "http://asr.lan")


# ── Odd answers from a model ─────────────────────────────────────────────────


async def test_a_title_that_is_not_text_loses_only_itself(monkeypatch):
    answer = json.dumps(
        {
            "suggestions": [
                {"title": 7, "description": "x"},
                {"title": "The Barred Gate", "description": ["x"]},
            ]
        }
    )
    monkeypatch.setattr(
        lore_writer, "generate_structured_text", AsyncMock(return_value=answer)
    )
    titles = await lore_writer.generate_session_titles("ctx", _llm())
    assert titles == [{"title": "The Barred Gate", "description": ""}]


async def test_a_lore_proposal_that_is_not_text_loses_only_itself(monkeypatch):
    answer = json.dumps(
        {
            "proposals": [
                {"title": {"a": 1}, "body": "x"},
                {"title": "Gate", "body": "A barred gate.", "entry_type": 3},
            ]
        }
    )
    monkeypatch.setattr(
        lore_writer, "generate_structured_text", AsyncMock(return_value=answer)
    )
    found = await lore_writer.match_extracts_to_lore(
        [{"title": "Gate", "entry_type": "concept", "description": "d"}], [], _llm()
    )
    assert [(p["title"], p["entry_type"]) for p in found] == [("Gate", "concept")]


_NULL_CHOICE = {"choices": [{"message": {"content": None}, "finish_reason": "stop"}]}


@pytest.mark.parametrize("call", ["summary", "question", "test"])
@pytest.mark.parametrize(
    "provider, payload",
    [
        ("ollama", {"response": None}),
        ("llamacpp", _NULL_CHOICE),
        ("openai", _NULL_CHOICE),
        ("anthropic", {"content": []}),
    ],
)
async def test_an_answer_with_no_text_is_an_empty_one(call, provider, payload):
    async def _post(self, url, **kwargs):
        return httpx.Response(200, json=payload)

    target = _llm(provider)
    with patch.object(httpx.AsyncClient, "post", _post):
        if call == "summary":
            answer = await summary_writer._dispatch_prose(
                "prompt", target=target, system_prompt="system"
            )
        elif call == "question":
            answer = (
                await ask_service.answer_question("prompt", [], "Campaign", target)
            ).text
        else:
            answer = await ask_service.test_llm(target)
    assert answer == ""


# ── A bare .aac file ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "head, expected",
    [
        (b"\xff\xf1\x50\x80", "aac"),
        (b"\xff\xf9\x50\x80", "aac"),
        (b"ID3\x04", "aac"),
        (b"\x00\x00\x00\x20ftypM4A ", "mp4"),
        (b"\xff\xfb\x90\x00", "mp4"),  # MP3 frames are not AAC
        (b"", "mp4"),
    ],
)
def test_a_bare_aac_stream_is_not_opened_as_mp4(tmp_path, head, expected):
    part = tmp_path / "part-001.m4a"
    part.write_bytes(head)
    assert rr.input_format(part) == expected


def test_only_an_mp4_part_can_turn_out_to_be_aac(tmp_path):
    part = tmp_path / "part-001.mp3"
    part.write_bytes(b"ID3\x04")
    assert rr.input_format(part) == "mp3"


# ── The summary outlives a failed quote board ────────────────────────────────


async def test_quotes_that_cannot_be_saved_do_not_take_the_summary_with_them(
    db, campaign, gm_user, same_task_session
):
    s = Session(
        campaign_id=campaign.id,
        title="Room",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        recording_source="room",
        audio_processing_status=AudioProcessingStatus.processing,
        transcript="[00:00:01] GM: You enter",
        transcript_updated_at=datetime.now(timezone.utc),
        voices_named_at=datetime.now(timezone.utc),
    )
    db.add(s)
    await db.flush()
    # PostgreSQL takes no NUL in text, so this row is refused.
    bad = {"kind": "moment", "speaker": None, "text": "You\x00 enter"}
    from app.tasks import room_tasks

    with (
        patch(
            "app.services.settings_service.get_llm_config",
            AsyncMock(return_value=_llm()),
        ),
        patch(
            "app.services.settings_service.get_whisper_config",
            AsyncMock(return_value=None),
        ),
        patch(
            "app.services.summary_writer.summarise",
            AsyncMock(return_value="The party entered the cave."),
        ),
        patch(
            "app.services.highlight_finder.extract_highlights",
            AsyncMock(return_value=HighlightsExtraction(highlights=[bad])),
        ),
        patch(
            "app.services.highlight_finder.anchor_highlights",
            lambda found, segments: (found, SimpleNamespace(total=0)),
        ),
        patch(
            "app.services.summary_events.on_session_summary_available",
            MagicMock(return_value=[]),
        ),
        patch("app.services.post_session_tasks.record_fanout", AsyncMock()),
        patch(
            "app.tasks.fact_tasks.suggest_fact_changes",
            SimpleNamespace(delay=MagicMock()),
        ),
    ):
        await room_tasks._run_summarise_session(
            SimpleNamespace(request=SimpleNamespace(retries=0)), str(s.id)
        )

    await db.refresh(s)
    assert s.summary == "The party entered the cave."
    assert s.audio_processing_status == AudioProcessingStatus.ready
    rows = await db.execute(
        select(SessionHighlight).where(SessionHighlight.session_id == s.id)
    )
    assert rows.scalars().all() == []
