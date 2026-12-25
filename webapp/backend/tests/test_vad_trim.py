"""Tests for VAD silence trimming before transcription (issue #101).

The critical property is that the VAD path produces a merged transcript that is
indistinguishable from the untrimmed path — same ordering, same session-relative
timings, same speaker attribution.  ffmpeg/silencedetect and the Whisper HTTP
calls are mocked; no real audio or Whisper server is required.
"""

from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import audio_service, settings_service
from app.services.audio_service import (
    compute_speech_spans,
    parse_silencedetect,
    transcribe_session_vad,
    transcribe_with_optional_vad,
    _offset_segments,
)
from app.services.recorded_tracks import Track
from app.services.transcript_assembly import merge_attributed_transcript
from app.services.settings_service import VADConfig


# ── Pure parsing / span math ───────────────────────────────────────────────────


def test_parse_silencedetect_pairs():
    stderr = (
        "[silencedetect @ 0x1] silence_start: 0\n"
        "[silencedetect @ 0x1] silence_end: 9.7 | silence_duration: 9.7\n"
        "[silencedetect @ 0x1] silence_start: 12.3\n"
        "[silencedetect @ 0x1] silence_end: 99.7 | silence_duration: 87.4\n"
    )
    silences = parse_silencedetect(stderr, total_duration=120.0)
    assert silences == [(0.0, 9.7), (12.3, 99.7)]


def test_parse_silencedetect_dangling_start_closes_at_total():
    # A silence that runs to the end of the file has no silence_end line.
    stderr = (
        "[silencedetect @ 0x1] silence_start: 50\n"
        "[silencedetect @ 0x1] silence_end: 51 | silence_duration: 1\n"
        "[silencedetect @ 0x1] silence_start: 110\n"
    )
    silences = parse_silencedetect(stderr, total_duration=120.0)
    assert silences == [(50.0, 51.0), (110.0, 120.0)]


def test_compute_speech_spans_complement_and_padding():
    silences = [(0.0, 10.0), (12.0, 100.0), (102.0, 120.0)]
    spans = compute_speech_spans(silences, total_duration=120.0, padding_ms=300)
    # pytest 9's approx takes flat sequences only: compare the pairs flattened.
    assert [t for span in spans for t in span] == pytest.approx(
        [9.7, 12.3, 99.7, 102.3]
    )


def test_compute_speech_spans_fully_silent_returns_empty():
    silences = [(0.0, 120.0)]
    assert compute_speech_spans(silences, total_duration=120.0) == []


def test_compute_speech_spans_no_silence_is_whole_track():
    spans = compute_speech_spans([], total_duration=42.0, padding_ms=300)
    assert spans == [(0.0, 42.0)]


def test_compute_speech_spans_merges_padded_neighbours():
    # Speech (0-5), a 0.4s gap, then speech (5.4-15).  300ms padding on each side
    # of the two speech regions makes them overlap, so they merge into one span.
    silences = [(5.0, 5.4)]
    spans = compute_speech_spans(silences, total_duration=15.0, padding_ms=300)
    assert len(spans) == 1 and list(spans[0]) == pytest.approx([0.0, 15.0])


def test_offset_segments_shifts_start_and_end():
    segs = [{"start": 0.6, "end": 2.6, "text": "hi", "speaker": "Alice"}]
    out = _offset_segments(segs, 9.4)
    assert out[0]["start"] == pytest.approx(10.0)
    assert out[0]["end"] == pytest.approx(12.0)
    assert out[0]["text"] == "hi"
    assert out[0]["speaker"] == "Alice"
    # Original list is not mutated.
    assert segs[0]["start"] == 0.6


# ── Critical: VAD reassembles the exact session-relative timeline ──────────────

