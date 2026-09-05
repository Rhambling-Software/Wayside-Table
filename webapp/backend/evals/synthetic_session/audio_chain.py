"""The signal chain, in one place: piper -> Opus -> decode -> the bot's resample.

Split out of the authoring scripts because two very different callers need
pieces of it and must not drift apart:

* ``render.py`` and ``screen_markers.py`` run at **authoring** time, in a
  throwaway container that has piper and its 63 MB voice models. They use the
  synthesis and encode halves.
* ``assemble.py`` runs on **every test**, in the ordinary backend image. It uses
  the decode and resample halves, and must never touch piper.

So everything here is standard library plus a subprocess call to ``ffmpeg``.
Importing this module must not require numpy, piper, onnxruntime, or anything
else the backend does not already ship, or the assembler stops being runnable in
CI -- which is the whole point of committing the clips.

## Why the committed artifact is the Opus encode

TTS output has never been through a lossy speech codec and every real Discord
track has, which is likely the single largest fidelity gap between synthetic and
real audio. Encoding once at authoring time and committing *that* gives the
fixture exactly one codec generation -- the same count production has -- while
keeping it a lossless asset from the test's point of view. Committing 16 kHz
WAVs and applying Opus at run time would also work; committing an
already-resampled lossy clip and re-encoding would stack a second generation
production never has.

RFC 6716 makes Opus decoding bit-exact only for the **fixed-point** reference
decoder; libopus's floating-point decoder is required to stay within a tolerance
of it, not to reproduce it, and it dispatches on the CPU's SIMD features at run
time. The resampler does the same. So an exact PCM hash of an assembled track is
a property of the machine as much as of the audio -- see ``track_fingerprint``
below and README.md -> "What is exact, and what is banded".
"""

from __future__ import annotations

import array
import hashlib
import json
import math
import struct
import subprocess
import sys
import wave
from dataclasses import dataclass
from pathlib import Path

# Discord voice is 48 kHz stereo, and that is what an Opus decoder emits, so it
# is the format the clips are stored in and the format the assembler places on
# the session clock.
CLIP_SAMPLE_RATE = 48_000
CLIP_CHANNELS = 2
CLIP_SAMPLE_WIDTH = 2
BYTES_PER_SECOND_48K_STEREO = CLIP_SAMPLE_RATE * CLIP_CHANNELS * CLIP_SAMPLE_WIDTH

# Whisper's native format, and what the bot hands the backend.
WHISPER_SAMPLE_RATE = 16_000
WHISPER_CHANNELS = 1

# -- The track fingerprint, and the tolerances on it --------------------------
#
# See ``track_fingerprint``. The window is 250 ms because that localises a
# genuine drift to a quarter of a second while keeping the vector small enough
# to commit (7 200 windows for a 30-minute track).
FINGERPRINT_WINDOW_MS = 250

#: Absolute slack on one window's RMS, in int16 LSB. This is the term that
#: does the work, because the physics is absolute rather than proportional: two
#: renderings differ because a float sample landed either side of an int16
#: rounding boundary, which is +/-1 LSB whatever the level. Two signals that
#: differ by at most one LSB per sample differ in window RMS by at most 1.0 (the
#: reverse triangle inequality on the L2 norm), and that is what was measured --
#: 1 LSB, in one window of 7 200, on one track of ten, between an AVX-512
#: workstation and a QEMU CPU with SSE4.2 only. 4 LSB is four times the observed
#: worst case. It also keeps the relative term from being absurd on near-silent
#: windows, where a couple of LSB is all of the signal.
FINGERPRINT_RMS_ABS_TOLERANCE = 4

#: Relative slack on one window's RMS, binding only above ~800 LSB. A safety
#: valve rather than the calibration: the worst cross-CPU deviation measured was
#: 0.0438% of its window, so this is ~11x headroom. See README.md -> "What is
#: exact, and what is banded".
FINGERPRINT_RMS_REL_TOLERANCE = 0.005

#: Slack on the track's peak sample, same two-part shape. Measured deviation
#: between the two CPUs was **zero** on all ten speech tracks, so both terms are
#: pure headroom; the peak is here because it is an independent check on gain
#: and clipping that per-window RMS averages away.
FINGERPRINT_PEAK_ABS_TOLERANCE = 4
FINGERPRINT_PEAK_REL_TOLERANCE = 0.0005

