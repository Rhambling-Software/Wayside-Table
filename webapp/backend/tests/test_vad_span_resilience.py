"""One bad speech span must not destroy a session (#320 follow-up).

Production, 2026-08-26: a 77-minute six-speaker session was lost because three
clips out of 77 on a *single* track returned 500 from the transcription service.
Whisper was healthy — every other span on that track transcribed fine, the three
failed deterministically when replayed in isolation, and `/health` was green
throughout. But the exception propagated out of the per-span loop, so:

  * the 42 spans already transcribed were discarded
  * the other five speakers were never touched
  * the session ended as `failed` with a 3-hour recording and no transcript

For an unattended pipeline aimed at self-hosters, that is not a defensible
response to a handful of bad clips. These tests pin the behaviour that replaces
it: retry, then skip the span alone and carry on — while still failing loudly
when the losses stop looking like bad clips and start looking like an outage.
"""

from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from app.providers.errors import ProviderRateLimitError
from app.services import audio_service
from app.services.recorded_tracks import Track
from app.services.transcription_losses import FAILED_IN_A_ROW, TranscriptionLosses


def _spans(n):
    """n one-second speech spans, two seconds apart."""
    return [(float(i * 3), float(i * 3 + 1)) for i in range(n)]


def _seg(text="words"):
    return [{"start": 0.0, "end": 1.0, "text": text}]


def _patch_vad(monkeypatch, spans, total=4639.0):
    monkeypatch.setattr(audio_service, "_wav_duration_seconds", lambda p: total)
    monkeypatch.setattr(audio_service, "_run_silencedetect", lambda *a, **k: "")
    monkeypatch.setattr(audio_service, "parse_silencedetect", lambda *a, **k: [])
    monkeypatch.setattr(audio_service, "compute_speech_spans", lambda *a, **k: spans)
    monkeypatch.setattr(audio_service, "_cut_segment", lambda *a, **k: None)
    monkeypatch.setattr(audio_service, "_cut_segments_batch", lambda *a, **k: None)


def _span_index(segment_wav) -> int:
    """Recover the span index from the temp filename the cutter would have used.

    Keyed off the span rather than the call count on purpose: a retry issues a
    second call for the *same* span, so counting calls silently shifts which
    span a fake thinks it is answering — which is how the first draft of these
    tests passed while testing the wrong thing.
    """
    tail = Path(segment_wav).stem.rsplit("_", 1)[1]
    # Language-detection probes are cut as "<stem>_lang<idx>.wav" (#347).
    return int(tail[4:]) if tail.startswith("lang") else int(tail)


def _fails_on(indices, text="words"):
    """A transcribe_track double that always fails for the given span indices.

    Also answers the language-detection probe, which runs before the span loop
    and would otherwise consume the first span's result.
    """

    async def fake(
        track, endpoint_url, api_key="", *, language=None, return_language=False, **_
    ):
        idx = _span_index(track.path)
        if idx in indices:
            raise RuntimeError("Whisper service returned 500: Internal Server Error")
        segments = [{"start": 0.0, "end": 1.0, "text": f"{text}{idx}"}]
        return (segments, "en") if return_language else segments

    return fake


async def _run(path=Path("/tmp/x/111.wav"), name="Kira"):
    track = Track(path=path, label=name, owner_id="111")
    return await audio_service.transcribe_track_vad(
        track, "http://whisper:8091", min_silence_ms=2000, noise_floor_db=-45
    )


# ── The production failure ───────────────────────────────────────────────────


async def test_one_poisoned_span_no_longer_loses_the_whole_track(monkeypatch):
    """Three bad clips out of 77 must cost three clips, not the session."""
    _patch_vad(monkeypatch, _spans(77))

    # Spans 42, 45 and 76 (0-based) are the ones that failed in production.
    with patch.object(
        audio_service, "transcribe_track", side_effect=_fails_on({42, 45, 76})
    ):
        with patch.object(audio_service.asyncio, "sleep", new=AsyncMock()):
            segments, total, kept = await _run()

    # 77 spans, 3 unusable, and every one of the other 74 is present.
    assert len(segments) == 74
    assert total == 4639.0
    kept_texts = {s["text"] for s in segments}
    assert "words42" not in kept_texts
    assert "words41" in kept_texts and "words43" in kept_texts


