"""AssemblyAI (#1150): what it is sent, what is left there, and joined clips."""

import array
import asyncio
import wave
from types import SimpleNamespace

import httpx
import pytest

from app.providers import AssemblyAiProvider, ProviderError, transcribe_to_completion
from app.providers.registry import resolve_asr_provider, sniff_asr_provider
from app.services import audio_service, room_recording
from app.services.ai_pricing import lookup_asr_hourly_rate
from app.services.recorded_tracks import Track
from app.services.transcription_losses import TranscriptionLosses
from tests.conformance.stubs import AssemblyAiFake, install_transport, write_silence_wav

URL = "https://api.assemblyai.com"
RATE = 16000


@pytest.fixture(autouse=True)
def _no_waiting(monkeypatch):
    async def at_once(_seconds):
        return None

    monkeypatch.setattr("app.providers.asr.asyncio.sleep", at_once)
    monkeypatch.setattr(audio_service.asyncio, "sleep", at_once)


@pytest.fixture
def audio(tmp_path):
    return write_silence_wav(tmp_path / "a.wav")


def _serve(monkeypatch, **script) -> AssemblyAiFake:
    fake = AssemblyAiFake(**script)
    install_transport(monkeypatch, fake.handler)
    return fake


async def _run(audio, provider=None, **kwargs):
    provider = provider or AssemblyAiProvider(URL, "the-key")
    return await transcribe_to_completion(
        provider, track_id="Alice", audio_path=audio, **kwargs
    )


@pytest.mark.parametrize(
    "url", [URL, "https://api.eu.assemblyai.com", "https://api.assemblyai.com/v2/"]
)
def test_its_address_is_recognised(url):
    assert sniff_asr_provider(url) == "assemblyai"
    assert resolve_asr_provider(url).endpoint_url == url.split("/v2")[0]
    host = httpx.URL(url).host
    assert lookup_asr_hourly_rate(host, "assemblyai-stt-3-7") is not None


def test_a_lookalike_address_is_not():
    assert sniff_asr_provider("https://assemblyai.com.example.org") != "assemblyai"


async def test_what_is_sent(monkeypatch, audio):
    fake = _serve(monkeypatch)
    long_name = "The Order Of The Very Silver Hand"
    result = await _run(audio, vocabulary=("Strahd", long_name, "Barovia"))

    assert fake.uploads[0].content == audio.read_bytes()
    assert {r.headers["authorization"] for r in fake.requests} == {"the-key"}
    assert fake.transcribe_requests[0].json_body == {
        "audio_url": "https://up.invalid/1",
        "speech_models": ["assemblyai-stt-3-7"],
        "disfluencies": False,
        "language_detection": True,
        "language_detection_options": {"on_no_speech_detected": "fallback"},
        "keyterms_prompt": ["Strahd", "Barovia"],
    }
    assert result.language == "en"
    assert [(s.text, s.start, s.end) for s in result.segments] == [
        ("The dragon sleeps.", 0.2, 1.5),
        ("Quietly, now.", 3.0, 4.0),
    ]


async def test_a_known_language_is_not_detected_again(monkeypatch, audio):
    fake = _serve(monkeypatch)
    await _run(audio, language="de")
    body = fake.transcribe_requests[0].json_body
    assert body["language_code"] == "de"
    assert "language_detection" not in body


async def test_the_transcript_is_deleted_there(monkeypatch, audio):
    fake = _serve(monkeypatch)
    await _run(audio)
    assert fake.deleted == ["t1"]


async def test_a_deletion_that_fails_keeps_the_words_and_is_reported(
    monkeypatch, audio, caplog
):
    fake = _serve(monkeypatch, delete_status=500)
    result = await _run(audio)
    assert result.words
    assert fake.deleted == ["t1"] * 3
    assert "couldn't be deleted" in caplog.text


async def test_one_nobody_waits_for_any_more_is_deleted(monkeypatch, audio):
    fake = _serve(monkeypatch, pending=99)
    with pytest.raises(RuntimeError, match="did not complete"):
        await _run(audio, max_polls=2)
    assert fake.deleted == ["t1"]


async def test_one_we_may_no_longer_read_is_deleted(monkeypatch, audio):
    fake = _serve(monkeypatch, poll_answers=[401])
    with pytest.raises(ProviderError):
        await _run(audio)
    assert fake.deleted == ["t1"]


async def test_a_cancelled_run_deletes_too(monkeypatch, audio):
    fake = _serve(monkeypatch, pending=99)

    async def cancelled(_seconds):
        raise asyncio.CancelledError

    monkeypatch.setattr("app.providers.asr.asyncio.sleep", cancelled)
    with pytest.raises(asyncio.CancelledError):
        await _run(audio)
    assert fake.deleted == ["t1"]


async def test_a_question_that_gets_lost_is_asked_again_and_not_paid_twice(
    monkeypatch, audio
):
    fake = _serve(monkeypatch, poll_answers=[httpx.ReadTimeout("slow"), 503, 429])
    result = await _run(audio)
    assert result.words
    assert len(fake.transcribe_requests) == 1


async def test_audio_they_do_not_take_is_never_asked_about(monkeypatch, audio):
    fake = _serve(monkeypatch, upload_status=422)
    with pytest.raises(ProviderError) as excinfo:
        await _run(audio)
    assert excinfo.value.status_code == 422
    assert fake.transcribe_requests == []


async def test_their_failure_is_ours_and_is_deleted_too(monkeypatch, audio):
    fake = _serve(monkeypatch, failure="Audio file could not be decoded")
    with pytest.raises(ProviderError, match="could not be decoded"):
        await _run(audio)
    assert fake.deleted == ["t1"]


