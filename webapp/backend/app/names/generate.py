"""Drawing a set of names (#1257): n names, no repeats, none already offered."""

import random
import re
from collections.abc import Iterable

from app.names.catalog import STYLE_ROWS
from app.names.engine import MAKERS, Gen
from app.names.filters import ok
from app.names.readings import reading_of, wanted

#: id → (label, kind, blurb), in the catalogue's order.
STYLES: dict[str, tuple[str, str, str]] = {
    sid: (label, kind, blurb) for sid, label, kind, blurb in STYLE_ROWS
}

_MAX_TRIES = 4000
_VARIETY_TRIES = 3000


def name_key(name: str) -> str:
    """A name as compared for "have we offered this": case-folded, punctuation
    gone, runs of space collapsed."""
    s = re.sub(r"[^\w\s]", "", name.casefold())
    return re.sub(r"\s+", " ", s).strip()


def generate(
    style: str,
    n: int = 10,
    *,
    rng: random.Random,
    exclude: Iterable[str] = (),
    place: str | None = None,
    reading: str | None = None,
    family: str | None = None,
) -> list[str]:
    """Up to *n* names of *style*.

    No two share a first letter or the last three letters of their first word
    where that can be helped (the rule is dropped after a few thousand tries,
    never the no-repeat rule); none repeats or is in *exclude*, compared by
    :func:`name_key`. *place* is the place a pattern that names one (a guild's
    town, a house's seat, a company's region) should use; with none it makes
    its own. Returns fewer than *n* only if the style is truly exhausted.

    *reading* (#1376) holds a person style's given names to how they
    conventionally read: ``feminine``, ``masculine``, ``either`` or ``any``
    (:mod:`app.names.readings`). *family* is the person's family word
    (``she``, ``he`` or ``neutral``, from their pronouns,
    :func:`app.names.pronouns.family_of`), for a name that carries one
    (Northmarch's -sson, -sdottir, -sbur). With neither, a draw is exactly what
    it was before.
    """
    if style not in MAKERS or style not in STYLES:
        raise ValueError(f"Unknown name style: {style}")
    kind = STYLES[style][1]
    make = MAKERS[style]
    g = Gen(rng, place, family=family)
    hold = wanted(style, reading)
    taken = {name_key(x) for x in exclude}
    supplied = g.supplied_place
    out: list[str] = []
    firsts: set[str] = set()
    ends: set[str] = set()
    # A held reading keeps only some draws, and its endings are few by design,
    # so it gets more tries and its variety rule asks only for a new first
    # letter (#1376). Without one, both are as they always were.
    max_tries = _MAX_TRIES if hold is None else _MAX_TRIES * 5
    for tries in range(1, max_tries + 1):
        if len(out) >= n:
            break
        name = make(g)
        if not name:
            continue
        # A place the GM supplied is theirs: it is not held to the filters.
        checked = name.replace(supplied, "") if supplied else name
        if not ok(checked, kind):
            continue
        if hold is not None and reading_of(style, name) != hold:
            continue
        key = name_key(name)
        if key in taken:
            continue
        # What every name of a style opens with says nothing about it. "House"
        # left in place made the rule below impossible to meet for a noble
        # house, so each set spent every try on it (#1601).
        core = re.sub(r"^(?:The|House) ", "", name)
        first = core[:1].lower()
        end = core.split(" ")[0][-3:].lower()
        if tries < _VARIETY_TRIES and (
            first in firsts or (hold is None and end in ends)
        ):
            continue
        firsts.add(first)
        ends.add(end)
        taken.add(key)
        out.append(name)
    return out
