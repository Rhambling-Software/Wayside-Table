"""A track's speech spans are cut a batch at a time, not a process each (#684).

``_cut_segment`` is one ffmpeg process per span. A three-hour, five-speaker
session is on the order of 1,300 spans, so the worker spent minutes starting
ffmpeg before it transcribed anything. ``_SpanCutter`` cuts them
``_CUT_BATCH_SIZE`` to a process instead.

What has to stay true, and what these pin:

* **The bytes.** Each span's WAV is the file ``_cut_segment`` writes for it —
  the transcription service is sent those bytes and the segments that come back
  are offset by the span's start, so "nearly the same cut" is a different
  transcript. Proved against real ffmpeg at the bottom of this file, on PCM
  generated here (no audio is committed for it), and on the synthetic session's
  own tracks in ``test_synthetic_session_guards.py``.
* **The failure.** A batch that fails is cut one span at a time by
  ``_cut_segment``, so a span ffmpeg cannot cut fails where and how it always
  did.
* **The wait.** A batch's timeout grows with its size but is one wait, and a
  batch that timed out is not tried again a span at a time.
* **The files.** Every span file lives in the track's temporary directory and
  is gone when the track is done, however it ends.
"""

import array
import asyncio
import math
import random
import shutil
import subprocess
import wave
from pathlib import Path

import pytest

from app.services import audio_service
from app.services.audio_service import _SpanCutter
from app.services.recorded_tracks import Track


def _cuts(n, tmp=Path("/tmp/qb-vad-x"), stem="111"):
    """*n* one-second spans three seconds apart, keyed by span index."""
    return {
        i: (float(i * 3), float(i * 3 + 1), tmp / f"{stem}_{i}.wav") for i in range(n)
    }


class _Recorder:
    """Stands in for both cut functions and records what each was asked for."""

    def __init__(self, monkeypatch, *, batch_error=None, single_error_on=()):
        self.batches: list[list[str]] = []
        self.singles: list[str] = []
        self.batch_error = batch_error
        self.single_error_on = set(single_error_on)
        monkeypatch.setattr(audio_service, "_cut_segments_batch", self._batch)
        monkeypatch.setattr(audio_service, "_cut_segment", self._single)

    def _batch(self, src, cuts):
        self.batches.append([dst.name for _a, _b, dst in cuts])
        error = self.batch_error
        if callable(error):
            error = error(len(self.batches))
        if error is not None:
            raise error

    def _single(self, src, start, end, dst):
        self.singles.append(dst.name)
        if dst.name in self.single_error_on:
            raise subprocess.CalledProcessError(1, ["ffmpeg"], stderr="bad span")


def _failed(stderr="Error opening input file\nConversion failed!\n"):
    return subprocess.CalledProcessError(1, ["ffmpeg", "…"], stderr=stderr)


# ── The command ──────────────────────────────────────────────────────────────


def _single_cut_command(monkeypatch, start, end, dst):
    """The command ``_cut_segment`` runs for one span, captured not executed."""
    seen = {}

    def fake_run(cmd, **kwargs):
        seen["cmd"] = cmd

    monkeypatch.setattr(audio_service.subprocess, "run", fake_run)
    audio_service._cut_segment(Path("/audio/s/111.wav"), start, end, dst)
    return seen["cmd"]


def test_the_batch_command_is_one_process_with_one_seeked_input_per_span():
    """One input *per span*, each with its own ``-ss``/``-t`` before ``-i``.

    Not one input with many outputs: that form trims on the output side of a
    single decode, which is both slower on ffmpeg 7 and not the same bytes on a
    source that has to be resampled. See the comment on ``_CUT_BATCH_SIZE``.
    """
    src = Path("/audio/s/111.wav")
    cuts = [
        (0.0, 1.5, Path("/t/111_0.wav")),
        (10.2504, 12.0, Path("/t/111_1.wav")),
        (3599.9996, 3600.0, Path("/t/111_2.wav")),
    ]
    cmd = audio_service._cut_batch_command(src, cuts)

    assert cmd[:4] == ["ffmpeg", "-nostdin", "-hide_banner", "-y"]
    assert cmd.count("ffmpeg") == 1
    # Every input comes before every output, in span order, each seeked on the
    # input side.
    assert cmd[4:22] == [
        *["-ss", "0.000", "-t", "1.500", "-i", str(src)],
        *["-ss", "10.250", "-t", "1.750", "-i", str(src)],
        *["-ss", "3600.000", "-t", "0.000", "-i", str(src)],
    ]
    outputs = cmd[22:]
    assert len(outputs) == 3 * 9
    for position, (_a, _b, dst) in enumerate(cuts):
        assert outputs[position * 9 : position * 9 + 9] == [
            *["-map", f"{position}:a:0"],
            *["-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le"],
            str(dst),
        ]