# -- The edge treatment, and why it is not silence ----------------------------
#
# Real speech decays into a codec tail; it does not stop at a sample boundary. A
# hard cut to digital zero at each utterance edge makes ffmpeg ``silencedetect``
# find silence a beat early, and hands Whisper an abrupt attack, which it is
# well documented to respond to by clipping the first word. Both would show up
# as pipeline defects in the scores while being artifacts of the fixture.
#
# So each utterance is bedded on a low tone rather than butted against zero.
# -55 dBFS sits a full 10 dB below the production VAD floor (-45 dB, see
# ``settings_service.VAD_DEFAULT_NOISE_FLOOR_DB``), so it never registers as
# speech, and 110 Hz is below the highpass every mic profile applies to the
# voice itself, so it cannot be confused with one.
TONE_PAD_MS = 200
TONE_DBFS = -55.0
TONE_HZ = 110

FFMPEG_TIMEOUT = 600


@dataclass(frozen=True)
class VoiceProfile:
    """Everything that makes one speaker's audio sound like their setup.

    ``bitrate_k`` varies per speaker on purpose -- 32k is a bad connection, 64k
    the baseline, 96k a good client. It is nearly free heterogeneity, and it
    turns "WER tracks bitrate" from an assumption into something the harness can
    check.
    """

    voice: str
    """piper voice model basename, e.g. ``en_GB-alan-medium``."""

    length_scale: float
    """Phoneme duration. Below 1.0 is a faster talker."""

    noise_scale: float
    noise_w_scale: float

    level_db: float
    """Applied before the mic filter. One speaker is ~20 dB down on purpose."""

    mic_filter: str
    """An ffmpeg filter chain standing in for a microphone and a room."""

    bitrate_k: int

    def as_dict(self) -> dict:
        return {
            "voice": self.voice,
            "length_scale": self.length_scale,
            "noise_scale": self.noise_scale,
            "noise_w_scale": self.noise_w_scale,
            "level_db": self.level_db,
            "mic_filter": self.mic_filter,
            "bitrate_k": self.bitrate_k,
        }


def _run(cmd: list[str]) -> subprocess.CompletedProcess:
    proc = subprocess.run(cmd, capture_output=True, timeout=FFMPEG_TIMEOUT)
    if proc.returncode != 0:
        raise RuntimeError(
            f"{cmd[0]} exited {proc.returncode}: "
            f"{proc.stderr.decode(errors='replace')[-2000:]}"
        )
    return proc


# -- Authoring half (piper) ---------------------------------------------------


def synthesise(text: str, model: Path, out_wav: Path, profile: VoiceProfile) -> None:
    """Render *text* to a mono WAV with piper.

    **piper has no ``--seed``.** Two runs of this function on the same text
    produce different audio, which is why the clips are committed rather than
    regenerated: the clip *is* the artifact, and the manifest alone cannot
    reproduce it. See ``CLAUDE.md`` -> "Synthetic audio fixtures".

    Note also that piper accepts unknown positional arguments as *input text*.
    The spike lost an afternoon to ``--download-dir`` -- a flag belonging to the
    voice downloader, not the synthesiser -- being swallowed and spoken aloud,
    at exit 0, producing perfectly valid audio of entirely the wrong words.
    Nothing here may treat "the file exists" as "the render worked"; every
    clip's content is verified by transcribing it (``render.py``).
    """
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [
            "python",
            "-m",
            "piper",
            "--model",
            str(model),
            "--output-file",
            str(out_wav),
            "--length-scale",
            f"{profile.length_scale}",
            "--noise-scale",
            f"{profile.noise_scale}",
            "--noise-w-scale",
            f"{profile.noise_w_scale}",
            "--sentence-silence",
            "0.15",
        ],
        input=text.encode("utf-8"),
        capture_output=True,
        timeout=FFMPEG_TIMEOUT,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"piper exited {proc.returncode}: "
            f"{proc.stderr.decode(errors='replace')[-2000:]}"
        )
    if not out_wav.exists() or out_wav.stat().st_size <= 44:
        raise RuntimeError(f"piper produced no audio for {text!r}")


def encode_clip(src_wav: Path, out_opus: Path, profile: VoiceProfile) -> None:
    """Level, mic profile, dual-mono at 48 kHz, tone bed, then libopus.

    One ffmpeg pass, so there is no intermediate lossless file that could
    accidentally become the committed artifact.
    """
    out_opus.parent.mkdir(parents=True, exist_ok=True)
    pad_s = TONE_PAD_MS / 1000.0
    voice_chain = (
        f"[0:a]aresample={CLIP_SAMPLE_RATE},"
        f"volume={profile.level_db}dB,"
        f"{profile.mic_filter},"
        f"adelay=delays={TONE_PAD_MS}:all=1,"
        f"apad=pad_dur={pad_s}[v]"
    )
    tone_chain = f"[1:a]volume={TONE_DBFS}dB[t]"
    mix = "[v][t]amix=inputs=2:duration=first:normalize=0,pan=stereo|c0=c0|c1=c0[out]"
    _run(
        [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-y",
            "-i",
            str(src_wav),
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency={TONE_HZ}:sample_rate={CLIP_SAMPLE_RATE}:duration=3600",
            "-filter_complex",
            f"{voice_chain};{tone_chain};{mix}",
            "-map",
            "[out]",
            "-c:a",
            "libopus",
            "-b:a",
            f"{profile.bitrate_k}k",
            "-vbr",
            "on",
            "-application",
            "voip",
            "-frame_duration",
            "20",
            str(out_opus),
        ]
    )


