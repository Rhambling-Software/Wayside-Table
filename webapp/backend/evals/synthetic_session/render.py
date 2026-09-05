"""Render the scene to committed Opus clips, and **verify what they say**.

Authoring-time only. Needs piper and the voice models, which are never a test
dependency -- three 63 MB models in CI for a fixture that is already committed
would be 190 MB of downloads for no gain.

## The verification step is the point of this script

The spike's most expensive lesson was not about audio quality. A wrong flag --
``--download-dir``, which belongs to piper's voice *downloader* and not to its
synthesiser -- was swallowed as input text and spoken aloud. piper exited 0 and
produced a perfectly valid WAV of entirely the wrong words. Every check that
asked "does the clip exist?" passed.

That is this project's recurring failure mode appearing inside its own test
harness, so every clip here is transcribed after it is encoded and scored
against the text it was supposed to say. A clip that does not say its line does
not get committed.

## What a re-render is allowed to fix, and what it is not

piper has no ``--seed``, so a re-render is a genuinely different sample and
retrying is meaningful. It is allowed **only** for a synthesis failure: no
audio, an implausibly short clip, or a word error rate so high the render
cannot be of the right sentence.

It is explicitly **not** allowed for a missing marker. Re-rolling until the
marker survives would select the fixture toward audio the ASR happens to find
easy, and the per-speaker marker floor -- which exists to fail when the
assertion loses its teeth -- would be measuring the retry loop instead of the
pipeline. A marker that does not survive its committed clip is recorded as not
surviving, and the floor is calibrated against that.

Run::

    docker run --rm -v /repo:/repo -v /voices:/voices -w /repo/webapp/backend \\
      qb-piper-433 python -m evals.synthetic_session.render --voices /voices
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

from evals.synthetic_session import (
    asr_client,
    audio_chain,
    paths,
    roster,
    script,
    text_norm,
)

#: Above this, the render cannot plausibly be of the authored sentence -- that
#: is a synthesis failure, not an ASR miss, and it is retried.
RESYNTH_WER = 0.60

#: A clip shorter than this many seconds per authored word is not the sentence.
MIN_SECONDS_PER_WORD = 0.12

MAX_ATTEMPTS = 3


def _verify(opus: Path, turn: script.ScriptTurn, label: str, endpoint: str) -> dict:
    with tempfile.TemporaryDirectory(prefix="qb-verify-") as td:
        tmp = Path(td)
        raw = tmp / "clip.raw"
        raw.write_bytes(audio_chain.decode_pcm48(opus))
        wav = tmp / "clip.wav"
        audio_chain.to_whisper_wav(raw, wav)
        heard = asr_client.transcribe(wav, speaker=label, endpoint=endpoint).text
    duration = audio_chain.opus_duration_seconds(opus)
    words = len(text_norm.tokenise(turn.text))
    return {
        "heard": heard,
        "wer": round(text_norm.word_error_rate(turn.text, heard), 4),
        "duration_s": round(duration, 4),
        "seconds_per_word": round(duration / words, 4) if words else 0.0,
        "markers_expected": list(turn.markers),
        "markers_heard": [m for m in turn.markers if text_norm.contains_word(heard, m)],
    }


def _is_synthesis_failure(check: dict) -> str | None:
    if check["duration_s"] < 0.5:
        return f"clip is {check['duration_s']:.2f}s -- piper produced nothing"
    if check["seconds_per_word"] < MIN_SECONDS_PER_WORD:
        return (
            f"{check['seconds_per_word']:.3f}s per word -- too short to be the "
            "authored sentence"
        )
    if check["wer"] > RESYNTH_WER:
        return f"WER {check['wer']:.2f} -- this is not the authored sentence"
    return None


def render(
    voices: Path,
    endpoint: str,
    *,
    only: set[str] | None = None,
    force: bool = False,
) -> dict:
    turns = script.resolve_script()
    problems = script.check_script(turns)
    if problems:
        raise SystemExit("scene.py is not valid:\n  " + "\n  ".join(problems))

    paths.CLIPS_DIR.mkdir(parents=True, exist_ok=True)
    existing: dict[str, dict] = {}
    if paths.CLIP_VERIFICATION_PATH.exists() and not force:
        existing = {
            c["id"]: c
            for c in json.loads(
                paths.CLIP_VERIFICATION_PATH.read_text(encoding="utf-8")
            )["clips"]
        }

    records: list[dict] = []
    with tempfile.TemporaryDirectory(prefix="qb-render-") as td:
        tmp = Path(td)
        for turn in turns:
            speaker = roster.BY_KEY[turn.speaker]
            assert speaker.profile is not None
            opus = paths.CLIPS_DIR / turn.clip_name
            if only and turn.speaker not in only:
                if turn.id in existing:
                    records.append(existing[turn.id])
                    continue
            if opus.exists() and turn.id in existing and not force:
                if existing[turn.id].get("text") == turn.text:
                    records.append(existing[turn.id])
                    continue

            attempts: list[dict] = []
            check: dict = {}
            for attempt in range(1, MAX_ATTEMPTS + 1):
                src = tmp / f"{turn.id}.wav"
                audio_chain.synthesise(
                    turn.text,
                    voices / f"{speaker.profile.voice}.onnx",
                    src,
                    speaker.profile,
                )
                audio_chain.encode_clip(src, opus, speaker.profile)
                check = _verify(opus, turn, speaker.expected_label, endpoint)
                failure = _is_synthesis_failure(check)
                attempts.append({"attempt": attempt, "failure": failure, **check})
                if failure is None:
                    break
                print(f"    retry {turn.id}: {failure}", flush=True)
            else:
                raise RuntimeError(
                    f"{turn.id} did not render its own sentence after "
                    f"{MAX_ATTEMPTS} attempts: {attempts[-1]['failure']}"
                )

            record = {
                "id": turn.id,
                "speaker": turn.speaker,
                "clip": turn.clip_name,
                "text": turn.text,
                "voice": speaker.profile.voice,
                "bitrate_k": speaker.profile.bitrate_k,
                "level_db": speaker.profile.level_db,
                "clip_sha256": audio_chain.sha256_file(opus),
                "clip_bytes": opus.stat().st_size,
                "attempts": len(attempts),
                **check,
            }
            records.append(record)
            print(
                f"  {turn.id:<12} {check['duration_s']:>6.2f}s "
                f"wer={check['wer']:.2f} "
                f"markers={len(check['markers_heard'])}/"
                f"{len(check['markers_expected'])}",
                flush=True,
            )

    payload = {
        "endpoint": endpoint,
        "resynth_wer_threshold": RESYNTH_WER,
        "clips": records,
        "totals": {
            "clips": len(records),
            "bytes": sum(r["clip_bytes"] for r in records),
            "speech_seconds": round(sum(r["duration_s"] for r in records), 2),
            "mean_clip_wer": (
                round(sum(r["wer"] for r in records) / len(records), 4)
                if records
                else None
            ),
            "markers_expected": sum(len(r["markers_expected"]) for r in records),
            "markers_heard": sum(len(r["markers_heard"]) for r in records),
        },
    }
    paths.CLIP_VERIFICATION_PATH.write_text(
        json.dumps(payload, indent=2) + "\n", encoding="utf-8"
    )
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--voices", type=Path, required=True)
    parser.add_argument("--endpoint", default=None)
    parser.add_argument("--speaker", action="append", default=None)
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-render every clip even if it is already verified. piper has no "
        "seed, so this changes every committed clip and every hash with it.",
    )
    args = parser.parse_args(argv)

    endpoint = args.endpoint or asr_client.endpoint_from_env()
    print(f"ASR endpoint: {endpoint}")
    payload = render(
        args.voices,
        endpoint,
        only=set(args.speaker) if args.speaker else None,
        force=args.force,
    )
    totals = payload["totals"]
    print(
        f"\n{totals['clips']} clips, {totals['bytes'] / 1e6:.2f} MB, "
        f"{totals['speech_seconds']:.0f}s of speech, "
        f"mean clip WER {totals['mean_clip_wer']}, "
        f"markers {totals['markers_heard']}/{totals['markers_expected']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
