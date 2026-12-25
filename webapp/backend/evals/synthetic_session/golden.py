"""The true transcript, derived *through production code* rather than written.

The manifest knows exactly who said what and when, so the transcript a perfect
transcription would produce is computable. It is computed by feeding manifest
segments through the same three functions the pipeline uses --
``order_segments`` -> ``mark_overlapping`` -> ``merge_attributed_transcript`` --
and the result is committed as a golden file and byte-compared in CI.

## Why the byte comparison earns its place

``beat_service`` parses ``[HH:MM:SS] Speaker:`` lines back out of the rendered
transcript to verify that a claimed actor really spoke a cited line. The line
format is therefore load-bearing, not cosmetic. Deriving the golden file through
the real renderer means a change to that format breaks this test loudly, in the
same commit that makes the change, instead of silently desynchronising a
hand-written fixture that nobody re-derives.

It also means the golden file is not independent evidence about the renderer --
it cannot catch a renderer bug, because it is the renderer's own output. What it
catches is *drift*: the renderer changing while the fixture, the scorers and the
committed numbers assume it did not.

## Timing

Segments are timed from ``speech_start_s``/``speech_end_s``, not from the clip
placement. A clip carries 200 ms of -55 dB tone at each edge (see
``audio_chain``); a perfect transcriber would time the speech, not the bed.
"""

from __future__ import annotations

from pathlib import Path

from evals.synthetic_session import paths, scene


def manifest_segments(manifest: dict, assembly: str) -> list[dict]:
    """Manifest utterances as pipeline segment dicts, for the given assembly.

    The same shape ``transcribe_track`` produces: ``start``, ``end``, ``text``,
    ``speaker`` (the resolved label) and ``track_owner_id``.
    """
    keep = set(manifest["assemblies"][assembly]["registers"])
    return [
        {
            "start": u["speech_start_s"],
            "end": u["speech_end_s"],
            "text": u["text"],
            "speaker": u["expected_label"],
            "track_owner_id": u["discord_user_id"],
        }
        for u in manifest["utterances"]
        if u["register"] in keep
    ]


def derive(manifest: dict, assembly: str) -> str:
    """The golden transcript for *assembly*, through the production renderer."""
    from app.services import transcript_assembly

    segments = manifest_segments(manifest, assembly)
    ordered = transcript_assembly.order_segments(segments)
    overlapping = transcript_assembly.mark_overlapping(ordered)
    # ``merge_attributed_transcript`` re-derives both internally; calling them
    # here as well is not redundancy, it is how the harness gets the overlap
    # index set to report on. If the two ever disagreed the assertion below
    # would fail, which is the point.
    rendered = transcript_assembly.merge_attributed_transcript(segments)
    expected_ranges = sum(
        1 for line in rendered.splitlines() if line[:1] == "[" and "-" in line[:20]
    )
    if expected_ranges != len(overlapping):
        raise RuntimeError(
            f"{len(overlapping)} segments were marked overlapping but the "
            f"rendered transcript shows {expected_ranges} ranges -- "
            "order_segments/mark_overlapping and "
            "merge_attributed_transcript have diverged"
        )
    return rendered


def overlap_indices(manifest: dict, assembly: str) -> set[int]:
    from app.services import transcript_assembly

    ordered = transcript_assembly.order_segments(manifest_segments(manifest, assembly))
    return transcript_assembly.mark_overlapping(ordered)


def write_golden(manifest: dict, assembly: str, path: Path | None = None) -> Path:
    target = path or paths.golden_transcript_path(assembly)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(derive(manifest, assembly) + "\n", encoding="utf-8")
    return target


def read_golden(assembly: str, path: Path | None = None) -> str:
    target = path or paths.golden_transcript_path(assembly)
    return target.read_text(encoding="utf-8")


def assemblies() -> tuple[str, ...]:
    return tuple(scene.ASSEMBLIES)
