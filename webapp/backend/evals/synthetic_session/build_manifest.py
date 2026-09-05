"""Rendered clips + the authored scene -> ``manifest.json``, the ground truth.

The manifest is the authority for everything scoreable: who said what, when,
in which register, carrying which marker. Every scorer derives from it, and the
golden transcript is derived *through production code* from it rather than
written by hand -- see ``golden.py``.

## What is sampled and what is authored

The **content** is authored (``scene.py``). The **timing** is sampled here, with
a fixed seed, from six statistics that live next to the scene. Nothing per-line
from a real session is read at build time or committed, which is what keeps the
repository unambiguously clean of anything session-derived. The cost is real but
modest: statistics average away the burstiness and turn-taking micro-structure a
copied skeleton would have preserved.

Clip durations are *measured*, not sampled -- they are whatever piper produced,
and the timeline is laid out around them.

## Invariants the layout enforces rather than assumes

* No two utterances on one track ever overlap. Capture cannot produce that (each
  speaker has one stream), so an assembler that had to mix would be simulating
  something impossible. Enforced by pushing, and reported if it moves a turn.
* Every track spans the whole session from a single t0. That is the #320
  property everything downstream rests on.
* The late joiner's first audio is at ``LATE_JOIN_SECONDS`` and there is
  literally nothing on his track before it, so "zero segments before the late
  joiner's entry" is a real assertion rather than a tautology.

Run it in the backend image (it needs ffmpeg and, for the golden transcripts,
the app)::

    python -m evals.synthetic_session.build_manifest
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import tempfile
from pathlib import Path

from evals.synthetic_session import audio_chain, paths, roster, scene, script

SEED = 4330
"""The fixed seed. Changing it re-lays the whole timeline, which changes every
track measurement and the golden transcripts with them -- so it is a deliberate
re-authoring, not a tuning knob."""

SCENE_ID = "halloway_reach"
SCENE_VERSION = 1

#: Minimum silence between two utterances on the *same* track, so a placement
#: rounding can never produce an overlap the assembler would have to mix.
MIN_SAME_TRACK_GAP = 0.10

#: A gap with nothing on any track at least this long is a scripted silence:
#: somewhere the pipeline must produce no segments at all, and a hallucination
#: alarm if it does.
SCRIPTED_SILENCE_MIN = 8.0


def _sample_gap(rng: random.Random, gap_class: str) -> float:
    low, high, _weight = scene.GAP_CLASSES[gap_class]
    return rng.uniform(low, high)


def _union(intervals: list[tuple[float, float]]) -> list[tuple[float, float]]:
    out: list[list[float]] = []
    for a, b in sorted(intervals):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def _subtract(
    base: list[tuple[float, float]], cut: list[tuple[float, float]]
) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for a, b in base:
        pieces = [(a, b)]
        for ca, cb in cut:
            nxt: list[tuple[float, float]] = []
            for pa, pb in pieces:
                if cb <= pa or ca >= pb:
                    nxt.append((pa, pb))
                    continue
                if ca > pa:
                    nxt.append((pa, ca))
                if cb < pb:
                    nxt.append((cb, pb))
            pieces = nxt
        out.extend(p for p in pieces if p[1] - p[0] > 1e-6)
    return out


def lay_out(
    turns: list[script.ScriptTurn], durations: dict[str, float]
) -> tuple[list[dict], list[str]]:
    """Place every turn on the session clock. Returns ``(utterances, notes)``."""
    rng = random.Random(SEED)
    notes: list[str] = []
    front = 0.0
    prev_start = 0.0
    prev_end = 0.0
    prev_speaker = ""
    track_end: dict[str, float] = {}
    out: list[dict] = []

    by_section: dict[str, list[script.ScriptTurn]] = {}
    for turn in turns:
        by_section.setdefault(turn.section_id, []).append(turn)

    for section in scene.SECTIONS:
        section_turns = by_section[section.id]
        first = section_turns[0]
        if section.anchor_s is not None:
            start = max(section.anchor_s, front + 0.5)
            if start > section.anchor_s + 0.5:
                notes.append(
                    f"section {section.id!r} wanted {section.anchor_s:.0f}s but "
                    f"the previous section ran to {front:.1f}s; placed at "
                    f"{start:.1f}s"
                )
        else:
            start = front + _sample_gap(rng, first.gap)

        for i, turn in enumerate(section_turns):
            duration = durations[turn.id]
            if i == 0:
                s = start
            elif turn.overlap:
                back = rng.uniform(*scene.OVERLAP_SECONDS)
                s = max(prev_start + 0.30, prev_end - back)
            else:
                s = front + _sample_gap(rng, turn.gap)

            floor = track_end.get(turn.speaker)
            if floor is not None and s < floor + MIN_SAME_TRACK_GAP:
                s = floor + MIN_SAME_TRACK_GAP
                notes.append(
                    f"{turn.id}: pushed to {s:.2f}s to keep "
                    f"{turn.speaker}'s own track from overlapping itself"
                )
            e = s + duration
            speaker = roster.BY_KEY[turn.speaker]
            pad = audio_chain.TONE_PAD_MS / 1000.0
            out.append(
                {
                    "id": turn.id,
                    "speaker": turn.speaker,
                    "discord_user_id": speaker.discord_user_id,
                    "expected_label": speaker.expected_label,
                    "section": turn.section_id,
                    "episode": turn.episode,
                    "register": turn.register,
                    "overlap_intended": turn.overlap,
                    "start_s": round(s, 3),
                    "end_s": round(e, 3),
                    "speech_start_s": round(s + pad, 3),
                    "speech_end_s": round(e - pad, 3),
                    "clip": turn.clip_name,
                    "clip_duration_s": round(duration, 4),
                    "text": turn.text,
                    "markers": list(turn.markers),
                    "marker_indices": list(turn.marker_indices),
                    "note": turn.note,
                }
            )
            prev_start, prev_end, prev_speaker = s, e, turn.speaker
            front = max(front, e)
            track_end[turn.speaker] = e

    _ = prev_speaker
    return out, notes


def realised_statistics(utterances: list[dict]) -> dict:
    """What the layout actually produced, next to what it was aiming at."""
    speech: dict[str, float] = {}
    for u in utterances:
        speech[u["speaker"]] = speech.get(u["speaker"], 0.0) + u["clip_duration_s"]
    total = sum(speech.values())

    overlapping = 0
    ordered = sorted(utterances, key=lambda u: u["start_s"])
    for i, u in enumerate(ordered):
        for other in ordered[:i][::-1]:
            if other["end_s"] <= u["start_s"]:
                continue
            if other["discord_user_id"] != u["discord_user_id"]:
                overlapping += 1
                break
        else:
            continue

    by_register: dict[str, float] = {}
    for u in utterances:
        by_register[u["register"]] = (
            by_register.get(u["register"], 0.0) + u["clip_duration_s"]
        )

    return {
        "utterances": len(utterances),
        "total_speech_seconds": round(total, 2),
        "wall_clock_seconds": scene.SESSION_SECONDS,
        "duty_cycle": round(total / scene.SESSION_SECONDS, 4),
        "speech_seconds_by_speaker": {k: round(v, 2) for k, v in speech.items()},
        "speech_share_by_speaker": {
            k: round(v / total, 4) for k, v in sorted(speech.items())
        },
        "speech_share_targets": scene.SPEECH_SHARE_TARGETS,
        "speech_seconds_by_register": {
            k: round(v, 2) for k, v in sorted(by_register.items())
        },
        "table_talk_share": round(
            (by_register.get(scene.OOC, 0.0) + by_register.get(scene.META, 0.0))
            / total,
            4,
        ),
        "overlap_rate": round(overlapping / len(utterances), 4) if utterances else 0.0,
        "overlap_rate_target": scene.OVERLAP_RATE,
        "late_join_first_audio_s": min(
            (u["start_s"] for u in utterances if u["speaker"] == "bryn"), default=None
        ),
        "quiet_player_speech_seconds": round(speech.get("wren", 0.0), 2),
        "session_end_s": round(max(u["end_s"] for u in utterances), 2)
        if utterances
        else 0.0,
    }


def derive_regions(utterances: list[dict]) -> dict:
    """Silence and register regions the assertions are written against."""
    ic_like = _union(
        [
            (u["speech_start_s"], u["speech_end_s"])
            for u in utterances
            if u["register"] in (scene.IC, scene.PROPOSED)
        ]
    )
    ooc_like = _union(
        [
            (u["speech_start_s"], u["speech_end_s"])
            for u in utterances
            if u["register"] in (scene.OOC, scene.META)
        ]
    )
    everything = _union([(u["start_s"], u["end_s"]) for u in utterances])

    silences: list[list[float]] = []
    cursor = 0.0
    for a, b in everything:
        if a - cursor >= SCRIPTED_SILENCE_MIN:
            silences.append([round(cursor, 2), round(a, 2)])
        cursor = max(cursor, b)
    if scene.SESSION_SECONDS - cursor >= SCRIPTED_SILENCE_MIN:
        silences.append([round(cursor, 2), float(scene.SESSION_SECONDS)])

    episodes: dict[str, list[float]] = {}
    for u in utterances:
        if not u["episode"]:
            continue
        window = episodes.setdefault(u["episode"], [u["start_s"], u["end_s"]])
        window[0] = min(window[0], u["start_s"])
        window[1] = max(window[1], u["end_s"])

    return {
        "scripted_silence_regions": silences,
        "ooc_only_spans": [
            [round(a, 2), round(b, 2)] for a, b in _subtract(ooc_like, ic_like)
        ],
        "episodes": {
            k: [round(v[0], 2), round(v[1], 2)] for k, v in sorted(episodes.items())
        },
    }


def build(clips_dir: Path | None = None) -> dict:
    clips = clips_dir or paths.CLIPS_DIR
    turns = script.resolve_script()
    problems = script.check_script(turns)
    if problems:
        raise SystemExit("scene.py is not valid:\n  " + "\n  ".join(problems))

    verification = json.loads(paths.CLIP_VERIFICATION_PATH.read_text(encoding="utf-8"))
    verified = {c["id"]: c for c in verification["clips"]}
    missing = [t.id for t in turns if t.id not in verified]
    if missing:
        raise SystemExit(
            f"{len(missing)} turn(s) have no verified clip: {missing[:5]}. "
            "Run render.py first -- a clip that has not been transcribed back "
            "has not been shown to say its own line."
        )
    drifted = [t.id for t in turns if verified[t.id]["text"] != t.text]
    if drifted:
        raise SystemExit(
            f"{len(drifted)} clip(s) were rendered from different text than "
            f"scene.py now holds: {drifted[:5]}. Re-render them."
        )

    durations = {t.id: verified[t.id]["duration_s"] for t in turns}
    utterances, notes = lay_out(turns, durations)
    for note in notes:
        print(f"  note: {note}")
    # The clip hash travels with the utterance so the assembler can refuse a
    # clip that has drifted from the manifest without having to consult a
    # second file. ``clip_verification.json`` stays the record of *what the
    # clip was heard to say*; the manifest carries the identity.
    for utterance in utterances:
        utterance["clip_sha256"] = verified[utterance["id"]]["clip_sha256"]
        utterance["clip_bytes"] = verified[utterance["id"]]["clip_bytes"]

    for turn in turns:
        record = verified[turn.id]
        got = audio_chain.sha256_file(clips / turn.clip_name)
        if got != record["clip_sha256"]:
            raise SystemExit(
                f"{turn.clip_name} on disk does not match its verification "
                "record. Re-render rather than re-hashing: the recorded "
                "transcription is evidence about a specific piece of audio."
            )

    survivors = script.load_survivors()
    speakers = []
    for speaker in roster.SPEAKERS:
        speakers.append(
            {
                "key": speaker.key,
                "discord_user_id": speaker.discord_user_id,
                "display_name": speaker.display_name,
                "expected_label": speaker.expected_label,
                "expected_role": speaker.role,
                "has_track": speaker.has_track,
                "silent": speaker.silent,
                "db": {
                    "linked": speaker.linked,
                    "member_role": "gm" if speaker.role == "gm" else "player",
                    "characters": list(speaker.characters),
                },
                "markers": list(survivors.get(speaker.key, ())),
                "profile": speaker.profile.as_dict() if speaker.profile else None,
            }
        )

    manifest = {
        "scene_id": SCENE_ID,
        "scene_version": SCENE_VERSION,
        "seed": SEED,
        "duration_seconds": scene.SESSION_SECONDS,
        "clip_format": {
            "container": "opus",
            "sample_rate": audio_chain.CLIP_SAMPLE_RATE,
            "channels": audio_chain.CLIP_CHANNELS,
            "tone_pad_ms": audio_chain.TONE_PAD_MS,
            "tone_dbfs": audio_chain.TONE_DBFS,
            "tone_hz": audio_chain.TONE_HZ,
        },
        "track_format": track_format(),
        "speakers": speakers,
        "utterances": utterances,
        "presence_uncaptured": [
            s.discord_user_id for s in roster.SPEAKERS if not s.has_track
        ],
        "assemblies": {
            name: {
                "registers": list(registers),
                "track_sha256": {},
                "track_fingerprint": {},
            }
            for name, registers in scene.ASSEMBLIES.items()
        },
        "statistics": realised_statistics(utterances),
        **derive_regions(utterances),
    }
    return manifest


def track_format() -> dict:
    """What the recorded track measurements mean, written into the manifest.

    A function rather than a literal because ``fill_track_measurements`` rewrites
    it too: the description of a measurement and the measurement itself must be
    re-recorded together, or ``--measurements-only`` leaves the manifest
    describing a contract it no longer carries.
    """
    return {
        "sample_rate": audio_chain.WHISPER_SAMPLE_RATE,
        "channels": audio_chain.WHISPER_CHANNELS,
        "sha256_covers": "pcm frames plus the rate/channels/width triple, not "
        "the file bytes -- ffmpeg writes its own version string into a LIST "
        "chunk. Informational only: libopus's float decoder and ffmpeg's "
        "resampler both dispatch on CPU SIMD features, so this hash is "
        "reproducible on one machine and not across them. The exception is a "
        "track that is all zeros, which every code path reproduces exactly",
        "fingerprint_covers": "sample count, peak, and one uint16 RMS per "
        f"{audio_chain.FINGERPRINT_WINDOW_MS} ms window, big-endian and "
        "hex-packed. 0 means the window is bit-exact digital silence; a window "
        "with any nonzero sample stores at least 1. This is what is asserted "
        "across machines",
    }


def fill_track_measurements(manifest: dict, clips_dir: Path | None = None) -> dict:
    """Assemble each variant once and record what it measured.

    Both the exact hash and the fingerprint. Only the second is asserted across
    machines -- see ``assemble.check_against_manifest`` -- but the hash is worth
    keeping: it is what pins the all-zero track, and on a re-authoring run it is
    the fastest way to see that nothing moved at all.
    """
    from evals.synthetic_session import assemble as assembler

    manifest["track_format"] = track_format()
    for name in manifest["assemblies"]:
        with tempfile.TemporaryDirectory(prefix=f"qb-{name}-") as td:
            result = assembler.assemble(
                name,
                Path(td) / "session",
                manifest=manifest,
                clips_dir=clips_dir,
                verify_clip_hashes=True,
            )
            manifest["assemblies"][name]["track_sha256"] = result.track_sha256
            manifest["assemblies"][name]["track_fingerprint"] = result.track_fingerprint
            manifest["assemblies"][name]["tracks"] = {
                t.discord_user_id: {
                    "utterances": t.utterances,
                    "speech_seconds": t.speech_seconds,
                    "peak_amplitude": t.peak_amplitude,
                }
                for t in result.tracks
            }
            print(f"  assembled {name}: {len(result.tracks)} tracks")
    return manifest


def write(manifest: dict, path: Path | None = None) -> Path:
    target = path or paths.MANIFEST_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clips", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument(
        "--skip-golden",
        action="store_true",
        help="Do not re-derive the golden transcripts (they need the app "
        "importable, which needs its configuration).",
    )
    parser.add_argument(
        "--measurements-only",
        action="store_true",
        help="Re-record track_sha256, track_fingerprint and the tracks block in "
        "the existing manifest and change nothing else. For a deliberate "
        "toolchain move -- it does not re-lay the timeline and cannot alter "
        "what anybody says.",
    )
    args = parser.parse_args(argv)

    if args.measurements_only:
        manifest = json.loads(
            (args.out or paths.MANIFEST_PATH).read_text(encoding="utf-8")
        )
        manifest = fill_track_measurements(manifest, args.clips)
        target = write(manifest, args.out)
        print(f"\nre-recorded the track measurements in {target}")
        return 0

    manifest = build(args.clips)
    manifest = fill_track_measurements(manifest, args.clips)
    target = write(manifest, args.out)

    if not args.skip_golden:
        from evals.synthetic_session import golden

        for name in manifest["assemblies"]:
            written = golden.write_golden(manifest, name)
            print(f"  golden {name}: {written}")

    stats = manifest["statistics"]
    print(f"\nwrote {target}")
    print(
        f"  {stats['utterances']} utterances, "
        f"{stats['total_speech_seconds']:.0f}s of speech "
        f"({stats['duty_cycle']:.0%} duty cycle), "
        f"ends at {stats['session_end_s']:.0f}s"
    )
    print(f"  shares: {stats['speech_share_by_speaker']}")
    print(f"  registers: {stats['speech_seconds_by_register']}")
    print(
        f"  table talk {stats['table_talk_share']:.1%}, "
        f"overlap {stats['overlap_rate']:.1%} "
        f"(target {stats['overlap_rate_target']:.1%})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