@pytest.mark.parametrize(
    "start,end",
    [(0.0, 7.3320542), (10.0710197, 14.5183608), (1798.76544, 1800.0), (5.0005, 5.0)],
)
def test_each_span_gets_exactly_the_options_the_single_cut_gives_it(
    monkeypatch, start, end
):
    """Same rounding, same flags: the two commands must not be able to drift.

    The start and the duration are rounded to the millisecond *separately* by
    ``_cut_segment``, so a batch that rounded the end instead, or seeked on the
    output side, would cut a different sample range.
    """
    dst = Path("/t/111_0.wav")
    src = Path("/audio/s/111.wav")
    batch = audio_service._cut_batch_command(src, [(start, end, dst)])
    single = _single_cut_command(monkeypatch, start, end, dst)

    head = ["ffmpeg", "-nostdin", "-hide_banner", "-y"]
    assert single[:4] == batch[:4] == head
    # Input side: identical. Output side: identical but for the ``-map`` that
    # says which of the batch's inputs this output is cut from.
    assert batch[4:10] == single[4:10]
    assert batch[10:12] == ["-map", "0:a:0"]
    assert batch[12:] == single[10:]


def test_a_full_batch_stays_far_inside_the_argument_limit():
    """Chunking is what bounds the command line, whatever the track holds."""
    tmp = Path("/tmp/qb-vad-abcdefgh")
    src = Path("/audio/1234567890123456789/123456789012345678.wav")
    cuts = [
        (i * 7.25, i * 7.25 + 3.0, tmp / f"{src.stem}_{i}.wav")
        for i in range(audio_service._CUT_BATCH_SIZE)
    ]
    cmd = audio_service._cut_batch_command(src, cuts)
    # Linux allows about 2 MB of arguments and 128 KB for any one of them;
    # Windows, the tightest platform anyone develops this on, about 32 KB total.
    assert sum(len(arg) + 1 for arg in cmd) < 8_000


def test_the_batch_size_is_the_one_chosen_for_the_workers_memory():
    """25, on purpose. See the measurements beside ``_CUT_BATCH_SIZE``.

    Pinned because the number looks like one that could be raised for speed by
    someone who has not read why it is what it is: a larger batch saves a
    couple of seconds per track and costs resident memory in a worker with a
    1 GB limit and a history of dying under memory pressure (#841).
    """
    assert audio_service._CUT_BATCH_SIZE == 25


# ── Chunking ─────────────────────────────────────────────────────────────────


def test_spans_are_cut_a_batch_at_a_time_and_only_when_reached(monkeypatch):
    """At the size the worker really uses: 60 spans are 25, 25 and 10."""
    rec = _Recorder(monkeypatch)
    cuts = _cuts(60)
    cutter = _SpanCutter(Path("/a/111.wav"), "Kira", cuts)

    assert cutter.cut(0) == cuts[0][2]
    assert [len(b) for b in rec.batches] == [25], "it cut further ahead than one batch"
    for i in range(1, 25):
        cutter.cut(i)
    assert [len(b) for b in rec.batches] == [25], "a span already cut was cut again"

    for i in range(25, 60):
        assert cutter.cut(i) == cuts[i][2]
    assert [len(b) for b in rec.batches] == [25, 25, 10]
    # Every span exactly once, in order, and never one at a time.
    assert [n for b in rec.batches for n in b] == [f"111_{i}.wav" for i in range(60)]
    assert rec.singles == []