# silencedetect stderr per track (dispatched by wav stem).  padding_ms=0 is used
# in this test so the offset arithmetic lands on float-exact values and the
# merged string can be compared exactly.
_ALICE_STDERR = (
    "silence_start: 0\n"
    "silence_end: 10 | silence_duration: 10\n"
    "silence_start: 12\n"
    "silence_end: 100 | silence_duration: 88\n"
    "silence_start: 102\n"
    "silence_end: 120 | silence_duration: 18\n"
)
_BOB_STDERR = (
    "silence_start: 0\n"
    "silence_end: 50 | silence_duration: 50\n"
    "silence_start: 51\n"
    "silence_end: 120 | silence_duration: 69\n"
)

# Per-span 0-based Whisper output, dispatched by the cut file's stem
# ("{track_stem}_{span_index}").
_SEGMENTS_BY_STEM = {
    "alice_0": [{"start": 0.0, "end": 2.0, "text": "hello", "speaker": "Alice"}],
    "alice_1": [{"start": 0.0, "end": 2.0, "text": "world", "speaker": "Alice"}],
    "bob_0": [{"start": 0.0, "end": 1.0, "text": "hi there", "speaker": "Bob"}],
}

# What the untrimmed /transcribe/session path would have returned for the full
# session — the ground truth the VAD path must reproduce.
_UNTRIMMED_TRUTH = [
    {"start": 10.0, "end": 12.0, "text": "hello", "speaker": "Alice"},
    {"start": 100.0, "end": 102.0, "text": "world", "speaker": "Alice"},
    {"start": 50.0, "end": 51.0, "text": "hi there", "speaker": "Bob"},
]


async def test_transcribe_session_vad_matches_untrimmed_timeline(monkeypatch):
    def fake_duration(wav_path: Path) -> float:
        return 120.0

    def fake_silencedetect(wav_path, noise_floor_db, min_silence_ms) -> str:
        return {"alice": _ALICE_STDERR, "bob": _BOB_STDERR}[wav_path.stem]

    def fake_cut(src, start, end, dst) -> None:
        # No real ffmpeg; the cut file's stem is what dispatches the mock Whisper.
        return None

    async def fake_transcribe_track(
        track,
        endpoint_url,
        api_key="",
        *,
        language=None,
        return_language=False,
        asr_provider=None,
        asr_model="",
        vocabulary=(),
        asr_campaign_address=False,
    ):
        # Language detection cuts its probe as "{track_stem}_lang{index}" (#347);
        # it is the same span, so it resolves to the same canned output.
        stem = track.path.stem.replace("_lang", "_")
        # Return a *copy* so offsetting can't leak across calls.
        segments = [dict(s) for s in _SEGMENTS_BY_STEM[stem]]
        return (segments, "en") if return_language else segments

    monkeypatch.setattr(audio_service, "_wav_duration_seconds", fake_duration)
    monkeypatch.setattr(audio_service, "_run_silencedetect", fake_silencedetect)
    monkeypatch.setattr(audio_service, "_cut_segment", fake_cut)
    monkeypatch.setattr(audio_service, "_cut_segments_batch", lambda src, cuts: None)
    monkeypatch.setattr(audio_service, "transcribe_track", fake_transcribe_track)

    tracks = [
        Track(path=Path("alice.wav"), label="Alice", owner_id="111"),
        Track(path=Path("bob.wav"), label="Bob", owner_id="222"),
    ]
    segments, original_s, kept_s = await transcribe_session_vad(
        tracks,
        "http://whisper.example",
        "",
        min_silence_ms=2000,
        noise_floor_db=-30,
        padding_ms=0,
    )

    # The merged transcript is byte-for-byte what the untrimmed path produces.
    assert merge_attributed_transcript(segments) == merge_attributed_transcript(
        _UNTRIMMED_TRUTH
    )

    # Offset arithmetic reconstructed the exact session-relative start times.
    assert sorted(s["start"] for s in segments) == [10.0, 50.0, 100.0]

    # Speaker attribution is intact and per-track.
    by_text = {s["text"]: s["speaker"] for s in segments}
    assert by_text == {"hello": "Alice", "world": "Alice", "hi there": "Bob"}

    # Reduction metrics: full length is 2 x 120s; kept is only the speech spans
    # (2s + 2s for Alice, 1s for Bob).
    assert original_s == pytest.approx(240.0)
    assert kept_s == pytest.approx(5.0)


