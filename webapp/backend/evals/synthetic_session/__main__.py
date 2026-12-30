"""``python -m evals.synthetic_session <command>``.

    assemble          manifest + clips -> a session directory in the bot's contract
    fingerprint       assemble and report how far this machine is from the
                      manifest's reference — the diagnostic for a red assembly
                      test, and the way to compare two CPUs
    verify            structural checks that need no network and no GPU
    asr-leg           the live transcription leg (needs the Whisper server)
    summary-leg       leg 3 in one command: audio -> ASR -> merged transcript ->
                      LLM summary -> scores (#506); --provider stub is offline
    asr-leg --record  the same, writing calibration.json — the record the band
                      constants in scorers.py cite — and appending a line per
                      assembly to evals/results/history.jsonl

The ASR leg takes the same three inputs the production caller settles before
transcription — ``--asr-provider``, ``--asr-model`` and ``--vocabulary`` — so a
run can say which configuration it measured instead of measuring the defaults
and presenting the result as the number. ``--vocabulary markers`` is the #355
comparison: the manifest's screened proper nouns handed to the model as bias,
against ``none``, which is what the calibration run measured.

The authoring commands live in their own modules, because they need piper and
its voice models and nothing else should be able to import them by accident:
``render``, ``build_manifest``, ``screen_markers``, ``seed_db``.
"""

from __future__ import annotations

import argparse
import json
import os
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


#: Where a set of legs lands in ``calibration.json``.
#:
#: ``legs`` is the *control* and stays the control: every band constant in
#: ``scorers.py`` cites it, ``scorers._calibrated_kept`` reads it, and
#: ``test_the_calibration_record_matches_the_bands_it_justifies`` asserts it
#: covers exactly the manifest's assemblies. A run with bias on therefore lands
#: in ``vocabulary_legs`` rather than overwriting the record the thresholds were
#: derived from -- otherwise recording the experiment would silently re-derive
#: the bands from the experiment, which is the one way to make a comparison
#: prove nothing.
#:
#: ``vocabulary_legs`` is keyed *by mode* rather than being one list, because
#: there is more than one interesting list to try and they are not variants of
#: each other: ``markers`` names exactly the words being scored and measures
#: the ceiling of the mechanism, while a diluted ``file:`` list measures what a
#: real wiki-derived vocabulary would buy. Storing the second over the first
#: would leave the record unable to say which question it answered.
CALIBRATION_CONTROL_SLOT = "legs"
CALIBRATION_VOCABULARY_SLOT = "vocabulary_legs"


def _is_control(vocabulary_mode: str) -> bool:
    from evals.synthetic_session import asr_leg

    return vocabulary_mode == asr_leg.VOCABULARY_NONE


def _run_provenance(leg) -> dict:
    """The configuration a leg ran under, as recorded next to its numbers."""
    return {
        "vocabulary_mode": leg.vocabulary_mode,
        "vocabulary_terms": len(leg.vocabulary),
        "vocabulary": list(leg.vocabulary),
        "asr_provider": leg.asr_provider or "(sniffed from the endpoint URL)",
        "asr_model": leg.asr_model or "(whatever the server has loaded)",
        # What the hallucination filter removed before the transcript was scored
        # (#569). Empty is the normal reading on this fixture — every utterance in
        # it is written to be speech — so a non-empty entry on a control run is
        # the filter reaching into invented dialogue and wants investigating.
        "hallucination_drops": dict(leg.hallucination_drops),
        # What the GM-stated name corrections changed before scoring (#579).
        # Empty here for the same reason: the fixture lists no misspellings, so
        # a non-empty entry is the scene having grown one or the step reaching
        # into text it should not be.
        "name_snaps": dict(leg.name_snaps),
        # Which field the vocabulary went in (#577): what this run asked for
        # ("" = the product's own QB_ASR_VOCABULARY_STYLE) and what the adapter
        # resolved from the server's /health. A fallback to initial_prompt on a
        # server without hotwords shows up as the two disagreeing.
        "vocabulary_mechanism": leg.vocabulary_mechanism or "(product default)",
        "vocabulary_style_resolved": leg.vocabulary_style_resolved or "(not probed)",
    }