def test_a_span_the_language_probe_already_did_is_never_cut(monkeypatch):
    """The cutter is given only the spans still to transcribe."""
    monkeypatch.setattr(audio_service, "_CUT_BATCH_SIZE", 4)
    rec = _Recorder(monkeypatch)
    cuts = {i: c for i, c in _cuts(9).items() if i != 5}
    cutter = _SpanCutter(Path("/a/111.wav"), "Kira", cuts)
    for i in cuts:
        cutter.cut(i)

    assert rec.batches == [
        ["111_0.wav", "111_1.wav", "111_2.wav", "111_3.wav"],
        ["111_4.wav", "111_6.wav", "111_7.wav", "111_8.wav"],
    ]


def test_a_lone_span_is_cut_by_the_single_cut(monkeypatch):
    """A batch of one would be the same process with more to go wrong."""
    monkeypatch.setattr(audio_service, "_CUT_BATCH_SIZE", 4)
    rec = _Recorder(monkeypatch)
    cutter = _SpanCutter(Path("/a/111.wav"), "Kira", _cuts(5))
    for i in range(5):
        cutter.cut(i)

    assert [len(b) for b in rec.batches] == [4]
    assert rec.singles == ["111_4.wav"]


# ── A failed batch ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "error",
    [
        _failed(),
        FileNotFoundError(2, "No such file or directory: 'ffmpeg'"),
        OSError(7, "Argument list too long"),
    ],
    ids=["non-zero exit", "ffmpeg missing", "command too long"],
)
def test_a_failed_batch_is_cut_one_span_at_a_time_and_says_so_once(
    monkeypatch, caplog, error
):
    monkeypatch.setattr(audio_service, "_CUT_BATCH_SIZE", 3)
    # Only the first batch fails: the next one must be tried as a batch again.
    rec = _Recorder(monkeypatch, batch_error=lambda n: error if n == 1 else None)
    cutter = _SpanCutter(Path("/a/111.wav"), "Kira", _cuts(6))

    with caplog.at_level("WARNING", logger=audio_service.log.name):
        cutter.cut(0)
        assert rec.singles == ["111_0.wav"], "the fallback cut ahead of the walk"
        for i in range(1, 6):
            cutter.cut(i)

    assert [len(b) for b in rec.batches] == [3, 3]
    assert rec.singles == ["111_0.wav", "111_1.wav", "111_2.wav"]
    fallbacks = [r for r in caplog.records if "one at a time" in r.getMessage()]
    assert len(fallbacks) == 1
    assert "3 span(s) of 'Kira'" in fallbacks[0].getMessage()


def test_the_fallback_log_carries_ffmpegs_reason_and_not_the_command(
    monkeypatch, caplog
):
    monkeypatch.setattr(audio_service, "_CUT_BATCH_SIZE", 2)
    _Recorder(monkeypatch, batch_error=_failed("a\nInvalid data found\n"))
    cutter = _SpanCutter(Path("/a/111.wav"), "Kira", _cuts(2))
    with caplog.at_level("WARNING", logger=audio_service.log.name):
        cutter.cut(0)

    message = caplog.records[-1].getMessage()
    assert "exit status 1: Invalid data found" in message
    assert "-nostdin" not in message and "…" not in message


def test_a_span_ffmpeg_cannot_cut_fails_where_it_always_did(monkeypatch):
    """The outcome per span is the one the single cut gives.

    Before batches, a span ffmpeg could not cut raised ``CalledProcessError``
    out of ``_cut_segment`` when the walk reached *that span* — after the spans
    before it had been cut and transcribed. A failed batch must not move that:
    not earlier (the batch's own failure is not the span's), and not swallowed.
    """
    monkeypatch.setattr(audio_service, "_CUT_BATCH_SIZE", 4)
    rec = _Recorder(monkeypatch, batch_error=_failed(), single_error_on={"111_2.wav"})
    cutter = _SpanCutter(Path("/a/111.wav"), "Kira", _cuts(4))

    cutter.cut(0)
    cutter.cut(1)
    with pytest.raises(subprocess.CalledProcessError):
        cutter.cut(2)
    assert rec.singles == ["111_0.wav", "111_1.wav", "111_2.wav"]