# -- Assembly half (no piper, no numpy) ---------------------------------------


def decode_pcm48(opus_path: Path) -> bytes:
    """Decode *opus_path* to raw 48 kHz stereo s16le.

    No resampling happens here: Opus is always decoded at 48 kHz and the clips
    are stored stereo, so the ``-ar``/``-ac`` flags assert the expected shape
    rather than converting. That keeps this step *one* transform rather than
    two, which is what makes a change in the audio attributable.

    It does **not** make it bit-exact, and the harness used to claim it did.
    Measured with the same image on two CPUs: the sha256 over every clip's
    decoded PCM differs, and so does the resample of a pure tone that never went
    near the decoder. Both halves of the chain dispatch on SIMD features -- RFC
    6716 only pins the fixed-point reference decoder, and libopus's float
    decoder is required to stay *close* to it, not to reproduce it.
    """
    proc = _run(
        [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-v",
            "error",
            "-i",
            str(opus_path),
            "-f",
            "s16le",
            "-acodec",
            "pcm_s16le",
            "-ar",
            str(CLIP_SAMPLE_RATE),
            "-ac",
            str(CLIP_CHANNELS),
            "-",
        ]
    )
    return proc.stdout


def to_whisper_wav(raw_48k_stereo: Path, out_wav: Path) -> None:
    """Run **the bot's own** 48 kHz stereo -> 16 kHz mono command over a raw track.

    Element for element the command in ``bot/questboard_bot/utils/audio.py`` ->
    ``convert_to_whisper_wav(..., raw_s16le=True, input_rate=48_000,
    input_channels=2)``. Reproduced rather than imported because the bot package
    is a separate distribution the backend's test environment does not install,
    and vendoring six list elements is a smaller liability than putting ``bot/``
    on the backend's import path.

    **Caveat, stated because it is easy to miss.** Since #176 the live capture
    path does not use this command: the sink resamples as audio arrives, with
    the hand-rolled windowed-sinc filter in ``bot/questboard_bot/utils/
    resample.py``, and the bot writes 16 kHz mono directly. This command is
    still the bot's -- it is what #399's crash recovery runs over a 48 kHz
    stereo track left by an older build -- but its anti-aliasing filter is
    ffmpeg's (soxr), not the capture path's. Using the capture path's instead
    would mean adding numpy to the backend for one filter, so the harness
    accepts the difference and names it here and in the README. The two differ
    in the stopband, not in anything Whisper's mel front end can see, but "not
    measurably different" is not "identical".
    """
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    _run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "s16le",
            "-ar",
            str(CLIP_SAMPLE_RATE),
            "-ac",
            str(CLIP_CHANNELS),
            "-i",
            str(raw_48k_stereo),
            "-ar",
            str(WHISPER_SAMPLE_RATE),
            "-ac",
            str(WHISPER_CHANNELS),
            str(out_wav),
        ]
    )


def wav_pcm_sha256(wav_path: Path) -> str:
    """sha256 over a WAV's **PCM frames**, deliberately not over its file bytes.

    ffmpeg stamps a ``LIST``/``INFO`` chunk carrying its own version string
    (``Lavf62.x.x``) into every WAV it writes, so a hash of the file would change
    on an ffmpeg upgrade for a reason that has nothing to do with the audio.
    Hashing the samples, plus the format triple they are meaningless without,
    keeps the value pointed at the audio.

    Even so this is **not** a portable reference -- see ``track_fingerprint``.
    It is exact within one environment, which is what makes it the right thing
    to assert in a determinism test and the wrong thing to assert in a manifest.
    """
    with wave.open(str(wav_path), "rb") as wf:
        digest = hashlib.sha256()
        digest.update(
            json.dumps(
                {
                    "rate": wf.getframerate(),
                    "channels": wf.getnchannels(),
                    "width": wf.getsampwidth(),
                },
                sort_keys=True,
            ).encode()
        )
        while chunk := wf.readframes(1 << 16):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