async def test_a_room_is_told_apart_by_voice(monkeypatch, audio):
    fake = _serve(
        monkeypatch,
        words=[("Roll", 0, 400), ("it.", 400, 800), ("Nine!", 850, 1350)],
        voices="AAB",
    )
    result = await _run(audio, diarize=True)
    assert fake.transcribe_requests[0].json_body["speaker_labels"] is True
    assert [(s.speaker, s.text) for s in result.segments] == [
        ("A", "Roll it."),
        ("B", "Nine!"),
    ]
    assert [(v["speaker"], v["turns"], v["spread"]) for v in result.speakers] == [
        ("A", 1, None),
        ("B", 1, None),
    ]
    assert result.speakers[0]["seconds"] == pytest.approx(0.8)
    voices = room_recording.number_voices(
        [
            {"start": s.start, "end": s.end, "text": s.text, "speaker": s.speaker}
            for s in result.segments
        ],
        result.speakers,
    )
    assert [v["number"] for v in voices] == [1, 2]


async def test_nobody_is_named_in_a_players_own_track(monkeypatch, audio):
    _serve(monkeypatch, voices="AB")
    result = await _run(audio)
    assert {w.speaker for w in result.words} == {None}
    assert result.speakers == ()
    assert len(result.segments) == 2


# ── Clips joined into one file ───────────────────────────────────────────────


def _track(path, seconds: int) -> Track:
    """Each second of it holds its own number, so a cut can be told by its sound."""
    samples = array.array("h")
    for second in range(seconds):
        samples.extend([second + 1] * RATE)
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(samples.tobytes())
    return Track(path=path, label="Alice", owner_id="111")


def _speech_at(monkeypatch, *spans):
    monkeypatch.setattr(audio_service, "_run_silencedetect", lambda *a: "")
    monkeypatch.setattr(audio_service, "compute_speech_spans", lambda *a: list(spans))


def test_clips_are_written_one_after_the_other(tmp_path):
    track = _track(tmp_path / "t.wav", 60)
    joined = tmp_path / "joined.wav"
    starts = audio_service._join_spans(track.path, [(10.0, 12.0), (50.0, 51.0)], joined)
    assert starts == [0.0, 2.5]
    with wave.open(str(joined), "rb") as audio:
        assert audio.getnframes() == 4 * RATE
        heard = array.array("h", audio.readframes(audio.getnframes()))
    assert [heard[int(at * RATE)] for at in (0.5, 1.5, 2.2, 2.6, 3.7)] == [
        11,
        12,
        0,
        51,
        0,
    ]


async def test_words_come_back_at_their_own_time(monkeypatch, tmp_path):
    track = _track(tmp_path / "t.wav", 60)
    _speech_at(monkeypatch, (10.0, 12.0), (50.0, 51.0))
    # "again" is heard running on into the pause after the first clip.
    fake = _serve(
        monkeypatch,
        words=[("Hello", 100, 600), ("again", 1500, 2200), ("world", 2600, 3100)],
    )
    learnt = []
    segments, total, kept = await audio_service.transcribe_track_vad(
        track,
        URL,
        "k",
        min_silence_ms=500,
        on_language_detected=lambda *a: learnt.append(a),
    )
    assert len(fake.transcribe_requests) == 1
    assert (total, kept) == (60.0, 3.0)
    assert learnt == [("en", 3.0)]
    assert [(s["text"], s["track_owner_id"]) for s in segments] == [
        ("Hello", "111"),
        ("again", "111"),
        ("world", "111"),
    ]
    times = [t for s in segments for t in (s["start"], s["end"])]
    assert times == pytest.approx([10.1, 10.6, 11.5, 12.0, 50.1, 50.6])
    assert segments[2]["words"][0]["start"] == pytest.approx(50.1)


async def test_a_long_evening_is_several_files_in_one_language(monkeypatch, tmp_path):
    track = _track(tmp_path / "t.wav", 60)
    monkeypatch.setattr(audio_service, "_JOINED_MAX_SECONDS", 12.0)
    _speech_at(monkeypatch, (0.0, 10.0), (20.0, 25.0), (30.0, 34.0))
    fake = _serve(monkeypatch, words=[("Hi", 100, 600)])
    segments, _, _ = await audio_service.transcribe_track_vad(
        track, URL, "k", min_silence_ms=500
    )
    assert [s["start"] for s in segments] == pytest.approx([0.1, 20.1])
    bodies = [r.json_body for r in fake.transcribe_requests]
    assert [b.get("language_code") for b in bodies] == [None, "en"]


async def test_a_file_that_fails_loses_its_own_clips(monkeypatch, tmp_path):
    """Thirty clips in one request are one failure and not thirty in a row."""
    track = _track(tmp_path / "t.wav", 60)
    _speech_at(monkeypatch, *[(float(n), n + 0.5) for n in range(30)])
    _serve(monkeypatch, failure="no")
    losses = TranscriptionLosses()
    segments, _, _ = await audio_service.transcribe_track_vad(
        track, URL, "k", min_silence_ms=500, losses=losses
    )
    assert segments == []
    assert losses.as_record()["clips"] == 30


async def test_a_track_nobody_trims_is_sent_whole(monkeypatch, tmp_path):
    track = _track(tmp_path / "t.wav", 5)
    fake = _serve(monkeypatch)
    segments, original, _ = await audio_service.transcribe_with_optional_vad(
        [track], URL, "k", SimpleNamespace(enabled=False)
    )
    assert original is None
    assert len(segments) == 2
    assert fake.uploads[0].content == track.path.read_bytes()
