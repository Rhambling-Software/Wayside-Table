"""Recorded audio to text: reading tracks, finding the speech, transcribing it.

What happens to the text afterwards is beside this file (#1669):
:mod:`app.services.transcript_filter` drops what the recognizer made up,
:mod:`app.services.transcript_assembly` puts the speakers together, and
:mod:`app.services.summary_writer` writes the summary.

Called by the ``process_audio`` job after the bot has written one 16 kHz mono
WAV per speaker to the session's folder on the shared ``audio_temp`` volume and
told ``POST /api/bot/sessions/{id}/audio`` where it is. The recognizer is read
from app_settings (``whisper_config``). The bundled one is a WhisperX server:

    POST {url}/transcribe          one file; form: audio, speaker
                                   returns {"segments": [{start, end, text,
                                   speaker}], "language"}

Each track is its own request.

Never log transcript text or audio content: ids, counts and durations only.
"""

import asyncio
from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
import logging
from pathlib import Path
import re
import subprocess
import tempfile
import wave

import httpx

from app.config import BASE_ASR_TIMEOUT_SECONDS
from app.providers.asr import (
    _SEGMENT_GAP_SECONDS,
    audio_duration_seconds,
    transcribe_to_completion,
)
from app.providers.errors import ProviderInputTooLargeError, ProviderRateLimitError
from app.providers.registry import resolve_asr_provider
from app.services.guarded_http import AddressRefused
from app.services.recorded_tracks import Track, UNREADABLE_WAV, _wav_duration_seconds
from app.services.transcript_assembly import check_every_speaker_was_transcribed
from app.services.transcription_losses import TranscriptionLosses


log = logging.getLogger(__name__)


# The GPU-profile baselines. What is actually used is ``ai_timeouts()``,
# resolved per call, so the CPU profile can multiply them (#353). Kept as names
# because they are still the numbers to reason about.
_TRANSCRIBE_TIMEOUT = BASE_ASR_TIMEOUT_SECONDS  # 10 minutes on a GPU
_FFMPEG_TIMEOUT = 600.0  # 10 minutes — silencedetect scans the whole track

# Padding kept on each side of a detected speech span so word onsets/offsets are
# not clipped when the track is cut for transcription.
_VAD_PADDING_MS = 300


def words_as_dicts(words) -> list[dict]:
    """One segment's words in the shape the pipeline and the rows carry (#352).

    Four keys, and the same four for every provider: ``word``, ``start``,
    ``end``, ``interpolated``. That is what makes the persisted form comparable
    across adapters — the local server's alignment scores and a managed API's
    per-word confidence are on different scales and neither has a reader, so
    keeping them here would only guarantee that two runs of the same session on
    two providers stored visibly different things for no gain.

    ``interpolated`` is the key that has to survive. It is the difference
    between "this quote starts here" and "this quote starts somewhere around
    here", and it is what ``anchor_highlights`` checks before tightening a
    highlight onto a word.
    """
    return [
        {
            "word": word.text,
            "start": word.start,
            "end": word.end,
            "interpolated": word.interpolated,
        }
        for word in words
    ]


async def transcribe_track(
    track: Track,
    endpoint_url: str,
    api_key: str = "",
    *,
    language: str | None = None,
    return_language: bool = False,
    asr_provider: str | None = None,
    asr_model: str = "",
    asr_campaign_address: bool = False,
    vocabulary: tuple[str, ...] = (),
) -> list[dict] | tuple[list[dict], str | None]:
    """Transcribe a single 16 kHz mono WAV track, returning timestamped segments.

    Each returned segment dict has ``"start"`` (float seconds), ``"end"`` (float
    seconds), ``"text"`` (str), ``"speaker"`` (the track's resolved label), and
    ``"track_owner_id"`` (the Discord user id that owns the file).

    *language* pins the transcription language instead of letting the server
    detect it. This matters far more than it looks: see
    :func:`_detect_track_language`.

    With *return_language* the server's detected language is returned alongside
    the segments, so a caller can detect once and reuse the answer.

    *vocabulary* is campaign proper nouns to bias the model toward; the adapter
    maps it to whatever its provider accepts, and truncates to the declared
    limit. It is assembled once per session by ``vocabulary_service`` and
    carried down to every request, including every VAD span (#355).

    *asr_model* names the transcription model for a provider that takes one.
    Blank is correct for the bundled server, which chooses its own, and falls
    back to a per-host default on the OpenAI-compatible adapter (#128).

    Raises RuntimeError on Whisper errors or empty audio.

    ## Why this goes through the provider abstraction (#350)

    The wire format is unchanged — the bundled adapter sends the same multipart
    ``POST /transcribe`` with the same fields — but the transport now lives
    behind a contract several providers can satisfy, so adding a managed one is
    a registry entry rather than a branch here.

    Each segment dict also carries ``"words"`` — ``{word, start, end,
    interpolated}`` in track-relative seconds (#352). It travels rather than
    branches: ``merge_attributed_transcript`` and the renderer never look at it,
    ``anchor_highlights`` tightens a quote's anchor when it is there and
    measured, and the transcript rows persist it. Every provider fills it —
    interpolated from segments where the provider has nothing better — so
    nothing downstream has to know which one ran.

    ``confidence`` is deliberately dropped on the way into the dict. Nothing
    consumes it, and carrying it would make the persisted shape differ between
    an adapter that reports scores and one that does not, for a value no reader
    would then be able to compare.

    Speaker identity is stamped here from the ``Track`` we submitted. It cannot
    come from the provider — :class:`TranscriptionResult` has no speaker field
    at all — which is the structural version of the rule #342 had to enforce by
    convention.
    """
    provider = resolve_asr_provider(
        endpoint_url,
        provider=asr_provider,
        api_key=api_key,
        model=asr_model,
        campaign_address=asr_campaign_address,
    )

    log.info(
        "Transcribing track for %r via %s (%s)",
        track.label,
        endpoint_url,
        provider.capabilities.name,
    )

    result = await transcribe_to_completion(
        provider,
        # The label, so the value the server sees and logs is what it always
        # was. It is write-only from our side: the echo comes back and is
        # discarded, because ownership is authoritative (#342).
        track_id=track.label,
        audio_path=track.path,
        language=language,
        vocabulary=vocabulary,
    )

    segments = [
        {
            "start": seg.start,
            "end": seg.end,
            "text": seg.text,
            "speaker": track.label,
            "track_owner_id": track.owner_id,
            "words": words_as_dicts(seg.words),
        }
        for seg in result.segments
    ]

    log.info(
        "Track transcription complete: speaker=%r segments=%d%s",
        track.label,
        len(segments),
        f" (degraded: {', '.join(result.degraded)})" if result.degraded else "",
    )
    if return_language:
        return segments, result.language
    return segments


#: The most audio one request carries when silence trimming is off (#1628).
#: Thirty minutes at three times real time fits the ten-minute deadline.
_WHOLE_TRACK_MAX_SECONDS = 30 * 60.0


def _is_long_track(track: Track) -> bool:
    try:
        return _wav_duration_seconds(track.path) > _WHOLE_TRACK_MAX_SECONDS
    except UNREADABLE_WAV:
        return False  # sent whole, for the server to refuse


def _measured_speech_seconds(track: Track) -> float | None:
    """How much speech *track* holds by the default thresholds, or None when it
    can't be measured."""
    from app.services import settings_service

    try:
        total = _wav_duration_seconds(track.path)
        stderr = _run_silencedetect(
            track.path,
            settings_service.VAD_DEFAULT_NOISE_FLOOR_DB,
            settings_service.VAD_DEFAULT_MIN_SILENCE_MS,
        )
    except (*UNREADABLE_WAV, subprocess.SubprocessError) as exc:
        log.warning(
            "Could not measure the speech of %r: %s", track.label, type(exc).__name__
        )
        return None
    spans = compute_speech_spans(parse_silencedetect(stderr, total), total)
    return sum(end - start for start, end in spans)