def test_a_failed_batch_leaves_no_half_written_span_behind(monkeypatch, tmp_path):
    monkeypatch.setattr(audio_service, "_CUT_BATCH_SIZE", 3)
    cuts = _cuts(3, tmp=tmp_path)

    def half_done(src, batch):
        batch[0][2].write_bytes(b"RIFF only the start")
        raise _failed()

    monkeypatch.setattr(audio_service, "_cut_segments_batch", half_done)
    monkeypatch.setattr(audio_service, "_cut_segment", lambda *a: None)
    _SpanCutter(Path("/a/111.wav"), "Kira", cuts).cut(0)

    assert list(tmp_path.iterdir()) == []


# ── Time ─────────────────────────────────────────────────────────────────────


def test_a_batchs_timeout_grows_with_it_but_is_not_a_wait_per_span():
    one = audio_service._FFMPEG_TIMEOUT
    full = audio_service._cut_batch_timeout(audio_service._CUT_BATCH_SIZE)

    assert audio_service._cut_batch_timeout(2) > one
    assert audio_service._cut_batch_timeout(40) > audio_service._cut_batch_timeout(20)
    # A full batch is allowed a small multiple of one cut's time, where the
    # spans cut one after another could have waited once each.
    assert full <= 2 * one
    assert full < audio_service._CUT_BATCH_SIZE * one / 10


def test_the_batch_process_is_given_the_scaled_timeout(monkeypatch, tmp_path):
    seen = {}

    def fake_run(cmd, **kwargs):
        seen.update(kwargs)
        for arg in cmd:
            if arg.startswith(str(tmp_path)):
                Path(arg).write_bytes(b"")

    monkeypatch.setattr(audio_service.subprocess, "run", fake_run)
    cuts = list(_cuts(7, tmp=tmp_path).values())
    audio_service._cut_segments_batch(Path("/a/111.wav"), cuts)

    assert seen["timeout"] == audio_service._cut_batch_timeout(7)
    assert seen["check"] is True


def test_a_batch_that_timed_out_is_not_retried_span_by_span(monkeypatch, tmp_path):
    """One wait, then the failure — as a timed-out single cut has always been.

    Falling back would start the same hung ffmpeg again for the first span and
    wait out ``_FFMPEG_TIMEOUT`` a second time to learn the same thing.
    """
    monkeypatch.setattr(audio_service, "_CUT_BATCH_SIZE", 3)
    cuts = _cuts(3, tmp=tmp_path)
    singles = []

    def hang(src, batch):
        batch[1][2].write_bytes(b"partial")
        raise subprocess.TimeoutExpired(["ffmpeg"], 636.0)

    monkeypatch.setattr(audio_service, "_cut_segments_batch", hang)
    monkeypatch.setattr(audio_service, "_cut_segment", lambda *a: singles.append(a))

    with pytest.raises(subprocess.TimeoutExpired):
        _SpanCutter(Path("/a/111.wav"), "Kira", cuts).cut(0)
    assert singles == []
    assert list(tmp_path.iterdir()) == []


def test_a_clean_exit_that_wrote_no_file_counts_as_a_failed_batch(
    monkeypatch, tmp_path
):
    """Exit status 0 is not trusted on its own to mean every span exists."""
    cuts = list(_cuts(3, tmp=tmp_path).values())

    def writes_all_but_one(cmd, **kwargs):
        cuts[0][2].write_bytes(b"")
        cuts[2][2].write_bytes(b"")

    monkeypatch.setattr(audio_service.subprocess, "run", writes_all_but_one)
    with pytest.raises(FileNotFoundError, match="111_1.wav"):
        audio_service._cut_segments_batch(Path("/a/111.wav"), cuts)

    # …which the cutter answers the way it answers any failed batch.
    monkeypatch.setattr(audio_service, "_CUT_BATCH_SIZE", 3)
    singles = []
    monkeypatch.setattr(
        audio_service, "_cut_segment", lambda s, a, b, d: singles.append(d.name)
    )
    cutter = _SpanCutter(Path("/a/111.wav"), "Kira", _cuts(3, tmp=tmp_path))
    cutter.cut(0)
    assert singles == ["111_0.wav"]


