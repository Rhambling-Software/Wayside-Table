"""The language is established once per session, not guessed per span (#347).

Production, 2026-08-26. A session was lost to this exact chain:

    whisperx.asr - WARNING - Audio is shorter than 30s, language detection may
                             be inaccurate
    whisperx.asr - INFO    - Detected language: is (0.95) in first 30s of audio
    whisperx.alignment - ERROR - No default alignment model for language: is
    ValueError: No default align-model for language: is

Three seconds of English, confidently identified as Icelandic, and WhisperX
ships no wav2vec2 aligner for Icelandic. Spans that had enough audio to be
recognisable reported `en (1.00)` in the same log.

VAD is what created the conditions: it cuts a track into 1-3 second clips and
transcribes each alone, discarding the context detection depends on. Detecting
once from the longest available speech and pinning that answer is the fix.

Worth being clear about why this is not merely a crash fix. The 500 was the
*lucky* outcome — it was loud. Had the misdetection landed on a language
WhisperX does have an aligner for, the same clip would have come back as
confident, silently wrong text in the transcript.
"""

from pathlib import Path
from unittest.mock import AsyncMock, patch

from app.services import audio_service
from app.services.recorded_tracks import Track


def _speaking(track):
    """One segment attributed to *track*.

    Not an empty list: a fake that returns nothing for forty seconds of speech
    is modelling a dropped track, which #343 now correctly refuses. These tests
    are about language plumbing, so they need a track that behaves normally.
    """
    return [
        {
            "start": 1.0,
            "end": 2.0,
            "text": "hi",
            "speaker": track.label,
            "track_owner_id": track.owner_id,
        }
    ]


def _patch_vad(monkeypatch, spans, total=4639.0):
    monkeypatch.setattr(audio_service, "_wav_duration_seconds", lambda p: total)
    monkeypatch.setattr(audio_service, "_run_silencedetect", lambda *a, **k: "")
    monkeypatch.setattr(audio_service, "parse_silencedetect", lambda *a, **k: [])
    monkeypatch.setattr(audio_service, "compute_speech_spans", lambda *a, **k: spans)
    monkeypatch.setattr(audio_service, "_cut_segment", lambda *a, **k: None)
    monkeypatch.setattr(audio_service, "_cut_segments_batch", lambda *a, **k: None)


def _recorder(detected="en"):
    """A transcribe_track double recording the language each call was given."""
    seen: list[str | None] = []

    async def fake(
        track, endpoint_url, api_key="", *, language=None, return_language=False, **_
    ):
        seen.append(language)
        segments = [{"start": 0.0, "end": 1.0, "text": "hi", "speaker": track.label}]
        if return_language:
            return segments, detected
        return segments

    return fake, seen


# ── Detect once, from the best evidence available ────────────────────────────


async def test_the_language_is_detected_once_and_pinned_for_every_span(monkeypatch):
    spans = [(0.0, 1.2), (10.0, 11.4), (20.0, 37.8), (50.0, 51.0)]
    _patch_vad(monkeypatch, spans)
    fake, seen = _recorder("en")

    with patch.object(audio_service, "transcribe_track", side_effect=fake):
        await audio_service.transcribe_track_vad(
            Track(path=Path("/tmp/x/1.wav"), label="Kira", owner_id="111"),
            "http://w",
            min_silence_ms=2000,
            noise_floor_db=-45,
        )

    # First call is the detection probe (no language pinned); everything after
    # it carries the detected language.
    assert seen[0] is None
    assert set(seen[1:]) == {"en"}


async def test_detection_uses_the_longest_span_not_the_first(monkeypatch):
    """Detection is only as good as the audio it sees.

    The first span in a session is often someone saying "hey" — the failure in
    production came from exactly that kind of clip.
    """
    spans = [(0.0, 0.8), (10.0, 28.0), (40.0, 1.0 + 40.0)]
    _patch_vad(monkeypatch, spans)
    probed: list[float] = []

    async def fake(track, endpoint_url, api_key="", **kw):
        if kw.get("return_language"):
            # The probe file is named after the span index it was cut from.
            probed.append(int(track.path.stem.rsplit("lang", 1)[1]))
            return _speaking(track), "en"
        return _speaking(track)

    with patch.object(audio_service, "transcribe_track", side_effect=fake):
        await audio_service.transcribe_track_vad(
            Track(path=Path("/tmp/x/1.wav"), label="Kira", owner_id="111"),
            "http://w",
            min_silence_ms=2000,
            noise_floor_db=-45,
        )

    assert probed == [1]  # span 1 is the 18-second one


async def test_the_probe_result_is_not_transcribed_a_second_time(monkeypatch):
    # The detection call is a real transcription; throwing it away would double
    # the cost of the longest span on every track.
    spans = [(0.0, 1.0), (10.0, 30.0)]
    _patch_vad(monkeypatch, spans)
    fake, seen = _recorder("en")

    with patch.object(audio_service, "transcribe_track", side_effect=fake):
        segments, _, _ = await audio_service.transcribe_track_vad(
            Track(path=Path("/tmp/x/1.wav"), label="Kira", owner_id="111"),
            "http://w",
            min_silence_ms=2000,
            noise_floor_db=-45,
        )

    assert len(seen) == 2  # one probe + one remaining span, not three
    assert len(segments) == 2


