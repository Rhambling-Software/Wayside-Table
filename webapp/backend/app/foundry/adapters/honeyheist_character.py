"""The Honey Heist character map: a Foundry actor ⇄ a Wayside Table sheet (#1528).

Contract: ``docs/design/foundry-honeyheist.md``. The counterpart of
:mod:`app.foundry.adapters.dnd5e_character`, with the same public names, so
:mod:`app.services.foundry_sheets` picks one by the campaign's system.
Everything here is **pure**: dicts in, dicts out.

The Foundry system is ``honey-heist`` (jbhaywood/foundryvtt-honeyheist, MIT).
Its one actor type is ``character``, and everything on it is a key from its own
``CONFIG.HONEYHEIST`` choice lists or a whole number, so a send is a patch of
plain values: no compendium lookups, no items, nothing granted.

* ``stats.bear`` is the sheet's Bear. ``stats.criminal`` is always ``6 - bear``
  here (the sheet computes it), and Foundry's own is never read back as a value.
* The choice fields go as the system's keys ("Honey badger" is
  ``honey-badger``). Hats are free text on the sheet: text that is one of the
  system's hats (or two, joined by "and", for its Roll Twice) goes as its key,
  and anything else stays in Wayside Table only, said in the send's report.
* The disguise rolls go as their 1 to 6 index (0 is "not rolled").
* The bear's relationships go into the biography under a "Relationships"
  heading, after what the GM wrote there. A pull never reads that section back:
  it cuts everything from the heading on.
"""

from __future__ import annotations

import html
import re
from collections.abc import Mapping
from typing import Any

from app.foundry.adapters.pf2e_character import (
    _get,
    _int,
    _set,
    _text,
    build_hash,
    diff_lines,
    norm_name,
    payload_hash,
    validate_projection,
)

SYSTEM_KEY = "honeyheist"
#: The Foundry system id: the campaign's game system key has no hyphen.
FOUNDRY_SYSTEM_ID = "honey-heist"

#: Bear and Criminal always add up to this.
STAT_TOTAL = 6
#: What a new sheet's Bear starts at (the definition's default).
DEFAULT_BEAR = 3

# The sheet's choice lists, in the definition's order, and the system's keys
# (CONFIG.HONEYHEIST). tests/foundry/test_honeyheist_character.py holds them to
# ``honeyheist/character.json``.
DESCRIPTORS: dict[str, str] = {
    "Rookie": "rookie",
    "Washed-up": "washed-up",
    "Retired": "retired",
    "Unhinged": "unhinged",
    "Slick": "slick",
    "Incompetent": "incompetent",
}
KINDS: dict[str, str] = {
    "Grizzly": "grizzly",
    "Polar": "polar",
    "Panda": "panda",
    "Black": "black",
    "Sun": "sun",
    "Honey badger": "honey-badger",
}
ROLES: dict[str, str] = {
    "Muscle": "muscle",
    "Brains": "brains",
    "Driver": "driver",
    "Hacker": "hacker",
    "Face": "face",
    "Thief": "thief",
}
#: The system's hats by label. The key "tribly" is the system's own spelling.
HATS: dict[str, str] = {
    "Trilby": "tribly",
    "Top": "top",
    "Bowler": "bowler",
    "Flat Cap": "flat-cap",
    "Cowboy": "cowboy",
    "Fez": "fez",
    "Crown": "crown",
}
HAT_LABELS = {key: label for label, key in HATS.items()}
#: ``hat`` when the bear rolled two hats; ``hat2a`` and ``hat2b`` hold them.
ROLL_TWICE = "roll-twice"
#: What a person may write for a hat besides its label (lower case).
HAT_ALIASES: dict[str, str] = {
    "trilby hat": "tribly",
    "tribly": "tribly",
    "top hat": "top",
    "bowler hat": "bowler",
    "cowboy hat": "cowboy",
    "flat": "flat-cap",
}