def _record_calibration(
    records: list[dict],
    *,
    endpoint: str,
    health: dict,
    manifest: dict,
    vocabulary_mode: str,
) -> None:
    """Write this run's legs into their slot, preserving the other one.

    Read-modify-write rather than a fresh document, because the control and the
    with-vocabulary runs are two different invocations minutes apart and the
    file has to end up holding both. Each slot carries its own ``recorded_at``
    so a stale half is visible as a date rather than inferred.
    """
    from datetime import datetime, timezone

    payload: dict = {}
    if paths.CALIBRATION_PATH.exists():
        payload = json.loads(paths.CALIBRATION_PATH.read_text(encoding="utf-8"))
    payload["endpoint"] = endpoint
    payload["health"] = health
    payload["scene_id"] = manifest["scene_id"]
    payload["scene_version"] = manifest["scene_version"]
    now = datetime.now(timezone.utc).isoformat()
    stamps = dict(payload.get("recorded_at") or {})
    if _is_control(vocabulary_mode):
        payload[CALIBRATION_CONTROL_SLOT] = records
        stamps[CALIBRATION_CONTROL_SLOT] = now
    else:
        by_mode = dict(payload.get(CALIBRATION_VOCABULARY_SLOT) or {})
        by_mode[vocabulary_mode] = records
        payload[CALIBRATION_VOCABULARY_SLOT] = by_mode
        stamps[f"{CALIBRATION_VOCABULARY_SLOT}.{vocabulary_mode}"] = now
    payload["recorded_at"] = stamps
    paths.CALIBRATION_PATH.write_text(
        json.dumps(payload, indent=2) + "\n", encoding="utf-8"
    )


def asr_history_records(
    records: list[dict], *, git_sha: str, timestamp: str
) -> list[dict]:
    """One ``history.jsonl`` line per assembly, from the scored records.

    Pure, so the shape can be asserted without a server, a database or the
    eval runner's imports.

    The same file as the summary leg's history on purpose. The question these
    runs exist to answer -- "did turning vocabulary bias on help?" -- is the
    question that file was built for, and a second history file is a second
    place to forget to look. ``leg`` distinguishes the rows, and the ASR leg's
    metric names do not collide with the summariser's.
    """
    lines = []
    for record in records:
        run = record.get("run") or {}
        lines.append(
            {
                "timestamp": timestamp,
                "git_sha": git_sha,
                "leg": "asr",
                "fixture_id": f"synthetic-session-asr-{record['assembly']}",
                "provider": run.get("asr_provider"),
                "model": run.get("asr_model"),
                "vocabulary_mode": run.get("vocabulary_mode"),
                "vocabulary_terms": run.get("vocabulary_terms"),
                "vocabulary_mechanism": run.get("vocabulary_mechanism"),
                "vocabulary_style_resolved": run.get("vocabulary_style_resolved"),
                "marker_detection": record["markers"]["session_detection_rate"],
                "markers_detected": record["markers"]["detected"],
                "markers_total": record["markers"]["total"],
                "foreign_markers": len(record["markers"]["foreign"]),
                "markers_out_of_position": record["markers"]["out_of_position"],
                "session_wer": record["wer"]["session"],
                "worst_speaker_wer": max(record["wer"]["by_owner"].values()),
                "onset_drift_median": record["onset_drift"]["median"],
                "onset_drift_p95": record["onset_drift"]["p95_abs"],
                "segments": record["segments"],
                "wall_seconds": record["elapsed_s"],
            }
        )
    return lines


def _append_history(records: list[dict]) -> int:
    from datetime import datetime, timezone

    from evals.runner import append_history

    lines = asr_history_records(
        records,
        git_sha=_git_sha(),
        timestamp=datetime.now(timezone.utc).isoformat(),
    )
    append_history(lines)
    return len(lines)