# -- The portable fingerprint -------------------------------------------------
#
# ``wav_pcm_sha256`` above is the strongest statement you can make about a track
# and the weakest one you can *assert*, because it is only reproducible on the
# machine that recorded it. Both libopus's float decoder and ffmpeg's resampler
# choose their kernels from the CPU's SIMD features at run time, and the kernels
# round differently in the last bit. Measured: an Ubuntu 24.04 runner (ffmpeg
# 6.1) and the Debian 13 backend image (ffmpeg 7.1.5, libopus 1.5.2) agreed with
# each other exactly on a QEMU CPU with no AVX2, and both disagreed with an
# AVX-512 workstation running the same backend image. Same audio, same commands,
# different last bit.
#
# So the committed reference is this: sample count, peak, and one RMS value per
# 250 ms window. Gross drift -- a clip placed at the wrong offset, a resampler
# that changed its filter, a missing utterance -- moves a window's RMS by orders
# of magnitude more than the tolerance. Last-bit rounding does not move it at
# all beyond a few LSB.

_SQUARES: list[int] | None = None


def _squares() -> list[int]:
    """``value ** 2`` indexed by the *unsigned* reading of an int16 sample.

    Built once and used through ``map(table.__getitem__, ...)``, which is the
    difference between ~0.8 s and ~15 s per 30-minute track. The backend does
    not ship numpy and this module is not allowed to make it, so the fast path
    has to be a C-level loop over a lookup table.
    """
    global _SQUARES
    if _SQUARES is None:
        _SQUARES = [(u - 65536 if u >= 32768 else u) ** 2 for u in range(65536)]
    return _SQUARES


def track_fingerprint(
    wav_path: Path, *, window_ms: int = FINGERPRINT_WINDOW_MS
) -> dict:
    """A tolerance-comparable description of a 16-bit WAV.

    ``{"window_ms", "samples", "peak", "rms"}``, where ``rms`` is one big-endian
    ``uint16`` per window, hex-packed so the whole vector is a single line in the
    manifest.

    **Zero means digital silence, exactly.** A window with any nonzero sample
    stores at least 1, even if its true RMS rounds to zero. That convention is
    what lets the comparison assert silence exactly -- a scripted gap, the tail
    padding, everything before the late joiner's first word -- while banding
    everything else. Zeros survive any resampler: an FIR filter over an all-zero
    support emits zeros on every code path, which is why the all-zero track is
    the one place the exact hash still holds.
    """
    with wave.open(str(wav_path), "rb") as wf:
        if wf.getsampwidth() != 2:
            raise ValueError(
                f"{wav_path} is {wf.getsampwidth() * 8}-bit; the fingerprint is "
                "defined on int16 samples"
            )
        rate = wf.getframerate()
        if rate * window_ms % 1000:
            raise ValueError(
                f"a {window_ms} ms window is not a whole number of samples at "
                f"{rate} Hz"
            )
        frames_per_window = rate * window_ms // 1000

        get = _squares().__getitem__
        values: list[int] = []
        peak_square = 0
        samples = 0
        while chunk := wf.readframes(frames_per_window):
            block = array.array("H")
            block.frombytes(chunk[: len(chunk) - len(chunk) % 2])
            if sys.byteorder != "little":  # pragma: no cover - x86/ARM only
                block.byteswap()
            squares = list(map(get, block))
            if not squares:
                break
            total = sum(squares)
            highest = max(squares)
            if highest > peak_square:
                peak_square = highest
            samples += len(squares)
            values.append(
                0 if total == 0 else max(1, round(math.sqrt(total / len(squares))))
            )

    return {
        "window_ms": window_ms,
        "samples": samples,
        "peak": math.isqrt(peak_square),
        "rms": struct.pack(f">{len(values)}H", *values).hex(),
    }


def unpack_fingerprint_rms(fingerprint: dict) -> tuple[int, ...]:
    raw = bytes.fromhex(fingerprint["rms"])
    return struct.unpack(f">{len(raw) // 2}H", raw)


def _within(got: int, want: int, abs_tol: float, rel_tol: float) -> bool:
    return abs(got - want) <= max(abs_tol, rel_tol * want)


