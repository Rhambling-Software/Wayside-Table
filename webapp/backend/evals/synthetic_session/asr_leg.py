"""Run the real transcription path over an assembled session, and measure it.

This deliberately calls the *production* functions rather than reimplementing
the loop:

* ``drop_silent_tracks`` -- so the silent track's drop is exercised, not assumed.
* ``check_tracks_cover_session`` -- so the duration guard runs and passes rather
  than being skipped, which is half of what a green run is supposed to prove.
* ``transcribe_with_optional_vad`` -- so ``compute_speech_spans``,
  ``_cut_segment``, ``_offset_segments`` and the per-span retry are all in the
  path. ``_offset_segments`` in particular is where #320's shape lives, and it
  is only reachable through the VAD branch.
* ``check_transcript_covers_session`` and ``merge_attributed_transcript``.

What it does **not** do is call an LLM. The summary half of the pipeline is a
separate leg (the eval harness's ``--provider live``), because mixing them makes
ASR-induced degradation and model variance impossible to tell apart. Leg 3 minus
leg 2 is the number worth having, and it needs the two run separately.

Needs the live Whisper server and ffmpeg. Never runs in CI.
"""

from __future__ import annotations

import asyncio
import json
import re
import subprocess
import time
import wave
from dataclasses import dataclass
from pathlib import Path

from evals.synthetic_session import asr_client, assemble, paths

_SILENCE_START_RE = re.compile(r"silence_start:\s*(-?[\d.]+)")
_SILENCE_END_RE = re.compile(r"silence_end:\s*(-?[\d.]+)")


@dataclass(frozen=True)
class VadConfig:
    """The shape ``transcribe_with_optional_vad`` reads off its ``vad_cfg``.

    A plain object rather than the app's settings type so this can be
    constructed without loading settings, and so the values used are visible in
    the recorded calibration rather than depending on whatever the database
    happened to hold.
    """

    enabled: bool = True
    min_silence_ms: int = 2000
    noise_floor_db: int = -45


@dataclass
class LegResult:
    assembly: str
    segments: list[dict]
    transcript: str
    kept_seconds: dict[str, float]
    original_seconds: float
    total_kept_seconds: float
    silent_dropped: list[str]
    elapsed_s: float


def measure_vad_kept(wav_path: Path, cfg: VadConfig) -> float:
    """VAD kept seconds for one track, through the production functions.

    This is the input to the quiet-player branch, and the reason the harness
    measures it rather than assuming it: ``check_every_speaker_was_transcribed``
    compares against *kept* seconds, and ``compute_speech_spans`` pads every span
    by 300 ms a side and folds in every gap under 2 s. Fourteen seconds of speech
    in twenty short bursts yields well over 26 s kept; the same fourteen seconds
    contiguous yields about 14.6. Which branch Wren takes is decided by how her
    audio chunks, not by how long she spoke.
    """
    from app.services import audio_service

    with wave.open(str(wav_path), "rb") as wf:
        total = wf.getnframes() / float(wf.getframerate() or 1)
    proc = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-i",
            str(wav_path),
            "-af",
            f"silencedetect=noise={cfg.noise_floor_db}dB:"
            f"d={cfg.min_silence_ms / 1000:g}",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        timeout=600,
    )
    silences = audio_service.parse_silencedetect(proc.stderr or "", total)
    spans = audio_service.compute_speech_spans(silences, total)
    return sum(b - a for a, b in spans)


async def run_leg(
    session_dir: Path,
    manifest: dict,
    assembly: str,
    *,
    endpoint: str | None = None,
    api_key: str = "",
    vad: VadConfig | None = None,
) -> LegResult:
    from app.services import audio_service

    endpoint = endpoint or asr_client.endpoint_from_env()
    cfg = vad or VadConfig()

    labels = {s["discord_user_id"]: s["expected_label"] for s in manifest["speakers"]}
    tracks = [
        audio_service.Track(
            path=wav, label=labels.get(wav.stem, wav.stem), owner_id=wav.stem
        )
        for wav in sorted(session_dir.glob("*.wav"))
    ]
    speaking, silent = audio_service.drop_silent_tracks(tracks)

    duration = audio_service.derive_session_duration(session_dir)
    audio_service.check_tracks_cover_session(speaking, duration)

    kept_by_track = {t.owner_id: measure_vad_kept(t.path, cfg) for t in speaking}

    started = time.monotonic()
    (
        segments,
        original_seconds,
        kept_seconds,
    ) = await audio_service.transcribe_with_optional_vad(
        speaking, endpoint, api_key, cfg
    )
    elapsed = time.monotonic() - started

    audio_service.check_transcript_covers_session(segments, duration, speaking)
    transcript = audio_service.merge_attributed_transcript(segments)

    return LegResult(
        assembly=assembly,
        segments=segments,
        transcript=transcript,
        kept_seconds=kept_by_track,
        original_seconds=original_seconds or 0.0,
        total_kept_seconds=kept_seconds or 0.0,
        silent_dropped=[t.owner_id for t in silent],
        elapsed_s=elapsed,
    )


def run(
    assembly: str,
    out_dir: Path,
    *,
    manifest: dict | None = None,
    endpoint: str | None = None,
    keep_audio: bool = False,
) -> LegResult:
    """Assemble, transcribe, score-ready. Writes the artifacts under *out_dir*."""
    manifest = manifest if manifest is not None else assemble.load_manifest()
    session_dir = out_dir / f"session_{assembly}"
    result = assemble.assemble(assembly, session_dir, manifest=manifest)
    problems = assemble.check_against_manifest(result, manifest)
    if problems:
        raise RuntimeError(
            "the assembled tracks do not match the manifest:\n  "
            + "\n  ".join(problems)
        )

    leg = asyncio.run(run_leg(session_dir, manifest, assembly, endpoint=endpoint))

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{assembly}.segments.json").write_text(
        json.dumps(leg.segments, indent=2), encoding="utf-8"
    )
    (out_dir / f"{assembly}.asr.transcript.txt").write_text(
        leg.transcript + "\n", encoding="utf-8"
    )
    if not keep_audio:
        for wav in session_dir.glob("*.wav"):
            wav.unlink()
    return leg


def default_out_dir() -> Path:
    return paths.RESULTS_DIR / "synthetic_session"
