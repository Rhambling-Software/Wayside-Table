"""Cutting a track down to what the provider will accept (#350, #128).

The contract puts chunking on the caller: an adapter that cut audio internally
would return timestamps in its own private frame, which is the #320
misattribution again. So the adapter *declares* a limit, ``enforce_input_limits``
holds the caller to it, and the code here is the other half of that bargain.

Two things had to become true when a provider with a real limit arrived:

**Trimming can no longer be purely the operator's choice.** OpenAI and Groq take
25 MB, about 13.6 minutes of the 16 kHz mono 16-bit WAV the bot writes. A
per-speaker track from a three-hour session is an order of magnitude past that,
so with trimming switched off *every* track would be refused before a byte was
sent and transcription would simply stop. The span-cutting path is taken anyway
in that case, and said so in the log.

**A speech span is not guaranteed to fit either.** Usually it does — spans are
speech runs bounded by silence and a session's are minutes long. But a noise
floor set high enough that ``silencedetect`` finds nothing returns the whole
track as one span, and that is the realistic case, not the hypothetical
quarter-hour monologue. So an oversized span is cut again at fixed windows,
with overlap so the model hears a straddling word from both sides, and each
window keeps only the output nearer to it.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from app.providers.asr import AsrCapabilities, LocalWhisperProvider
from app.providers.asr_openai import OpenAiCompatibleAsrProvider
from app.providers.errors import ProviderInputTooLargeError
from app.services import audio_service
from app.services.audio_service import (
    SpanWindow,
    provider_max_span_seconds,
    split_oversized_spans,
    track_exceeds_provider_limits,
    transcribe_track_vad,
    transcribe_with_optional_vad,
)
from app.services.recorded_tracks import Track
from app.services.settings_service import VADConfig

# ── What the declared limits mean in seconds ──────────────────────────────────


def test_the_bundled_server_declares_no_limit_so_nothing_is_cut():
    caps = LocalWhisperProvider("http://whisper.lan:9000").capabilities

    assert caps.needs_chunking is False
    assert provider_max_span_seconds(caps) is None


def test_the_managed_limit_becomes_a_window_that_actually_fits():
    """25 MB is a size, and what the cutter needs is a duration. The conversion
    has to leave room: ffmpeg's output is a little larger than the arithmetic,
    and a window one byte over the cap is refused in full."""
    caps = OpenAiCompatibleAsrProvider("https://api.openai.com/v1").capabilities
    seconds = provider_max_span_seconds(caps)

    # ~13.4 minutes of 16 kHz mono 16-bit audio.
    assert 780 < seconds < 820
    assert seconds * 32000 + 44 < caps.max_bytes


def test_a_duration_limit_wins_when_it_is_the_tighter_of_the_two():
    caps = AsrCapabilities(
        name="x", word_timestamps=True, max_bytes=25 * 1024 * 1024, max_audio_seconds=60
    )

    assert provider_max_span_seconds(caps) == pytest.approx(58.8)


# ── Splitting, and the seam ───────────────────────────────────────────────────


def test_an_unlimited_provider_gets_the_spans_vad_computed_untouched():
    spans = [(0.0, 4000.0), (5000.0, 5010.0)]

    windows = split_oversized_spans(spans, None)

    assert [(w.start, w.end) for w in windows] == spans
    assert all(w.keep_from == float("-inf") for w in windows)
    assert all(w.keep_to == float("inf") for w in windows)


def test_a_span_inside_the_limit_passes_through_unbounded():
    windows = split_oversized_spans([(10.0, 20.0)], 800.0)

    assert windows == [SpanWindow(start=10.0, end=20.0)]


def test_an_oversized_span_becomes_overlapping_windows_that_cover_it():
    windows = split_oversized_spans([(0.0, 2000.0)], 800.0, overlap_seconds=2.0)

    assert [(w.start, w.end) for w in windows] == [
        (0.0, 800.0),
        (798.0, 1598.0),
        (1596.0, 2000.0),
    ]
    # Every window is something the provider will accept…
    assert all(w.seconds <= 800.0 for w in windows)
    # …and between them they cover the span with no hole, which is the property
    # that stops a split from silently losing the audio at a boundary.
    assert windows[0].start == 0.0 and windows[-1].end == 2000.0
    for earlier, later in zip(windows, windows[1:]):
        assert later.start < earlier.end


def test_the_seams_partition_the_output_so_nothing_is_kept_twice_or_dropped():
    """Adjacent windows both transcribe the overlap; exactly one keeps it.

    By midpoint, so a segment straddling the seam belongs to the window it is
    mostly in. Testing the start would double it; testing containment would
    drop it from both, and a transcript quietly missing a sentence at every
    boundary is the failure this whole pipeline exists to avoid.
    """
    windows = split_oversized_spans([(0.0, 2000.0)], 800.0, overlap_seconds=2.0)

    # Seams sit in the middle of each overlap.
    assert windows[0].keep_to == pytest.approx(799.0)
    assert windows[1].keep_from == pytest.approx(799.0)
    assert windows[1].keep_to == pytest.approx(1597.0)
    assert windows[2].keep_from == pytest.approx(1597.0)

    # A moment anywhere in the span is the responsibility of exactly one window.
    for moment in (0.0, 500.0, 798.9, 799.0, 799.1, 1596.9, 1597.0, 1999.0):
        segment = {"start": moment, "end": moment}
        owners = [index for index, w in enumerate(windows) if w.keeps(segment)]
        assert len(owners) == 1, f"{moment} is owned by {owners}"


def test_an_overlap_as_large_as_the_window_still_advances():
    """Clamped rather than trusted: a stride of zero would loop forever, and
    the limit is derived arithmetic rather than a value anyone checks by eye."""
    windows = split_oversized_spans([(0.0, 100.0)], 10.0, overlap_seconds=50.0)

    assert len(windows) < 40
    assert windows[-1].end == 100.0


# ── Deciding whether a track has to be cut at all ─────────────────────────────


def test_a_track_that_cannot_be_measured_is_not_assumed_to_be_too_large(tmp_path):
    """Guessing "too big" would force ffmpeg onto a path that does not need it.
    The adapter's own limit check is still there to refuse it for real."""
    caps = OpenAiCompatibleAsrProvider("https://api.openai.com/v1").capabilities

    assert track_exceeds_provider_limits(tmp_path / "missing.wav", caps) is False