#: The sheet's disguise field → (the system's ``disguise`` key, its choices in
#: the order of the d6 table: the choice at index 0 is a roll of 1).
DISGUISE: dict[str, tuple[str, tuple[str, ...]]] = {
    "top_colour": (
        "colour",
        (
            "Fluorescent Yellow",
            "Very 90s Tie Dyed",
            "Powder Blue + Frilly",
            "Black + White Striped",
            "Beige",
            "Black",
        ),
    ),
    "top": (
        "top",
        (
            "Mittens",
            "Crop Top",
            "Tuxedo Jacket/Shirt + bow tie",
            "T-Shirt",
            "Jumper",
            "Trench Coat",
        ),
    ),
    "bottom_colour": (
        "pattern",
        (
            "Peach Velour",
            "Leopard Print",
            "Tartan",
            "Black Leather",
            "Blue Denim",
            "Grey",
        ),
    ),
    "bottom": (
        "bottom",
        (
            "Y Fronts",
            "Knee Length Skirt",
            "Knickerbockers",
            "Bell Bottomed Flares",
            "Cargo Pants",
            "Smart Trousers",
        ),
    ),
    "accessory": (
        "accessory",
        (
            "Pink Cowboy Hat",
            "Bejewelled Crown",
            "Badge that says BEAR 'N PROUD",
            "Tophat + Monocle",
            "Beautiful Blonde Wig",
            "Cool Shades",
        ),
    ),
}

#: No play state: Bear and Criminal are the sheet's own numbers, which the
#: pull reads as part of the build (there is no hit point to follow).
TRACKS: dict[str, int] = {}

#: How many relationships go into the biography, and how long each is.
RELATIONSHIPS_MAX = 50
RELATIONSHIPS_HEADING = "Relationships"
#: How much of the biography the module reads back (it cuts strings at 200
#: unless a path says more).
BIOGRAPHY_MAX = 8000
MAX_PROJECTION_BYTES = 48 * 1024
NAME_MAX = 200

# ── What the module reads ────────────────────────────────────────────────────

ACTOR_PATHS: list[dict[str, Any]] = [
    {"path": "name"},
    {"path": "system.biography", "max": BIOGRAPHY_MAX},
    {"path": "system.stats.bear"},
    {"path": "system.stats.criminal"},
    {"path": "system.descriptor"},
    {"path": "system.bear-type"},
    {"path": "system.role"},
    {"path": "system.hat"},
    {"path": "system.hat2a"},
    {"path": "system.hat2b"},
] + [{"path": f"system.disguise.{key}"} for key, _ in DISGUISE.values()]


def build_request() -> dict[str, Any]:
    return {"paths": ACTOR_PATHS, "item_paths": [], "item_types": []}


def watch_request() -> dict[str, Any]:
    """Nothing is play state here, so the watch reads no play paths."""
    return {"paths": [], "item_paths": [], "item_types": []}


# ── Hats ─────────────────────────────────────────────────────────────────────


def _hat_key(text: str) -> str | None:
    """The system's key for one hat written by a person, or None."""
    plain = " ".join(re.sub(r"[-_]", " ", text).casefold().split())
    if not plain:
        return None
    for label, key in HATS.items():
        if plain in (label.casefold(), key.replace("-", " ")):
            return key
    return HAT_ALIASES.get(plain)


def hats_from_text(text: Any) -> tuple[str, str, str] | None:
    """``(hat, hat2a, hat2b)`` for the sheet's free-text hat, or None when it is
    not one of the system's hats. One hat is its key; "Fez and Crown" is
    ``roll-twice`` with the two. Matched whole, ignoring case."""
    if not isinstance(text, str) or not text.strip():
        return None
    one = _hat_key(text)
    if one is not None:
        return one, "", ""
    parts = re.split(r"\s+and\s+", text.strip(), flags=re.IGNORECASE)
    if len(parts) == 2:
        first, second = _hat_key(parts[0]), _hat_key(parts[1])
        if first and second:
            return ROLL_TWICE, first, second
    return None


def hat_text(hat: Any, hat2a: Any = None, hat2b: Any = None) -> str | None:
    """The sheet's hat text for the system's keys: a hat's label, or both of a
    Roll Twice's, joined by "and". None when there is none to say."""
    if hat == ROLL_TWICE:
        labels = [HAT_LABELS[k] for k in (hat2a, hat2b) if k in HAT_LABELS]
        return " and ".join(labels) or None
    return HAT_LABELS.get(hat) if isinstance(hat, str) else None


# ── Disguise ─────────────────────────────────────────────────────────────────


def disguise_index(field: str, value: Any) -> int:
    """The d6 result (1 to 6) of a sheet disguise choice; 0 for none."""
    choices = DISGUISE[field][1]
    return choices.index(value) + 1 if value in choices else 0


def disguise_choice(field: str, index: Any) -> str | None:
    """The sheet's choice for a d6 result; None for 0 (not rolled) or anything
    that is not 1 to 6."""
    n = _int(index)
    choices = DISGUISE[field][1]
    return choices[n - 1] if n is not None and 1 <= n <= len(choices) else None


