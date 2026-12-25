"""Words travel the pipeline without anything branching on them (#352).

#350 normalised every provider onto word-level timings and then had nothing to
do with them: on the bundled server they were interpolated from segments, so
consuming them downstream would have dressed an estimate up as a measurement.
#352 makes them real on the default provider, and this is the path they take.

The property under test is that they *travel* — the transcript renderer, the
merge, the overlap marking and the coverage checks are all untouched, and a word
list rides along on each segment dict for the two consumers that want it
(highlight anchoring, and the persisted rows). The one place that must not
merely pass them through is the VAD path, which re-frames every timestamp.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from app.services import audio_service
from app.services.audio_service import (
    _offset_segments,
    transcribe_track,
    transcribe_with_optional_vad,
    words_as_dicts,
)
from app.services.recorded_tracks import Track
from app.services.transcript_assembly import merge_attributed_transcript

V2_HEALTH = {
    "status": "ok",
    "model_loaded": True,
    "api_version": 2,
    "capabilities": {
        "word_timestamps": True,
        "initial_prompt": True,
        "vad": True,
        "alignment": True,
        "concurrency_limit": 1,
    },
}
V1_HEALTH = {"status": "ok", "model_loaded": True}

V2_BODY = {
    "api_version": 2,
    "language": "en",
    "segments": [
        {
            "start": 0.0,
            "end": 2.0,
            "text": "we open the door",
            "speaker": "SPEAKER_00",
            "words": [
                {"word": "we", "start": 0.0, "end": 0.3, "score": 0.9},
                {"word": "open", "start": 0.3, "end": 0.9, "score": 0.9},
                {"word": "the", "start": 0.9, "end": 1.2, "score": 0.8},
                {"word": "door", "start": 1.2, "end": 2.0, "score": 0.9},
            ],
        }
    ],
}

V1_BODY = {
    "language": "en",
    "segments": [{"start": 0.0, "end": 2.0, "text": "we open the door"}],
}


def _install(monkeypatch, health, body):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/health"):
            return httpx.Response(200, json=health)
        return httpx.Response(200, json=body)

    class _Mocked(httpx.AsyncClient):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(handler)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", _Mocked)


def _track(tmp_path: Path, owner_id: str = "111", label: str = "Kira") -> Track:
    path = tmp_path / f"{owner_id}.wav"
    path.write_bytes(b"RIFF....WAVEfmt ")
    return Track(path=path, label=label, owner_id=owner_id)


# ── Out of the adapter and onto the segment dict ──────────────────────────────


@pytest.mark.real_asr_probe
async def test_a_measured_track_carries_its_words(tmp_path, monkeypatch):
    _install(monkeypatch, V2_HEALTH, V2_BODY)

    segments = await transcribe_track(_track(tmp_path), "http://asr.lan:9000")

    assert segments[0]["words"] == [
        {"word": "we", "start": 0.0, "end": 0.3, "interpolated": False},
        {"word": "open", "start": 0.3, "end": 0.9, "interpolated": False},
        {"word": "the", "start": 0.9, "end": 1.2, "interpolated": False},
        {"word": "door", "start": 1.2, "end": 2.0, "interpolated": False},
    ]
    # The rest of the dict is exactly what it always was.
    assert segments[0]["speaker"] == "Kira"
    assert segments[0]["track_owner_id"] == "111"
    assert segments[0]["text"] == "we open the door"


@pytest.mark.real_asr_probe
async def test_a_v1_track_carries_words_too_and_says_they_are_estimates(
    tmp_path, monkeypatch
):
    """No branch downstream: every provider fills the key.

    The difference between the servers is in ``interpolated``, not in whether
    the key is there — which is what lets ``anchor_highlights`` ask one question
    instead of asking which provider ran.
    """
    _install(monkeypatch, V1_HEALTH, V1_BODY)

    segments = await transcribe_track(_track(tmp_path), "http://asr.lan:9000")

    words = segments[0]["words"]
    assert [w["word"] for w in words] == ["we", "open", "the", "door"]
    assert all(w["interpolated"] for w in words)
    assert words[0]["start"] == 0.0
    assert words[-1]["end"] == 2.0


def test_words_as_dicts_keeps_four_keys_and_no_confidence():
    from app.providers.asr import Word

    out = words_as_dicts([Word("hi", 0.0, 0.5, confidence=0.93, interpolated=False)])

    assert out == [{"word": "hi", "start": 0.0, "end": 0.5, "interpolated": False}]


# ── The VAD path re-frames them ───────────────────────────────────────────────


def test_offset_segments_shifts_word_times_with_the_segment():
    """A word left in span-relative time is worse than no word at all.

    It would be a *measured* timestamp pointing at the wrong moment, and nothing
    would mark it wrong — unlike an interpolated one, which at least says so.
    """
    segs = [
        {
            "start": 0.6,
            "end": 2.6,
            "text": "hi there",
            "speaker": "Alice",
            "words": [
                {"word": "hi", "start": 0.6, "end": 1.2, "interpolated": False},
                {"word": "there", "start": 1.2, "end": 2.6, "interpolated": True},
            ],
        }
    ]

    out = _offset_segments(segs, 120.0)

    assert out[0]["start"] == pytest.approx(120.6)
    assert out[0]["words"][0]["start"] == pytest.approx(120.6)
    assert out[0]["words"][0]["end"] == pytest.approx(121.2)
    assert out[0]["words"][1]["start"] == pytest.approx(121.2)
    assert out[0]["words"][1]["end"] == pytest.approx(122.6)
    # Flags ride along untouched, and the input is not mutated.
    assert out[0]["words"][1]["interpolated"] is True
    assert segs[0]["words"][0]["start"] == 0.6


def test_offset_segments_tolerates_a_segment_with_no_words():
    out = _offset_segments([{"start": 1.0, "end": 2.0, "text": "x"}], 5.0)
    assert out[0]["start"] == 6.0
    assert "words" not in out[0]


@pytest.mark.real_asr_probe
async def test_a_vad_span_at_two_minutes_yields_words_at_two_minutes(
    tmp_path, monkeypatch
):
    """End to end on the default path — VAD is on by default (#323).

    The span is cut at 120 s and transcribed as its own file starting at zero,
    so every word in it comes back needing the same +120 the segment gets.
    """
    _install(monkeypatch, V2_HEALTH, V2_BODY)
    monkeypatch.setattr(audio_service, "_wav_duration_seconds", lambda p: 300.0)
    monkeypatch.setattr(audio_service, "_run_silencedetect", lambda *a, **k: "")
    monkeypatch.setattr(audio_service, "parse_silencedetect", lambda *a, **k: [])
    monkeypatch.setattr(
        audio_service, "compute_speech_spans", lambda *a, **k: [(120.0, 140.0)]
    )
    monkeypatch.setattr(
        audio_service,
        "_cut_segment",
        lambda src, start, end, dst: Path(dst).write_bytes(b"RIFF....WAVEfmt "),
    )

    segments, _, _ = await transcribe_with_optional_vad(
        [_track(tmp_path)],
        "http://asr.lan:9000",
        "",
        SimpleNamespace(enabled=True, min_silence_ms=800, noise_floor_db=-35),
    )

    assert segments[0]["start"] == pytest.approx(120.0)
    assert [w["start"] for w in segments[0]["words"]] == pytest.approx(
        [120.0, 120.3, 120.9, 121.2]
    )
    assert [w["end"] for w in segments[0]["words"]] == pytest.approx(
        [120.3, 120.9, 121.2, 122.0]
    )


# ── Nothing else changes ──────────────────────────────────────────────────────


def test_the_rendered_transcript_ignores_words_entirely():
    """The line format is a data contract (beat evidence parses it back).

    Words riding along on the segment dicts must not reach it.
    """
    plain = [
        {"start": 5.0, "end": 6.0, "text": "I roll.", "speaker": "Kira"},
        {"start": 7.0, "end": 8.0, "text": "You miss.", "speaker": "GM"},
    ]
    with_words = [
        {**seg, "words": [{"word": "x", "start": 5.0, "end": 6.0}]} for seg in plain
    ]

    assert merge_attributed_transcript(with_words) == merge_attributed_transcript(plain)