def test_a_track_over_the_declared_size_is_recognised(tmp_path):
    caps = AsrCapabilities(name="x", word_timestamps=True, max_bytes=2048)
    path = tmp_path / "big.wav"
    path.write_bytes(b"\0" * 4096)

    assert track_exceeds_provider_limits(path, caps) is True


# ── Routing: the toggle is off, but the provider still needs cutting ──────────


def _capture_paths(monkeypatch):
    """Replace both transcribe paths with recorders. Returns the record."""
    seen: dict = {}

    async def fake_session(tracks, endpoint_url, api_key, **kwargs):
        seen["path"] = "untrimmed"
        seen["kwargs"] = kwargs
        return []

    async def fake_vad(tracks, endpoint_url, api_key, **kwargs):
        seen["path"] = "vad"
        seen["kwargs"] = kwargs
        return [], 0.0, 0.0

    monkeypatch.setattr(audio_service, "transcribe_session", fake_session)
    monkeypatch.setattr(audio_service, "transcribe_session_vad", fake_vad)
    return seen


def _pin_provider(monkeypatch, caps):
    monkeypatch.setattr(
        audio_service,
        "resolve_asr_provider",
        lambda *a, **k: SimpleNamespace(capabilities=caps),
    )


async def test_an_oversized_track_is_cut_even_though_trimming_is_off(
    monkeypatch, tmp_path
):
    """Otherwise every track would be refused unsent and a self-hoster who
    switched to a managed provider would find transcription had stopped."""
    caps = AsrCapabilities(name="managed", word_timestamps=True, max_bytes=2048)
    _pin_provider(monkeypatch, caps)
    seen = _capture_paths(monkeypatch)

    path = tmp_path / "long.wav"
    path.write_bytes(b"\0" * 8192)
    tracks = [Track(path=path, label="Alice", owner_id="111")]

    await transcribe_with_optional_vad(
        tracks,
        "https://api.groq.com/openai/v1",
        "key",
        VADConfig(enabled=False, min_silence_ms=2000, noise_floor_db=-30),
    )

    assert seen["path"] == "vad"
    # And with a window size derived from the provider's own declaration, not
    # from anything the operator was asked to set.
    assert seen["kwargs"]["max_span_seconds"] == pytest.approx(
        provider_max_span_seconds(caps)
    )