async def transcribe_session(
    tracks: list[Track],
    endpoint_url: str,
    api_key: str = "",
    *,
    language: str | None = None,
    asr_provider: str | None = None,
    asr_model: str = "",
    asr_campaign_address: bool = False,
    vocabulary: tuple[str, ...] = (),
    losses: TranscriptionLosses | None = None,
) -> list[dict]:
    """Transcribe every per-speaker track and merge the results.

    One request per track, through :func:`transcribe_track`, which stamps each
    segment with the label of the file it sent. Attribution therefore never
    depends on anything the server says.

    ## Why this is a loop and not one ``/transcribe/session`` request (#342)

    It used to send every WAV in a single request with a JSON array of speaker
    labels, and recover attribution by mapping each returned label back to the
    track it was sent for. That join is the defect #342 was opened about, and it
    cannot be repaired by joining on a better key.

    A *one-directional* swap was caught: the victim track ends up with no
    segments and trips ``check_every_speaker_was_transcribed``. A **symmetric**
    swap was not. If a server keys results by upload position rather than by
    source file, Kira's audio returns labelled "Bryn" and Bryn's labelled
    "Kira" — every label that was sent comes back, so every segment resolves,
    every track receives segments, the coverage check passes, and the entire
    session is misattributed with nothing raised and nothing logged. That is
    verbatim the scenario #342's body describes as the reason it exists.

    #342's proposed fix — "zip results back to tracks by an explicit identifier
    rather than by position" — would not have closed it. A permutation of ids
    survives an id-join exactly as a permutation of names survives a name-join.
    *Any* echo-based join is unverifiable in principle, because the only thing
    that could confirm it is the very association being asserted.

    One file per request removes the join entirely: the response can only be
    about the file that was sent, so there is nothing to permute. This is what
    the VAD path has always done — and VAD is on by default (#323), so the safe
    shape was already the shipping one for most deployments, and this brings the
    remaining path in line rather than inventing anything.

    ## What it costs

    N requests instead of 1. The same endpoint the VAD path already calls many
    times per session, so it is a proven shape rather than a new load pattern;
    per-file is also the ordinary Whisper contract, where ``/transcribe/session``
    was a custom multi-file extension.

    Sequential, matching ``transcribe_session_vad`` and for the same reason: a
    local server has a small fixed slot count, so firing every track at once
    queues behind it anyway or trips a hosted provider's rate limit. The whole
    ASR phase now runs inside one declared provider slot (#356), so this loop
    stays sequential by design rather than by omission — it is one session's
    share of the endpoint, and the cap is what stops a second session joining
    it.

    ## Long tracks (#1628)

    A track longer than ``_WHOLE_TRACK_MAX_SECONDS`` is cut into overlapping
    windows of that length. A four-hour track in one request had ten minutes to
    come back, which a slow GPU cannot meet, so the session failed every time.
    Nothing is trimmed: every second is still sent. *losses* collects the
    windows that had to be left out.

    Raises RuntimeError on Whisper errors, or if a track with real speech comes
    back with nothing.
    """
    losses = TranscriptionLosses() if losses is None else losses
    segments: list[dict] = []
    for track in tracks:
        if _is_long_track(track):
            cut, _total, _sent = await transcribe_track_vad(
                track,
                endpoint_url,
                api_key,
                min_silence_ms=None,
                language=language,
                # A pinned language is certain; there is nothing to detect.
                language_probe_seconds=float("inf") if language else 0.0,
                asr_provider=asr_provider,
                asr_model=asr_model,
                asr_campaign_address=asr_campaign_address,
                max_span_seconds=_WHOLE_TRACK_MAX_SECONDS,
                vocabulary=vocabulary,
                losses=losses,
            )
            segments.extend(cut)
            continue
        segments.extend(
            await transcribe_track(
                track,
                endpoint_url,
                api_key,
                language=language,
                asr_provider=asr_provider,
                asr_model=asr_model,
                asr_campaign_address=asr_campaign_address,
                vocabulary=vocabulary,
            )
        )
    losses.judge()

    # Silent tracks are dropped before transcription (#348), so a speaker who
    # comes back with nothing was usually skipped by the server, not quiet
    # (#343). Usually: one cough is enough to keep a track, and that player must
    # not fail the session for everyone else (#1628). So the tracks that came
    # back empty, and only those, are measured, and judged as the trimmed path
    # judges its own.
    heard = {s["track_owner_id"] for s in segments}
    speech: dict[str, float] = {}
    for track in tracks:
        if track.owner_id not in heard:
            seconds = await asyncio.to_thread(_measured_speech_seconds, track)
            if seconds is not None:
                speech[track.owner_id] = seconds
    check_every_speaker_was_transcribed(tracks, segments, speech)

    log.info(
        "Session transcription complete: %d segments across %d speaker(s)",
        len(segments),
        len(tracks),
    )
    return segments


# ── VAD silence trimming ──────────────────────────────────────────────────────
#
# The bot uploads per-speaker WAVs padded with silence to the full session
# length, so a speaker who talks 8 minutes in a 4-hour session still ships a
# 4-hour track.  When enabled, this path uses ffmpeg ``silencedetect`` to find
# the speech spans in each track, cuts the track down to just those spans, and
# transcribes only the speech — cutting Whisper time/cost dramatically.
#
# CORRECTNESS: every span is transcribed as its own file whose timestamps start
# at 0, so each returned segment is offset by the span's session-relative start
# time before it is merged.  The merged transcript is therefore identical
# (ordering, timings, speaker attribution) to the untrimmed path.

_SILENCE_START_RE = re.compile(r"silence_start:\s*(-?[\d.]+)")
_SILENCE_END_RE = re.compile(r"silence_end:\s*(-?[\d.]+)")


def parse_silencedetect(
    stderr: str, total_duration: float
) -> list[tuple[float, float]]:
    """Parse ffmpeg ``silencedetect`` stderr into a list of ``(start, end)`` silences.

    ffmpeg emits paired ``silence_start`` / ``silence_end`` lines.  A trailing
    ``silence_start`` with no matching ``silence_end`` means the track is silent
    through to the end, so it is closed at *total_duration*.  Only silences that
    ffmpeg deemed long enough (its ``d=`` threshold) appear here, so shorter gaps
    are implicitly folded into the surrounding speech.
    """
    starts = [float(m) for m in _SILENCE_START_RE.findall(stderr)]
    ends = [float(m) for m in _SILENCE_END_RE.findall(stderr)]

    silences: list[tuple[float, float]] = []
    for i, start in enumerate(starts):
        end = ends[i] if i < len(ends) else total_duration
        start = max(0.0, min(start, total_duration))
        end = max(0.0, min(end, total_duration))
        if end > start:
            silences.append((start, end))
    silences.sort()
    return silences


def compute_speech_spans(
    silences: list[tuple[float, float]],
    total_duration: float,
    padding_ms: int = _VAD_PADDING_MS,
) -> list[tuple[float, float]]:
    """Return padded, merged speech spans as the complement of *silences*.

    The spans are the parts of ``[0, total_duration]`` not covered by a silence,
    each expanded by ``padding_ms`` on either side (clamped to the track) and
    merged where the padding makes neighbours overlap or touch.  A fully silent
    track yields an empty list.
    """
    if total_duration <= 0:
        return []

    padding_s = max(0, padding_ms) / 1000.0

    raw: list[tuple[float, float]] = []
    cursor = 0.0
    for s_start, s_end in silences:
        if s_start > cursor:
            raw.append((cursor, min(s_start, total_duration)))
        cursor = max(cursor, s_end)
    if cursor < total_duration:
        raw.append((cursor, total_duration))

    merged: list[tuple[float, float]] = []
    for a, b in raw:
        pa = max(0.0, a - padding_s)
        pb = min(total_duration, b + padding_s)
        if pb <= pa:
            continue
        if merged and pa <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], pb))
        else:
            merged.append((pa, pb))
    return merged