# ── Through transcribe_track_vad: same result, and nothing left on disk ──────


def _install_track(monkeypatch, spans, *, batch_error=None, single_error_on=()):
    """A track of *spans* whose cuts write real (empty) files, and say where."""
    written: list[Path] = []
    batches: list[int] = []

    monkeypatch.setattr(audio_service, "_wav_duration_seconds", lambda p: 4000.0)
    monkeypatch.setattr(audio_service, "_run_silencedetect", lambda *a, **k: "")
    monkeypatch.setattr(audio_service, "parse_silencedetect", lambda *a, **k: [])
    monkeypatch.setattr(audio_service, "compute_speech_spans", lambda *a, **k: spans)

    def single(src, start, end, dst):
        if dst.name in single_error_on:
            raise _failed()
        dst.write_bytes(b"")
        written.append(dst)

    def batch(src, cuts):
        batches.append(len(cuts))
        if batch_error is not None:
            cuts[0][2].write_bytes(b"half")
            written.append(cuts[0][2])
            raise batch_error
        for _a, _b, dst in cuts:
            dst.write_bytes(b"")
            written.append(dst)

    monkeypatch.setattr(audio_service, "_cut_segment", single)
    monkeypatch.setattr(audio_service, "_cut_segments_batch", batch)
    return written, batches


def _span_index(path) -> int:
    tail = Path(path).stem.rsplit("_", 1)[1]
    return int(tail[4:]) if tail.startswith("lang") else int(tail)


async def _answers(track, endpoint_url, api_key="", *, return_language=False, **_):
    assert track.path.is_file(), f"{track.path.name} was sent before it was cut"
    segments = [{"start": 0.25, "end": 0.75, "text": f"w{_span_index(track.path)}"}]
    return (segments, "en") if return_language else segments


async def _run():
    track = Track(path=Path("/audio/s/111.wav"), label="Kira", owner_id="111")
    return await audio_service.transcribe_track_vad(
        track, "http://whisper:8091", min_silence_ms=2000, noise_floor_db=-45
    )


def _spans(n):
    # Span 3 is the longest, so it is the one the language probe transcribes.
    return [(i * 10.0, i * 10.0 + (2.0 if i == 3 else 1.0)) for i in range(n)]


async def test_segments_orders_and_offsets_do_not_depend_on_how_spans_were_cut(
    monkeypatch,
):
    """Batched, fallen back, or a batch of one: the same transcript."""
    results = []
    for size, error in [(5, None), (5, _failed()), (1, None), (25, None)]:
        monkeypatch.setattr(audio_service, "_CUT_BATCH_SIZE", size)
        _install_track(monkeypatch, _spans(12), batch_error=error)
        monkeypatch.setattr(audio_service, "transcribe_track", _answers)
        results.append(await _run())

    segments, total, kept = results[0]
    assert [(s["start"], s["text"]) for s in segments] == [
        (i * 10.0 + 0.25, f"w{i}") for i in range(12)
    ]
    assert (total, kept) == (4000.0, pytest.approx(13.0))
    assert all(r == results[0] for r in results[1:])


async def test_the_span_files_are_gone_when_the_track_is_done(monkeypatch):
    monkeypatch.setattr(audio_service, "_CUT_BATCH_SIZE", 5)
    written, batches = _install_track(monkeypatch, _spans(12))
    monkeypatch.setattr(audio_service, "transcribe_track", _answers)
    await _run()

    # The probe's span, then eleven more: two batches of five and a single.
    assert batches == [5, 5]
    assert len(written) == 12
    directory = written[0].parent
    assert directory.name.startswith("qb-vad-")
    assert {p.parent for p in written} == {directory}, "a span was cut elsewhere"
    assert not directory.exists()


async def test_the_span_files_are_gone_when_a_batch_and_then_a_span_fail(monkeypatch):
    monkeypatch.setattr(audio_service, "_CUT_BATCH_SIZE", 5)
    written, _ = _install_track(
        monkeypatch, _spans(12), batch_error=_failed(), single_error_on={"111_2.wav"}
    )
    monkeypatch.setattr(audio_service, "transcribe_track", _answers)

    with pytest.raises(subprocess.CalledProcessError):
        await _run()
    assert written and not written[0].parent.exists()


