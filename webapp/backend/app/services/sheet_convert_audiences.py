"""Who may see what, carried through a conversion to another system (#1704).

A sheet's audiences are kept by field ("Age: only me"). A conversion moves
values to fields with other names, so an audience kept only where the names
agree would leave a hidden value open to the party under its new name. Here
each new value takes the narrowest of its new field's own audience and those of
the old values it was made from. A value whose sources aren't known is treated
as made from everything the old sheet hid. A list the new sheet works out from
another ("Strikes", from the inventory) repeats its names and text, so it is
never more open than that list.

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
from app.services.sheet_projection import GM_ONLY, Visibility
from app.services.sheet_service import Ctx

_LISTS = ("rows", "entries", "derived_rows")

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


def _hidden_keys(old: Ctx, visibility: Visibility) -> list[str]:
    """The old sheet's keys whose audience may differ from the rest of it: the
    whole sheet's own (``*``), those somebody chose, and the filled-in fields
    the definition itself keeps from some readers (a "Private notes")."""
    data = old.sheet.data or {}
    by_definition = [k for k, spec in old.fields.items() if spec.get("audience")]
    return ["*", *visibility.stored, *(k for k in by_definition if data.get(k))]


def _with_columns(visibility: Visibility, key: str) -> list[Audience]:
    """The audience of *key* and, for a list, those chosen for its columns."""
    inside = [k for k in visibility.stored if k.startswith(f"{key}[")]
    inside += [
        gid
        for gid, specs in visibility.groups
        if gid in visibility.stored and any(s.startswith(f"{key}[") for s in specs)
    ]
    return [visibility.audience(k) for k in (key, *inside)]


def _carry_to_derived(target: Ctx, stored: dict[str, Any]) -> dict[str, Any]:
    """What the lists worked out from other lists need, given the audiences
    *stored* on the new sheet. In the order they are worked out, because one
    may be made from another (5e's attacks, from its weapons)."""
    out: dict[str, Any] = {}
    for path in target.cd.order:
        spec = target.fields.get(path) or {}
        if spec.get("type") != "derived_rows":
            continue
        visibility = target.visibility({**stored, **out})
        own = visibility.audience(path)
        found = [own]
        for source in dict.fromkeys(target.cd.deps[path]):
            if (target.fields.get(source) or {}).get("type") in _LISTS:
                found += _with_columns(visibility, source)
        narrow = narrowest(target.roster, found)
        if narrow != own:
            out[path] = audience_to_json(narrow)
    return out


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
    hidden = _hidden_keys(old, before)

    out: dict[str, Any] = {}
    for path, made_from in sources.items():
        own = after.audience(path)
        found = [own]
        for keys in made_from:
            for key in known_keys(old, keys) or hidden:
                found += _with_columns(before, key)
        narrow = narrowest(target.roster, found)
        if narrow != own:
            out[path] = audience_to_json(narrow)
    return {**out, **_carry_to_derived(target, {**kept, **out})}