# ── Provider size limits, and cutting spans down to them (#350, #128) ─────────
#
# A managed provider caps what one request may carry — 25 MB on both OpenAI and
# Groq — and the contract is explicit that the *caller* owns cutting input to
# fit. An adapter that chunked internally would return timestamps in its own
# private frame, which is the #320 misattribution all over again.
#
# VAD spans are the cutting machinery that already exists, and they are usually
# enough: they are speech runs bounded by silence, and a session's are far
# shorter than the cap. But they are not *guaranteed* to be. A speaker who
# genuinely talks for a quarter of an hour without a two-second pause, or —
# far more likely — a noise floor set so high that ``silencedetect`` finds no
# silence at all and the whole track comes back as one span, both produce a
# span the provider will refuse. So an oversized span is cut again, here, at
# fixed windows.

# Bytes per second of the WAV ``_cut_segment`` writes: 16 kHz, mono, 16-bit.
# The cut format is fixed by that function, so this is not an assumption about
# the source file.
_CUT_BYTES_PER_SECOND = 16000 * 2
_WAV_HEADER_BYTES = 44

# Windows are sized to this share of the declared limit. ffmpeg's output is a
# few hundred bytes larger than the arithmetic (header chunks, and the frame
# count rounding up), and a window that lands one byte over the cap is refused
# in full — so the margin buys back a whole request.
_SPAN_SIZE_SAFETY = 0.98

# Seconds shared between adjacent windows of a split span. The cut is made
# mid-word by construction — that is what "no silence to cut at" means — so
# each window is given a little of its neighbour's audio to hear the word from
# both sides. Only one of the two transcriptions of that second is kept; see
# :func:`split_oversized_spans`.
_SPAN_WINDOW_OVERLAP_SECONDS = 2.0


@dataclass(frozen=True)
class SpanWindow:
    """One request's worth of audio, and which of its output to keep.

    ``start``/``end`` are the audio to send, track-relative. ``keep_from`` and
    ``keep_to`` are the session-relative bounds of the output this window is
    *responsible* for; a window that was not split is responsible for all of it
    and carries infinities.

    The two differ only for a split span, and that difference is the whole
    point: adjacent windows overlap on the wire so the model hears a straddling
    word in context, then each keeps only the half of the overlap nearer to it,
    so no second of audio is transcribed into the transcript twice.
    """

    start: float
    end: float
    keep_from: float = float("-inf")
    keep_to: float = float("inf")

    @property
    def seconds(self) -> float:
        return max(0.0, self.end - self.start)

    def keeps(self, segment: dict) -> bool:
        """Is this already-offset *segment* this window's responsibility?

        By midpoint, so a segment straddling a seam belongs to exactly one
        window — the one it is mostly in. Testing the start would double a
        segment that begins before the seam and ends after it; testing
        containment would drop it from both.
        """
        midpoint = (float(segment["start"]) + float(segment["end"])) / 2.0
        return self.keep_from <= midpoint < self.keep_to


def provider_max_span_seconds(capabilities) -> float | None:
    """The longest span *capabilities* will accept, or ``None`` for unlimited.

    Derived from the declared limits rather than configured, so an adapter that
    declares a cap gets chunked to it without anything here knowing which
    provider it is. The bundled server declares neither and gets ``None``,
    which leaves the VAD path exactly as it was.
    """
    limits: list[float] = []
    if capabilities.max_bytes is not None:
        usable = max(0, capabilities.max_bytes - _WAV_HEADER_BYTES)
        limits.append(max(1.0, (usable / _CUT_BYTES_PER_SECOND) * _SPAN_SIZE_SAFETY))
    if capabilities.max_audio_seconds is not None:
        limits.append(max(1.0, capabilities.max_audio_seconds * _SPAN_SIZE_SAFETY))
    return min(limits) if limits else None


def track_exceeds_provider_limits(path: Path, capabilities) -> bool:
    """Would submitting *path* whole be refused by *capabilities*?

    The question :func:`transcribe_with_optional_vad` asks to decide whether a
    track has to be cut even though the operator did not ask for trimming. A
    file that cannot be measured answers ``False``: guessing "too big" would
    force ffmpeg onto a path that does not need it, and the adapter's own
    ``enforce_input_limits`` is still there to refuse it for real.
    """
    if capabilities.max_bytes is not None:
        try:
            if path.stat().st_size > capabilities.max_bytes:
                return True
        except OSError:
            pass
    if capabilities.max_audio_seconds is not None:
        duration = audio_duration_seconds(path)
        if duration is not None and duration > capabilities.max_audio_seconds:
            return True
    return False


def split_oversized_spans(
    spans: list[tuple[float, float]],
    max_seconds: float | None,
    overlap_seconds: float = _SPAN_WINDOW_OVERLAP_SECONDS,
) -> list[SpanWindow]:
    """Cut any span longer than *max_seconds* into overlapping windows.

    A span within the limit passes through untouched and unbounded, so a
    provider that declares no limit (``max_seconds is None``) gets exactly the
    spans VAD computed and this function is a no-op — which is what keeps the
    bundled path byte-identical to what it was.

    Windows advance by ``max_seconds - overlap_seconds`` and each is
    responsible for the output from the midpoint of its overlap with the
    previous window to the midpoint of its overlap with the next. Splitting the
    difference rather than preferring one side is deliberate: whichever window
    a straddling utterance is mostly inside is also the one that heard most of
    it, so it is the one whose transcription of it is worth keeping.

    Pure, and returns the windows rather than performing the cut, so the seam
    arithmetic can be tested without ffmpeg or a provider.
    """
    if max_seconds is None or max_seconds <= 0:
        return [SpanWindow(start=a, end=b) for a, b in spans]

    # Each window advances by ``max_seconds - overlap``. Clamping the overlap to
    # half the window keeps that stride positive, so the loop below cannot fail
    # to advance on a pathologically small limit.
    overlap = max(0.0, min(overlap_seconds, max_seconds / 2.0))

    windows: list[SpanWindow] = []
    for start, end in spans:
        if end - start <= max_seconds:
            windows.append(SpanWindow(start=start, end=end))
            continue

        cuts: list[tuple[float, float]] = []
        cursor = start
        while cursor < end - 1e-9:
            stop = min(cursor + max_seconds, end)
            cuts.append((cursor, stop))
            if stop >= end:
                break
            cursor = stop - overlap

        for index, (a, b) in enumerate(cuts):
            keep_from = float("-inf")
            keep_to = float("inf")
            if index > 0:
                previous_end = cuts[index - 1][1]
                keep_from = (a + previous_end) / 2.0
            if index + 1 < len(cuts):
                next_start = cuts[index + 1][0]
                keep_to = (next_start + b) / 2.0
            windows.append(
                SpanWindow(start=a, end=b, keep_from=keep_from, keep_to=keep_to)
            )

    return windows


def _offset_segments(segments: list[dict], offset: float) -> list[dict]:
    """Shift every segment's ``start``/``end`` by *offset* seconds (session-relative).

    This is the single most correctness-critical step: a span cut from the track
    is transcribed with timestamps starting at 0, so adding the span's own start
    time restores the original session-relative timeline exactly.

    Word spans are shifted with them (#352). They are in the same span-relative
    frame as the segment that holds them, and a word left behind at its
    span-relative time would be a *measured* timestamp pointing two hours away
    from the words it belongs to — worse than the interpolated one it replaced,
    because nothing marks it as wrong.
    """
    shifted: list[dict] = []
    for seg in segments:
        out = {**seg, "start": seg["start"] + offset, "end": seg["end"] + offset}
        words = seg.get("words")
        if words:
            out["words"] = [
                {**word, "start": word["start"] + offset, "end": word["end"] + offset}
                for word in words
            ]
        shifted.append(out)
    return shifted


