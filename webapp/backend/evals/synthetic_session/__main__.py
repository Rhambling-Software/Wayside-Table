"""``python -m evals.synthetic_session <command>``.

    assemble          manifest + clips -> a session directory in the bot's contract
    fingerprint       assemble and report how far this machine is from the
                      manifest's reference — the diagnostic for a red assembly
                      test, and the way to compare two CPUs
    verify            structural checks that need no network and no GPU
    asr-leg           the live transcription leg (needs the Whisper server)
    asr-leg --record  the same, writing calibration.json — the record the band
                      constants in scorers.py cite

The authoring commands live in their own modules, because they need piper and
its voice models and nothing else should be able to import them by accident:
``render``, ``build_manifest``, ``screen_markers``, ``seed_db``.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from evals.synthetic_session import assemble, paths, scene


def _cmd_assemble(args: argparse.Namespace) -> int:
    manifest = assemble.load_manifest()
    result = assemble.assemble(
        args.assembly, args.out, manifest=manifest, verify_clip_hashes=True
    )
    problems = assemble.check_against_manifest(result, manifest)
    for track in result.tracks:
        print(
            f"  {track.discord_user_id}  {track.utterances:>3} utterances  "
            f"{track.speech_seconds:>7.1f}s speech  peak {track.peak_amplitude:>5}  "
            f"sha {track.track_sha256[:12]}"
        )
    print(f"{result.session_dir}")
    # Printed, never asserted, and labelled so nobody re-learns why: the exact
    # hash is reproducible on one machine and not across CPUs.
    print(
        "  (`sha` is this machine's exact PCM hash — informational. The asserted "
        "contract is the per-window fingerprint; see `fingerprint`.)"
    )
    for problem in problems:
        print(f"  MISMATCH {problem}")
    return 1 if problems else 0


def _cmd_fingerprint(args: argparse.Namespace) -> int:
    """What this machine measures, next to what the manifest recorded.

    Exists because "the assembly test is red" is not an actionable statement.
    The number that matters is *how far* this machine is from the reference: a
    few LSB is another CPU's rounding, and anything else is a real change in the
    audio. Printing the deviation on a passing run too is deliberate -- it is
    the only way anyone notices the headroom being eaten.
    """
    import tempfile

    from evals.synthetic_session import audio_chain

    manifest = assemble.load_manifest()
    report: dict[str, dict] = {}
    failures = 0
    for name in args.assembly:
        with tempfile.TemporaryDirectory(prefix=f"qb-fingerprint-{name}-") as td:
            out = args.out_audio / name if args.out_audio else Path(td) / "session"
            result = assemble.assemble(name, out, manifest=manifest)
            reference = manifest["assemblies"][name].get("track_fingerprint") or {}
            recorded_hashes = manifest["assemblies"][name].get("track_sha256") or {}
            print(f"{name}:")
            entry: dict[str, dict] = {}
            for track in result.tracks:
                owner = track.discord_user_id
                want = reference.get(owner)
                row: dict = {
                    "fingerprint": track.fingerprint,
                    "track_sha256": track.track_sha256,
                    "track_sha256_matches_manifest": (
                        recorded_hashes.get(owner) == track.track_sha256
                    ),
                }
                if want is None:
                    print(f"  {owner}  no reference in the manifest")
                else:
                    stats = audio_chain.fingerprint_deviation(want, track.fingerprint)
                    problems = audio_chain.fingerprint_differences(
                        want, track.fingerprint
                    )
                    failures += len(problems)
                    row["deviation"] = {
                        k: v for k, v in stats.items() if k != "silence_broken"
                    }
                    row["deviation"]["silence_broken"] = len(stats["silence_broken"])
                    row["problems"] = problems
                    print(
                        f"  {owner}  peak {stats['peak_measured']:>5} vs "
                        f"{stats['peak_expected']:>5}  max window "
                        f"{stats['max_rel']:.4%} / {stats['max_abs']} LSB  "
                        f"silence broken {len(stats['silence_broken'])}  "
                        f"sha {'==' if row['track_sha256_matches_manifest'] else '!='}"
                    )
                    for problem in problems:
                        print(f"    FAIL {problem}")
                entry[owner] = row
            report[name] = entry
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {args.out}")
    return 1 if failures else 0


def _cmd_verify(args: argparse.Namespace) -> int:
    from evals.synthetic_session import audio_chain, golden, script

    manifest = assemble.load_manifest()
    failures: list[str] = []

    failures.extend(script.check_script(script.resolve_script()))

    for utterance in manifest["utterances"]:
        clip = paths.CLIPS_DIR / utterance["clip"]
        if not clip.exists():
            failures.append(f"{utterance['clip']}: missing")
            continue
        got = audio_chain.sha256_file(clip)
        if got != utterance["clip_sha256"]:
            failures.append(f"{utterance['clip']}: sha256 {got[:12]} != manifest")

    # No audio is decoded here, on purpose -- this is the cheap check that the
    # manifest still *carries* a reference to assert against. A manifest
    # regenerated by a build that predates the fingerprint would otherwise fail
    # only in the slow assembly test, and only as "no track_fingerprint".
    expected_owners = {
        s["discord_user_id"] for s in manifest["speakers"] if s["has_track"]
    }
    want_windows = (
        manifest["duration_seconds"] * 1000 // audio_chain.FINGERPRINT_WINDOW_MS
    )
    for name, entry in manifest["assemblies"].items():
        prints = entry.get("track_fingerprint") or {}
        if set(prints) != expected_owners:
            failures.append(
                f"{name}: track_fingerprint covers {sorted(prints)}, not the "
                f"{len(expected_owners)} captured speakers"
            )
        for owner, fingerprint in sorted(prints.items()):
            if fingerprint.get("window_ms") != audio_chain.FINGERPRINT_WINDOW_MS:
                failures.append(
                    f"{name}/{owner}: fingerprint window is "
                    f"{fingerprint.get('window_ms')} ms, the code measures "
                    f"{audio_chain.FINGERPRINT_WINDOW_MS} ms"
                )
                continue
            windows = len(audio_chain.unpack_fingerprint_rms(fingerprint))
            if windows != want_windows:
                failures.append(
                    f"{name}/{owner}: {windows} fingerprint windows for a "
                    f"{manifest['duration_seconds']}s session, expected "
                    f"{want_windows}"
                )
            samples = manifest["duration_seconds"] * audio_chain.WHISPER_SAMPLE_RATE
            if fingerprint.get("samples") != samples:
                failures.append(
                    f"{name}/{owner}: fingerprint claims "
                    f"{fingerprint.get('samples')} samples, not {samples}"
                )

    for name in manifest["assemblies"]:
        try:
            want = golden.read_golden(name)
        except FileNotFoundError:
            failures.append(f"golden transcript for {name!r} is missing")
            continue
        if golden.derive(manifest, name) + "\n" != want:
            failures.append(
                f"golden transcript for {name!r} does not match what the "
                "production renderer produces from the manifest"
            )

    for failure in failures:
        print(f"  FAIL {failure}")
    if not failures:
        stats = manifest["statistics"]
        print(
            f"ok: {len(manifest['utterances'])} utterances, "
            f"{len(manifest['speakers'])} speakers, "
            f"{stats['total_speech_seconds']:.0f}s of speech, "
            f"{sorted(manifest['assemblies'])} assemblies, "
            f"{want_windows} fingerprint windows per track"
        )
    _ = args
    return 1 if failures else 0


def _cmd_asr_leg(args: argparse.Namespace) -> int:
    from evals.synthetic_session import asr_client, asr_leg, scorers

    if not asr_client.is_reachable(args.endpoint):
        print(
            f"the Whisper server at "
            f"{args.endpoint or asr_client.endpoint_from_env()} is not reachable"
        )
        return 2

    manifest = assemble.load_manifest()
    out = args.out or asr_leg.default_out_dir()
    out.mkdir(parents=True, exist_ok=True)
    records = []
    failures: list[str] = []
    for name in args.assembly:
        leg = asr_leg.run(name, out, manifest=manifest, endpoint=args.endpoint)
        score = scorers.score_asr_leg(manifest, leg.segments, name)
        record = score.as_dict()
        record["kept_seconds_by_owner"] = {
            k: round(v, 2) for k, v in sorted(leg.kept_seconds.items())
        }
        record["silent_dropped"] = leg.silent_dropped
        record["elapsed_s"] = round(leg.elapsed_s, 1)
        records.append(record)
        print(json.dumps(record, indent=2))
        # Checked here as well as in the tests, because this is the command
        # somebody actually runs against a server they have just changed. A
        # scorer whose thresholds are only ever consulted by CI is a scorer
        # nobody reads at the moment it would have told them something.
        failures.extend(
            f"[{name}] {problem}" for problem in scorers.check(score, leg.kept_seconds)
        )
    # Recorded before reporting failures on purpose: a run that broke a band is
    # exactly the run whose numbers you want written down.
    if args.record:
        paths.CALIBRATION_PATH.write_text(
            json.dumps(
                {
                    "endpoint": args.endpoint or asr_client.endpoint_from_env(),
                    "health": asr_client.health(args.endpoint),
                    "scene_id": manifest["scene_id"],
                    "scene_version": manifest["scene_version"],
                    "legs": records,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        print(f"recorded {paths.CALIBRATION_PATH}")
    for failure in failures:
        print(f"  {failure}")
    if failures:
        print(
            f"\n{len(failures)} assertion(s) failed. `EXACT` means attribution "
            "or timing is wrong; `BAND` means the measurement moved past a "
            "threshold set from a previous measured run — widen one only with a "
            "new measurement in hand and the reason written down."
        )
    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="evals.synthetic_session")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("assemble")
    p.add_argument("assembly", choices=sorted(scene.ASSEMBLIES))
    p.add_argument("--out", type=Path, required=True)
    p.set_defaults(func=_cmd_assemble)

    p = sub.add_parser("fingerprint")
    p.add_argument(
        "--assembly", action="append", default=None, choices=sorted(scene.ASSEMBLIES)
    )
    p.add_argument("--out", type=Path, default=None, help="write the report as JSON")
    p.add_argument(
        "--out-audio",
        type=Path,
        default=None,
        help="keep the assembled WAVs here instead of a temporary directory",
    )
    p.set_defaults(func=_cmd_fingerprint)

    p = sub.add_parser("verify")
    p.set_defaults(func=_cmd_verify)

    p = sub.add_parser("asr-leg")
    p.add_argument(
        "--assembly", action="append", default=None, choices=sorted(scene.ASSEMBLIES)
    )
    p.add_argument("--endpoint", default=None)
    p.add_argument("--out", type=Path, default=None)
    p.add_argument("--record", action="store_true")
    p.set_defaults(func=_cmd_asr_leg)

    args = parser.parse_args(argv)
    if getattr(args, "assembly", None) is None and args.command in (
        "asr-leg",
        "fingerprint",
    ):
        args.assembly = sorted(scene.ASSEMBLIES)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