async def test_transcribe_session_vad_skips_fully_silent_track(monkeypatch):
    monkeypatch.setattr(audio_service, "_wav_duration_seconds", lambda p: 120.0)
    monkeypatch.setattr(
        audio_service,
        "_run_silencedetect",
        lambda p, n, m: "silence_start: 0\nsilence_end: 120 | silence_duration: 120\n",
    )

    async def _fail_track(*a, **k):  # pragma: no cover - must never be called
        raise AssertionError("transcribe_track called for a fully silent track")

    monkeypatch.setattr(audio_service, "transcribe_track", _fail_track)
    monkeypatch.setattr(audio_service, "_cut_segment", lambda *a: None)

    segments, original_s, kept_s = await transcribe_session_vad(
        [Track(path=Path("quiet.wav"), label="Quiet", owner_id="333")],
        "http://whisper.example",
        "",
        min_silence_ms=2000,
        noise_floor_db=-30,
    )
    assert segments == []
    assert original_s == pytest.approx(120.0)
    assert kept_s == pytest.approx(0.0)


# ── Toggle OFF is byte-identical to the untrimmed path ─────────────────────────


async def test_optional_vad_off_uses_untrimmed_path_unchanged(monkeypatch):
    calls: dict = {}
    sentinel = [{"start": 1.0, "end": 2.0, "text": "x", "speaker": "A"}]

    async def fake_session(
        tracks,
        endpoint_url,
        api_key,
        *,
        language=None,
        asr_provider=None,
        asr_model="",
        vocabulary=(),
        losses=None,
        asr_campaign_address=False,
    ):
        calls["session"] = (tracks, endpoint_url, api_key, language)
        calls["vocabulary"] = vocabulary
        calls["campaign_address"] = asr_campaign_address
        return sentinel

    async def fake_vad(*a, **k):  # pragma: no cover - must never be called
        raise AssertionError("VAD path invoked while disabled")

    monkeypatch.setattr(audio_service, "transcribe_session", fake_session)
    monkeypatch.setattr(audio_service, "transcribe_session_vad", fake_vad)

    tracks = [Track(path=Path("a.wav"), label="A", owner_id="111")]
    disabled = VADConfig(enabled=False, min_silence_ms=2000, noise_floor_db=-30)

    segments, original_s, kept_s = await transcribe_with_optional_vad(
        tracks,
        "http://w",
        "k",
        disabled,
        vocabulary=("Greymarch",),
        asr_campaign_address=True,
    )
    # Segments pass through unchanged; no reduction metrics; VAD never called.
    assert segments is sentinel
    assert original_s is None and kept_s is None
    # The language now travels on this branch too — it could not before, because
    # the single multi-file request took no language parameter (#419/#342).
    assert calls["session"] == (tracks, "http://w", "k", None)
    # And so does the campaign vocabulary (#355) — both branches, same terms.
    assert calls["vocabulary"] == ("Greymarch",)
    # And whether a GM typed the address (#1691): it is checked if one did.
    assert calls["campaign_address"] is True

    # A missing config (None) behaves identically to disabled.
    segments2, o2, k2 = await transcribe_with_optional_vad(
        tracks, "http://w", "k", None
    )
    assert segments2 is sentinel and o2 is None and k2 is None