async def test_the_span_files_are_gone_when_transcription_fails_the_run(monkeypatch):
    monkeypatch.setattr(audio_service, "_CUT_BATCH_SIZE", 5)
    monkeypatch.setattr(audio_service, "_SPAN_RETRY_BACKOFF_SECONDS", 0)
    written, _ = _install_track(monkeypatch, _spans(12))

    async def down(track, *a, return_language=False, **k):
        if return_language:
            return await _answers(track, *a, return_language=True, **k)
        raise RuntimeError("Whisper service returned 500")

    monkeypatch.setattr(audio_service, "transcribe_track", down)
    with pytest.raises(RuntimeError, match="Refusing to build a transcript"):
        await _run()
    assert len(written) == 12 and not written[0].parent.exists()


async def test_the_span_files_are_gone_when_the_run_is_cancelled(monkeypatch):
    """Cancelled mid-track, with a batch cut and most of it not yet sent."""
    monkeypatch.setattr(audio_service, "_CUT_BATCH_SIZE", 5)
    written, _ = _install_track(monkeypatch, _spans(12))

    async def cancelled_on_the_second_span(track, *a, return_language=False, **k):
        if return_language or _span_index(track.path) == 0:
            return await _answers(track, *a, return_language=return_language, **k)
        raise asyncio.CancelledError

    monkeypatch.setattr(audio_service, "transcribe_track", cancelled_on_the_second_span)
    with pytest.raises(asyncio.CancelledError):
        await _run()
    # The probe's file and the first batch of five were on disk at that point.
    assert len(written) == 6 and not written[0].parent.exists()


# ── The bytes, against real ffmpeg ───────────────────────────────────────────

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None,
    reason=(
        "ffmpeg is not installed. The same comparison runs over the synthetic "
        "session's tracks in test_synthetic_session_guards.py, in the CI job "
        "that is not allowed to skip."
    ),
)


def _write_tones(path: Path, *, seconds: int, rate: int, channels: int) -> None:
    """Tones with noise on them, in bursts, with digital silence between.

    Generated here so that no audio is committed for this test. Noise matters:
    a pure tone cut one sample off is still a tone, and two wrong cuts of it
    can agree with each other.
    """
    rnd = random.Random(684)
    with wave.open(str(path), "wb") as out:
        out.setnchannels(channels)
        out.setsampwidth(2)
        out.setframerate(rate)
        for second in range(seconds):
            if second % 4 == 3:
                out.writeframes(bytes(2 * rate * channels))
                continue
            freq = (220, 330, 440, 1320)[second % 4]
            out.writeframes(
                array.array(
                    "h",
                    (
                        int(9000 * math.sin(2 * math.pi * freq * i / rate))
                        + rnd.randint(-400, 400)
                        for i in range(rate)
                        for _ in range(channels)
                    ),
                ).tobytes()
            )


def _awkward_spans(seconds: float) -> list[tuple[float, float]]:
    """Spans chosen for their boundaries, not their content.

    The first sample; boundaries that are not whole milliseconds, which round;
    one that rounds *up*; the half-millisecond tie; a span a few samples long;
    overlapping spans; one ending on the last sample; one running past the end
    of the file; and enough ordinary ones that the batch is more than one.
    """
    rnd = random.Random(433)
    spans = [
        (0.0, 1.2345678),
        (0.9994, 2.0006),
        (2.0005, 2.9995),
        (3.3333333, 3.3343333),
        (4.0, 9.0),
        (6.5, 7.25),
        (seconds - 1.23456, seconds),
        (seconds - 0.5, seconds + 2.0),
    ]
    at = 9.0
    while at < seconds - 3:
        length = rnd.uniform(0.2, 1.8)
        spans.append((at, at + length))
        at += length + rnd.uniform(0.1, 1.0)
    return spans


