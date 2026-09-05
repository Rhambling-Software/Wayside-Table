"""Turn the authored scene into a concrete, marker-filled script.

Two things happen here, and both are deterministic given the same
``screening.json``:

1. **Marker slots are filled.** ``{m}`` in an authored line takes the next
   marker from that speaker's *screened* lexicon, cycling. Nothing chooses a
   marker by judgement -- ``screen_markers.py`` already established which
   invented proper nouns survive the ASR intact, and only those get here.

2. **Every filled slot gets a sequence number.** ``marker_index`` counts a
   speaker's marker occurrences from zero in scene order, so the harness can
   assert that a speaker's markers appear in the transcript in strictly
   increasing sequence. That is the assertion a plain "the right owner said it"
   check cannot make: a defect in ``_offset_segments`` puts every marker under
   the right owner at the *wrong time*, which is the #320 shape, and an owner
   check is blind to it.

The rendered order of the two is what makes both meaningful: because the slot's
sequence number is a property of the *script* rather than of a particular
lexicon, re-screening and getting different survivors changes which words carry
the sequence but not the sequence itself.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from evals.synthetic_session import paths, roster, scene


@dataclass(frozen=True)
class ScriptTurn:
    """One authored turn with its markers resolved. Timing comes later."""

    id: str
    section_id: str
    section_index: int
    scene_index: int
    speaker: str
    text: str
    register: str
    episode: str | None
    gap: str
    overlap: bool
    markers: tuple[str, ...]
    marker_indices: tuple[int, ...]
    note: str

    @property
    def clip_name(self) -> str:
        return f"{self.id}.opus"


def load_survivors(path: Path | None = None) -> dict[str, tuple[str, ...]]:
    """The screened marker lexicons, in the order the screening reported them."""
    payload = json.loads((path or paths.SCREENING_PATH).read_text(encoding="utf-8"))
    return {k: tuple(v) for k, v in payload["survivors"].items()}


def resolve_script(
    survivors: dict[str, tuple[str, ...]] | None = None,
) -> list[ScriptTurn]:
    """The full scene, marker slots filled, in scene order.

    Raises if a speaker's authored slots cannot be filled -- a speaker with no
    surviving markers is a screening failure, not something to paper over with
    an empty lexicon that would make the marker assertions vacuously pass.
    """
    survivors = survivors if survivors is not None else load_survivors()
    for speaker in roster.VOICED:
        slots = scene.marker_slots_for(speaker.key)
        if slots and not survivors.get(speaker.key):
            raise ValueError(
                f"{speaker.key} has {slots} marker slot(s) but no screened "
                "markers survived. Re-run screen_markers.py with more "
                "candidates rather than committing a speaker whose marker "
                "assertions can never fail."
            )

    cursor: dict[str, int] = {}
    out: list[ScriptTurn] = []
    scene_index = 0
    for section in scene.SECTIONS:
        for i, turn in enumerate(section.turns):
            lexicon = survivors.get(turn.speaker, ())
            used: list[str] = []
            indices: list[int] = []
            text = turn.text
            while scene.MARKER_SLOT in text:
                n = cursor.get(turn.speaker, 0)
                marker = lexicon[n % len(lexicon)]
                text = text.replace(scene.MARKER_SLOT, marker, 1)
                used.append(marker)
                indices.append(n)
                cursor[turn.speaker] = n + 1
            out.append(
                ScriptTurn(
                    id=f"{turn.speaker}_{scene_index:03d}",
                    section_id=section.id,
                    section_index=i,
                    scene_index=scene_index,
                    speaker=turn.speaker,
                    text=text,
                    register=turn.register,
                    episode=section.episode,
                    gap=turn.gap,
                    overlap=turn.overlap,
                    markers=tuple(used),
                    marker_indices=tuple(indices),
                    note=turn.note,
                )
            )
            scene_index += 1
    return out


def check_script(turns: list[ScriptTurn]) -> list[str]:
    """Structural problems that must be fixed in ``scene.py``, not worked around.

    Returned rather than raised so the builder can report all of them at once;
    the builder treats a non-empty list as fatal.
    """
    problems: list[str] = []

    for i, turn in enumerate(turns):
        if turn.register not in scene.REGISTERS:
            problems.append(f"{turn.id}: unknown register {turn.register!r}")
        if turn.speaker not in roster.BY_KEY:
            problems.append(f"{turn.id}: unknown speaker {turn.speaker!r}")
            continue
        speaker = roster.BY_KEY[turn.speaker]
        if speaker.profile is None:
            problems.append(f"{turn.id}: {turn.speaker} has no voice and cannot speak")
        # Overlap is only meaningful across tracks: ``mark_overlapping`` treats
        # two segments from one track as the same person however their timings
        # sit, and overlapping audio on one track would have to be *mixed*,
        # which capture never does.
        if turn.overlap and i > 0 and turns[i - 1].speaker == turn.speaker:
            problems.append(
                f"{turn.id}: marked overlap but follows the same speaker "
                f"({turn.speaker}); that is not an overlap, it is a mix"
            )
        if turn.overlap and i == 0:
            problems.append(f"{turn.id}: first turn cannot overlap anything")

    # Marker lexicons must partition. A marker owned by two speakers makes
    # "foreign markers = 0" unfalsifiable.
    owners: dict[str, set[str]] = {}
    for turn in turns:
        for marker in turn.markers:
            owners.setdefault(marker.lower(), set()).add(turn.speaker)
    for marker, speakers in sorted(owners.items()):
        if len(speakers) > 1:
            problems.append(
                f"marker {marker!r} is used by {sorted(speakers)} -- lexicons "
                "must be private or the foreign-marker assertion is vacuous"
            )

    # A marker must not appear in any *other* speaker's authored text either,
    # even outside a slot.
    for turn in turns:
        for marker, speakers in owners.items():
            if turn.speaker in speakers:
                continue
            from evals.synthetic_session import text_norm

            if text_norm.contains_word(turn.text, marker):
                problems.append(
                    f"{turn.id} ({turn.speaker}) says {marker!r}, which belongs "
                    f"to {sorted(speakers)}"
                )

    speaking = {t.speaker for t in turns}
    for speaker in roster.SPEAKERS:
        if speaker.silent and speaker.key in speaking:
            problems.append(f"{speaker.key} is the silent track but has turns")
        if not speaker.has_track and speaker.key in speaking:
            problems.append(f"{speaker.key} is presence-only but has turns")

    return problems