# ── Shared across the session, best evidence winning ─────────────────────────


async def test_a_quiet_player_inherits_the_language_rather_than_guessing(monkeypatch):
    """The whole point, in one test.

    A player whose longest utterance is three seconds cannot be detected
    reliably — that is the player whose track failed in production. They should
    inherit the answer from whoever had enough speech to be sure.
    """
    _patch_vad(monkeypatch, [(0.0, 40.0)])  # placeholder, overridden per track

    per_track = {
        "Talkative": [(0.0, 40.0), (60.0, 61.0)],
        "Quiet": [(5.0, 8.0), (90.0, 92.0)],
    }
    monkeypatch.setattr(
        audio_service,
        "compute_speech_spans",
        lambda silences, total, padding, _c={"n": 0}: list(per_track.values())[
            _c.__setitem__("n", _c["n"] + 1) or _c["n"] - 1
        ],
    )

    probes: list[str] = []
    pinned: list[str | None] = []

    async def fake(track, endpoint_url, api_key="", **kw):
        if kw.get("return_language"):
            probes.append(track.label)
            return _speaking(track), "en"
        pinned.append(kw.get("language"))
        return _speaking(track)

    with patch.object(audio_service, "transcribe_track", side_effect=fake):
        await audio_service.transcribe_session_vad(
            [
                Track(path=Path("/tmp/x/1.wav"), label="Talkative", owner_id="111"),
                Track(path=Path("/tmp/x/2.wav"), label="Quiet", owner_id="222"),
            ],
            "http://w",
            min_silence_ms=2000,
            noise_floor_db=-45,
        )

    # The quiet track never runs its own probe, and its spans are pinned to the
    # language established from 40 seconds of the talkative one.
    assert probes == ["Talkative"]
    assert set(pinned) == {"en"}


async def test_an_operator_supplied_language_wins_over_any_detection(monkeypatch):
    """A GM saying "we play in Portuguese" beats any guess from a clip."""
    _patch_vad(monkeypatch, [(0.0, 40.0), (60.0, 61.0)])
    probes: list[str] = []

    async def fake(track, endpoint_url, api_key="", **kw):
        if kw.get("return_language"):
            probes.append(track.label)
            return _speaking(track), "en"
        assert kw.get("language") == "pt"
        return _speaking(track)

    with patch.object(audio_service, "transcribe_track", side_effect=fake):
        await audio_service.transcribe_session_vad(
            [Track(path=Path("/tmp/x/1.wav"), label="Kira", owner_id="111")],
            "http://w",
            min_silence_ms=2000,
            noise_floor_db=-45,
            language="pt",
        )

    assert probes == []  # no detection attempted at all


async def test_detection_falls_through_to_the_next_longest_span(monkeypatch):
    # The longest span may itself be one the service refuses.
    _patch_vad(monkeypatch, [(0.0, 5.0), (10.0, 30.0), (40.0, 60.0)])
    attempts: list[int] = []

    async def fake(track, endpoint_url, api_key="", **kw):
        if kw.get("return_language"):
            idx = int(track.path.stem.rsplit("lang", 1)[1])
            attempts.append(idx)
            if len(attempts) == 1:
                raise RuntimeError("Whisper service returned 500")
            return _speaking(track), "en"
        return _speaking(track)

    with patch.object(audio_service, "transcribe_track", side_effect=fake):
        with patch.object(audio_service.asyncio, "sleep", new=AsyncMock()):
            await audio_service.transcribe_track_vad(
                Track(path=Path("/tmp/x/1.wav"), label="Kira", owner_id="111"),
                "http://w",
                min_silence_ms=2000,
                noise_floor_db=-45,
            )

    # Tried the two longest spans, in descending order of length.
    assert attempts == [1, 2] or attempts == [2, 1]
    assert len(attempts) == 2


async def test_undetectable_language_still_transcribes_rather_than_failing(
    monkeypatch,
):
    # If nothing can be detected, fall back to the previous behaviour (let the
    # server decide per span) rather than refusing to transcribe at all.
    _patch_vad(monkeypatch, [(0.0, 2.0), (10.0, 12.0)])

    async def fake(track, endpoint_url, api_key="", **kw):
        if kw.get("return_language"):
            return _speaking(track), None
        return [{"start": 0.0, "end": 1.0, "text": "hi", "speaker": track.label}]

    with patch.object(audio_service, "transcribe_track", side_effect=fake):
        segments, _, _ = await audio_service.transcribe_track_vad(
            Track(path=Path("/tmp/x/1.wav"), label="Kira", owner_id="111"),
            "http://w",
            min_silence_ms=2000,
            noise_floor_db=-45,
        )

    assert len(segments) >= 1
