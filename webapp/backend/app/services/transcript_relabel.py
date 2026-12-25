"""Put new speaker names into a transcript a GM has edited by hand (#1610).

Naming the voices of a room recording rebuilds ``sessions.transcript`` from its
segment rows. The rows hold what was transcribed, not what a GM corrected
since, so rebuilding over a hand edit would lose the corrections. Here only the
speakers change, in the text as the GM left it.
"""

from __future__ import annotations

import re
from collections.abc import Hashable
from dataclasses import dataclass

_STAMP = re.compile(r"^\[(\d+):(\d\d):(\d\d)(?:-\d+:\d\d:\d\d)?\] ")


@dataclass(frozen=True)
class Line:
    """One rendered transcript line and the row it came from."""

    key: Hashable
    speaker: str
    text: str
    """The whole line, as the transcript shows it."""

    @property
    def lead(self) -> str:
        """``[stamp] Speaker: ``, which is all that naming a voice changes."""
        return self.text[: self.text.index("] ") + 2] + f"{self.speaker}: "


def rendered(segments: list[dict]) -> list[Line]:
    """*segments* as transcript lines, in transcript order. Each needs a
    ``key`` besides what ``merge_attributed_transcript`` reads."""
    from app.services.transcript_assembly import (
        mark_overlapping,
        order_segments,
        render_transcript_line,
    )

    ordered = order_segments(segments)
    overlapping = mark_overlapping(ordered)
    return [
        Line(
            key=seg["key"],
            speaker=seg["speaker"],
            text=render_transcript_line(
                seg["start"],
                seg["speaker"],
                seg["text"],
                end=seg["end"] if i in overlapping else None,
            ),
        )
        for i, seg in enumerate(ordered)
    ]


def as_text(lines: list[Line]) -> str:
    return "\n".join(line.text for line in lines)


def only_speakers_differ(one: str, other: str) -> bool:
    """Whether two transcripts say the same words, whoever they say spoke."""

    def words(text: str) -> list[str]:
        return [
            line.split(": ", 1)[-1] if _STAMP.match(line) else line
            for line in text.split("\n")
        ]

    return words(one) == words(other)


def _seconds(line: str) -> int | None:
    match = _STAMP.match(line)
    if match is None:
        return None
    hours, minutes, seconds = (int(g) for g in match.groups())
    return hours * 3600 + minutes * 60 + seconds


def relabel(edited: str, before: list[Line], after: list[Line]) -> str:
    """*edited* with the speakers of *after*.

    *before* and *after* are the rows' lines before and after the naming. A
    line of *edited* that still starts as one of *before* does gets its new
    speaker and keeps the GM's words; it goes when its row has gone (noise). A
    row that came back is put in by its time. Any other line, such as one
    whose speaker the GM typed by hand, stays as it is.
    """
    waiting: dict[str, list[Line]] = {}
    for line in before:
        waiting.setdefault(_STAMP.match(line.text).group(0), []).append(line)
    now = {line.key: line for line in after}

    out: list[str] = []
    dropping = False
    for text in edited.split("\n"):
        match = _STAMP.match(text)
        if match is None:
            # The rest of the line above it, in a paragraph the GM broke up.
            if not dropping:
                out.append(text)
            continue
        dropping = False
        same_time = waiting.get(match.group(0), [])
        same_start = [w for w in same_time if text.startswith(w.lead)]
        if not same_start:
            out.append(text)
            continue
        # Two lines of one voice can share a second: the unedited one is known
        # by its words.
        was = next((w for w in same_start if w.text == text), same_start[0])
        same_time.remove(was)
        new = now.get(was.key)
        if new is None:
            dropping = True
        else:
            out.append(new.lead + text[len(was.lead) :])

    known = {line.key for line in before}
    for line in after:
        if line.key in known:
            continue
        at = _seconds(line.text)
        place = next(
            (i for i, text in enumerate(out) if (_seconds(text) or -1) > at), len(out)
        )
        out.insert(place, line.text)
    return "\n".join(out)
