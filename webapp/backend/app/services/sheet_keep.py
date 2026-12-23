"""What a sheet keeps when part of it is replaced (#1708).

A save sends a whole list, and "Put back" a whole version, as it was when the
page was read or the version was made. What has happened at the table since is
not in it: a use spent, a spell cast, a rest taken, an audience narrowed. These
say what carries over. Pure: no database.
"""

from __future__ import annotations

import copy
import uuid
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
    audience_from_json,
    audience_to_json,
)
from app.services.sheet_projection import GM_ONLY, KIND_DEFAULT, Visibility
from app.sheets.validator import row_columns

# ── Rows ─────────────────────────────────────────────────────────────────────


def row_name(row: Any) -> str:
    if not isinstance(row, Mapping):
        return ""
    return str(row.get("name") or row.get("label") or "").strip().casefold()


def match_rows(new: list, old: list, hot: Iterable[str]) -> list[int | None]:
    """For each row of *new*, the index of the row of *old* it is, or None.

    A ``rows`` list has no ids, so a row is the one that says the same (its
    *hot* columns aside), then the one with the same name, then, in a list as
    long as it was, the one in the same place (a row renamed).
    """
    hot = set(hot)

    def cold(row: Any) -> Any:
        if not isinstance(row, Mapping):
            return row
        return {k: v for k, v in row.items() if k not in hot and v is not None}

    found: list[int | None] = [None] * len(new)
    free = set(range(len(old)))

    def take(same) -> None:
        # The same place first, so that of two rows alike each keeps its own.
        for i in range(len(new)):
            if found[i] is None and i in free and same(new[i], old[i]):
                found[i] = i
                free.discard(i)
        for i in range(len(new)):
            if found[i] is None:
                j = next((j for j in sorted(free) if same(new[i], old[j])), None)
                if j is not None:
                    found[i] = j
                    free.discard(j)

    take(lambda a, b: cold(a) == cold(b))
    take(lambda a, b: bool(row_name(a)) and row_name(a) == row_name(b))
    if len(new) == len(old):
        for i in range(len(new)):
            if found[i] is None and i in free:
                found[i] = i
                free.discard(i)
    return found


def _carry(row: dict, was: Mapping, hot: Iterable[str]) -> None:
    for column in hot:
        if column in was:
            row[column] = copy.deepcopy(was[column])
        else:
            row.pop(column, None)


def keep_hot_rows(new: list, old: Any, hot: Iterable[str]) -> list:
    """*new* with the *hot* columns of the rows it shares with *old*."""
    if not isinstance(old, list):
        return new
    hot = set(hot)
    out = copy.deepcopy(new)
    for row, j in zip(out, match_rows(new, old, hot), strict=True):
        if j is not None and isinstance(row, dict) and isinstance(old[j], Mapping):
            _carry(row, old[j], hot)
    return out


def keep_hot_entries(
    new: list[dict], old: Iterable[Any], columns: Mapping[str, Iterable[str]]
) -> None:
    """The same for ``entries`` rows, which have ids. Changes *new*."""
    was = {str(r.get("id")): r for r in old if isinstance(r, Mapping)}
    for row in new:
        hot = columns.get(str(row.get("field")))
        then = was.get(str(row.get("id")))
        if hot and then is not None:
            fields = dict(row.get("fields") or {})
            _carry(fields, then.get("fields") or {}, hot)
            row["fields"] = fields


# ── Audiences ────────────────────────────────────────────────────────────────

#: Of two audiences that reach the same people today, the one that will reach
#: fewer tomorrow (a player who joins, a party that changes).
_NARROWEST = (
    AUDIENCE_GM,
    AUDIENCE_MINE,
    AUDIENCE_CHOSEN,
    AUDIENCE_PARTY,
    AUDIENCE_TABLE,
)


def _stays_within(a: Audience, b: Audience) -> bool:
    """Whether *a*, inside *b* today, stays there when a party changes or a
    character changes hands: it names its people, or *b* follows it."""
    return (
        b.kind == AUDIENCE_TABLE
        or a.kind in (AUDIENCE_GM, AUDIENCE_MINE)
        or (
            a.kind == AUDIENCE_CHOSEN
            and (
                not a.character_ids
                or (b.kind == AUDIENCE_CHOSEN and a.character_ids <= b.character_ids)
            )
        )
    )