def _run_silencedetect(wav_path: Path, noise_floor_db: int, min_silence_ms: int) -> str:
    """Run ffmpeg ``silencedetect`` over *wav_path* and return its stderr text."""
    min_silence_s = max(1, min_silence_ms) / 1000.0
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-hide_banner",
        "-i",
        str(wav_path),
        "-af",
        f"silencedetect=noise={noise_floor_db}dB:d={min_silence_s:g}",
        "-f",
        "null",
        "-",
    ]
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=_FFMPEG_TIMEOUT,
    )
    return proc.stderr or ""


def _cut_segment(src: Path, start: float, end: float, dst: Path) -> None:
    """Extract ``[start, end)`` of *src* into *dst* as a 16 kHz mono PCM WAV."""
    duration = max(0.0, end - start)
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-hide_banner",
        "-y",
        "-ss",
        f"{start:.3f}",
        "-t",
        f"{duration:.3f}",
        "-i",
        str(src),
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        str(dst),
    ]
    subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=_FFMPEG_TIMEOUT,
        check=True,
    )


# ── Cutting a track's spans a batch at a time (#684) ──────────────────────────
#
# ``_cut_segment`` is one ffmpeg process per span, and a span is a second or two
# of work wrapped in a tenth of a second of process start-up. A three-hour,
# five-speaker session is on the order of 1,300 spans, so the worker spent
# minutes starting ffmpeg before any transcription — and the synthetic-session
# harness, which transcribes its 30-minute scene seven times, spent most of its
# run there.
#
# So the spans of a track are cut by one ffmpeg process per ``_CUT_BATCH_SIZE``
# of them. The form is **one input per span**:
#
#     ffmpeg -ss a -t d -i track.wav  -ss b -t e -i track.wav  …
#            -map 0:a:0 … span_0.wav  -map 1:a:0 … span_1.wav  …
#
# which is deliberately not the obvious "one input, many outputs". Each span
# keeps its *own* input seek, decoder and resampler, exactly as it has in
# ``_cut_segment``, so every output is byte-for-byte the file the per-span
# command writes, whatever the source is. Measured on ffmpeg 7.1, the one-input
# form (``-i track.wav -ss a -t d out0 -ss b -t e out1 …``) is neither
# equivalent nor fast:
#
# * it decodes the whole track once and trims on the output side, so on a
#   source that needs resampling the resampler runs across the span boundary
#   and the edge samples differ — 55 of 101 cuts of a 48 kHz stereo file were
#   not the bytes ``_cut_segment`` produces;
# * every decoded frame is handed to every output's filter graph, so 100 cuts
#   of a 30-minute track took 34 s against 11 s for 100 separate processes.
#
# The ``segment`` muxer was not a candidate: it splits on packet boundaries and
# writes the silences as files too.
#
# ffmpeg runs a handful of threads per input and per output, so a batch costs
# memory in proportion to its size, and memory is what the batch size is chosen
# by — not the length of the command line, which is a few kilobytes either way.
# Measured peak resident size of the ffmpeg process, and the time for 300 cuts
# of a three-hour track:
#
#     one cut at a time    56 MB                      27.8 s
#     batches of 25        63-66 MB  (81 MB)           5.4 s
#     batches of 50        74-81 MB  (103 MB)          3.2 s
#     batches of 100       99-108 MB (150 MB)          3.2 s
#
# (the 16 kHz mono the bot writes; in brackets, a 48 kHz stereo source, which
# also carries a resampler per span).
#
# 25, not 50. The worker runs under a 1 GB limit, a transcription can run
# beside other tasks, and the worker has died under memory pressure before
# (#841). Fifty buys about two seconds per 300 spans — per three-hour track —
# for 10 to 20 MB more at the peak; that is not a trade worth making against
# headroom. Almost all of the gain is in no longer starting a process per span,
# and 25 already has it.
_CUT_BATCH_SIZE = 25

# What one more span adds to a batch's time allowance. A single cut is allowed
# ``_FFMPEG_TIMEOUT``, which is generous by three orders of magnitude; a batch
# is allowed that plus this much per span, so a full batch gets half as long
# again as one cut rather than twenty-five times as long.
_CUT_BATCH_TIMEOUT_PER_SPAN = 12.0

# One cut: ``(start, end, dst)``, track-relative seconds and where to write it.
SpanCut = tuple[float, float, Path]


def _cut_batch_command(src: Path, cuts: Sequence[SpanCut]) -> list[str]:
    """The ffmpeg command that writes every one of *cuts* from *src*.

    Each cut's input and output options are the ones ``_cut_segment`` passes,
    formatted the same way, so the two commands cannot drift apart on rounding:
    the start and the duration are each rounded to the millisecond, separately.
    """
    cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-y"]
    for start, end, _dst in cuts:
        duration = max(0.0, end - start)
        cmd += ["-ss", f"{start:.3f}", "-t", f"{duration:.3f}", "-i", str(src)]
    for position, (_start, _end, dst) in enumerate(cuts):
        cmd += [
            "-map",
            f"{position}:a:0",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            str(dst),
        ]
    return cmd


def _cut_batch_timeout(span_count: int) -> float:
    """Seconds one batch of *span_count* cuts may take before it is killed."""
    return _FFMPEG_TIMEOUT + _CUT_BATCH_TIMEOUT_PER_SPAN * max(0, span_count)


def _cut_segments_batch(src: Path, cuts: Sequence[SpanCut]) -> None:
    """Write every one of *cuts* with a single ffmpeg process.

    Raises if ffmpeg could not be run, exited non-zero, ran out of time, or
    reported success without writing one of the files. It is all or nothing by
    design: the caller's answer to any failure is to cut these spans one at a
    time, which is the path that knows how to fail a single span.
    """
    if not cuts:
        return
    subprocess.run(
        _cut_batch_command(src, cuts),
        capture_output=True,
        text=True,
        timeout=_cut_batch_timeout(len(cuts)),
        check=True,
    )
    missing = [dst.name for _start, _end, dst in cuts if not dst.is_file()]
    if missing:
        raise FileNotFoundError(
            f"ffmpeg exited cleanly without writing {len(missing)} of "
            f"{len(cuts)} span file(s), first {missing[0]}"
        )