# ── The biography ────────────────────────────────────────────────────────────

_HEADING = re.compile(
    rf"<h[1-6][^>]*>\s*{RELATIONSHIPS_HEADING}\s*</h[1-6]>", re.IGNORECASE
)


def strip_relationships(biography: str) -> str:
    """The biography without its Relationships section: everything from the
    heading on is cut, and the whitespace left before it. A biography with no
    such heading is returned as it is."""
    found = _HEADING.search(biography)
    return biography[: found.start()].rstrip() if found else biography


def relationships_html(rows: Any) -> str:
    """The section a send appends: the heading and a list, or "" when no row
    says anything. Names and notes are escaped; nothing else is HTML."""
    items: list[str] = []
    for row in (rows if isinstance(rows, list) else [])[:RELATIONSHIPS_MAX]:
        if not isinstance(row, Mapping):
            continue
        name = _text(row.get("name"), 100)
        note = _text(row.get("relationship"), 200)
        if name and note:
            items.append(
                f"<li><strong>{html.escape(name, quote=False)}</strong>: "
                f"{html.escape(note, quote=False)}</li>"
            )
        elif name or note:
            text = html.escape(name or note or "", quote=False)
            items.append(
                f"<li><strong>{text}</strong></li>" if name else f"<li>{text}</li>"
            )
    if not items:
        return ""
    return f"<h2>{RELATIONSHIPS_HEADING}</h2><ul>{''.join(items)}</ul>"


def with_relationships(biography: Any, section: str) -> str:
    """What the biography becomes on a send: the bear's own text (the GM's
    edits), then the section. The module does this on the actor; it is here so
    the round trip is tested."""
    base = biography if isinstance(biography, str) else ""
    return strip_relationships(base) + section


# ── Reading an actor: the build projection ───────────────────────────────────


def project_build(actor: Mapping[str, Any]) -> dict[str, Any]:
    """The build projection of a Honey Heist actor, in pf2e's shape
    (``{"scalars", "lists", "lores", "extras", "notes", "manual"}``), so the
    service's three-way read-in, hash and diff work unchanged. Scalars are the
    sheet's own paths and labels. Tolerant: a value of the wrong type is left
    out, never an error."""
    scalars: dict[str, Any] = {}
    notes: list[str] = []

    def put(path: str, value: Any) -> None:
        if value is not None:
            scalars[path] = value

    put("name", _text(actor.get("name")))
    for path, key, table in (
        ("descriptor", "descriptor", DESCRIPTORS),
        ("kind", "bear-type", KINDS),
        ("role", "role", ROLES),
    ):
        value = _get(actor, f"system.{key}")
        label = next((k for k, v in table.items() if v == value), None)
        put(path, label)
    put(
        "hat",
        hat_text(
            _get(actor, "system.hat"),
            _get(actor, "system.hat2a"),
            _get(actor, "system.hat2b"),
        ),
    )

    bear = _int(_get(actor, "system.stats.bear"))
    if bear is not None and 0 <= bear <= STAT_TOTAL:
        put("bear", bear)
        criminal = _int(_get(actor, "system.stats.criminal"))
        # The sheet works Criminal out from Bear, so only Bear is read; a
        # Foundry that disagrees is said, not read in.
        if criminal is not None and bear + criminal != STAT_TOTAL:
            notes.append(
                f"Bear and Criminal add up to {bear + criminal} in Foundry, "
                f"not {STAT_TOTAL}. Criminal is worked out from Bear here."
            )
    for field, (key, _choices) in DISGUISE.items():
        put(
            f"disguise.{field}",
            disguise_choice(field, _get(actor, f"system.disguise.{key}")),
        )

    extras: dict[str, Any] = {}
    biography = _get(actor, "system.biography")
    if isinstance(biography, str):
        # What the GM wrote, without the section a send appended. Kept beside
        # the build, not in it: the sheet has no field for it.
        extras["biography"] = strip_relationships(biography)
    return {
        "v": 1,
        "system": SYSTEM_KEY,
        "manual": False,
        "scalars": dict(sorted(scalars.items())),
        "lists": {},
        "lores": [],
        "extras": extras,
        "notes": notes[:40],
    }


def play_state(actor: Mapping[str, Any]) -> dict[str, Any]:
    """Honey Heist has no play state to pull: no hit points, slots or
    conditions. Bear and Criminal are read as the build."""
    return {}


# ── The documents Wayside Table sends ──────────────────────────────────────────