@needs_ffmpeg
@pytest.mark.parametrize(
    "rate,channels",
    [(16000, 1), (48000, 2)],
    ids=["16 kHz mono (what the bot writes)", "48 kHz stereo (resampled)"],
)
def test_a_batch_writes_the_bytes_the_single_cut_writes(
    tmp_path, monkeypatch, rate, channels
):
    """Every output of the batch, compared byte for byte with ``_cut_segment``'s.

    Whole files, header included: the sample format, rate, channel count, the
    RIFF sizes and the muxer's ``LIST`` chunk are all part of what is sent.

    The resampled case is the one that tells the two possible batch forms
    apart. With one decode feeding every output, the resampler runs across each
    span's edges and the first and last samples of a span differ from a cut
    that started decoding *at* the span.
    """
    monkeypatch.setattr(audio_service, "_CUT_BATCH_SIZE", 8)
    seconds = 40
    src = tmp_path / "track.wav"
    _write_tones(src, seconds=seconds, rate=rate, channels=channels)
    spans = _awkward_spans(float(seconds))
    assert len(spans) > 2 * 8, "this has to span more than two batches"

    single_dir = tmp_path / "single"
    batch_dir = tmp_path / "batch"
    single_dir.mkdir()
    batch_dir.mkdir()

    for i, (start, end) in enumerate(spans):
        audio_service._cut_segment(src, start, end, single_dir / f"track_{i}.wav")

    spawned = []
    real_run = subprocess.run

    def counting_run(cmd, **kwargs):
        spawned.append(cmd)
        return real_run(cmd, **kwargs)

    monkeypatch.setattr(audio_service.subprocess, "run", counting_run)
    cutter = _SpanCutter(
        src,
        "Kira",
        {i: (a, b, batch_dir / f"track_{i}.wav") for i, (a, b) in enumerate(spans)},
    )
    for i in range(len(spans)):
        cutter.cut(i)

    assert len(spawned) == math.ceil(len(spans) / 8), "it fell back to single cuts"
    different = [
        i
        for i in range(len(spans))
        if (single_dir / f"track_{i}.wav").read_bytes()
        != (batch_dir / f"track_{i}.wav").read_bytes()
    ]
    assert different == [], f"spans {different} are not the bytes _cut_segment writes"

    # And the cuts are what they are supposed to be, so two equally wrong
    # commands cannot pass this by agreeing: 16 kHz mono 16-bit, and exactly
    # the span's samples for a span that lies inside the file.
    with wave.open(str(batch_dir / "track_4.wav"), "rb") as wf:
        assert (wf.getframerate(), wf.getnchannels(), wf.getsampwidth()) == (
            16000,
            1,
            2,
        )
        assert wf.getnframes() == 5 * 16000
    if (rate, channels) == (16000, 1):
        with wave.open(str(src), "rb") as wf:
            wf.setpos(4 * 16000)
            expected = wf.readframes(5 * 16000)
        with wave.open(str(batch_dir / "track_4.wav"), "rb") as wf:
            assert wf.readframes(5 * 16000) == expected


@needs_ffmpeg
def test_a_track_ffmpeg_cannot_read_fails_as_the_single_cut_does(tmp_path, caplog):
    """The fallback against the real thing, not a double of it.

    A file that is not audio makes the batch exit non-zero. The spans are then
    offered to ``_cut_segment``, which raises what it has always raised for
    such a file — so what reaches the caller is the single cut's own error,
    from the first span, and the batch's failure is only a line in the log.
    """
    src = tmp_path / "track.wav"
    src.write_bytes(b"this is not a WAV file at all\n" * 50)
    out = tmp_path / "out"
    out.mkdir()
    cutter = _SpanCutter(
        src, "Kira", {i: (i * 2.0, i * 2.0 + 1.0, out / f"t_{i}.wav") for i in range(4)}
    )

    with caplog.at_level("WARNING", logger=audio_service.log.name):
        with pytest.raises(subprocess.CalledProcessError) as single_error:
            cutter.cut(0)

    assert "-map" not in single_error.value.cmd, "the batch's error reached the caller"
    fallbacks = [r for r in caplog.records if "one at a time" in r.getMessage()]
    assert len(fallbacks) == 1 and "exit status" in fallbacks[0].getMessage()
    assert [p for p in out.iterdir() if p.stat().st_size > 0] == []
