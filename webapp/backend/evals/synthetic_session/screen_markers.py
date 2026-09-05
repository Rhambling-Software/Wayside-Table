"""Screen marker candidates against the real ASR before committing any of them.

The design this replaces was "choose ordinary but rare, phonetically distinct
proper nouns". The spike measured what that actually buys: **three of eight
invented names survived** a word-boundary match, and the failures followed no
rule that could be stated in advance. ``Thistledown`` and ``Bramblewick`` were
perfect; ``Copperkettle``, two extremely common English words stuck together,
came back *copperkittle*; ``Zhaltirmek`` came back *chaltramek*.

So markers are not chosen, they are **selected** -- rendered in a carrier
sentence with the owner's own voice, pushed through the same Opus chain the
clips use, transcribed by the same server the pipeline uses, and kept only if
they come back as a whole word. A candidate must survive every carrier, because
piper has no seed and one lucky render is not evidence.

Authoring-time only. This needs piper and the voice models; it is never a test
dependency. Run it from the piper container::

    docker run --rm --network host \\
      -v /repo:/repo -v /voices:/voices -w /repo/webapp/backend \\
      qb-piper-433 python -m evals.synthetic_session.screen_markers \\
        --voices /voices --out evals/fixtures/synthetic_session/screening.json

``--measure-vad`` additionally reports the ffmpeg ``silencedetect`` kept-seconds
for each speaker's profile, which is how the ~20 dB-down channel's level was
settled: the plan wanted the VAD floor stressed, and "stressed" has to stop
short of "the quiet speaker is cut entirely".
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

from evals.synthetic_session import asr_client, audio_chain, roster, text_norm

_SILENCE_START_RE = re.compile(r"silence_start:\s*(-?[\d.]+)")
_SILENCE_END_RE = re.compile(r"silence_end:\s*(-?[\d.]+)")

# The production defaults, from ``settings_service``. Duplicated as literals
# rather than imported so this script keeps running without the backend's
# configuration loaded; ``tests/test_synthetic_session_scorers.py`` asserts they
# still agree with the app.
VAD_NOISE_FLOOR_DB = -45
VAD_MIN_SILENCE_MS = 2000
VAD_PADDING_MS = 300


@dataclass
class CandidateResult:
    speaker: str
    marker: str
    trials: int
    survived: int
    heard: list[str]
    """What the ASR returned for the carrier, one entry per trial."""

    @property
    def kept(self) -> bool:
        return self.survived == self.trials


def _clip_to_whisper_wav(opus: Path, out_wav: Path, tmp: Path) -> None:
    """Decode a clip and run the bot's resample over it -- the assembler's path."""
    raw = tmp / (opus.stem + ".raw")
    raw.write_bytes(audio_chain.decode_pcm48(opus))
    audio_chain.to_whisper_wav(raw, out_wav)


def _render_carrier(
    text: str,
    speaker: roster.Speaker,
    voices: Path,
    tmp: Path,
    tag: str,
) -> Path:
    assert speaker.profile is not None
    src = tmp / f"{tag}.src.wav"
    opus = tmp / f"{tag}.opus"
    wav = tmp / f"{tag}.16k.wav"
    audio_chain.synthesise(
        text, voices / f"{speaker.profile.voice}.onnx", src, speaker.profile
    )
    audio_chain.encode_clip(src, opus, speaker.profile)
    _clip_to_whisper_wav(opus, wav, tmp)
    return wav


def screen(
    voices: Path, endpoint: str, only: set[str] | None = None
) -> list[CandidateResult]:
    results: list[CandidateResult] = []
    with tempfile.TemporaryDirectory(prefix="qb-screen-") as td:
        tmp = Path(td)
        for speaker in roster.VOICED:
            if only and speaker.key not in only:
                continue
            for marker in roster.MARKER_CANDIDATES[speaker.key]:
                heard: list[str] = []
                survived = 0
                for i, carrier in enumerate(roster.SCREENING_CARRIERS):
                    text = carrier.format(marker=marker)
                    wav = _render_carrier(
                        text, speaker, voices, tmp, f"{speaker.key}_{marker}_{i}"
                    )
                    got = asr_client.transcribe(
                        wav, speaker=speaker.expected_label, endpoint=endpoint
                    ).text
                    heard.append(got)
                    if text_norm.contains_word(got, marker):
                        survived += 1
                    wav.unlink(missing_ok=True)
                result = CandidateResult(
                    speaker=speaker.key,
                    marker=marker,
                    trials=len(roster.SCREENING_CARRIERS),
                    survived=survived,
                    heard=heard,
                )
                results.append(result)
                print(
                    f"  {speaker.key:>7} {marker:<14} "
                    f"{'KEEP' if result.kept else 'drop'} "
                    f"({survived}/{result.trials})",
                    flush=True,
                )
    return results


def measure_vad(voices: Path) -> dict[str, dict]:
    """Kept seconds per speaker profile, at the production VAD settings.

    Answers the one question the levels cannot be chosen without: does the
    ~20 dB-down channel still register as speech at a -45 dB floor? Reported,
    not assumed -- the same rule the harness applies to the quiet player's
    branch.
    """
    sentence = (
        "We should head back toward the mill before the tide turns, "
        "and I would rather not do it in the dark."
    )
    out: dict[str, dict] = {}
    with tempfile.TemporaryDirectory(prefix="qb-vad-") as td:
        tmp = Path(td)
        for speaker in roster.VOICED:
            wav = _render_carrier(sentence, speaker, voices, tmp, f"vad_{speaker.key}")
            total = _wav_seconds(wav)
            proc = subprocess.run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-hide_banner",
                    "-i",
                    str(wav),
                    "-af",
                    f"silencedetect=noise={VAD_NOISE_FLOOR_DB}dB:"
                    f"d={VAD_MIN_SILENCE_MS / 1000:g}",
                    "-f",
                    "null",
                    "-",
                ],
                capture_output=True,
                text=True,
                timeout=audio_chain.FFMPEG_TIMEOUT,
            )
            kept = _kept_seconds(proc.stderr or "", total)
            assert speaker.profile is not None
            out[speaker.key] = {
                "level_db": speaker.profile.level_db,
                "bitrate_k": speaker.profile.bitrate_k,
                "total_seconds": round(total, 3),
                "kept_seconds": round(kept, 3),
                "kept_share": round(kept / total, 4) if total else 0.0,
            }
            print(f"  {speaker.key:>7} kept {kept:.2f}s of {total:.2f}s", flush=True)
    return out


def _wav_seconds(path: Path) -> float:
    import wave

    with wave.open(str(path), "rb") as wf:
        return wf.getnframes() / float(wf.getframerate() or 1)


def _kept_seconds(stderr: str, total: float) -> float:
    starts = [float(m) for m in _SILENCE_START_RE.findall(stderr)]
    ends = [float(m) for m in _SILENCE_END_RE.findall(stderr)]
    silences = []
    for i, start in enumerate(starts):
        end = ends[i] if i < len(ends) else total
        silences.append((max(0.0, start), min(total, end)))
    pad = VAD_PADDING_MS / 1000.0
    spans: list[tuple[float, float]] = []
    cursor = 0.0
    for s, e in sorted(silences):
        if s > cursor:
            spans.append((cursor, min(s, total)))
        cursor = max(cursor, e)
    if cursor < total:
        spans.append((cursor, total))
    merged: list[list[float]] = []
    for a, b in spans:
        pa, pb = max(0.0, a - pad), min(total, b + pad)
        if pb <= pa:
            continue
        if merged and pa <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], pb)
        else:
            merged.append([pa, pb])
    return sum(b - a for a, b in merged)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--voices", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--endpoint", default=None)
    parser.add_argument("--speaker", action="append", default=None)
    parser.add_argument("--measure-vad", action="store_true")
    parser.add_argument(
        "--merge",
        action="store_true",
        help="Keep rows for speakers this run did not screen. Screening one "
        "speaker takes minutes of GPU time; re-screening the other four to "
        "widen one thin lexicon wastes it. Rows are replaced per speaker, "
        "never merged within a speaker, so a candidate never carries a result "
        "from two different runs.",
    )
    args = parser.parse_args(argv)

    endpoint = args.endpoint or asr_client.endpoint_from_env()
    print(f"ASR endpoint: {endpoint}")
    print(json.dumps(asr_client.health(endpoint)))

    only = set(args.speaker) if args.speaker else None
    results = screen(args.voices, endpoint, only)
    vad = measure_vad(args.voices) if args.measure_vad else {}

    if args.merge and args.out.exists():
        previous = json.loads(args.out.read_text(encoding="utf-8"))
        screened = {r.speaker for r in results}
        carried = [
            CandidateResult(**row)
            for row in previous.get("candidates", [])
            if row["speaker"] not in screened
        ]
        order = {s.key: i for i, s in enumerate(roster.VOICED)}
        results = sorted(
            carried + results, key=lambda r: (order.get(r.speaker, 99), r.marker)
        )
        if not vad:
            vad = previous.get("vad", {})

    kept: dict[str, list[str]] = {}
    for r in results:
        if r.kept:
            kept.setdefault(r.speaker, []).append(r.marker)

    payload = {
        "endpoint": endpoint,
        "carriers": list(roster.SCREENING_CARRIERS),
        "trials_per_candidate": roster.SCREENING_TRIALS,
        "candidates": [asdict(r) for r in results],
        "survivors": kept,
        "survival_rate": (
            round(sum(1 for r in results if r.kept) / len(results), 4)
            if results
            else None
        ),
        "vad": vad,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"\nsurvival rate: {payload['survival_rate']}")
    for speaker, markers in sorted(kept.items()):
        print(f"  {speaker}: {', '.join(markers)}")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