class _SpanCutter:
    """Cuts a track's spans on demand, a batch ahead of the one asked for.

    ``cut(index)`` returns that span's WAV, written. The first request for a
    span that has not been cut yet cuts it together with the spans that follow
    it, up to ``_CUT_BATCH_SIZE`` — so the caller still walks the spans in
    order and transcribes each as it goes, and nothing is cut further ahead
    than one batch.

    **A batch that fails changes nothing about what the caller sees.** Its
    spans are cut by ``_cut_segment`` instead, one at a time, each when it is
    asked for: a span ffmpeg really cannot cut raises from the same call, with
    the same exception, at the same point in the walk as it did before batches
    existed. The fallback is logged once per batch.

    The exception is a timeout, which is not retried one span at a time: a
    batch that hung would only hang again, span by span, and the run would
    wait out ``_FFMPEG_TIMEOUT`` twice to reach the failure it has already
    found. It propagates, as a timed-out single cut always has.
    """

    def __init__(self, src: Path, label: str, cuts: dict[int, SpanCut]) -> None:
        self._src = src
        self._label = label
        self._cuts = cuts
        # Span indices still to be cut, in the order they will be asked for.
        self._waiting = list(cuts)
        self._written: set[int] = set()
        self._one_at_a_time: set[int] = set()

    def cut(self, index: int) -> Path:
        start, end, dst = self._cuts[index]
        if index in self._written:
            return dst
        if index not in self._one_at_a_time:
            batch = self._take_batch(index)
            if len(batch) > 1 and self._cut_together(batch):
                self._written.update(batch)
                return dst
            # A batch of one is the single cut already; a failed batch falls
            # back to it. Either way these spans are now cut as they are
            # reached.
            self._one_at_a_time.update(batch)
        _cut_segment(self._src, start, end, dst)
        self._written.add(index)
        return dst

    def _take_batch(self, index: int) -> list[int]:
        """*index* and the spans waiting after it, up to one batch's worth."""
        at = self._waiting.index(index)
        batch = self._waiting[at : at + max(1, _CUT_BATCH_SIZE)]
        del self._waiting[at : at + len(batch)]
        return batch

    def _cut_together(self, batch: list[int]) -> bool:
        cuts = [self._cuts[i] for i in batch]
        try:
            _cut_segments_batch(self._src, cuts)
        except subprocess.TimeoutExpired:
            self._discard(cuts)
            raise
        except (subprocess.CalledProcessError, OSError) as exc:
            self._discard(cuts)
            log.warning(
                "Cutting %d span(s) of %r in one ffmpeg run failed (%s); "
                "cutting them one at a time instead",
                len(batch),
                self._label,
                _describe_cut_failure(exc),
            )
            return False
        return True

    @staticmethod
    def _discard(cuts: Sequence[SpanCut]) -> None:
        """Remove whatever a failed batch left behind.

        The temporary directory is removed with everything in it when the
        track is done, so this is not what keeps the disk clean. It is so a
        half-written file from the failed batch can never be mistaken for a
        span's audio: after this, a span's file exists only if a cut that
        succeeded wrote it.
        """
        for _start, _end, dst in cuts:
            try:
                dst.unlink(missing_ok=True)
            except OSError:
                pass


def _describe_cut_failure(exc: Exception) -> str:
    """A short reason for a failed batch: never the command, which is long."""
    if isinstance(exc, subprocess.CalledProcessError):
        lines = [ln.strip() for ln in (exc.stderr or "").splitlines() if ln.strip()]
        detail = f": {lines[-1][:200]}" if lines else ""
        return f"exit status {exc.returncode}{detail}"
    return f"{type(exc).__name__}: {exc}"[:240]


# How many times one speech span is offered to the transcription service before
# it is given up on. How many may be given up on is the session's question, not
# a track's: see ``transcription_losses``.
_SPAN_ATTEMPTS = 3
_SPAN_RETRY_BACKOFF_SECONDS = 1.0

# Failures that are the server's and not the clip's (#1609): busy, or not there.
# Skipping the clip would lose speech that a later try transcribes, so these end
# the attempt and the task waits and starts again.
_NOT_THE_CLIPS_FAULT = (ProviderRateLimitError, httpx.TransportError, AddressRefused)

# How many of a track's longest spans to try before giving up on detecting its
# language. More than one because the longest span may itself be unusable.
_LANGUAGE_DETECT_ATTEMPTS = 3


async def _detect_track_language(
    track: Track,
    endpoint_url: str,
    api_key: str,
    spans: list[tuple[float, float]],
    tmp: Path,
    *,
    asr_provider: str | None = None,
    asr_model: str = "",
    asr_campaign_address: bool = False,
    vocabulary: tuple[str, ...] = (),
) -> tuple[str | None, dict[int, list[dict]]]:
    """Detect the spoken language once, from the longest span of the track.

    VAD cuts a track into speech spans and transcribes each one alone, which
    quietly throws away the thing language detection depends on: context. A
    3-hour recording is unambiguous; a 1.4-second clip of someone saying "yeah,
    fair" is not, and the server will guess — differently for each clip.

    That is not a quality nicety. The transcription service runs forced
    alignment and loads an alignment model for whatever language it decided on,
    so a clip guessed as some language it has no aligner for is a hard 500. In
    production this cost an entire 77-minute session: three clips out of 77 on
    one track guessed wrong, and every one of them transcribes fine the moment
    the language is pinned.

    So detect once where detection is reliable — the longest span — and pin that
    answer for the rest of the track. Deliberately detected rather than
    configured: this must work for a group playing in any language, without
    anyone having to find a setting first.

    Returns ``(language, {span_index: segments})``; the result of the span used
    for detection is passed back so it is not transcribed twice.

    The probe carries the campaign vocabulary like any other span, precisely
    *because* its transcript is kept: skipping it here would leave one span per
    track unbiased for no gain. Detection itself is unaffected — Whisper decides
    the language from the audio, not from the prompt.
    """
    if not spans:
        return None, {}

    order = sorted(
        range(len(spans)), key=lambda i: spans[i][1] - spans[i][0], reverse=True
    )
    for rank, idx in enumerate(order[:_LANGUAGE_DETECT_ATTEMPTS]):
        start, end = spans[idx]
        probe = tmp / f"{track.path.stem}_lang{idx}.wav"
        try:
            _cut_segment(track.path, start, end, probe)
            probe_track = Track(path=probe, label=track.label, owner_id=track.owner_id)
            segments, language = await transcribe_track(
                probe_track,
                endpoint_url,
                api_key,
                return_language=True,
                asr_provider=asr_provider,
                asr_model=asr_model,
                asr_campaign_address=asr_campaign_address,
                vocabulary=vocabulary,
            )
        except Exception as exc:  # noqa: BLE001 — detection is best-effort
            log.warning(
                "Language detection on span %d of %r (%.1fs) failed: %s",
                idx,
                track.label,
                end - start,
                type(exc).__name__,
            )
            continue

        if language:
            log.info(
                "Detected language %r for %r from its longest span (%.1fs, "
                "attempt %d) — pinning it for all %d span(s)",
                language,
                track.label,
                end - start,
                rank + 1,
                len(spans),
            )
            return language, {idx: segments}
        return None, {idx: segments}

    log.warning(
        "Could not detect a language for %r — each span will be detected on its "
        "own, which is what makes short spans fail",
        track.label,
    )
    return None, {}


