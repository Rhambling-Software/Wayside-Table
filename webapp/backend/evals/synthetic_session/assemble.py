"""Manifest + committed clips -> the exact directory the bot hands the backend.

This is the piece that runs on every test, so it depends on nothing but the
standard library and ``ffmpeg``. No piper, no numpy, no voice models.

## The contract it produces

Exactly what ``bot/questboard_bot/cogs/recording.py`` writes and what
``app/routers/bot.py`` -> ``bot_upload_audio`` and the ``process_audio`` task
then read:

* ``{discord_user_id}.wav`` per captured speaker -- 16 kHz mono PCM, every one
  of them spanning the **whole** session from a single t0, because that is the
  property #320 was about and everything downstream assumes it.
* ``speakers.json`` -- ``{discord_user_id: display_name}``, for every track in
  the directory *including* the silent one. That is deliberate: the bot's own
  #348 drop would have excluded it, but ``drop_silent_tracks`` exists precisely
  for directories the current bot did not produce, and leaving the silent owner
  in ``speakers.json`` is the input shape that makes ``narrow_speakers_to_
  captured`` (#432) reachable at all.
* ``presence.json`` -- the JSON array of uncaptured member ids the intake
  endpoint writes from ``uncaptured_member_ids``. Written here as well so a
  direct ``process_audio`` call behaves like one that came through HTTP; a run
  going through the real endpoint will simply overwrite it with the same value.

## Silence is bit-exact zero, on purpose

Real capture pads with literal zeros -- gaps, DTX frames and tail padding all
are -- so the assembler places decoded clips into a zeroed buffer rather than
crossfading or noise-filling anything. The only thing between an utterance and
digital silence is the clip's own -55 dB tone bed, which is part of the clip
(see ``audio_chain``), not something added here.

## Packet loss is modelled as a hole, not a glitch

Nothing here simulates concealment artifacts, and that is not an omission. The
bot's sink discards jitter-buffer FakePackets and decodes with ``fec=False``, so
PLC output structurally cannot reach the backend: loss arrives as a gap that
gets silence-padded. Modelling PLC would be modelling something the pipeline
cannot see.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from evals.synthetic_session import audio_chain, paths

#: Written in 1 MiB units so a 30-minute 48 kHz stereo track (345 MB of silence
#: before the clips go in) never has to exist in memory.
_ZERO_CHUNK = b"\x00" * (1 << 20)


@dataclass(frozen=True)
class TrackResult:
    discord_user_id: str
    path: Path
    track_sha256: str
    peak_amplitude: int
    utterances: int
    speech_seconds: float


@dataclass(frozen=True)
class AssemblyResult:
    assembly: str
    session_dir: Path
    duration_seconds: int
    tracks: tuple[TrackResult, ...]
    speakers: dict[str, str]
    presence_uncaptured: tuple[str, ...]

    @property
    def track_sha256(self) -> dict[str, str]:
        return {t.discord_user_id: t.track_sha256 for t in self.tracks}


def load_manifest(path: Path | None = None) -> dict:
    return json.loads((path or paths.MANIFEST_PATH).read_text(encoding="utf-8"))


def _write_zeros(fh, n_bytes: int) -> None:
    while n_bytes > 0:
        step = min(n_bytes, len(_ZERO_CHUNK))
        fh.write(_ZERO_CHUNK[:step])
        n_bytes -= step


def _frame_offset(seconds: float) -> int:
    """Byte offset of *seconds* into a 48 kHz stereo s16le buffer, frame-aligned.

    Rounded to the nearest whole frame rather than truncated: a truncation would
    bias every placement early by up to one sample, which is nothing acoustically
    but is exactly the kind of systematic offset that makes an onset-drift
    measurement quietly wrong.
    """
    frames = round(seconds * audio_chain.CLIP_SAMPLE_RATE)
    return frames * audio_chain.CLIP_CHANNELS * audio_chain.CLIP_SAMPLE_WIDTH


def _peak_amplitude(wav_path: Path) -> int:
    import array
    import wave

    peak = 0
    with wave.open(str(wav_path), "rb") as wf:
        while chunk := wf.readframes(1 << 16):
            usable = chunk[: len(chunk) - (len(chunk) % 2)]
            for value in array.array("h", usable):
                magnitude = -value if value < 0 else value
                if magnitude > peak:
                    peak = magnitude
    return peak


def assemble(
    assembly: str,
    out_dir: Path,
    *,
    manifest: dict | None = None,
    clips_dir: Path | None = None,
    verify_clip_hashes: bool = True,
) -> AssemblyResult:
    """Build the session directory for *assembly* under *out_dir*.

    *verify_clip_hashes* checks every clip against the manifest before it is
    placed. Leave it on. The manifest is the source of truth for content and the
    clips are build output; a clip that has drifted from its recorded hash means
    either the audio or the manifest is lying, and finding that out at assembly
    time is far cheaper than reading it out of a WER number later.
    """
    manifest = manifest if manifest is not None else load_manifest()
    clips = clips_dir or paths.CLIPS_DIR
    if assembly not in manifest["assemblies"]:
        raise KeyError(
            f"unknown assembly {assembly!r}; "
            f"manifest has {sorted(manifest['assemblies'])}"
        )
    keep = set(manifest["assemblies"][assembly]["registers"])
    duration = int(manifest["duration_seconds"])
    total_bytes = duration * audio_chain.BYTES_PER_SECOND_48K_STEREO

    out_dir.mkdir(parents=True, exist_ok=True)
    by_speaker: dict[str, list[dict]] = {}
    for utterance in manifest["utterances"]:
        if utterance["register"] not in keep:
            continue
        by_speaker.setdefault(utterance["discord_user_id"], []).append(utterance)

    results: list[TrackResult] = []
    speakers: dict[str, str] = {}
    with tempfile.TemporaryDirectory(prefix="qb-assemble-") as td:
        tmp = Path(td)
        for speaker in manifest["speakers"]:
            if not speaker["has_track"]:
                continue
            owner = speaker["discord_user_id"]
            speakers[owner] = speaker["display_name"]
            mine = sorted(by_speaker.get(owner, []), key=lambda u: u["start_s"])

            raw = tmp / f"{owner}.raw"
            cursor = 0
            speech = 0.0
            with raw.open("wb") as fh:
                for utterance in mine:
                    pcm = audio_chain.decode_pcm48(clips / utterance["clip"])
                    if verify_clip_hashes:
                        got = audio_chain.sha256_file(clips / utterance["clip"])
                        if got != utterance["clip_sha256"]:
                            raise RuntimeError(
                                f"{utterance['clip']} does not match the manifest "
                                f"({got[:12]} != {utterance['clip_sha256'][:12]}). "
                                "The clips are build output; the manifest is the "
                                "source of truth for what they say."
                            )
                    start = _frame_offset(utterance["start_s"])
                    if start < cursor:
                        raise RuntimeError(
                            f"{utterance['id']} starts at {utterance['start_s']:.3f}s, "
                            f"before the previous utterance on the same track ends. "
                            "Two utterances on one track would have to be mixed, "
                            "which capture never does."
                        )
                    if start + len(pcm) > total_bytes:
                        raise RuntimeError(
                            f"{utterance['id']} runs past the end of the "
                            f"{duration}s session"
                        )
                    _write_zeros(fh, start - cursor)
                    fh.write(pcm)
                    cursor = start + len(pcm)
                    speech += len(pcm) / audio_chain.BYTES_PER_SECOND_48K_STEREO
                _write_zeros(fh, total_bytes - cursor)

            wav = out_dir / f"{owner}.wav"
            audio_chain.to_whisper_wav(raw, wav)
            raw.unlink(missing_ok=True)
            results.append(
                TrackResult(
                    discord_user_id=owner,
                    path=wav,
                    track_sha256=audio_chain.wav_pcm_sha256(wav),
                    peak_amplitude=_peak_amplitude(wav),
                    utterances=len(mine),
                    speech_seconds=round(speech, 3),
                )
            )

    (out_dir / "speakers.json").write_text(
        json.dumps(speakers, ensure_ascii=False), encoding="utf-8"
    )
    presence = tuple(manifest["presence_uncaptured"])
    (out_dir / "presence.json").write_text(json.dumps(list(presence)), encoding="utf-8")

    return AssemblyResult(
        assembly=assembly,
        session_dir=out_dir,
        duration_seconds=duration,
        tracks=tuple(results),
        speakers=speakers,
        presence_uncaptured=presence,
    )


def check_against_manifest(result: AssemblyResult, manifest: dict) -> list[str]:
    """Differences between what was assembled and what the manifest promised.

    Returned rather than raised so a caller can report every one; an assertion
    that stops at the first difference tells you the least useful thing about a
    toolchain change.
    """
    expected = manifest["assemblies"][result.assembly].get("track_sha256") or {}
    problems: list[str] = []
    for track in result.tracks:
        want = expected.get(track.discord_user_id)
        if want is None:
            problems.append(f"{track.discord_user_id}: no track_sha256 in manifest")
        elif want != track.track_sha256:
            problems.append(
                f"{track.discord_user_id}: track_sha256 {track.track_sha256[:12]} "
                f"!= manifest {want[:12]}"
            )
    for owner in expected:
        if owner not in {t.discord_user_id for t in result.tracks}:
            problems.append(f"{owner}: manifest expects a track that was not built")
    return problems


def copy_session_dir(src: Path, dst: Path) -> Path:
    """Copy an assembled directory, for a negative fixture that mutates it."""
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst)
    return dst