def narrower(
    a: Audience, b: Audience, roster: Roster, nobody: Audience = GM_ONLY
) -> Audience:
    """The more private of two audiences: the one inside the other, or the
    people in both, by name, when neither is or when it is so only until a
    party changes (*nobody* when they share no player)."""
    if a == b:
        return a
    a_in_b = roster.within(a, b) and _stays_within(a, b)
    b_in_a = roster.within(b, a) and _stays_within(b, a)
    if a_in_b and b_in_a:

        def width(audience: Audience) -> tuple[int, int]:
            named = len(audience.user_ids) + len(audience.character_ids)
            return _NARROWEST.index(audience.kind), named

        return min(a, b, key=width)
    if a_in_b:
        return a
    if b_in_a:
        return b
    both = roster.members_of(a, b) - roster.gm_ids
    return Audience(AUDIENCE_CHOSEN, user_ids=both) if both else nobody


def _at(visibility: Visibility, key: str) -> Audience:
    """The audience a stored *key* (a field, a group, ``*``) has or falls to."""
    if key in visibility.fields or "[" in key or key == "conditions":
        return visibility.audience(key)
    stored = visibility.stored
    try:
        if key in stored:
            return audience_from_json(stored[key])
        if "*" in stored:
            return audience_from_json(stored["*"])
    except (ValueError, TypeError):
        return GM_ONLY
    return Audience(KIND_DEFAULT.get(visibility.entity_kind, AUDIENCE_GM))


def audience_columns(
    definition: Mapping[str, Any], fields: Mapping[str, Mapping[str, Any]]
) -> dict[str, list[str]]:
    """The columns of each list that can have an audience of their own."""
    out: dict[str, list[str]] = {}
    for path, spec in fields.items():
        if spec.get("type") == "rows":
            out[path] = list(row_columns(definition, spec))
        elif spec.get("type") == "derived_rows":
            out[path] = [str(c) for c in spec.get("columns") or []]
    return out


def narrower_visibility(
    then: Visibility,
    now: Visibility,
    columns: Mapping[str, Iterable[str]],
    roster: Roster,
    players: Iterable[uuid.UUID] = (),
) -> dict[str, dict]:
    """The ``field_visibility`` under which each field is as private as the
    more private of *then* and *now* (D408). *columns* are the lists' columns,
    which can have an audience of their own. The two may be of different
    versions of the rules; the answer is for *then*'s. *players* are who play the sheet:
    they read all of it whatever is said, and it is never GMs only (L5)."""
    own = frozenset(players)
    nobody = GM_ONLY
    if len(own) == 1:
        nobody = Audience(AUDIENCE_MINE, user_id=next(iter(own)))
    elif own:
        nobody = Audience(AUDIENCE_CHOSEN, user_ids=own)

    def least(a: Audience, b: Audience) -> Audience:
        return narrower(a, b, roster, nobody)

    def wanted(key: str) -> Audience:
        return least(then.audience(key), now.audience(key))

    same_rules = then.fields == now.fields and then.groups == now.groups
    if same_rules and then.stored == now.stored:
        return copy.deepcopy(then.stored)
    # What was said of a group stays said of the group …
    out: dict[str, dict] = {
        key: audience_to_json(least(_at(then, key), _at(now, key)))
        for key in {**then.stored, **now.stored}
    }

    def merged() -> Visibility:
        return Visibility(then.entity_kind, then.fields, then.groups, out)

    # … and a field its groups don't settle (two groups hold it, or it has a
    # default of its own) is said by itself.
    said = merged()
    for path in [*then.fields, "conditions"]:
        want = wanted(path)
        # A resource's maximum can be in a group its current value isn't in,
        # and is only ever said through the field.
        top = f"{path}.max"
        if least(said.audience(top), wanted(top)) != said.audience(top):
            want = least(want, wanted(top))
        if said.audience(path) != want or want != wanted(path):
            out[path] = audience_to_json(want)
    said = merged()
    for path, cols in columns.items():
        for col in cols:
            key = f"{path}[0].{col}"
            want = wanted(key)
            if said.audience(key) != want:
                out[f"{path}[*].{col}"] = audience_to_json(want)
    return out