def fingerprint_deviation(expected: dict, got: dict) -> dict:
    """How far *got* is from *expected*, without judging it.

    Separate from ``fingerprint_differences`` because the number is worth
    printing on a **passing** run too: it is the only way anyone finds out that
    the headroom on the band has quietly been eaten.
    """
    want = unpack_fingerprint_rms(expected)
    have = unpack_fingerprint_rms(got)
    common = min(len(want), len(have))

    worst_abs = 0
    worst_rel = 0.0
    worst_rel_window = -1
    worst_abs_window = -1
    silence_broken: list[int] = []
    for index in range(common):
        reference = want[index]
        measured = have[index]
        if reference == 0:
            if measured != 0:
                silence_broken.append(index)
            continue
        delta = abs(measured - reference)
        if delta > worst_abs:
            worst_abs, worst_abs_window = delta, index
        relative = delta / reference
        if relative > worst_rel:
            worst_rel, worst_rel_window = relative, index

    return {
        "windows": common,
        "windows_expected": len(want),
        "windows_measured": len(have),
        "zero_windows": sum(1 for v in want if v == 0),
        "silence_broken": silence_broken,
        "max_abs": worst_abs,
        "max_abs_window": worst_abs_window,
        "max_rel": worst_rel,
        "max_rel_window": worst_rel_window,
        "peak_expected": expected["peak"],
        "peak_measured": got["peak"],
        "peak_abs": abs(got["peak"] - expected["peak"]),
        "peak_rel": (
            abs(got["peak"] - expected["peak"]) / expected["peak"]
            if expected["peak"]
            else 0.0
        ),
        "samples_expected": expected["samples"],
        "samples_measured": got["samples"],
    }


def fingerprint_differences(
    expected: dict, got: dict, *, examples: int = 5
) -> list[str]:
    """Every way *got* violates the fingerprint contract, as readable lines.

    Returned rather than raised so a caller can report all of them at once; an
    assertion that stops at the first difference tells you the least useful
    thing about a toolchain change.
    """
    problems: list[str] = []
    if expected.get("window_ms") != got.get("window_ms"):
        problems.append(
            f"window_ms {got.get('window_ms')} != reference "
            f"{expected.get('window_ms')}; the vectors are not comparable"
        )
        return problems
    if expected["samples"] != got["samples"]:
        problems.append(
            f"sample count {got['samples']} != reference {expected['samples']} "
            f"({(got['samples'] - expected['samples']) / WHISPER_SAMPLE_RATE:+.3f} s)"
        )

    stats = fingerprint_deviation(expected, got)
    if stats["windows_expected"] != stats["windows_measured"]:
        problems.append(
            f"{stats['windows_measured']} windows != reference "
            f"{stats['windows_expected']}"
        )

    if not _within(
        got["peak"],
        expected["peak"],
        FINGERPRINT_PEAK_ABS_TOLERANCE,
        FINGERPRINT_PEAK_REL_TOLERANCE,
    ):
        problems.append(
            f"peak {got['peak']} != reference {expected['peak']} "
            f"({stats['peak_rel']:.4%} > "
            f"{FINGERPRINT_PEAK_REL_TOLERANCE:.2%} / "
            f"{FINGERPRINT_PEAK_ABS_TOLERANCE} LSB)"
        )

    window_s = expected["window_ms"] / 1000.0
    if stats["silence_broken"]:
        broken = stats["silence_broken"]
        where = ", ".join(f"{i * window_s:.2f}s" for i in broken[:examples])
        problems.append(
            f"{len(broken)} window(s) that are digital silence in the reference "
            f"carry signal here (at {where}"
            f"{', ...' if len(broken) > examples else ''}). Silence is exact: a "
            "gap, the tail padding and everything before the late joiner are "
            "literal zeros, and no resampler moves them"
        )

    want = unpack_fingerprint_rms(expected)
    have = unpack_fingerprint_rms(got)
    outside = [
        index
        for index in range(min(len(want), len(have)))
        if want[index]
        and not _within(
            have[index],
            want[index],
            FINGERPRINT_RMS_ABS_TOLERANCE,
            FINGERPRINT_RMS_REL_TOLERANCE,
        )
    ]
    if outside:
        where = ", ".join(
            f"{i * window_s:.2f}s {have[i]} vs {want[i]}" for i in outside[:examples]
        )
        problems.append(
            f"{len(outside)} of {stats['windows']} windows outside the RMS band "
            f"(max {stats['max_rel']:.3%} at "
            f"{stats['max_rel_window'] * window_s:.2f}s, band "
            f"{FINGERPRINT_RMS_REL_TOLERANCE:.2%} / "
            f"{FINGERPRINT_RMS_ABS_TOLERANCE} LSB): {where}"
            f"{', ...' if len(outside) > examples else ''}"
        )
    return problems


def opus_duration_seconds(opus_path: Path) -> float:
    """Clip length measured from the decoded samples, not container metadata.

    The decoded length is what the assembler actually places on the session
    clock; a container duration field is only a claim about it.
    """
    return len(decode_pcm48(opus_path)) / BYTES_PER_SECOND_48K_STEREO
