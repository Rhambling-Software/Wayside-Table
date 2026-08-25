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


async def convert_to_whisper_wav(
    input_path: Path, output_path: Path, *, raw_s16le: bool = False
) -> None:
    """Resample *input_path* to a 16 kHz mono WAV at *output_path*.

    Whisper ASR works natively at 16 kHz mono; resampling here avoids
    server-side conversion overhead and ensures consistent quality.

    Set *raw_s16le* when the input is a headerless 48 kHz stereo s16le capture
    track, which is what the recording sink now produces — gap-filled tracks run
    the full wall clock of the session and would overflow WAV's 4 GB RIFF size
    field at the 6-hour cap, so they carry no header and their format has to be
    declared on the command line.

    Raises RuntimeError if FFmpeg exits with a non-zero code.
    """
    input_args = ["-i", str(input_path)]
    if raw_s16le:
        input_args = [
            "-f", "s16le",
            "-ar", "48000",
            "-ac", "2",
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