async def _transcribe_span_resiliently(
    span_track: Track,
    endpoint_url: str,
    api_key: str,
    *,
    span: tuple[float, float],
    index: int,
    total_spans: int,
    language: str | None = None,
    asr_provider: str | None = None,
    asr_model: str = "",
    asr_campaign_address: bool = False,
    vocabulary: tuple[str, ...] = (),
    on_language=None,
) -> list[dict] | None:
    """Transcribe one speech span, or return None if it cannot be transcribed.

    A single span used to be able to end a session. Whisper is called once per
    span, the call raised on any non-200, and nothing caught it — so one clip the
    server refused discarded every span already transcribed, aborted the run
    before the remaining speakers were touched at all, and left a 3-hour
    recording with nothing to show for it.

    That happened in production: three clips of 77 on one track of six returned
    500 deterministically — reproducibly, in isolation, on a server that was
    otherwise healthy and answering every other span. Whatever those clips
    contained, losing the session over them is not a defensible outcome for an
    unattended pipeline.

    So: retry (the same call may simply have been unlucky), then give up on that
    span alone and let the caller carry on. The loss is counted and reported by
    the caller rather than swallowed — a transcript quietly missing a passage is
    the failure mode this whole pipeline is built to avoid.

    A server that is busy or cannot be reached is not a bad clip (#1609). After
    the same short tries that error is raised, so the whole run waits its turn.
    """
    start, end = span
    last_error: Exception | None = None
    for attempt in range(1, _SPAN_ATTEMPTS + 1):
        try:
            answer = await transcribe_track(
                span_track,
                endpoint_url,
                api_key,
                language=language,
                return_language=on_language is not None,
                asr_provider=asr_provider,
                asr_model=asr_model,
                asr_campaign_address=asr_campaign_address,
                # Every span, not just the first. A track is dozens to hundreds
                # of separate requests on this path, and the provider holds no
                # state between them — a vocabulary sent once would bias one
                # clip and leave the rest of the session exactly as it was.
                vocabulary=vocabulary,
            )
            if on_language is None:
                return answer
            segments, heard = answer
            if heard:
                on_language(heard)
            return segments
        except ProviderInputTooLargeError as exc:
            # The one failure retrying cannot fix: the next attempt sends the
            # identical too-large file to the identical limit. Reached when the
            # window sizing above and the provider's real cap disagree, which
            # is worth seeing as one clear error rather than as three.
            log.error(
                "VAD span %d/%d of %r (%.1f-%.1fs, %.2fs) exceeds the "
                "provider's per-request limit and cannot be retried: %s — "
                "skipping this span and continuing",
                index + 1,
                total_spans,
                span_track.label,
                start,
                end,
                end - start,
                exc,
            )
            return None
        except Exception as exc:  # noqa: BLE001 — any failure is retryable here
            last_error = exc
            if attempt < _SPAN_ATTEMPTS:
                log.warning(
                    "VAD span %d/%d of %r (%.1f-%.1fs) failed on attempt %d/%d: "
                    "%s — retrying",
                    index + 1,
                    total_spans,
                    span_track.label,
                    start,
                    end,
                    attempt,
                    _SPAN_ATTEMPTS,
                    type(exc).__name__,
                )
                await asyncio.sleep(_SPAN_RETRY_BACKOFF_SECONDS * attempt)

    if isinstance(last_error, _NOT_THE_CLIPS_FAULT):
        raise last_error

    log.error(
        "VAD span %d/%d of %r (%.1f-%.1fs, %.2fs) could not be transcribed after "
        "%d attempts: %s — skipping this span and continuing",
        index + 1,
        total_spans,
        span_track.label,
        start,
        end,
        end - start,
        _SPAN_ATTEMPTS,
        last_error,
    )
    return None


# Speech sent as one file (#1150): the pause put between two clips, so that words
# on either side of it are not run together, and the most speech in one file.
_JOIN_PAUSE_SECONDS = 0.5
_JOINED_MAX_SECONDS = 30 * 60.0


def _joins_clips(
    endpoint_url: str, provider: str | None, api_key: str, model: str
) -> bool:
    return resolve_asr_provider(
        endpoint_url, provider=provider, api_key=api_key, model=model
    ).capabilities.joins_clips


def _join_groups(spans: list[tuple[float, float]]) -> list[list[tuple[float, float]]]:
    """*spans* in order, in groups that each fit one file. A span longer than a
    file on its own is a group on its own."""
    groups: list[list[tuple[float, float]]] = []
    length = 0.0
    for start, end in spans:
        seconds = end - start + _JOIN_PAUSE_SECONDS
        if not groups or length + seconds > _JOINED_MAX_SECONDS:
            groups.append([])
            length = 0.0
        groups[-1].append((start, end))
        length += seconds
    return groups


def _join_spans(src: Path, spans: list[tuple[float, float]], dst: Path) -> list[float]:
    """Write *spans* of the 16 kHz mono *src* one after the other into *dst*.
    Returns where each one starts there."""
    starts: list[float] = []
    with wave.open(str(src), "rb") as audio, wave.open(str(dst), "wb") as out:
        rate, width = audio.getframerate(), audio.getsampwidth()
        out.setnchannels(audio.getnchannels())
        out.setsampwidth(width)
        out.setframerate(rate)
        pause = bytes(int(_JOIN_PAUSE_SECONDS * rate) * width * audio.getnchannels())
        written = 0
        for start, end in spans:
            starts.append(written / rate)
            first = min(int(start * rate), audio.getnframes())
            audio.setpos(first)
            speech = audio.readframes(int(end * rate) - first)
            out.writeframesraw(speech + pause)
            written += len(speech + pause) // (width * audio.getnchannels())
    return starts


def _unjoin(
    segments: list[dict], spans: list[tuple[float, float]], starts: list[float]
) -> list[dict]:
    """Put each word of a joined file back at its place in the track.

    By word and not by segment: a segment can run across a pause, over what was
    minutes of silence. A word belongs to the clip its middle is in, and never
    reaches outside it.
    """
    placed: dict[int, list[dict]] = {}
    for segment in segments:
        for word in segment["words"]:
            middle = (word["start"] + word["end"]) / 2
            clip = max(0, bisect_right(starts, middle) - 1)
            start, end = spans[clip]
            moved = start - starts[clip]
            placed.setdefault(clip, []).append(
                {
                    **word,
                    "start": min(max(word["start"] + moved, start), end),
                    "end": min(max(word["end"] + moved, start), end),
                }
            )
    out: list[dict] = []
    owner = {k: segments[0][k] for k in ("speaker", "track_owner_id")} if placed else {}
    for clip in sorted(placed):
        words = placed[clip]
        runs = [[words[0]]]
        for word in words[1:]:
            if word["start"] - runs[-1][-1]["end"] > _SEGMENT_GAP_SECONDS:
                runs.append([])
            runs[-1].append(word)
        out.extend(
            {
                "start": run[0]["start"],
                "end": run[-1]["end"],
                "text": " ".join(w["word"] for w in run),
                **owner,
                "words": run,
            }
            for run in runs
        )
    return out


async def _transcribe_joined(
    track: Track,
    endpoint_url: str,
    api_key: str,
    spans: list[tuple[float, float]],
    *,
    language: str | None,
    language_probe_seconds: float,
    on_language_detected,
    losses: TranscriptionLosses,
    asr_provider: str | None,
    asr_model: str,
    asr_campaign_address: bool,
    vocabulary: tuple[str, ...],
) -> list[dict]:
    """A track's clips as one request, or a few for a long evening (#1150)."""
    out: list[dict] = []
    groups = _join_groups(spans)
    with tempfile.TemporaryDirectory(prefix="qb-join-") as tmpdir:
        joined = Path(tmpdir) / "speech.wav"
        for index, group in enumerate(groups):
            starts = _join_spans(track.path, group, joined)
            speech = sum(end - start for start, end in group)
            # As with single clips, the language comes from the most speech
            # anybody has offered so far.
            known = language if language_probe_seconds >= speech else None
            found: list[str] = []
            answer = await _transcribe_span_resiliently(
                Track(path=joined, label=track.label, owner_id=track.owner_id),
                endpoint_url,
                api_key,
                span=(group[0][0], group[-1][1]),
                index=index,
                total_spans=len(groups),
                language=known,
                asr_provider=asr_provider,
                asr_model=asr_model,
                asr_campaign_address=asr_campaign_address,
                vocabulary=vocabulary,
                on_language=found.append,
            )
            if answer is None:
                for clip, (start, end) in enumerate(group):
                    # One request failed, however many clips were in it.
                    losses.lost(track.label, start, end, same_request=clip > 0)
                continue
            losses.heard()
            if found and known is None:
                language, language_probe_seconds = found[-1], speech
                if on_language_detected is not None:
                    on_language_detected(language, speech)
            out.extend(_unjoin(answer, group, starts))
    return out