async def test_a_track_that_already_fits_is_not_cut_just_because_it_could_be(
    monkeypatch, tmp_path
):
    """Silence trimming is a cost optimisation the operator chose to decline.
    Forcing it when nothing requires it would take away a choice they made."""
    caps = AsrCapabilities(name="managed", word_timestamps=True, max_bytes=1024 * 1024)
    _pin_provider(monkeypatch, caps)
    seen = _capture_paths(monkeypatch)

    path = tmp_path / "short.wav"
    path.write_bytes(b"\0" * 4096)

    await transcribe_with_optional_vad(
        [Track(path=path, label="Alice", owner_id="111")],
        "https://api.groq.com/openai/v1",
        "key",
        None,
    )

    assert seen["path"] == "untrimmed"


async def test_the_window_size_reaches_the_vad_path_when_trimming_is_on_too(
    monkeypatch, tmp_path
):
    caps = AsrCapabilities(name="managed", word_timestamps=True, max_bytes=2048)
    _pin_provider(monkeypatch, caps)
    seen = _capture_paths(monkeypatch)

    await transcribe_with_optional_vad(
        [Track(path=tmp_path / "a.wav", label="Alice", owner_id="111")],
        "https://api.groq.com/openai/v1",
        "key",
        VADConfig(enabled=True, min_silence_ms=2000, noise_floor_db=-30),
        asr_model="whisper-large-v3-turbo",
    )

    assert seen["path"] == "vad"
    assert seen["kwargs"]["max_span_seconds"] == pytest.approx(
        provider_max_span_seconds(caps)
    )
    assert seen["kwargs"]["asr_model"] == "whisper-large-v3-turbo"


async def test_an_unlimited_provider_keeps_the_untrimmed_path_exactly_as_it_was(
    monkeypatch, tmp_path
):
    caps = LocalWhisperProvider("http://whisper.lan:9000").capabilities
    _pin_provider(monkeypatch, caps)
    seen = _capture_paths(monkeypatch)

    path = tmp_path / "huge.wav"
    path.write_bytes(b"\0" * 8192)

    await transcribe_with_optional_vad(
        [Track(path=path, label="Alice", owner_id="111")],
        "http://whisper.lan:9000",
        "",
        None,
    )

    assert seen["path"] == "untrimmed"


# ── End to end through the cutter ─────────────────────────────────────────────

#: Session-relative utterances the "model" hears. Four of them sit inside an
#: overlap and are therefore transcribed by two windows each — which is the
#: point: the merged transcript must contain each exactly once.
_UTTERANCES = [
    (10.0, 12.0, "alpha"),
    (798.2, 798.8, "before the seam"),
    (798.5, 799.5, "across the seam"),
    (900.0, 902.0, "beta"),
    (1596.2, 1596.8, "before the second seam"),
    (1597.2, 1597.8, "across the second seam"),
    (1700.0, 1702.0, "gamma"),
]


def _install_cutter(monkeypatch, *, total=2000.0, fail_with=None):
    """A track of *total* seconds with no detectable silence, and a fake model.

    No ffmpeg and no network. ``_cut_segment`` records which window each
    temporary file corresponds to, so the fake can answer with whatever it
    would have "heard" in that stretch — including the parts it shares with its
    neighbour.
    """
    cuts: dict[str, tuple[float, float]] = {}
    calls: list[str] = []

    monkeypatch.setattr(audio_service, "_wav_duration_seconds", lambda p: total)
    # No silence detected at all: the whole track is one span. This is the
    # realistic way an oversized span happens — a noise floor set too high —
    # rather than someone talking for a quarter of an hour without a breath.
    monkeypatch.setattr(audio_service, "_run_silencedetect", lambda p, n, m: "")

    def fake_cut(src, start, end, dst):
        cuts[str(dst)] = (start, end)

    async def fake_transcribe_track(track, endpoint_url, api_key="", **kwargs):
        calls.append(track.path.name)
        if fail_with is not None:
            raise fail_with
        start, end = cuts[str(track.path)]
        segments = [
            {
                "start": s - start,
                "end": e - start,
                "text": text,
                "speaker": track.label,
                "track_owner_id": track.owner_id,
            }
            for s, e, text in _UTTERANCES
            if s >= start and e <= end
        ]
        if kwargs.get("return_language"):
            return segments, "en"
        return segments

    monkeypatch.setattr(audio_service, "_cut_segment", fake_cut)
    # Spans past the first are cut a batch at a time (#684); the same record.
    monkeypatch.setattr(
        audio_service,
        "_cut_segments_batch",
        lambda src, batch: [fake_cut(src, a, b, dst) for a, b, dst in batch],
    )
    monkeypatch.setattr(audio_service, "transcribe_track", fake_transcribe_track)
    return calls