async def test_a_failing_span_is_retried_before_being_given_up_on(monkeypatch):
    """A transient failure must not cost a span at all."""
    _patch_vad(monkeypatch, _spans(1))

    attempts = {"n": 0}

    async def flaky(*a, **k):
        attempts["n"] += 1
        if attempts["n"] < audio_service._SPAN_ATTEMPTS:
            raise RuntimeError("Whisper service returned 503")
        return _seg("recovered")

    with patch.object(audio_service, "transcribe_track", side_effect=flaky):
        with patch.object(audio_service.asyncio, "sleep", new=AsyncMock()):
            segments, _, _ = await _run()

    assert attempts["n"] == audio_service._SPAN_ATTEMPTS
    assert segments[0]["text"] == "recovered"


async def test_a_span_is_only_given_up_on_after_every_attempt(monkeypatch):
    # 20 spans with one bad one, so the give-up path is exercised without
    # tripping the outage guard.
    _patch_vad(monkeypatch, _spans(20))
    fake = _fails_on({7})
    spy = AsyncMock(side_effect=fake)

    with patch.object(audio_service, "transcribe_track", spy):
        with patch.object(audio_service.asyncio, "sleep", new=AsyncMock()):
            segments, _, _ = await _run()

    # 19 spans answered once, the bad one attempted the full number of times.
    assert spy.await_count == 19 + audio_service._SPAN_ATTEMPTS
    assert len(segments) == 19


async def test_surviving_segments_keep_their_place_on_the_session_clock(monkeypatch):
    """A skipped span must not shift the spans after it.

    Segments are offset by their own span's start time, so a gap is a gap — but
    this is worth pinning: an off-by-one here would silently reorder a session,
    which is exactly the class of bug the wall-clock work fixed.
    """
    # Eight spans at known positions; the second one fails.
    spans = [(float(i * 100 + 10), float(i * 100 + 11)) for i in range(8)]
    _patch_vad(monkeypatch, spans)

    with patch.object(audio_service, "transcribe_track", side_effect=_fails_on({1})):
        with patch.object(audio_service.asyncio, "sleep", new=AsyncMock()):
            segments, _, _ = await _run()

    # Every surviving segment sits at its own span's start — the gap left by
    # span 1 does not pull the later spans forward.
    assert [(s["start"], s["text"]) for s in segments] == [
        (10.0, "words0"),
        (210.0, "words2"),
        (310.0, "words3"),
        (410.0, "words4"),
        (510.0, "words5"),
        (610.0, "words6"),
        (710.0, "words7"),
    ]


# ── But silence is not success ───────────────────────────────────────────────


async def test_a_service_outage_still_fails_loudly(monkeypatch):
    """Losing most of a track is an outage, not a bad clip.

    Returning three-quarters of a session as though it were whole is the silent
    data loss this pipeline is built to prevent — so past a threshold it must
    raise and let the GM reprocess, not paper over it.
    """
    _patch_vad(monkeypatch, _spans(20))

    with patch.object(
        audio_service, "transcribe_track", AsyncMock(side_effect=RuntimeError("500"))
    ):
        with patch.object(audio_service.asyncio, "sleep", new=AsyncMock()):
            with pytest.raises(RuntimeError, match="Refusing to build a transcript"):
                await _run()


async def test_the_failure_message_says_what_to_check(monkeypatch):
    _patch_vad(monkeypatch, _spans(20))

    with patch.object(
        audio_service, "transcribe_track", AsyncMock(side_effect=RuntimeError("500"))
    ):
        with patch.object(audio_service.asyncio, "sleep", new=AsyncMock()):
            with pytest.raises(RuntimeError) as excinfo:
                await _run()

    message = str(excinfo.value)
    assert "20 of 20" in message
    assert "Whisper" in message


async def test_the_outage_threshold_is_a_share_not_a_count(monkeypatch):
    # 3 of 77 is fine; 3 of 4 is not. A fixed count would treat them the same.
    _patch_vad(monkeypatch, _spans(4))

    with patch.object(
        audio_service, "transcribe_track", side_effect=_fails_on({0, 1, 2})
    ):
        with patch.object(audio_service.asyncio, "sleep", new=AsyncMock()):
            with pytest.raises(RuntimeError, match="Refusing to build a transcript"):
                await _run()


async def test_losses_are_reported_with_the_timestamps_that_were_lost(
    monkeypatch, caplog
):
    """A GM has to be able to find out what is missing and where."""
    spans = _spans(20)
    spans[1] = (3106.9, 3110.3)  # the span that failed in production
    _patch_vad(monkeypatch, spans)

    with caplog.at_level("WARNING"):
        with patch.object(
            audio_service, "transcribe_track", side_effect=_fails_on({1})
        ):
            with patch.object(audio_service.asyncio, "sleep", new=AsyncMock()):
                await _run()

    warning = "\n".join(caplog.messages)
    assert "3106.9" in warning
    assert "1 of 20" in warning


