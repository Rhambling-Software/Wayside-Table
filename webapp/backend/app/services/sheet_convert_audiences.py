"""Who may see what, carried through a conversion to another system (#1704).

A sheet's audiences are kept by field ("Age: only me"). A conversion moves
values to fields with other names, so an audience kept only where the names
agree would leave a hidden value open to the party under its new name. Here
each new value takes the narrowest of its new field's own audience and those of
the old values it was made from. A value whose sources aren't known is treated
as made from everything the old sheet hid.

A character's player and the GMs read all of a character sheet, so "GMs only"
(what differing audiences come to) never hides a character from its player.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from app.services.audience_service import (
    AUDIENCE_CHOSEN,
    AUDIENCE_GM,
    AUDIENCE_MINE,
    AUDIENCE_PARTY,
    AUDIENCE_TABLE,
    Audience,
    Roster,
    audience_to_json,
)
from app.services.sheet_projection import GM_ONLY
from app.services.sheet_service import Ctx

#: Narrowest first, for audiences that reach the same people today.
_ORDER = (
    AUDIENCE_GM,
    AUDIENCE_MINE,
    AUDIENCE_CHOSEN,
    AUDIENCE_PARTY,
    AUDIENCE_TABLE,
)


def narrowest(roster: Roster, audiences: Iterable[Audience]) -> Audience:
    """The one of *audiences* that reaches nobody any other doesn't, or GMs
    only when there is none."""
    found = sorted(audiences, key=lambda a: _ORDER.index(a.kind))
    for a in found:
        if all(roster.within(a, b) for b in found):
            return a
    return GM_ONLY


def known_keys(old: Ctx, keys: Any) -> list[str]:
    """Those of *keys* that name something on the old sheet; anything else (and
    anything that isn't a list) is dropped."""
    if not isinstance(keys, list):
        return []
    data = old.sheet.data or {}
    return [k for k in keys if isinstance(k, str) and (k in old.fields or k in data)]


def carry(
    old: Ctx,
    target: Ctx,
    kept: Mapping[str, Any],
    sources: Mapping[str, list[list[str]]],
) -> dict[str, Any]:
    """The audiences the new sheet needs beyond *kept* (the old ones whose
    field or group it has too): ``{path: stored audience}``. *sources* has, for
    each new path, the old keys each thing placed there was made from; an empty
    list is "not known"."""
    before, after = old.visibility(), target.visibility(kept)
    chosen = [k for k in before.stored if k != "*"]

    def of(key: str) -> list[Audience]:
        # A list's own audience, and those of its columns.
        inside = [k for k in chosen if k.startswith(f"{key}[")]
        inside += [
            gid
            for gid, specs in before.groups
            if gid in before.stored and any(s.startswith(f"{key}[") for s in specs)
        ]
        return [before.audience(k) for k in (key, *inside)]

    out: dict[str, Any] = {}
    for path, made_from in sources.items():
        own = after.audience(path)
        found = [own]
        for keys in made_from:
            for key in known_keys(old, keys) or chosen:
                found += of(key)
        narrow = narrowest(target.roster, found)
        if narrow != own:
            out[path] = audience_to_json(narrow)
    return out