def _git_sha() -> str:
    """The commit these numbers describe.

    Same contract as ``evals/__main__.py``: ``QB_EVAL_GIT_SHA`` wins, because
    the usual way to run this is a container with the repo bind-mounted and no
    ``git`` binary, and a measurement you cannot attach to a commit cannot
    answer "did that change help?".
    """
    import subprocess

    override = os.environ.get("QB_EVAL_GIT_SHA", "").strip()
    if override:
        return override
    try:
        return subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        ).stdout.strip()
    except Exception:
        return "unknown"


def _calibration_key(vocabulary_mode: str, mechanism: str | None) -> str:
    """The ``vocabulary_legs`` key: the mode, plus the mechanism when one was pinned.

    A pinned run is a different experiment from the same list under the
    product's default, so it gets its own key rather than overwriting it.
    """
    if _is_control(vocabulary_mode) or not mechanism:
        return vocabulary_mode
    return f"{vocabulary_mode}+{mechanism}"


def _score_leg(leg, manifest: dict, name: str):
    """Score one finished ASR leg and build its JSON record.

    Shared by ``asr-leg`` and ``summary-leg`` so the transcript leg 3 summarises
    is scored by exactly the code that scores leg 1.
    """
    from evals.synthetic_session import scorers

    score = scorers.score_asr_leg(manifest, leg.segments, name)
    record = score.as_dict()
    record["kept_seconds_by_owner"] = {
        k: round(v, 2) for k, v in sorted(leg.kept_seconds.items())
    }
    record["silent_dropped"] = leg.silent_dropped
    record["elapsed_s"] = round(leg.elapsed_s, 1)
    # Additive, and stored next to the numbers rather than only in the
    # filename: marker detection is not a property of the fixture alone, it
    # is a property of the fixture *and* the configuration that transcribed
    # it. "72.2%" with no note of the vocabulary mode is exactly the sort of
    # figure that gets quoted for a year against the wrong hypothesis.
    record["run"] = _run_provenance(leg)
    return score, record


def _cmd_summary_leg(args: argparse.Namespace) -> int:
    """Leg 3: audio -> ASR -> merged transcript -> summary -> scores (#506)."""
    from datetime import datetime, timezone

    from evals.providers import LiveProvider, ProviderError, StubProvider
    from evals.runner import DEFAULT_CONTEXT_TOKENS, append_history
    from evals.synthetic_session import asr_client, asr_leg, summary_leg

    manifest = assemble.load_manifest()
    fixture = summary_leg.load_leg2_fixture(args.fixture)
    name = args.assembly
    out = args.out or asr_leg.default_out_dir()
    out.mkdir(parents=True, exist_ok=True)

    provider = None
    if args.provider == "live":
        try:
            provider = LiveProvider.from_env()
        except ProviderError as exc:
            print(str(exc))
            return 2
    context_tokens = (
        args.context_tokens
        or (provider.target.context_tokens if provider else None)
        or DEFAULT_CONTEXT_TOKENS
    )
    if provider is not None:
        provider = provider.with_window(context_tokens)

    asr_record = None
    provenance = None
    if args.transcript:
        transcript = args.transcript.read_text(encoding="utf-8")
        source = f"file:{args.transcript.name}"
        stem = args.transcript.name.split(".")[0] or name
    else:
        if not asr_client.is_reachable(args.endpoint, args.asr_provider or ""):
            print(
                f"the Whisper server at "
                f"{args.endpoint or asr_client.endpoint_from_env()} is not reachable"
            )
            return 2
        try:
            vocabulary_mode, vocabulary = asr_leg.resolve_vocabulary(
                args.vocabulary, manifest
            )
        except (ValueError, OSError) as exc:
            print(f"  {exc}")
            return 2
        leg = asr_leg.run(
            name,
            out,
            manifest=manifest,
            endpoint=args.endpoint,
            asr_provider=args.asr_provider,
            asr_model=args.asr_model,
            vocabulary=vocabulary,
            vocabulary_mode=vocabulary_mode,
            mechanism=args.vocabulary_mechanism,
        )
        _, asr_record = _score_leg(leg, manifest, name)
        provenance = asr_record["run"]
        transcript = leg.transcript
        source = "asr"
        stem = asr_leg.artifact_stem(
            name, leg.vocabulary_mode, leg.vocabulary_mechanism or None
        )

    def stub_or_live(fx):
        return provider if provider is not None else StubProvider(fx.stub_beats)

    asr_fx = summary_leg.asr_fixture(fixture, transcript)
    asr_result = summary_leg.run_summary(asr_fx, stub_or_live(asr_fx), context_tokens)
    golden_result = None
    if args.baseline:
        golden_result = summary_leg.run_summary(
            fixture, stub_or_live(fixture), context_tokens
        )

    record = summary_leg.build_record(
        asr_result=asr_result,
        asr_record=asr_record,
        golden_result=golden_result,
        provenance=provenance,
        transcript_source=source,
    )
    target = out / f"{stem}.summary-leg.json"
    target.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(record, indent=2))
    print()
    print(summary_leg.render_table(record))
    print(f"wrote {target}")

    if args.record and record["summary_leg"]:
        line = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "git_sha": _git_sha(),
            "leg": summary_leg.LEG_NAME,
            **record["summary_leg"],
            "transcript_source": source,
            "vocabulary_mode": (provenance or {}).get("vocabulary_mode"),
            "vocabulary_mechanism": (provenance or {}).get("vocabulary_mechanism"),
            "asr_session_wer": (asr_record or {}).get("wer", {}).get("session"),
            "marker_detection": (asr_record or {})
            .get("markers", {})
            .get("session_detection_rate"),
        }
        append_history([line])
        print(f"appended 1 line to {paths.RESULTS_DIR / 'history.jsonl'}")
    return 1 if record["skipped_reason"] else 0