async def test_optional_vad_on_delegates_with_config(monkeypatch):
    captured: dict = {}

    async def fake_vad(
        tracks,
        endpoint_url,
        api_key,
        *,
        min_silence_ms,
        noise_floor_db,
        language=None,
        asr_provider=None,
        asr_model="",
        max_span_seconds=None,
        vocabulary=(),
        losses=None,
        asr_campaign_address=False,
    ):
        captured.update(
            min_silence_ms=min_silence_ms,
            noise_floor_db=noise_floor_db,
            vocabulary=vocabulary,
            campaign_address=asr_campaign_address,
        )
        return ([{"start": 0.0, "end": 1.0, "text": "y", "speaker": "B"}], 100.0, 10.0)

    async def fake_session(*a, **k):  # pragma: no cover - must never be called
        raise AssertionError("untrimmed path invoked while VAD enabled")

    monkeypatch.setattr(audio_service, "transcribe_session_vad", fake_vad)
    monkeypatch.setattr(audio_service, "transcribe_session", fake_session)

    enabled = VADConfig(enabled=True, min_silence_ms=1500, noise_floor_db=-25)
    segments, original_s, kept_s = await transcribe_with_optional_vad(
        [Track(path=Path("a.wav"), label="B", owner_id="222")],
        "http://w",
        "k",
        enabled,
        vocabulary=("Greymarch",),
        asr_campaign_address=True,
    )
    assert original_s == 100.0 and kept_s == 10.0
    assert captured == {
        "min_silence_ms": 1500,
        "noise_floor_db": -25,
        "vocabulary": ("Greymarch",),
        "campaign_address": True,
    }
    assert segments[0]["speaker"] == "B"


# ── Settings service + admin API wiring ────────────────────────────────────────


async def test_get_vad_config_defaults_enabled(db: AsyncSession):
    # Enabled by default since #323. With per-speaker tracks correctly spanning
    # the full session, each one is mostly silence — Whisper's documented worst
    # case for hallucinated phantom text. The floor is -45, not -30, because
    # Discord per-user tracks are digitally silent when nobody is transmitting,
    # and -30 clips genuinely quiet speech.
    cfg = await settings_service.get_vad_config(db)
    assert cfg.enabled is True
    assert cfg.min_silence_ms == 2000
    assert cfg.noise_floor_db == -45


async def test_get_vad_config_reads_stored_values(db: AsyncSession):
    await settings_service.set_setting(
        db,
        settings_service.KEY_VAD,
        {"enabled": True, "min_silence_ms": 1500, "noise_floor_db": -25},
    )
    cfg = await settings_service.get_vad_config(db)
    assert cfg.enabled is True
    assert cfg.min_silence_ms == 1500
    assert cfg.noise_floor_db == -25


async def test_admin_bot_settings_vad_roundtrip(admin_client: AsyncClient):
    resp = await admin_client.get("/api/admin/settings/bot")
    assert resp.status_code == 200
    body = resp.json()
    assert body["vad_trim_enabled"] is True
    assert body["vad_min_silence_ms"] == 2000
    assert body["vad_noise_floor_db"] == -45

    resp = await admin_client.put(
        "/api/admin/settings/bot",
        json={
            "vad_trim_enabled": False,
            "vad_min_silence_ms": 1500,
            "vad_noise_floor_db": -25,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["vad_trim_enabled"] is False
    assert body["vad_min_silence_ms"] == 1500
    assert body["vad_noise_floor_db"] == -25

    # Persisted and returned on a fresh GET — an explicit opt-out still wins
    # over the new default.
    resp = await admin_client.get("/api/admin/settings/bot")
    assert resp.json()["vad_trim_enabled"] is False


async def test_admin_bot_settings_vad_partial_update_preserves(
    admin_client: AsyncClient,
):
    # Enable VAD with explicit values.
    await admin_client.put(
        "/api/admin/settings/bot",
        json={
            "vad_trim_enabled": True,
            "vad_min_silence_ms": 1800,
            "vad_noise_floor_db": -28,
        },
    )
    # A PUT that omits the VAD fields must leave them untouched.
    resp = await admin_client.put(
        "/api/admin/settings/bot", json={"bot_url": "http://bot:8080"}
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["vad_trim_enabled"] is True
    assert body["vad_min_silence_ms"] == 1800
    assert body["vad_noise_floor_db"] == -28