async def test_an_oversized_span_is_cut_and_stitched_back_onto_one_timeline(
    monkeypatch,
):
    calls = _install_cutter(monkeypatch)

    segments, original, kept = await transcribe_track_vad(
        Track(path=Path("alice.wav"), label="Alice", owner_id="111"),
        "https://api.groq.com/openai/v1",
        "key",
        min_silence_ms=2000,
        noise_floor_db=-30,
        padding_ms=0,
        max_span_seconds=800.0,
    )

    # Three windows, and the language probe reused one of them rather than
    # transcribing it twice.
    assert len(calls) == 3

    # Every utterance appears exactly once, at its original session time, with
    # its speaker intact — including the four that two windows both heard.
    assert [
        (s["start"], s["text"]) for s in sorted(segments, key=lambda s: s["start"])
    ] == [
        (10.0, "alpha"),
        (798.2, "before the seam"),
        (798.5, "across the seam"),
        (900.0, "beta"),
        (1596.2, "before the second seam"),
        (1597.2, "across the second seam"),
        (1700.0, "gamma"),
    ]
    assert {s["speaker"] for s in segments} == {"Alice"}
    assert original == pytest.approx(2000.0)
    # Kept is the speech that was selected, not the audio that went over the
    # wire — the overlap is sent twice on purpose and counting it would make
    # the coverage check (#343) read a longer session than there was.
    assert kept == pytest.approx(2000.0)


async def test_the_same_track_is_one_request_when_the_provider_has_no_limit(
    monkeypatch,
):
    """The contrast that makes the test above mean something: without a limit
    nothing is cut and the path is exactly what it was before #128."""
    calls = _install_cutter(monkeypatch)

    segments, _, _ = await transcribe_track_vad(
        Track(path=Path("alice.wav"), label="Alice", owner_id="111"),
        "http://whisper.lan:9000",
        "",
        min_silence_ms=2000,
        noise_floor_db=-30,
        padding_ms=0,
        max_span_seconds=None,
    )

    assert len(calls) == 1
    assert len(segments) == len(_UTTERANCES)


async def test_a_window_the_provider_still_refuses_fails_loudly_not_partially(
    monkeypatch,
):
    """The limitation this design cannot rule out, asserted rather than hoped.

    If the window arithmetic and the provider's real cap ever disagree, the
    typed error has to surface as a failed run — a transcript quietly missing
    two thirds of a session, presented as complete, is the worst outcome
    available here. It is also not retried: the next attempt would send the
    identical file to the identical limit.
    """
    calls = _install_cutter(
        monkeypatch,
        fail_with=ProviderInputTooLargeError("25 MB please", provider="openai"),
    )

    with pytest.raises(RuntimeError, match="Refusing to build a transcript"):
        await transcribe_track_vad(
            Track(path=Path("alice.wav"), label="Alice", owner_id="111"),
            "https://api.groq.com/openai/v1",
            "key",
            min_silence_ms=2000,
            noise_floor_db=-30,
            padding_ms=0,
            max_span_seconds=800.0,
        )

    # One attempt per window, not three: the language probe tries three spans
    # (it is best-effort), then each of the three windows is offered once.
    window_calls = [name for name in calls if "_lang" not in name]
    assert len(window_calls) == 3


# ── The configured model, from the settings row to the multipart field ───────