def _cmd_asr_leg(args: argparse.Namespace) -> int:
    from evals.synthetic_session import asr_client, asr_leg, scorers

    if not asr_client.is_reachable(args.endpoint, args.asr_provider or ""):
        print(
            f"the Whisper server at "
            f"{args.endpoint or asr_client.endpoint_from_env()} is not reachable"
        )
        return 2

    manifest = assemble.load_manifest()
    try:
        vocabulary_mode, vocabulary = asr_leg.resolve_vocabulary(
            args.vocabulary, manifest
        )
    except (ValueError, OSError) as exc:
        print(f"  {exc}")
        return 2

    out = args.out or asr_leg.default_out_dir()
    out.mkdir(parents=True, exist_ok=True)
    records = []
    failures: list[str] = []
    print(
        f"vocabulary: {vocabulary_mode} ({len(vocabulary)} term(s))"
        + (f" -- {', '.join(vocabulary[:6])}..." if vocabulary else "")
    )
    for name in args.assembly:
        leg = asr_leg.run(
            name,
            out,
            manifest=manifest,
            endpoint=args.endpoint,
            asr_provider=args.asr_provider,
            asr_model=args.asr_model,
            vocabulary=vocabulary,
            vocabulary_mode=vocabulary_mode,
            mechanism=args.vocabulary_mechanism,
        )
        score, record = _score_leg(leg, manifest, name)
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
        _record_calibration(
            records,
            endpoint=args.endpoint or asr_client.endpoint_from_env(),
            health=asr_client.health(args.endpoint),
            manifest=manifest,
            vocabulary_mode=_calibration_key(
                vocabulary_mode, args.vocabulary_mechanism
            ),
        )
        print(f"recorded {paths.CALIBRATION_PATH}")
        history = paths.RESULTS_DIR / "history.jsonl"
        print(f"appended {_append_history(records)} line(s) to {history}")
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


def asr_leg_mechanisms() -> list[str]:
    from evals.synthetic_session import asr_leg

    return list(asr_leg.MECHANISMS)


def _summary_assemblies() -> list[str]:
    from evals.synthetic_session import summary_leg

    return list(summary_leg.SUPPORTED_ASSEMBLIES)