async def test_a_clean_run_reports_nothing_and_behaves_as_before(monkeypatch):
    _patch_vad(monkeypatch, _spans(5))

    with patch.object(audio_service, "transcribe_track", side_effect=_fails_on(set())):
        segments, total, kept = await _run()

    assert len(segments) == 5
    assert kept == pytest.approx(5.0)


# ── The whole session is judged, not each track (#1609) ──────────────────────


async def _run_session(monkeypatch, tracks, failing):
    """Transcribe *tracks* ({name: clips}) with *failing* ({name: indices})."""
    fakes = {name: _fails_on(failing.get(name, set())) for name in tracks}

    async def fake(track, *a, **k):
        answer = await fakes[track.label](track, *a, **k)
        for segment in answer[0] if k.get("return_language") else answer:
            segment["track_owner_id"] = track.owner_id
        return answer

    _patch_vad(monkeypatch, [])
    by_path = {f"/tmp/x/{name}.wav": _spans(n) for name, n in tracks.items()}
    current = {}

    def silences(path, *a, **k):
        current["path"] = str(path)
        return ""

    monkeypatch.setattr(audio_service, "_run_silencedetect", silences)
    monkeypatch.setattr(
        audio_service,
        "compute_speech_spans",
        lambda *a, **k: by_path[current["path"]],
    )
    losses = TranscriptionLosses()
    with patch.object(audio_service, "transcribe_track", side_effect=fake):
        with patch.object(audio_service.asyncio, "sleep", new=AsyncMock()):
            await audio_service.transcribe_session_vad(
                [
                    Track(path=Path(f"/tmp/x/{name}.wav"), label=name, owner_id=name)
                    for name in tracks
                ],
                "http://whisper:8091",
                min_silence_ms=2000,
                noise_floor_db=-45,
                losses=losses,
            )
    return losses


async def test_a_quiet_player_losing_half_their_clips_does_not_end_the_session(
    monkeypatch,
):
    losses = await _run_session(monkeypatch, {"Kira": 40, "Bram": 4}, {"Bram": {0, 2}})
    assert losses.as_record() == {
        "clips": 2,
        "seconds": 2.0,
        "speech_seconds": 44.0,
        "spans": [[0.0, 1.0], [6.0, 7.0]],
    }


async def test_losses_spread_over_the_tracks_are_added_up(monkeypatch):
    every_third = set(range(0, 12, 3))
    with pytest.raises(RuntimeError, match="8 of 24 speech clips on 'Kira', 'Bram'"):
        await _run_session(
            monkeypatch,
            {"Kira": 12, "Bram": 12},
            {"Kira": every_third, "Bram": every_third},
        )


async def test_one_bad_clip_of_a_short_recording_is_not_an_outage(monkeypatch):
    _patch_vad(monkeypatch, _spans(3))
    with patch.object(audio_service, "transcribe_track", side_effect=_fails_on({1})):
        with patch.object(audio_service.asyncio, "sleep", new=AsyncMock()):
            segments, _, _ = await _run()
    assert [s["text"] for s in segments] == ["words0", "words2"]


@pytest.mark.parametrize(
    "error",
    [
        ProviderRateLimitError("slow down", retry_after=30),
        httpx.ConnectError("refused"),
    ],
)
async def test_a_failure_the_task_can_wait_out_keeps_its_kind(monkeypatch, error):
    """The task tries again later for these, and only for these."""
    _patch_vad(monkeypatch, _spans(8))
    with patch.object(audio_service, "transcribe_track", AsyncMock(side_effect=error)):
        with patch.object(audio_service.asyncio, "sleep", new=AsyncMock()):
            with pytest.raises((ProviderRateLimitError, httpx.TransportError)) as info:
                await _run()
    assert type(info.value) is type(error)


async def test_a_server_that_is_down_is_not_asked_for_every_clip(monkeypatch):
    _patch_vad(monkeypatch, _spans(400))
    spy = AsyncMock(side_effect=_fails_on(set(range(400))))
    with patch.object(audio_service, "transcribe_track", spy):
        with patch.object(audio_service.asyncio, "sleep", new=AsyncMock()):
            with pytest.raises(RuntimeError, match="Refusing to build a transcript"):
                await _run()
    # And the language probes before them.
    clips = FAILED_IN_A_ROW * audio_service._SPAN_ATTEMPTS
    assert clips <= spy.await_count < clips + 20


def test_nothing_lost_leaves_nothing_to_say():
    losses = TranscriptionLosses()
    losses.sending(_spans(3))
    losses.judge()
    assert losses.as_record() is None
