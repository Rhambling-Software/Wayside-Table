"""Audio utilities for the Discord bot recording pipeline.

``mix_to_mp3`` — mixes one or more per-user WAV files into a single mono MP3.
``convert_to_whisper_wav`` — resamples a WAV, or a headerless s16le capture
    track, to 16 kHz mono PCM, the format Whisper ASR expects.  Used for
    per-speaker attributed transcription.

FFmpeg is invoked as a subprocess and must be on PATH (it is installed in the
Docker image via apt-get).
"""

import asyncio
import logging
import os
import wave
from pathlib import Path

log = logging.getLogger(__name__)


async def mix_to_mp3(wav_paths: list[Path], output_path: Path) -> None:
    """Mix *wav_paths* into a mono MP3 at *output_path*.

    Raises RuntimeError if FFmpeg exits with a non-zero code.
    wav_paths must not be empty.
    """
    if not wav_paths:
        raise ValueError("mix_to_mp3 requires at least one input file")

    if len(wav_paths) == 1:
        # Single stream — just re-encode to mono MP3.
        cmd = [
            "ffmpeg", "-y",
            "-i", str(wav_paths[0]),
            "-ac", "1",          # mono
            "-q:a", "4",         # VBR ~165 kbps — good quality, small file
            str(output_path),
        ]
    else:
        # Multiple streams — mix all inputs to a single mono MP3.
        input_args: list[str] = []
        for p in wav_paths:
            input_args += ["-i", str(p)]

        filter_str = f"amix=inputs={len(wav_paths)}:duration=longest:normalize=0"
        cmd = [
            "ffmpeg", "-y",
            *input_args,
            "-filter_complex", filter_str,
            "-ac", "1",
            "-q:a", "4",
            str(output_path),
        ]

    log.debug("FFmpeg command: %s", " ".join(cmd))

    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError:
        raise RuntimeError(
            "FFmpeg not found — ensure it is installed and available on PATH"
        )

    _, stderr = await proc.communicate()

    if proc.returncode != 0:
        raise RuntimeError(
            f"FFmpeg exited {proc.returncode}: {stderr.decode(errors='replace').strip()}"
        )

    size_kb = output_path.stat().st_size // 1024
    log.info("Mixed %d file(s) → %s (%d KB)", len(wav_paths), output_path.name, size_kb)


async def wrap_raw_as_wav(
    input_path: Path, output_path: Path, *, rate: int = 16_000, channels: int = 1
) -> None:
    """Give a headerless track already in Whisper's format a WAV header (#176).

    Since the sink resamples during capture, its output is *already* 16 kHz
    mono — the only thing missing is 44 bytes of RIFF header. Shelling out to
    FFmpeg to re-encode a stream into the format it is already in costs a
    subprocess and a full re-read of a file that can run to hundreds of
    megabytes, for a header we can write ourselves.

    The 4 GB RIFF ceiling that forced these files headerless in the first place
    (#321) is no longer in reach: 16 kHz mono is 32 kB/s, so the six-hour cap
    lands at 0.69 GB where 48 kHz stereo reached 4.15 GB.

    Copied on a worker thread: hours of audio take seconds, and the bot answers
    nobody while its event loop waits (#1629).
    """

    def copy() -> None:
        with open(input_path, "rb") as src, wave.open(str(output_path), "wb") as dst:
            dst.setnchannels(channels)
            dst.setsampwidth(2)
            dst.setframerate(rate)
            while chunk := src.read(1 << 20):
                dst.writeframesraw(chunk)

    await asyncio.to_thread(copy)


async def convert_to_whisper_wav(
    input_path: Path,
    output_path: Path,
    *,
    raw_s16le: bool = False,
    input_rate: int = 48_000,
    input_channels: int = 2,
) -> None:
    """Resample *input_path* to a 16 kHz mono WAV at *output_path*.

    Whisper ASR works natively at 16 kHz mono; resampling here avoids
    server-side conversion overhead and ensures consistent quality.

    Set *raw_s16le* when the input is a headerless s16le capture track. Since
    #176 the sink emits 16 kHz mono directly, so this path exists for tracks
    that are *not* already in that format — chiefly 48 kHz stereo tracks left
    on disk by a build from before that change, which crash recovery may still
    find (#399). *input_rate* and *input_channels* say which, and must come
    from the track itself rather than a default, or the audio is reinterpreted
    at the wrong rate and comes out the wrong length and pitch.

    Raises RuntimeError if FFmpeg exits with a non-zero code.
    """
    input_args = ["-i", str(input_path)]
    if raw_s16le:
        input_args = [
            "-f", "s16le",
            "-ar", str(input_rate),
            "-ac", str(input_channels),
            *input_args,
        ]

    cmd = [
        "ffmpeg", "-y",
        *input_args,
        "-ar", "16000",   # 16 kHz — Whisper's native sample rate
        "-ac", "1",       # mono
        str(output_path),
    ]

    log.debug("FFmpeg convert command: %s", " ".join(cmd))

    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError:
        raise RuntimeError(
            "FFmpeg not found — ensure it is installed and available on PATH"
        )

    _, stderr = await proc.communicate()

    if proc.returncode != 0:
        raise RuntimeError(
            f"FFmpeg exited {proc.returncode}: {stderr.decode(errors='replace').strip()}"
        )

    log.debug("Converted %s → %s (16 kHz mono)", input_path.name, output_path.name)
