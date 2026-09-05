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
keeping it a lossless asset from the test's point of view, because Opus decode
is normatively bit-exact (RFC 6716). Committing 16 kHz WAVs and applying Opus at
run time would also work; committing an already-resampled lossy clip and
re-encoding would stack a second generation production never has.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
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
    rather than converting. That matters -- it is what makes this step bit-exact
    across ffmpeg versions, and therefore what lets a change in ``track_sha256``
    be read as "the resampler moved" rather than "something, somewhere, moved".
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
    on an ffmpeg upgrade for a reason that has nothing to do with the audio --
    turning a genuinely useful drift alarm into one nobody trusts. Hashing the
    samples, plus the format triple they are meaningless without, keeps the
    alarm pointed at the resampler, which is the only part of this chain that
    can plausibly move.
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


def opus_duration_seconds(opus_path: Path) -> float:
    """Clip length measured from the decoded samples, not container metadata.

    The decoded length is what the assembler actually places on the session
    clock; a container duration field is only a claim about it.
    """
    return len(decode_pcm48(opus_path)) / BYTES_PER_SECOND_48K_STEREO