async def transcribe_track_vad(
    track: Track,
    endpoint_url: str,
    api_key: str = "",
    *,
    min_silence_ms: int | None,
    noise_floor_db: int = 0,
    padding_ms: int = _VAD_PADDING_MS,
    language: str | None = None,
    language_probe_seconds: float = 0.0,
    on_language_detected=None,
    asr_provider: str | None = None,
    asr_model: str = "",
    asr_campaign_address: bool = False,
    max_span_seconds: float | None = None,
    vocabulary: tuple[str, ...] = (),
    losses: TranscriptionLosses | None = None,
) -> tuple[list[dict], float, float]:
    """Transcribe only the speech spans of one track, returned session-relative.

    Returns ``(segments, original_seconds, kept_seconds)`` where *segments* are
    already offset to the session timeline, *original_seconds* is the full track
    length, and *kept_seconds* is the total audio actually sent to Whisper.

    Each speech span is cut to a temporary WAV and transcribed on its own via the
    per-file ``/transcribe`` endpoint; the returned (0-based) segments are offset
    by the span's start time so the merged result is indistinguishable from
    transcribing the untrimmed track.

    *max_span_seconds* caps how much audio one request may carry. It is derived
    from the resolved provider's declared limits by the caller, so this function
    never learns which provider it is talking to — a span longer than the cap is
    cut again into overlapping windows and each window keeps only the output
    nearer to it (:func:`split_oversized_spans`). ``None``, which is what the
    bundled server produces, leaves the spans exactly as VAD computed them.

    *min_silence_ms* of ``None`` looks for no silence and sends the whole track,
    cut only by *max_span_seconds* (#1628).

    *losses* counts the clips given up on across a session, and its owner judges
    them once every track is in. Without one this track is judged on its own.
    """
    judged_here = losses is None
    losses = TranscriptionLosses() if losses is None else losses
    total = _wav_duration_seconds(track.path)
    if min_silence_ms is None:
        spans = [(0.0, total)]
    else:
        stderr = _run_silencedetect(track.path, noise_floor_db, min_silence_ms)
        silences = parse_silencedetect(stderr, total)
        spans = compute_speech_spans(silences, total, padding_ms)

    kept = sum(b - a for a, b in spans)
    ratio = (kept / total) if total else 0.0
    log.info(
        "VAD track %r: %.1fs -> %.1fs (%.1f%% kept) across %d span(s)",
        track.label,
        total,
        kept,
        ratio * 100,
        len(spans),
    )
    # Trimming is silent by nature: cut audio is simply never transcribed, so a
    # noise floor set too high loses real speech with no other trace. Roughly
    # 5-35% kept is normal for one speaker in a group session; a track that
    # keeps almost nothing while the file is not actually empty is the signature
    # of a floor that is clipping quiet speech (#323). Keeping nothing at all is
    # the worst case of it, not an exception to it (#1679).
    if total > 60 and ratio < 0.01:
        log.warning(
            "VAD track %r kept only %.2f%% of %.1fs — check the noise floor "
            "(noise_floor_db=%d); quiet speech may be being cut",
            track.label,
            ratio * 100,
            total,
            noise_floor_db,
        )

    if not spans:
        return [], total, 0.0

    # Anything the provider will not take in one request is cut again. Almost
    # always a no-op: a session's speech spans are minutes, the cap is a
    # quarter of an hour, and the bundled server declares no cap at all.
    windows = split_oversized_spans(spans, max_span_seconds)
    if len(windows) != len(spans):
        log.info(
            "VAD track %r: %d span(s) exceeded the provider's %.0fs per-request "
            "limit and were cut into %d overlapping window(s)",
            track.label,
            len(spans),
            max_span_seconds or 0.0,
            len(windows),
        )

    all_segments: list[dict] = []
    losses.sending([(w.start, w.end) for w in windows])
    # Windows that overlap are not joined: their doubled words are told apart by
    # the window each came from.
    if len(windows) == len(spans) and _joins_clips(
        endpoint_url, asr_provider, api_key, asr_model
    ):
        all_segments = await _transcribe_joined(
            track,
            endpoint_url,
            api_key,
            spans,
            language=language,
            language_probe_seconds=language_probe_seconds,
            on_language_detected=on_language_detected,
            losses=losses,
            asr_provider=asr_provider,
            asr_model=asr_model,
            asr_campaign_address=asr_campaign_address,
            vocabulary=vocabulary,
        )
        if judged_here:
            losses.judge()
        return all_segments, total, kept
    with tempfile.TemporaryDirectory(prefix="qb-vad-") as tmpdir:
        tmp = Path(tmpdir)
        # Detect once, from the longest span, and reuse it for the rest — see
        # _detect_track_language for why per-span detection is actively harmful.
        # A language already established elsewhere in the session is preferred:
        # everyone at the table is speaking the same language, and it was
        # detected from whichever span gave the best evidence so far.
        already_done: dict[int, list[dict]] = {}
        window_spans = [(w.start, w.end) for w in windows]
        own_best = max(w.seconds for w in windows)
        # Use a language established elsewhere in the session only when it rests
        # on better evidence than this track can offer. Detection is a function
        # of how much speech it had to look at, so the longest probe anywhere in
        # the session is the most trustworthy answer available — and everyone at
        # the table is speaking the same language.
        if not (language and language_probe_seconds >= own_best):
            detected, already_done = await _detect_track_language(
                track,
                endpoint_url,
                api_key,
                window_spans,
                tmp,
                asr_provider=asr_provider,
                asr_model=asr_model,
                asr_campaign_address=asr_campaign_address,
                vocabulary=vocabulary,
            )
            if detected:
                language = detected
                if on_language_detected is not None:
                    on_language_detected(detected, own_best)
            elif not language:
                log.warning(
                    "No language established for %r; its spans will be detected "
                    "individually, which is what short spans get wrong",
                    track.label,
                )
        # Every span still to be transcribed, cut a batch at a time as the walk
        # below reaches it (#684). The span the language probe already
        # transcribed is left out: it is never cut a second time.
        cutter = _SpanCutter(
            track.path,
            track.label,
            {
                idx: (window.start, window.end, tmp / f"{track.path.stem}_{idx}.wav")
                for idx, window in enumerate(windows)
                if idx not in already_done
            },
        )
        for idx, window in enumerate(windows):
            raw_segments = already_done.get(idx)
            if raw_segments is None:
                segment_wav = cutter.cut(idx)
                # The span carries the owning track's identity, so a segment cut
                # out of it is attributed to the same person as the whole (#342).
                span_track = Track(
                    path=segment_wav, label=track.label, owner_id=track.owner_id
                )
                raw_segments = await _transcribe_span_resiliently(
                    span_track,
                    endpoint_url,
                    api_key,
                    span=(window.start, window.end),
                    index=idx,
                    total_spans=len(windows),
                    language=language,
                    asr_provider=asr_provider,
                    asr_model=asr_model,
                    asr_campaign_address=asr_campaign_address,
                    vocabulary=vocabulary,
                )
                if raw_segments is None:
                    losses.lost(track.label, window.start, window.end)
                    continue
            losses.heard()
            # Offset first, then decide: ``keeps`` is expressed on the session
            # timeline, which is the only frame in which two windows of the same
            # split span are comparable at all.
            placed = _offset_segments(raw_segments, window.start)
            all_segments.extend(seg for seg in placed if window.keeps(seg))

    if judged_here:
        losses.judge()
    return all_segments, total, kept