async def _model_on_the_wire(monkeypatch, tmp_path, vad_cfg, **kwargs):
    """Run a real track through ``transcribe_with_optional_vad`` to a fake wire.

    Nothing is stubbed between the argument and the request: the real registry
    resolves the real adapter, which builds the real multipart body, and an
    ``httpx.MockTransport`` is the only thing that is not production code.
    """
    from tests.conformance.stubs import (
        OpenAiTranscriptionFake,
        install_transport,
        write_silence_wav,
    )

    fake = OpenAiTranscriptionFake()
    install_transport(monkeypatch, fake.handler)
    track = Track(
        path=write_silence_wav(tmp_path / "alice.wav", seconds=1.0),
        label="Alice",
        owner_id="111",
    )

    await transcribe_with_optional_vad(
        [track],
        "https://asr.mydomain.test/v1",
        "key",
        vad_cfg,
        asr_provider="openai",
        **kwargs,
    )
    return fake


async def test_the_configured_model_reaches_the_request(monkeypatch, tmp_path):
    """The end of the wire #128 exists to reach.

    A self-hosted OpenAI-compatible server has no per-host default, so a
    configured model is the only thing that makes it work at all — and every
    hop between the settings row and the multipart field is a place it could be
    dropped without anything failing until a session is recorded.
    """
    fake = await _model_on_the_wire(
        monkeypatch,
        tmp_path,
        VADConfig(enabled=False, min_silence_ms=2000, noise_floor_db=-30),
        asr_model="whisper-large-v3",
    )

    assert fake.last_request.fields["model"] == "whisper-large-v3"


async def test_the_configured_model_reaches_every_span_on_the_trimmed_path(
    monkeypatch, tmp_path
):
    """Both branches, because a track is dozens of separate requests on one of
    them and the provider holds no state between them."""
    monkeypatch.setattr(audio_service, "_wav_duration_seconds", lambda p: 12.0)
    monkeypatch.setattr(
        audio_service,
        "_run_silencedetect",
        lambda p, n, m: "silence_start: 4\nsilence_end: 8 | silence_duration: 4\n",
    )
    # The cut is a copy: the adapter has to open and send a real WAV.
    monkeypatch.setattr(
        audio_service,
        "_cut_segment",
        lambda src, start, end, dst: dst.write_bytes(src.read_bytes()),
    )
    monkeypatch.setattr(
        audio_service,
        "_cut_segments_batch",
        lambda src, batch: [dst.write_bytes(src.read_bytes()) for _a, _b, dst in batch],
    )

    fake = await _model_on_the_wire(
        monkeypatch,
        tmp_path,
        VADConfig(enabled=True, min_silence_ms=2000, noise_floor_db=-30),
        asr_model="whisper-large-v3",
    )

    assert len(fake.requests) > 1
    assert {request.fields["model"] for request in fake.requests} == {
        "whisper-large-v3"
    }


def test_process_audio_forwards_the_configured_provider_and_model():
    """Read off the task's own source, because nothing else can read it.

    ``process_audio`` is a Celery task with a database session, a session
    directory of WAVs and a notify callback in its body; every test in this
    repository mocks it rather than running it, so there is no harness in which
    this one call site can be exercised. The argument it forwards is also
    exactly the kind that goes missing silently — a blank model still works on
    OpenAI and Groq via their per-host defaults, so dropping it would break
    only self-hosted OpenAI-compatible servers, and only once a session had
    already been recorded.

    So this asserts the call's *shape* from the AST rather than its behaviour:
    resilient to reformatting and to arguments being added (which #356 is doing
    to this function), and it fails if either provider or model stops being
    passed. It is a stopgap for the missing harness, not a substitute for one.
    """
    import ast
    import inspect

    from app.tasks import recording_tasks

    tree = ast.parse(inspect.getsource(recording_tasks.process_audio))
    calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "transcribe_with_optional_vad"
    ]
    assert len(calls) == 1, "expected exactly one transcription call in process_audio"

    passed = {
        keyword.arg: ast.unparse(keyword.value)
        for keyword in calls[0].keywords
        if keyword.arg
    }
    assert passed.get("asr_provider") == "whisper_cfg.provider"
    assert passed.get("asr_model") == "whisper_cfg.model"
