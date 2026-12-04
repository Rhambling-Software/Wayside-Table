"""Fixture loading for the accuracy eval harness.

A fixture describes one recorded (or invented) tabletop session: its
transcript, the speaker identities present in it, and a list of events a
human verified actually happened — each with the phrases ("mentions") that
prove a summary described it. See README.md for the full format and
``evals/fixtures/private/shifting_caverns.json`` for a hand-authored, real
example (never copy that fixture's contents anywhere else — see its own
``.gitignore`` and README.md's "Private fixtures" section).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from app.services import beat_service
from app.services.speaker_service import SpeakerIdentity


@dataclass(frozen=True)
class FixtureEvent:
    """One event a human verified happened in the session, and how to detect it.

    ``mentions`` is a list of groups; each group is a list of alternative
    phrases. A summary is considered to mention this event when *every* group
    has *at least one* alternative present as a case-insensitive substring —
    see ``scoring.py`` for exactly how that is used.
    """

    id: str
    description: str
    actors: tuple[str, ...]
    window: tuple[str, str]
    evidence: tuple[str, ...]
    mentions: tuple[tuple[str, ...], ...]

    @property
    def window_start_seconds(self) -> int:
        return beat_service.parse_timestamp(self.window[0]) or 0

    @property
    def window_end_seconds(self) -> int:
        return beat_service.parse_timestamp(self.window[1]) or self.window_start_seconds


@dataclass(frozen=True)
class ForbiddenClaim:
    """Something the summary must **not** say about this session (#586).

    The mirror image of :class:`FixtureEvent`. An event is a thing that
    happened and ``mentions`` proves a summary described it; a forbidden claim
    is a thing that did *not* happen, and ``mentions`` — matched exactly the
    same way — proves a summary asserted it anyway.

    This exists because every other scorer measures recall or correctness of
    what a summary *does* contain, so a summary that invents an extra, false
    claim scores 1.000 on all four. #584 was exactly that: a verified-but-wrong
    beat that put the party in the wrong town, survived every model tried, and
    was found by a person reading the prose rather than by the harness.

    ``mentions`` must be groups of *alternatives*, not one phrase, or the claim
    measures wording rather than meaning — "is in Ironroot Hold", "arrived at
    Ironroot Hold" and "reached Ironroot Hold" are the same false claim.
    """

    id: str
    description: str
    mentions: tuple[tuple[str, ...], ...]


@dataclass(frozen=True)
class FixtureCharacter:
    """A character whose pronouns the summary must keep (#1378).

    ``pronouns`` is written as a person would type it into a page's Pronouns
    field: a known label (``they/them``, ``she/they``) or five forms
    (``xe/xem/xyr/xyrs/xemself``). The harness hands it to the summariser
    through ``pronoun_context``, the same renderer production uses, and
    ``scoring.score_pronouns`` reads it back as the reference.
    """

    name: str
    pronouns: str


@dataclass(frozen=True)
class Fixture:
    id: str
    title: str
    provenance: str
    notes: tuple[str, ...]
    transcript: str
    reference_summary: str | None
    identities: tuple[SpeakerIdentity, ...]
    events: tuple[FixtureEvent, ...]
    forbidden: tuple[ForbiddenClaim, ...]
    """Claims a summary of this session must not make (#586). Empty for a
    fixture that pins none, which scores as "not measured" rather than as a
    clean pass — see ``scoring.score_precision``."""
    stub_beats: tuple[dict, ...] | None
    """The exact beat list ``StubProvider`` returns for this fixture. ``None``
    (rather than an empty tuple) means the fixture carries none at all — the
    private, real-session fixture has no stub beats, and the runner must
    handle that gracefully rather than crash or silently score an empty run.
    """
    expected: dict | None
    """CI-asserted scores for a synthetic fixture. ``None`` for fixtures (like
    the private one) that are not meant to be checked against a fixed number."""
    path: Path
    characters: tuple[FixtureCharacter, ...] = ()
    """Characters with pronouns (#1378). Empty for a fixture that has none, in
    which case the prompt carries no pronoun block and ``pronouns`` is not
    measured."""

    @property
    def has_stub_beats(self) -> bool:
        return self.stub_beats is not None


def _read_maybe_file(
    raw: dict, inline_key: str, file_key: str, base: Path
) -> str | None:
    """Resolve a field that may be given inline or as a sibling filename.

    A ``*_file`` value always wins over an inline value if both are somehow
    present, since the file form exists specifically to keep large or private
    text out of the fixture JSON itself.
    """
    filename = raw.get(file_key)
    if filename:
        return (base / str(filename)).read_text(encoding="utf-8")
    value = raw.get(inline_key)
    return str(value) if value is not None else None


def _build_identity(raw: dict) -> SpeakerIdentity:
    characters = tuple(str(c) for c in (raw.get("characters") or ()))
    return SpeakerIdentity(
        owner_id=str(raw["owner_id"]),
        label=str(raw["label"]),
        role=str(raw.get("role") or "unknown"),
        display_name=str(raw.get("display_name") or raw["label"]),
        character_name=characters[0] if characters else None,
        characters=characters,
    )


def _build_event(raw: dict) -> FixtureEvent:
    window = raw.get("window") or ["00:00:00", "00:00:00"]
    mentions = tuple(
        tuple(str(alt) for alt in group) for group in (raw.get("mentions") or [])
    )
    return FixtureEvent(
        id=str(raw["id"]),
        description=str(raw.get("description") or ""),
        actors=tuple(str(a) for a in (raw.get("actors") or ())),
        window=(str(window[0]), str(window[1])),
        evidence=tuple(str(e) for e in (raw.get("evidence") or ())),
        mentions=mentions,
    )


def _build_forbidden(raw: dict) -> ForbiddenClaim:
    mentions = tuple(
        tuple(str(alt) for alt in group) for group in (raw.get("mentions") or [])
    )
    return ForbiddenClaim(
        id=str(raw["id"]),
        description=str(raw.get("description") or ""),
        mentions=mentions,
    )


def _build_character(raw: dict) -> FixtureCharacter:
    return FixtureCharacter(
        name=str(raw["name"]), pronouns=str(raw.get("pronouns") or "")
    )


def load_fixture(path: Path) -> Fixture:
    """Load one fixture JSON file, resolving any sibling transcript/summary files."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    base = path.parent

    transcript = _read_maybe_file(raw, "transcript", "transcript_file", base)
    if transcript is None:
        raise ValueError(
            f"{path}: fixture has neither 'transcript' nor 'transcript_file'"
        )

    reference_summary = _read_maybe_file(
        raw, "reference_summary", "reference_summary_file", base
    )

    identities = tuple(_build_identity(i) for i in raw.get("identities") or [])
    events = tuple(_build_event(e) for e in raw.get("events") or [])
    forbidden = tuple(_build_forbidden(f) for f in raw.get("forbidden") or [])

    raw_stub_beats = raw.get("stub_beats")
    stub_beats = tuple(raw_stub_beats) if raw_stub_beats is not None else None

    return Fixture(
        id=str(raw["id"]),
        title=str(raw.get("title") or raw["id"]),
        provenance=str(raw.get("provenance") or ""),
        notes=tuple(str(n) for n in (raw.get("notes") or ())),
        transcript=transcript,
        reference_summary=reference_summary,
        identities=identities,
        events=events,
        forbidden=forbidden,
        stub_beats=stub_beats,
        expected=raw.get("expected"),
        path=path,
        characters=tuple(_build_character(c) for c in raw.get("characters") or []),
    )


def load_fixtures(directory: Path) -> list[Fixture]:
    """Load every ``*.json`` fixture in *directory*, sorted by filename.

    Sorted so the runner's output (and therefore ``--record`` history and the
    determinism test) does not depend on filesystem iteration order.
    """
    return [load_fixture(p) for p in sorted(directory.glob("*.json"))]