async def transcribe_session_vad(
    tracks: list[Track],
    endpoint_url: str,
    api_key: str = "",
    *,
    min_silence_ms: int,
    noise_floor_db: int,
    padding_ms: int = _VAD_PADDING_MS,
    language: str | None = None,
    asr_provider: str | None = None,
    asr_model: str = "",
    asr_campaign_address: bool = False,
    max_span_seconds: float | None = None,
    vocabulary: tuple[str, ...] = (),
    losses: TranscriptionLosses | None = None,
) -> tuple[list[dict], float, float]:
    """VAD-trimmed counterpart to :func:`transcribe_session`.

    *language*, when given, is treated as certain and no detection is attempted
    — it is the operator telling us what the table speaks, which is always
    better evidence than a guess from an audio clip.

    Trims each per-speaker track to its speech spans, transcribes the spans
    individually, and returns ``(segments, original_seconds, kept_seconds)`` with
    every segment already on the session timeline.  *segments* are returned
    unsorted; :func:`merge_attributed_transcript` sorts them by start time, so
    the merged transcript matches the untrimmed path exactly.

    *losses* collects the clips that could not be transcribed. They are judged
    here, over every track together: raises when too much is missing.
    """
    losses = TranscriptionLosses() if losses is None else losses
    all_segments: list[dict] = []
    original_seconds = 0.0
    kept_seconds = 0.0
    # Everyone at the table speaks the same language, so whichever track has the
    # most speech to go on settles it for the rest. This matters for the quiet
    # player whose longest span is three seconds: on their own they would be
    # guessed at, which is what produced "Icelandic" and a lost session (#347).
    session_language: str | None = language
    session_probe_seconds = float("inf") if language else 0.0
    speech_by_owner: dict[str, float] = {}

    def _remember(detected: str, probe_seconds: float) -> None:
        nonlocal session_language, session_probe_seconds
        if probe_seconds > session_probe_seconds:
            session_language, session_probe_seconds = detected, probe_seconds

    for track in tracks:
        segments, original, kept = await transcribe_track_vad(
            track,
            endpoint_url,
            api_key,
            min_silence_ms=min_silence_ms,
            noise_floor_db=noise_floor_db,
            padding_ms=padding_ms,
            language=session_language,
            language_probe_seconds=session_probe_seconds,
            on_language_detected=_remember,
            asr_provider=asr_provider,
            asr_model=asr_model,
            asr_campaign_address=asr_campaign_address,
            max_span_seconds=max_span_seconds,
            vocabulary=vocabulary,
            losses=losses,
        )
        all_segments.extend(segments)
        original_seconds += original
        kept_seconds += kept
        speech_by_owner[track.owner_id] = kept

    log.info(
        "Session VAD transcription complete: %d segments, %.1fs -> %.1fs kept",
        len(all_segments),
        original_seconds,
        kept_seconds,
    )
    losses.judge()
    # Checked here rather than in the caller because this is where per-track
    # speech duration is known, and that is what separates "the server dropped
    # a track" from "this player barely spoke" (#343).
    check_every_speaker_was_transcribed(tracks, all_segments, speech_by_owner)
    return all_segments, original_seconds, kept_seconds


async def transcribe_with_optional_vad(
    tracks: list[Track],
    endpoint_url: str,
    api_key: str,
    vad_cfg,
    language: str | None = None,
    *,
    asr_provider: str | None = None,
    asr_model: str = "",
    asr_campaign_address: bool = False,
    vocabulary: tuple[str, ...] = (),
    losses: TranscriptionLosses | None = None,
) -> tuple[list[dict], float | None, float | None]:
    """Select the transcribe path based on the VAD config.

    When *vad_cfg* is ``None`` or disabled it calls :func:`transcribe_session`
    and returns its segments with ``(segments, None, None)`` — no trimming, no
    reduction metrics, and no cutting unless a track is very long. When enabled it delegates to
    :func:`transcribe_session_vad` and returns
    ``(segments, original_seconds, kept_seconds)``.

    Both branches now send one file per request. They used to differ: the
    untrimmed branch sent every track in a single ``/transcribe/session`` call
    and recovered attribution from the server's echoed labels, which is the
    unverifiable join #342 is about. See :func:`transcribe_session`.

    *asr_provider*, *asr_model* and *vocabulary* are settled once by the caller
    — the configured adapter, its model, and the campaign's proper nouns (#355)
    — and reach every request either branch makes, down to each individual VAD
    span. *losses* is filled in with the clips that had to be left out (#1609);
    without voice detection only a track long enough to be cut has any.

    ## Why a provider limit can force the trimmed path on

    This used to be purely the operator's choice. It cannot be, once a provider
    declares a per-request limit: OpenAI and Groq accept 25 MB, which is about
    13.6 minutes of the 16 kHz mono 16-bit WAV the bot writes, and a
    per-speaker track from a 3-hour session is an order of magnitude past that.
    With trimming off, *every* track would be refused by
    ``enforce_input_limits`` before a byte was sent, and a self-hoster who
    switched to a managed provider would find transcription simply stopped.

    Cutting is what makes it work, and the cutting machinery is the VAD path —
    ``compute_speech_spans`` plus ``_transcribe_span_resiliently``, which
    already offsets every span back onto the session timeline. So when the
    resolved provider needs chunking and a track would not fit, that path is
    taken regardless of the toggle, and said so in the log rather than done
    quietly. It is not the same thing the toggle asks for: silence trimming is
    a cost optimisation, this is a hard requirement of the endpoint, and
    conflating them would leave an operator unable to turn off something they
    never turned on. **It does mean ffmpeg is required on this path**
    — see OPERATIONS.md.
    """
    provider = resolve_asr_provider(
        endpoint_url,
        provider=asr_provider,
        api_key=api_key,
        model=asr_model,
        campaign_address=asr_campaign_address,
    )
    capabilities = provider.capabilities
    max_span_seconds = provider_max_span_seconds(capabilities)

    if vad_cfg is not None and getattr(vad_cfg, "enabled", False):
        return await transcribe_session_vad(
            tracks,
            endpoint_url,
            api_key,
            min_silence_ms=vad_cfg.min_silence_ms,
            noise_floor_db=vad_cfg.noise_floor_db,
            language=language,
            asr_provider=asr_provider,
            asr_model=asr_model,
            asr_campaign_address=asr_campaign_address,
            max_span_seconds=max_span_seconds,
            vocabulary=vocabulary,
            losses=losses,
        )

    oversized = [
        track
        for track in tracks
        if track_exceeds_provider_limits(track.path, capabilities)
    ]
    if capabilities.needs_chunking and oversized:
        # Imported here rather than at module scope purely to keep this change
        # to the ASR routing; the defaults are the same ones a fresh
        # installation gets, so a forced cut behaves like the shipping config.
        from app.services import settings_service

        log.warning(
            "Silence trimming is off, but %d of %d track(s) exceed what %s "
            "accepts in one request (%s bytes). Cutting them into speech spans "
            "anyway — otherwise every one of them would be refused unsent. "
            "Turn trimming on in Admin → AI models to choose the "
            "thresholds yourself; this run uses the defaults.",
            len(oversized),
            len(tracks),
            capabilities.name,
            capabilities.max_bytes,
        )
        return await transcribe_session_vad(
            tracks,
            endpoint_url,
            api_key,
            min_silence_ms=settings_service.VAD_DEFAULT_MIN_SILENCE_MS,
            noise_floor_db=settings_service.VAD_DEFAULT_NOISE_FLOOR_DB,
            language=language,
            asr_provider=asr_provider,
            asr_model=asr_model,
            asr_campaign_address=asr_campaign_address,
            max_span_seconds=max_span_seconds,
            vocabulary=vocabulary,
            losses=losses,
        )
    # *language* now reaches this path too. It could not before: the single
    # multi-file request took no language, so a campaign that had pinned one
    # (#419) had it honoured on the VAD path and silently ignored here. One file
    # per request makes it the same call the VAD path already makes.
    segments = await transcribe_session(
        tracks,
        endpoint_url,
        api_key,
        language=language,
        asr_provider=asr_provider,
        asr_model=asr_model,
        asr_campaign_address=asr_campaign_address,
        vocabulary=vocabulary,
        losses=losses,
    )
    return segments, None, None