def build_parser() -> argparse.ArgumentParser:
    """Built separately from ``main`` so the defaults can be asserted.

    The ASR leg's defaults are load-bearing -- ``--vocabulary none`` is what
    makes an un-flagged run the control the band constants cite -- and a
    default that can only be checked by running the leg against a GPU is a
    default nobody checks.
    """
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
    # Blank means "sniff from the endpoint URL", which is what the leg did
    # before it could say. Defaulting from the environment keeps the docker run
    # in README.md a matter of -e flags rather than a rewritten command line.
    p.add_argument(
        "--asr-provider",
        default=os.environ.get("QB_SYNTH_ASR_PROVIDER", ""),
        help=(
            "the provider adapter to resolve (blank: sniff from the endpoint "
            "URL, as the pipeline does with nothing configured)"
        ),
    )
    p.add_argument(
        "--asr-model",
        default=os.environ.get("QB_SYNTH_ASR_MODEL", ""),
        help="the model name to send (blank: whatever the server has loaded)",
    )
    p.add_argument(
        "--vocabulary",
        default="none",
        metavar="{none,markers,file:<path>}",
        help=(
            "vocabulary bias (#355). 'none' is the pipeline with nothing "
            "configured; 'markers' is the union of the manifest's per-speaker "
            "marker lists, which is the best case a wiki-derived list could "
            "ever be; 'file:<path>' reads one term per line"
        ),
    )
    p.add_argument(
        "--vocabulary-mechanism",
        default=None,
        choices=asr_leg_mechanisms(),
        help=(
            "which request field carries the vocabulary (#577). Default: leave "
            "the product's QB_ASR_VOCABULARY_STYLE alone. 'both' is harness-only: "
            "the adapter sends exactly one field, so the harness adds the other"
        ),
    )
    p.add_argument("--out", type=Path, default=None)
    p.add_argument("--record", action="store_true")
    p.set_defaults(func=_cmd_asr_leg)

    p = sub.add_parser(
        "summary-leg",
        help="leg 3: audio -> ASR -> transcript -> LLM summary -> scores",
    )
    p.add_argument("--assembly", default="full", choices=_summary_assemblies())
    p.add_argument("--endpoint", default=None, help="the Whisper server")
    p.add_argument(
        "--asr-provider", default=os.environ.get("QB_SYNTH_ASR_PROVIDER", "")
    )
    p.add_argument("--asr-model", default=os.environ.get("QB_SYNTH_ASR_MODEL", ""))
    p.add_argument("--vocabulary", default="none", metavar="{none,markers,file:<path>}")
    p.add_argument("--vocabulary-mechanism", default=None, choices=asr_leg_mechanisms())
    p.add_argument(
        "--provider",
        choices=["stub", "live"],
        default="stub",
        help=(
            "the summariser, as in `python -m evals`: 'stub' is offline and "
            "returns the fixture's canned beats; 'live' calls the LLM named by "
            "QB_EVAL_ENDPOINT / QB_EVAL_MODEL / QB_EVAL_PROVIDER"
        ),
    )
    p.add_argument("--context-tokens", type=int, default=None)
    p.add_argument(
        "--transcript",
        type=Path,
        default=None,
        help=(
            "summarise this transcript file instead of running the ASR "
            "(e.g. a saved <assembly>.asr.transcript.txt); needs no Whisper server"
        ),
    )
    p.add_argument(
        "--baseline",
        action="store_true",
        help="also run leg 2 (the golden transcript) and report leg 3 minus leg 2",
    )
    p.add_argument("--fixture", type=Path, default=None, help="leg-2 fixture JSON")
    p.add_argument("--out", type=Path, default=None)
    p.add_argument("--record", action="store_true")
    p.set_defaults(func=_cmd_summary_leg)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if getattr(args, "assembly", None) is None and args.command in (
        "asr-leg",
        "fingerprint",
    ):
        args.assembly = sorted(scene.ASSEMBLIES)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
