"""Dice for generators — creation and levelling only (D85; contract §3.4).

Never used during play: the sheet shows static numbers and rolls nothing. A
generator's ``expr`` (``4d6kh3``, ``1d8 + @abilities.con.mod``) has its
``@paths`` substituted with numbers first, then is parsed with the grammar::

    expr := term ( ("+" | "-" | "*") term )*
    term := INT? "d" INT ( ("kh" | "kl" | "dh" | "dl") INT )?  |  "-"? INT

``*`` binds tighter than ``+``/``-``. ``kh N`` keeps the highest N dice,
``kl N`` the lowest, ``dh N`` drops the highest N, ``dl N`` the lowest.
Every die is recorded, dropped ones with ``dropped: true``; among equal
values the earlier die is the one dropped. The RNG is
``secrets.SystemRandom`` unless a test injects one (anything with
``randint(a, b)``).
"""

from __future__ import annotations

import math
import re
import secrets
from collections.abc import Callable
from typing import Any, Protocol

from app.sheets.expr import is_number, round_half_away

MAX_DICE = 100
MAX_SIDES = 1000

_PATH = re.compile(r"@[A-Za-z0-9_$.]+(?:\[\*\][A-Za-z0-9_$.]*)*")
_TOKEN = re.compile(
    r"\s*(?:(?P<dice>[0-9]*d[0-9]+(?:(?:kh|kl|dh|dl)[0-9]+)?)|(?P<int>[0-9]+)|(?P<op>[-+*]))"
)
_DICE = re.compile(
    r"(?P<count>[0-9]*)d(?P<sides>[0-9]+)(?:(?P<keep>kh|kl|dh|dl)(?P<n>[0-9]+))?"
)


class RNG(Protocol):
    def randint(self, a: int, b: int) -> int: ...


class DiceError(ValueError):
    def __init__(self, message: str, at: int = 0):
        super().__init__(message)
        self.code = "dice"
        self.message = message
        self.at = at


def substitute(expr: str, resolve: Callable[[str], Any] | None) -> str:
    """Replace every ``@path`` with its integer value (null/non-numbers -> 0,
    fractions rounded half away from zero). Negative values are written as
    ``-n`` so ``1d8 + @con`` with con -1 reads ``1d8 + -1``."""

    def repl(m: re.Match) -> str:
        value = resolve(m.group(0)[1:]) if resolve else None
        if value is True:
            value = 1
        if not is_number(value) or not math.isfinite(value):
            value = 0
        return str(int(round_half_away(float(value))))

    return _PATH.sub(repl, expr)


def _tokens(text: str) -> list[tuple[str, str, int]]:
    out: list[tuple[str, str, int]] = []
    i = 0
    n = len(text)
    while i < n:
        if text[i].isspace():
            i += 1
            continue
        m = _TOKEN.match(text, i)
        if not m or m.end() == i:
            raise DiceError(f"unexpected '{text[i]}'", i)
        kind = m.lastgroup
        assert kind is not None
        start = m.start(kind)
        out.append((kind, m.group(kind), start))
        i = m.end()
    return out


def parse(text: str) -> list[tuple[str, Any]]:
    """Parse a substituted dice expression into ``[(op, term), ...]`` where
    op is the operator before the term ("+" for the first). Raises
    ``DiceError``."""
    tokens = _tokens(text)
    if not tokens:
        raise DiceError("empty dice expression", 0)
    out: list[tuple[str, Any]] = []
    i = 0
    op = "+"
    while True:
        negative = False
        if i < len(tokens) and tokens[i][0] == "op" and tokens[i][1] == "-":
            negative = True
            i += 1
        if i >= len(tokens):
            raise DiceError("expected a number or dice", len(text))
        kind, value, at = tokens[i]
        if kind == "int":
            out.append((op, ("int", -int(value) if negative else int(value))))
        elif kind == "dice" and not negative:
            m = _DICE.fullmatch(value)
            assert m is not None
            count = int(m.group("count") or 1)
            sides = int(m.group("sides"))
            keep = m.group("keep")
            keep_n = int(m.group("n")) if keep else None
            if count < 1 or count > MAX_DICE:
                raise DiceError(f"between 1 and {MAX_DICE} dice", at)
            if sides < 1 or sides > MAX_SIDES:
                raise DiceError(f"a die has between 1 and {MAX_SIDES} sides", at)
            if keep_n is not None and keep_n > count:
                raise DiceError(f"cannot keep or drop {keep_n} of {count} dice", at)
            out.append((op, ("dice", value, count, sides, keep, keep_n)))
        else:
            raise DiceError("expected a number or dice", at)
        i += 1
        if i >= len(tokens):
            return out
        kind, value, at = tokens[i]
        if kind != "op":
            raise DiceError(f"expected +, - or * before '{value}'", at)
        op = value
        i += 1


def validate(expr: str) -> DiceError | None:
    """Is ``expr`` a well-formed dice expression once its paths are numbers?"""
    try:
        parse(substitute(expr, lambda _p: 1))
    except DiceError as exc:
        return exc
    return None


def _roll_term(term: tuple, rng: RNG) -> dict[str, Any]:
    _, notation, count, sides, keep, keep_n = term
    values = [rng.randint(1, sides) for _ in range(count)]
    order = sorted(
        range(count), key=lambda i: (values[i], i)
    )  # low -> high, earlier first
    dropped: set[int] = set()
    if keep == "kh":
        dropped = set(order[: count - keep_n])
    elif keep == "kl":
        dropped = set(
            sorted(range(count), key=lambda i: (-values[i], i))[: count - keep_n]
        )
    elif keep == "dl":
        dropped = set(order[:keep_n])
    elif keep == "dh":
        dropped = set(sorted(range(count), key=lambda i: (-values[i], i))[:keep_n])
    dice = [{"value": v, "dropped": i in dropped} for i, v in enumerate(values)]
    total = sum(v for i, v in enumerate(values) if i not in dropped)
    return {"kind": "dice", "notation": notation, "dice": dice, "total": total}


def roll(
    expr: str,
    *,
    rng: RNG | None = None,
    resolve: Callable[[str], Any] | None = None,
) -> dict[str, Any]:
    """Roll ``expr``. Returns ``{"expr", "resolved", "total", "terms"}``
    where each term is ``{"op", "kind": "dice", "notation", "dice": [{"value",
    "dropped"}], "total"}`` or ``{"op", "kind": "number", "value"}``."""
    rng = rng or secrets.SystemRandom()
    resolved = substitute(expr, resolve)
    parsed = parse(resolved)
    terms: list[dict[str, Any]] = []
    for op, term in parsed:
        if term[0] == "int":
            terms.append({"op": op, "kind": "number", "value": term[1]})
        else:
            terms.append({"op": op, **_roll_term(term, rng)})

    # Precedence: fold "*" runs first, then sum the +/- chunks.
    total = 0
    chunk: int | None = None
    chunk_sign = 1
    for t in terms:
        value = t["value"] if t["kind"] == "number" else t["total"]
        if t["op"] == "*" and chunk is not None:
            chunk *= value
            continue
        if chunk is not None:
            total += chunk_sign * chunk
        chunk_sign = -1 if t["op"] == "-" else 1
        chunk = value
    if chunk is not None:
        total += chunk_sign * chunk
    return {"expr": expr, "resolved": resolved, "total": total, "terms": terms}