def character_payload(
    *,
    link: str,
    data: Mapping[str, Any],
    rows: list[Mapping[str, Any]] | None = None,
    create: bool,
    **_unused: Any,
) -> dict[str, Any]:
    """The ``create_character`` / ``update_character`` payload for a Honey
    Heist sheet. ``rows`` (a 5e sheet's compendium rows) is not used: this
    sheet has none."""
    name = _text(data.get("name")) or "Unnamed"
    system: dict[str, Any] = {}
    bear = _int(data.get("bear"))
    if bear is None:
        bear = DEFAULT_BEAR
    bear = max(0, min(bear, STAT_TOTAL))
    _set(system, "stats.bear", bear)
    _set(system, "stats.criminal", STAT_TOTAL - bear)
    for path, key, table in (
        ("descriptor", "descriptor", DESCRIPTORS),
        ("kind", "bear-type", KINDS),
        ("role", "role", ROLES),
    ):
        _set(system, key, table.get(str(data.get(path) or ""), ""))

    notes: list[dict[str, Any]] = []
    typed = data.get("hat")
    hats = hats_from_text(typed)
    if hats is None:
        hats = ("", "", "")
        text = _text(typed)
        if text:
            # Wayside Table keeps what Foundry has no hat for.
            notes.append({"kind": "hat_not_sent", "text": text})
    for key, value in zip(("hat", "hat2a", "hat2b"), hats):
        _set(system, key, value)

    # With no outfit chosen at all, Foundry's own rolls are left as they are:
    # the sheet keeps its disguise behind a campaign option, so an empty
    # outfit may only mean the option is off.
    picked = {f: disguise_index(f, data.get(f"disguise.{f}")) for f in DISGUISE}
    if any(picked.values()):
        for field, index in picked.items():
            _set(system, f"disguise.{DISGUISE[field][0]}", index)

    document: dict[str, Any] = {
        "name": name,
        "system": system,
        "flags": {"quest-board": {"link": link}},
    }
    if create:
        document["type"] = "character"
    payload: dict[str, Any] = {
        "system": SYSTEM_KEY,
        "document": document,
        # The module appends this to the actor's own biography, and replaces
        # a section a send made before.
        "biography": {"relationships": relationships_html(data.get("relationships"))},
        "class": None,
        "items": [],
        "keep": [],
        "skipped": [],
    }
    if notes:
        payload["report_notes"] = notes
    return payload


# ── The sheet in the projection's shape ──────────────────────────────────────


def sheet_projection(
    data: Mapping[str, Any], entries: list[Mapping[str, Any]] | None = None
) -> dict[str, Any]:
    """The sheet in the projection's shape, for "Foundry will change": what a
    send would leave on the actor, in the sheet's own labels."""
    scalars: dict[str, Any] = {}
    name = _text(data.get("name"))
    if name:
        scalars["name"] = name
    for path, table in (
        ("descriptor", DESCRIPTORS),
        ("kind", KINDS),
        ("role", ROLES),
    ):
        if data.get(path) in table:
            scalars[path] = data[path]
    hats = hats_from_text(data.get("hat"))
    text = hat_text(*hats) if hats else None
    if text:
        scalars["hat"] = text
    bear = _int(data.get("bear"))
    bear = DEFAULT_BEAR if bear is None else max(0, min(bear, STAT_TOTAL))
    scalars["bear"] = bear
    for field in DISGUISE:
        if disguise_index(field, data.get(f"disguise.{field}")):
            scalars[f"disguise.{field}"] = data[f"disguise.{field}"]
    return {"scalars": dict(sorted(scalars.items())), "lists": {}, "lores": []}


def what_a_send_changes(
    lines: list[dict[str, Any]], foundry_build: dict[str, Any]
) -> tuple[list[dict[str, Any]], list[str]]:
    """The first-link preview: "Keep Wayside Table's" writes every value above to
    the actor, and there is nothing it keeps back."""
    return list(lines), []


def compendium_for_item(source_ref: Mapping[str, Any] | None) -> dict[str, str] | None:
    """Honey Heist has no compendium rows."""
    return None


__all__ = [
    "SYSTEM_KEY",
    "FOUNDRY_SYSTEM_ID",
    "TRACKS",
    "build_hash",
    "build_request",
    "character_payload",
    "compendium_for_item",
    "diff_lines",
    "norm_name",
    "payload_hash",
    "play_state",
    "project_build",
    "sheet_projection",
    "validate_projection",
    "watch_request",
    "what_a_send_changes",
]
