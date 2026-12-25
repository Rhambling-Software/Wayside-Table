"""Make the scene an ordinary eval fixture too, so all three legs share one scene.

``evals/runner.py`` already accepts any fixture directory and ``transcript_file``
already resolves siblings, so the scene can be a normal fixture with no harness
changes at all. That buys a measurement the eval harness could not make before:

* **Stub leg** -- free, deterministic, runs in CI forever, keeps the scorers
  exercised.
* **Live on the golden transcript** -- the LLM half alone, on perfect input.
* **Live on the ASR transcript** -- the same events and mentions, scored on what
  Whisper actually produced.

Leg 3 minus leg 2 *is* ASR-induced degradation, isolated from model variance.

## Where the events come from

Not hand-written. The ``required`` probes in ``scene.py`` already name what a
summary of this session has to contain and who has to be credited for it, and
the manifest knows when each of those things was said. So the fixture's events
are derived from both -- which means a probe and an event cannot disagree, and
editing the scene cannot leave the fixture describing a session that no longer
exists.

## What the stub beats are, and what they are not

``StubProvider`` returns them verbatim, so they stand in for a *correct*
extraction. They are generated from the same probes, citing evidence timestamps
that are real lines in the golden transcript, so ``validate_beats`` accepts them
and the fixture scores near the top on a clean run. That is the right baseline
here: the four fixtures in ``evals/fixtures/synthetic/`` are adversarial on
purpose and this one is not -- its adversarial content is the *table talk*, and
what scores that is ``scorers.score_table_talk``, not the four recall metrics.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from evals.synthetic_session import golden, paths, scene

FIXTURE_ID = "synthetic-session-halloway-reach"
FIXTURE_FILE = "eval/halloway_reach.json"


def _line_index(transcript: str) -> list[tuple[int, str, str]]:
    """``(seconds, speaker, text)`` for every line of a rendered transcript.

    Indexed over the **compacted** transcript, because that is what the pipeline
    actually hands the extractor: ``runner.run_fixture`` calls
    ``compact_transcript`` before windowing, and compaction merges consecutive
    lines from one speaker keeping the run's *first* timestamp. Evidence cited
    at a timestamp that compaction absorbed is evidence ``validate_beats``
    cannot resolve, and the beat is rejected as citing a line that was never
    spoken -- which is correct behaviour and a fixture bug, not a pipeline one.
    """
    from app.services import beat_service, transcript_assembly

    transcript = transcript_assembly.compact_transcript(transcript)
    out: list[tuple[int, str, str]] = []
    for line in transcript.splitlines():
        if not line.startswith("["):
            continue
        stamp, _, rest = line[1:].partition("] ")
        speaker, _, text = rest.partition(": ")
        seconds = beat_service.parse_timestamp(stamp.split("-")[0])
        if seconds is not None:
            out.append((seconds, speaker, text))
    return out


def _anchor_utterance(probe, manifest: dict) -> dict:
    """The one authored line a required probe is about.

    Located by the probe's ``anchor`` -- an exact substring of a single
    utterance -- rather than by matching its ``phrases`` against the whole
    scene. Phrase matching produced beats spanning twenty minutes and naming
    every speaker who happened to use one of the words, which ``validate_beats``
    then correctly rejected for actors who had not spoken any cited line. A
    fixture whose own beats do not validate is not measuring the pipeline, it is
    measuring its own sloppiness.
    """
    if not probe.anchor:
        raise ValueError(f"{probe.id}: a required probe needs an anchor line")
    hits = [u for u in manifest["utterances"] if probe.anchor in u["text"]]
    if len(hits) != 1:
        raise ValueError(
            f"{probe.id}: anchor {probe.anchor!r} matches {len(hits)} "
            "utterances; it must match exactly one"
        )
    return hits[0]


def _discriminating_mentions(probe, actor_names: set[str]) -> list[list[str]]:
    """The probe's phrase groups, narrowed to the ones that identify *it*.

    Two rules, and both exist because of how ``scoring.py`` locates an event: an
    event's single reference offset is the **earliest** match from **any** of
    its groups, and both ``score_attribution`` and ``score_chronology`` are
    computed from that offset.

    1. **Drop a group that is only the actor's name.** Attribution already
       checks separately that an actor is named in the same sentence, so it is
       redundant here -- and two events sharing an actor collapse to the same
       offset.
    2. **Drop a group whose words also appear in another event's summary.**
       "sluice" turns up in the beat about the rope in the grating *and* in the
       beat about opening the winch; keeping it points the second event's offset
       at the first event's sentence, where its actor is correctly absent. That
       reads as an attribution failure on a summary that is entirely right.

    Computed rather than hand-listed so it cannot rot: adding a probe whose
    wording overlaps an existing one narrows both automatically instead of
    quietly degrading two metrics.
    """
    summaries = {p.id: p.summary.lower() for p in scene.probes_of(scene.REQUIRED)}
    mine = summaries[probe.id]
    kept: list[list[str]] = []
    for group in probe.phrases:
        if {a.lower() for a in group} <= actor_names:
            continue
        unique = [
            alt
            for alt in group
            if alt.lower() in mine
            and not any(
                alt.lower() in text
                for pid, text in summaries.items()
                if pid != probe.id
            )
        ]
        if unique:
            kept.append(unique)
    if kept:
        return kept
    raise ValueError(
        f"{probe.id}: no phrase group distinguishes it from the other required "
        "probes. Reword its summary or its phrases -- an event that cannot be "
        "located uniquely cannot be attributed or ordered."
    )


def build(manifest: dict) -> dict:
    from app.services import beat_service

    transcript = golden.read_golden("full")
    lines = _line_index(transcript)

    identities = [
        {
            "owner_id": s["discord_user_id"],
            "label": s["expected_label"],
            "role": s["expected_role"],
            "display_name": s["display_name"],
            "characters": list(s["db"]["characters"]),
        }
        for s in manifest["speakers"]
        if s["has_track"]
    ]

    actor_names = {i["label"].lower() for i in identities} | {
        c.lower() for i in identities for c in i["characters"]
    }

    events = []
    beats = []
    for probe in scene.probes_of(scene.REQUIRED):
        anchor = _anchor_utterance(probe, manifest)
        speaker = anchor["expected_label"]
        actors = list(probe.actors) or [speaker]
        # Evidence is the anchor line plus any adjacent line by the same
        # speaker, so every actor named is grounded in a line they actually
        # spoke -- which is exactly what ``validate_beats`` check 2 requires.
        window = (anchor["speech_start_s"] - 30, anchor["speech_end_s"] + 30)
        evidence = [
            seconds
            for seconds, who, _ in lines
            if who == speaker and window[0] <= seconds <= window[1]
        ]
        anchor_stamp = min(
            evidence,
            key=lambda s: abs(s - anchor["speech_start_s"]),
            default=int(anchor["speech_start_s"]),
        )
        evidence = sorted({anchor_stamp, *evidence[:3]})
        start, end = evidence[0], evidence[-1]
        events.append(
            {
                "id": probe.id,
                "description": probe.description,
                "actors": actors,
                "window": [
                    beat_service.format_timestamp(start),
                    beat_service.format_timestamp(end),
                ],
                "evidence": [
                    text for seconds, _, text in lines if seconds in set(evidence)
                ][:3],
                "mentions": _discriminating_mentions(probe, actor_names),
            }
        )
        # ``HH:MM:SS`` strings, not integers: ``_coerce_beat`` runs every field
        # through ``parse_timestamp``, and a beat whose start it cannot read is
        # discarded before validation ever sees it -- silently, apart from one
        # aggregate log line.
        beats.append(
            {
                "t_start": beat_service.format_timestamp(evidence[0]),
                "t_end": beat_service.format_timestamp(evidence[-1]),
                "actors": actors,
                "type": "action",
                "summary": probe.summary,
                "evidence": [beat_service.format_timestamp(s) for s in evidence[:4]],
                "narrated": False,
            }
        )

    return {
        "id": FIXTURE_ID,
        "title": "Halloway Reach — the synthetic session (#433)",
        "provenance": (
            "Entirely invented. Generated by "
            "evals/synthetic_session/build_fixture.py from manifest.json and "
            "the golden transcript, both of which are themselves derived from "
            "the authored scene in scene.py. No line, name or timing came from "
            "a recording of anybody. Do not hand-edit: re-run the builder."
        ),
        "notes": [
            "The same scene the audio harness assembles, as an ordinary eval "
            "fixture, so the LLM half can be scored on the golden transcript "
            "and on the ASR transcript and the difference read as ASR-induced "
            "degradation rather than model variance.",
            "This fixture is deliberately NOT adversarial in the way the four "
            "in fixtures/synthetic/ are. Its adversarial content is the table "
            "talk — about a fifth of the session is out of game — and what "
            "scores that is evals.synthetic_session.scorers.score_table_talk, "
            "which is a precision metric the four recall scorers here cannot "
            "express.",
            "Every event is derived from a `required` probe in scene.py, so a "
            "probe and an event cannot drift apart.",
        ],
        "transcript_file": "../golden/full.transcript.txt",
        "identities": identities,
        "events": events,
        "stub_beats": beats,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)

    from evals.synthetic_session import assemble

    manifest = assemble.load_manifest()
    fixture = build(manifest)
    target = args.out or (paths.FIXTURE_DIR / FIXTURE_FILE)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(fixture, indent=2) + "\n", encoding="utf-8")
    print(
        f"wrote {target}: {len(fixture['events'])} events, "
        f"{len(fixture['stub_beats'])} stub beats, "
        f"{len(fixture['identities'])} identities"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
