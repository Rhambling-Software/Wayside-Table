"""Reading the parts of ``data.json`` that are stored as they are written
(#991): a quest's details and a sheet.

``data.json`` is text anyone can edit, and these two sections are the first
whose values go into the database nearly as they arrive: a sheet's ``data``
is one JSONB column. So before anything is written, what the file holds is
checked for the three things that would otherwise be a 500 at the INSERT or,
worse, at the first read afterwards:

* **a shape that is not the one the readers expect** (a list where a row is
  an object, a number where a name is text): :func:`obj`, :func:`rows`,
  :func:`text` and their kin, each raising :class:`Refused` with words that
  say which page and which part;
* **text PostgreSQL cannot hold** (a NUL, half of a surrogate pair) and
  **numbers JSON cannot** (``NaN``, ``Infinity``, which Python's parser
  takes): :func:`check`;
* **nesting deep enough to exhaust the stack** of whatever walks it later.

:class:`Refused` is turned into the import's ordinary refusal (a 422 with
``{"detail": …}``) by ``import_service``.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any

#: A definition is at most this deep (``app.sheets.validator``); nothing a
#: sheet holds under one is deeper.
MAX_DEPTH = 64


class Refused(Exception):
    """A part of the file that cannot be imported. The message is the one the
    person importing reads."""


def parse_time(value: Any) -> datetime | None:
    """A time as an export writes it, in UTC; None for anything else. One
    with no zone is UTC, and one that UTC cannot hold is no time."""
    if not isinstance(value, str):
        return None
    try:
        at = datetime.fromisoformat(value.rstrip("Z"))
        if at.tzinfo is None:
            at = at.replace(tzinfo=timezone.utc)
        return at.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None


def check(value: Any, what: str) -> None:
    """Refuse *value* (anything ``json.loads`` gave) if the database could
    not hold it. Walks without recursing: the depth is the thing in doubt."""
    stack: list[tuple[Any, int]] = [(value, 0)]
    while stack:
        item, depth = stack.pop()
        if depth > MAX_DEPTH:
            raise Refused(f"{what} is nested too deeply.")
        if isinstance(item, str):
            _text_ok(item, what)
        elif isinstance(item, float):
            if not math.isfinite(item):
                raise Refused(f"{what} holds a number that is not one.")
        elif isinstance(item, dict):
            for key, inner in item.items():
                _text_ok(str(key), what)
                stack.append((inner, depth + 1))
        elif isinstance(item, list):
            stack.extend((inner, depth + 1) for inner in item)


def _text_ok(value: str, what: str) -> None:
    if "\x00" in value:
        raise Refused(f"{what} holds text with a NUL character in it.")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise Refused(f"{what} holds text that is not valid Unicode.") from None


def obj(value: Any, what: str) -> dict:
    if not isinstance(value, dict):
        raise Refused(f"{what} must be an object.")
    return value


def opt_obj(value: Any, what: str) -> dict | None:
    return None if value is None else obj(value, what)


def rows(value: Any, what: str) -> list[dict]:
    """A list of objects; a missing one is empty."""
    if value is None:
        return []
    if not isinstance(value, list):
        raise Refused(f"{what} must be a list.")
    for row in value:
        if not isinstance(row, dict):
            raise Refused(f"Every row of {what} must be an object.")
    return value


def text(value: Any, what: str) -> str:
    if not isinstance(value, str):
        raise Refused(f"{what} must be text.")
    return value


def opt_text(value: Any, what: str) -> str | None:
    return None if value is None else text(value, what)


def flag(value: Any, what: str) -> bool:
    if not isinstance(value, bool):
        raise Refused(f"{what} must be true or false.")
    return value


def whole(value: Any, what: str) -> int:
    """A whole number. ``True`` is an ``int`` to Python and never one here."""
    if not isinstance(value, int) or isinstance(value, bool):
        raise Refused(f"{what} must be a whole number.")
    return value


def key(value: Any) -> str | None:
    """A reference as the file's maps are keyed: a string, or no reference.
    A key that is neither text nor a number names nothing."""
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        return None
    return str(value)
