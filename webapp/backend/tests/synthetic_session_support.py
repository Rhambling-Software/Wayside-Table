"""Shared plumbing for the synthetic-session tests (#433).

Not a test module. It exists so the three test files that need an assembled
session directory build it **once** -- assembling one variant writes six
30-minute 16 kHz tracks, which is not something to do per test -- and so the
"this needs ffmpeg" decision is made in one place with one reason.

## The skip is allowed to be a skip, but not allowed to be silent

Everything that decodes Opus or resamples needs ffmpeg. In the ordinary backend
image it is there; on a bare runner it may not be. A plain ``skipif`` is the
right behaviour locally and the *wrong* behaviour in the job that exists
specifically to run these -- a job whose whole content silently skipped would
report green while proving nothing, which is the failure mode this whole harness
was built to stop.

So ``QB_SYNTHETIC_REQUIRE_AUDIO=1`` turns the skip into a failure. The dedicated
CI job sets it. See ``.forgejo/workflows/ci.yml`` -> ``synthetic-session``.
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from evals.synthetic_session import assemble, paths

REQUIRE_ENV = "QB_SYNTHETIC_REQUIRE_AUDIO"


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None


def requires_ffmpeg(func):
    """Skip unless ffmpeg is present -- or fail, if the job says it must be."""
    if ffmpeg_available():
        return func
    if os.environ.get(REQUIRE_ENV) == "1":
        return pytest.mark.xfail(
            reason=(
                f"{REQUIRE_ENV}=1 but ffmpeg is not on PATH. This job exists to "
                "run the synthetic-session audio tests; skipping them here would "
                "be a green run that proved nothing."
            ),
            strict=True,
            run=False,
        )(func)
    return pytest.mark.skip(
        reason=(
            "ffmpeg is not installed. The synthetic-session audio tests decode "
            "Opus and run the bot's resample command; set "
            f"{REQUIRE_ENV}=1 to make this a failure instead."
        )
    )(func)


def load_manifest() -> dict:
    return json.loads(paths.MANIFEST_PATH.read_text(encoding="utf-8"))


def build_session(manifest: dict, assembly: str, out: Path):
    """Assemble one variant, verifying every clip against the manifest."""
    return assemble.assemble(assembly, out, manifest=manifest, verify_clip_hashes=True)


def mutate_copy(src: Path, dst: Path) -> Path:
    return assemble.copy_session_dir(src, dst)


def wav_frames(path: Path) -> int:
    import wave

    with wave.open(str(path), "rb") as wf:
        return wf.getnframes()


def truncate_wav(path: Path, fraction: float) -> tuple[int, int]:
    """Rewrite *path* keeping only the first *fraction* of its frames.

    Returns ``(before, after)`` frame counts so the caller can assert the
    mutation took. That assertion is not ceremony: the recurring failure in this
    repository is a negative fixture that collapsed before it reached the code
    under test, and a truncation that silently did nothing would leave the guard
    untested and the test green.
    """
    import wave

    with wave.open(str(path), "rb") as wf:
        params = wf.getparams()
        before = wf.getnframes()
        keep = int(before * fraction)
        frames = wf.readframes(keep)
    tmp = path.with_suffix(".tmp.wav")
    with wave.open(str(tmp), "wb") as out:
        out.setparams(params._replace(nframes=keep))
        out.writeframes(frames)
    tmp.replace(path)
    return before, keep


def zero_tail(path: Path, fraction: float) -> tuple[int, int]:
    """Replace the last *fraction* of *path* with digital silence, same length.

    Length is preserved deliberately: this is the input shape #431 is about --
    a recording whose tracks are the right length and whose speech simply stops
    early, which the coverage guard used to destroy.
    """
    import wave

    with wave.open(str(path), "rb") as wf:
        params = wf.getparams()
        total = wf.getnframes()
        keep = int(total * (1 - fraction))
        head = wf.readframes(keep)
    width = params.sampwidth * params.nchannels
    tmp = path.with_suffix(".tmp.wav")
    with wave.open(str(tmp), "wb") as out:
        out.setparams(params)
        out.writeframes(head)
        out.writeframes(b"\x00" * ((total - keep) * width))
    tmp.replace(path)
    return total, keep


def zero_after(path: Path, seconds: float) -> tuple[float, float]:
    """Silence everything on *path* after *seconds*, keeping its length.

    Used to push a speaker *below* the 30 s VAD kept threshold on purpose. The
    quiet player is scripted above it -- she has to be, or the fixture could not
    prove she survives -- so the warn branch is only reachable by making her
    quieter still, and the caller asserts the measured kept seconds before and
    after rather than assuming the mutation had the intended effect.
    """
    import wave

    with wave.open(str(path), "rb") as wf:
        params = wf.getparams()
        rate = params.framerate
        total = params.nframes
        keep = min(total, int(seconds * rate))
        head = wf.readframes(keep)
    width = params.sampwidth * params.nchannels
    tmp = path.with_suffix(".tmp.wav")
    with wave.open(str(tmp), "wb") as out:
        out.setparams(params)
        out.writeframes(head)
        out.writeframes(b"\x00" * ((total - keep) * width))
    tmp.replace(path)
    return total / rate, keep / rate


def remember_silencedetect(monkeypatch, memo: dict) -> None:
    """Answer a repeated ``silencedetect`` of the *same file* from *memo* (#684).

    The guards transcribe one assembled session half a dozen times, and every
    one of those runs ffmpeg's ``silencedetect`` across the same five 30-minute
    tracks to get the same answer — about half a second each, and once the cuts
    were batched, the largest thing left in those tests.

    "The same file" is the whole of the safety argument, so the key is strict:
    the resolved path, the inode, the size, the modification time in
    nanoseconds, and both thresholds. Every mutation in this file rewrites its
    victim through a temporary file and a rename, which is a new inode and a
    new mtime even when the length is deliberately preserved, and a copy is a
    different path. A mutated track therefore can never be answered with what
    its original said — which matters here more than anywhere, because a guard
    test that was shown stale silences would be exactly the fixture that
    "collapsed before it reached the code under test".

    The real function still runs for every distinct file, so nothing about
    ``_run_silencedetect`` goes untested; it is only not run again on bytes it
    has already read. Test-only: production has no such cache and reads each
    track once.
    """
    from app.services import audio_service

    real = audio_service._run_silencedetect

    def remembered(wav_path: Path, noise_floor_db: int, min_silence_ms: int) -> str:
        stat = os.stat(wav_path)
        key = (
            os.path.realpath(wav_path),
            stat.st_ino,
            stat.st_size,
            stat.st_mtime_ns,
            noise_floor_db,
            min_silence_ms,
        )
        if key not in memo:
            memo[key] = real(wav_path, noise_floor_db, min_silence_ms)
        return memo[key]

    monkeypatch.setattr(audio_service, "_run_silencedetect", remembered)


def read_speakers(session_dir: Path) -> dict[str, str]:
    return json.loads((session_dir / "speakers.json").read_text(encoding="utf-8"))


def write_speakers(session_dir: Path, speakers: dict[str, str]) -> None:
    (session_dir / "speakers.json").write_text(
        json.dumps(speakers, ensure_ascii=False), encoding="utf-8"
    )


def owner_of(manifest: dict, key: str) -> str:
    return next(s["discord_user_id"] for s in manifest["speakers"] if s["key"] == key)


def tracks_for(session_dir: Path, manifest: dict):
    """``recorded_tracks.Track`` objects for an assembled directory."""
    from app.services import recorded_tracks

    labels = {s["discord_user_id"]: s["expected_label"] for s in manifest["speakers"]}
    return [
        recorded_tracks.Track(
            path=wav, label=labels.get(wav.stem, wav.stem), owner_id=wav.stem
        )
        for wav in sorted(session_dir.glob("*.wav"))
    ]
