"""The sheet expression language (lane 11, #737; build contract §3.4).

One grammar, two implementations: this module and the browser's
``src/sheets/expr.js`` must agree on every case under
``app/sheets/conformance/expr/``. Nothing here uses ``eval``, regular
expressions turned into code, or any dependency, and evaluation is total:
an expression that parsed never raises while being evaluated.

Grammar (precedence low to high; binary operators left-associative;
comparison non-associative)::

    expr    := or
    or      := and ( "or" and )*
    and     := not ( "and" not )*
    not     := "not" not | cmp
    cmp     := add ( ("=="|"!="|"<"|"<="|">"|">=") add )?
    add     := mul ( ("+"|"-") mul )*
    mul     := unary ( ("*"|"/"|"%") unary )*
    unary   := ("-"|"+") unary | primary
    primary := NUMBER | STRING | "true" | "false" | "null" | PATH | LOCAL
             | IDENT "(" [ expr ( "," expr )* ] ")" | "(" expr ")"

The whole input is tokenized before parsing starts, so a lexical error
(an unknown character, an unterminated string, a dice term such as ``4d6``)
is reported even when a grammar error sits earlier in the text.

Values are numbers (IEEE-754 doubles), strings, booleans, ``null``, and
lists/objects (lists from ``[*]`` paths and ``derived_rows``; objects are
the rows inside them). The numeric rules — floored ``%``, round half away
from zero, ``x / 0 == 0``, ``null`` as 0 in arithmetic, every comparison
with ``null`` false — are spelled out on the helpers below; see also
``app/sheets/conformance/README.md``.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from typing import Any

MAX_LENGTH = 2000
MAX_DEPTH = 64
#: The most one evaluation of a sheet may do, and the longest text an
#: expression may make (#1707): a definition of a kilobyte could otherwise keep
#: the server busy for good. ``src/sheets/expr.js`` has the same two. A field
#: past either is a runtime error, as any other that can't be worked out.
MAX_WORK = 200_000
MAX_TEXT = 20_000

STAR = "[*]"
LOCAL_NAMES = ("row", "entry", "it")
ALL_LOCALS: frozenset[str] = frozenset(LOCAL_NAMES)
KEYWORDS = frozenset({"and", "or", "not", "true", "false", "null"})
COMPARISONS = ("==", "!=", "<", "<=", ">", ">=")

# The compile-time error codes (contract §3.4). The first six can come out of
# this module; the rest are the definition validator's.
ERROR_CODES = (
    "parse",
    "unknown_function",
    "arity",
    "dice_not_allowed",
    "bad_path",
    "not_a_rank",
    "unknown_table",
    "unknown_path",
    "cycle",
    "derivation_terms",
)

# name -> (fewest arguments, most arguments or None for "any number")
FUNCTIONS: dict[str, tuple[int, int | None]] = {
    "floor": (1, 1),
    "ceil": (1, 1),
    "abs": (1, 1),
    "round": (1, 1),
    "min": (1, None),
    "max": (1, None),
    "clamp": (3, 3),
    "if": (3, 3),
    "lookup": (2, 3),
    "step": (2, 2),
    "rank": (1, 2),
    "rank_name": (1, 2),
    "sum": (1, 2),
    "count": (1, 2),
    "any": (2, 2),
    "all": (2, 2),
    "has": (2, 2),
    "concat": (1, None),
    "str": (1, 1),
    "without_suffix": (2, 2),
    "signed": (1, 1),
    "first": (1, 1),
    "last": (1, 1),
    "join": (1, 2),
}
# The second argument of these is evaluated once per list element, with
# ``it``, ``row`` and ``entry`` bound to that element.
BINDING_FUNCTIONS = frozenset({"sum", "count", "any", "all"})

_SEG = re.compile(r"\$[A-Za-z_][A-Za-z0-9_]*|\$|[A-Za-z_][A-Za-z0-9_]*|[0-9]+")
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_NUMBER = re.compile(r"[0-9]+(?:\.[0-9]+)?")
_DICE_TAIL = re.compile(r"d[0-9]+(?:(?:kh|kl|dh|dl)[0-9]+)?")
_DICE_IDENT = re.compile(r"d[0-9]+(?:(?:kh|kl|dh|dl)[0-9]+)?")
_TEXT_SUBST = re.compile(r"\$([A-Za-z_][A-Za-z0-9_]*)?")
_ESCAPES = {"\\": "\\", '"': '"', "'": "'", "n": "\n"}
_WHITESPACE = " \t\r\n"


class ExprError(Exception):
    """A compile-time error: a code from ``ERROR_CODES``, a message, and the
    character offset into the expression it concerns."""

    def __init__(self, code: str, message: str, at: int = 0, path: str | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.at = at
        self.path = path
        # The name an unknown_function error is about (for did-you-mean).
        self.subject: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "at": self.at,
            "path": self.path,
        }

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"ExprError({self.code!r}, {self.message!r}, at={self.at})"


# ── Numbers, strings, truth ──────────────────────────────────────────────────


def is_number(value: Any) -> bool:
    """A number, not a boolean (``bool`` is an ``int`` in Python)."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def to_number(value: Any) -> float:
    """The arithmetic coercion: number -> itself, true/false -> 1/0,
    everything else (null, string, list, object) -> 0."""
    if value is True:
        return 1.0
    if value is False or value is None:
        return 0.0
    if isinstance(value, (int, float)):
        try:
            return float(value)
        except OverflowError:
            return math.inf
    return 0.0


def finite(value: float) -> float | None:
    """An arithmetic result that is not finite (overflow) becomes ``null``."""
    return value if math.isfinite(value) else None


def round_half_away(x: float) -> float:
    """``sign(x) * floor(abs(x) + 0.5)`` — never banker's rounding."""
    if not math.isfinite(x):
        return x
    return math.copysign(math.floor(abs(x) + 0.5), x)


def floored_mod(a: float, b: float) -> float | None:
    """``a - b * floor(a / b)``; ``a % 0`` is 0."""
    if b == 0:
        return 0.0
    q = a / b
    if not math.isfinite(q):
        return None
    return finite(a - b * math.floor(q))


def _round6(x: float) -> float:
    return math.copysign(math.floor(abs(x) * 1e6 + 0.5), x) / 1e6


def normalise(value: Any) -> Any:
    """Output normalisation: an integral number becomes an int, any other
    number is rounded half away from zero to 6 decimals, a non-finite
    number becomes null; lists and objects are normalised element-wise."""
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    if isinstance(value, (int, float)):
        x = to_number(value)
        if not math.isfinite(x):
            return None
        if x == math.floor(x):
            return int(x)
        r = _round6(x)
        if r == math.floor(r):
            return int(r)
        return r
    if isinstance(value, list):
        return [normalise(v) for v in value]
    if isinstance(value, Mapping):
        return {str(k): normalise(v) for k, v in value.items()}
    return None


def format_number(x: Any) -> str:
    """How a number becomes text (``str``, ``concat``, ``lookup`` keys):
    integral -> digits with no point; otherwise rounded to 6 decimals with
    trailing zeros dropped (never exponent notation)."""
    n = normalise(x)
    if n is None:
        return ""
    if isinstance(n, int):
        return str(n)
    return f"{n:.6f}".rstrip("0").rstrip(".")


def to_text(value: Any) -> str:
    """The string coercion: null -> "", booleans -> "true"/"false",
    numbers per ``format_number``, lists and objects -> ""."""
    if value is None:
        return ""
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float)):
        return format_number(value)
    return ""


def truthy(value: Any) -> bool:
    """false, null, 0 and "" are false; everything else (including empty
    lists and objects) is true."""
    if value is None or value is False:
        return False
    if isinstance(value, str):
        return value != ""
    if is_number(value):
        return value != 0
    return True


def _kind(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, (int, float)):
        return "num"
    if isinstance(value, str):
        return "str"
    if isinstance(value, list):
        return "list"
    return "obj"


def compare(op: str, a: Any, b: Any) -> bool:
    """Comparison: any null side -> false (``!=`` too); different types ->
    false; numbers numerically; strings by code point; booleans support
    only ``==``/``!=``; lists and objects never compare."""
    ka, kb = _kind(a), _kind(b)
    if ka == "null" or kb == "null" or ka != kb:
        return False
    if ka == "bool":
        if op == "==":
            return a == b
        if op == "!=":
            return a != b
        return False
    if ka == "num":
        x, y = to_number(a), to_number(b)
    elif ka == "str":
        x, y = a, b
    else:
        return False
    if op == "==":
        return x == y
    if op == "!=":
        return x != y
    if op == "<":
        return x < y
    if op == "<=":
        return x <= y
    if op == ">":
        return x > y
    return x >= y


def lookup_key(value: Any) -> str | None:
    """A table key: numbers via ``format_number`` (so 2 and 2.0 are "2"),
    strings as they are, booleans "true"/"false", anything else none."""
    if value is None or isinstance(value, (list, dict)):
        return None
    return to_text(value)


def _nav(value: Any, seg: str) -> Any:
    if isinstance(value, Mapping):
        return value.get(seg)
    if isinstance(value, list) and seg.isascii() and seg.isdigit():
        i = int(seg)
        return value[i] if i < len(value) else None
    return None


def bind_element(element: Any) -> dict[str, Any]:
    """The locals for one list element: ``it`` is the element; for an
    entries row (an object with both ``fields`` and ``entry``) ``row`` is its
    sheet-owned ``fields`` and ``entry`` its effective entry fields; for any
    other object ``row`` is the object and ``entry`` null."""
    if isinstance(element, Mapping):
        if "fields" in element and "entry" in element:
            return {
                "it": element,
                "row": element.get("fields"),
                "entry": element.get("entry"),
            }
        return {"it": element, "row": element, "entry": None}
    return {"it": element, "row": None, "entry": None}


def as_list(value: Any) -> list:
    """A list argument: a list as it is, null as empty, anything else as a
    one-element list."""
    if isinstance(value, list):
        return value
    if value is None:
        return []
    return [value]


# ── Repeat templates ─────────────────────────────────────────────────────────


class RepeatBinding:
    """What ``$``, ``$label`` and ``$<param>`` mean inside one key of a
    ``repeat`` group. Substituted at compile time."""

    __slots__ = ("key", "label", "params")

    def __init__(
        self,
        key: str,
        label: str | None = None,
        params: Mapping[str, Any] | None = None,
    ):
        self.key = key
        self.label = label if label is not None else key
        self.params = dict(params or {})

    def lookup(self, name: str) -> str | None:
        if name == "":
            return self.key
        if name == "label":
            return self.label
        if name in self.params:
            value = self.params[name]
            return to_text(value)
        return None


def substitute_text(text: str, binding: RepeatBinding | None) -> str:
    """Text (labels, hints, selectors) inside a repeat template: ``$``,
    ``$label`` and ``$<param>`` are replaced; an unknown ``$name`` is left."""
    if binding is None or "$" not in text:
        return text

    def repl(m: re.Match) -> str:
        found = binding.lookup(m.group(1) or "")
        return m.group(0) if found is None else found

    return _TEXT_SUBST.sub(repl, text)


# ── Lexer ────────────────────────────────────────────────────────────────────


class Token:
    __slots__ = ("kind", "value", "at", "end")

    def __init__(self, kind: str, value: Any, at: int, end: int):
        self.kind = kind  # NUM STR IDENT PATH LOCAL OP EOF
        self.value = value
        self.at = at
        self.end = end

    def describe(self) -> str:
        if self.kind == "EOF":
            return "the end"
        if self.kind == "STR":
            return "a string"
        if self.kind in ("PATH", "LOCAL"):
            return "a path"
        return f"'{self.value}'"


def _seg(src: str, start: int, binding: RepeatBinding | None) -> tuple[str, int] | None:
    m = _SEG.match(src, start)
    if not m:
        return None
    text = m.group(0)
    if text.startswith("$"):
        if binding is None:
            raise ExprError(
                "bad_path",
                f"'{text}' only means something inside a repeat group",
                start,
            )
        found = binding.lookup(text[1:])
        if found is None:
            raise ExprError(
                "bad_path", f"the repeat group has no parameter '{text}'", start
            )
        return found, m.end()
    return text, m.end()


def tokenize(src: str, repeat: RepeatBinding | None = None) -> list[Token]:
    tokens: list[Token] = []
    i, n = 0, len(src)
    while i < n:
        c = src[i]
        if c in _WHITESPACE:
            i += 1
            continue
        if "0" <= c <= "9":
            m = _NUMBER.match(src, i)
            assert m is not None
            j = m.end()
            if _DICE_TAIL.match(src, j):
                raise ExprError(
                    "dice_not_allowed", "dice are rolled only by generators", i
                )
            tokens.append(Token("NUM", float(m.group(0)), i, j))
            i = j
            continue
        if c in "\"'":
            j = i + 1
            buf: list[str] = []
            while True:
                if j >= n:
                    raise ExprError("parse", "the string is never closed", i)
                ch = src[j]
                if ch == c:
                    j += 1
                    break
                if ch == "\\":
                    if j + 1 >= n:
                        raise ExprError("parse", "the string is never closed", i)
                    esc = src[j + 1]
                    if esc not in _ESCAPES:
                        raise ExprError("parse", f"unknown escape '\\{esc}'", j)
                    buf.append(_ESCAPES[esc])
                    j += 2
                    continue
                buf.append(ch)
                j += 1
            tokens.append(Token("STR", "".join(buf), i, j))
            i = j
            continue
        if c == "@":
            first = _seg(src, i + 1, repeat)
            if first is None:
                raise ExprError("parse", "expected a name after '@'", i + 1)
            segs = [first[0]]
            j = first[1]
            while j < n:
                if src[j] == ".":
                    nxt = _seg(src, j + 1, repeat)
                    if nxt is None:
                        raise ExprError("parse", "expected a name after '.'", j + 1)
                    segs.append(nxt[0])
                    j = nxt[1]
                elif src.startswith(STAR, j):
                    segs.append(STAR)
                    j += 3
                elif src[j] == "[":
                    raise ExprError("parse", "only '[*]' may follow a path", j)
                else:
                    break
            tokens.append(Token("PATH", tuple(segs), i, j))
            i = j
            continue
        m = _IDENT.match(src, i)
        if m:
            name = m.group(0)
            j = m.end()
            if name in LOCAL_NAMES:
                segs = []
                while j < n and src[j] == ".":
                    nxt = _seg(src, j + 1, repeat)
                    if nxt is None:
                        raise ExprError("parse", "expected a name after '.'", j + 1)
                    segs.append(nxt[0])
                    j = nxt[1]
                tokens.append(Token("LOCAL", (name, tuple(segs)), i, j))
            else:
                tokens.append(Token("IDENT", name, i, j))
            i = j
            continue
        two = src[i : i + 2]
        if two in ("==", "!=", "<=", ">="):
            tokens.append(Token("OP", two, i, i + 2))
            i += 2
            continue
        if c in "+-*/%(),<>":
            tokens.append(Token("OP", c, i, i + 1))
            i += 1
            continue
        raise ExprError("parse", f"unexpected character '{c}'", i)
    tokens.append(Token("EOF", None, n, n))
    return tokens


# ── What an evaluation may cost ──────────────────────────────────────────────


class TooMuchWork(Exception):
    """Past :data:`MAX_WORK` or :data:`MAX_TEXT`, by an environment's own
    ``work_left``. What evaluates (a sheet, :func:`evaluate_in_context`)
    catches it."""


def _spend(env: Any, steps: int) -> None:
    env.work_left -= steps
    if env.work_left < 0:
        raise TooMuchWork


def _made(env: Any, text: str) -> str:
    if len(text) > MAX_TEXT:
        raise TooMuchWork
    _spend(env, len(text) // 100)
    return text


# ── AST ──────────────────────────────────────────────────────────────────────


class Node:
    __slots__ = ("at", "paren")

    def ev(self, env: Any, loc: Mapping[str, Any] | None) -> Any:  # pragma: no cover
        raise NotImplementedError

    def children(self) -> tuple[Node, ...]:
        return ()


class Lit(Node):
    __slots__ = ("value",)

    def __init__(self, value: Any, at: int):
        self.value = value
        self.at = at
        self.paren = False

    def ev(self, env, loc):
        return self.value


class Path(Node):
    """``@a.b.c`` (a flat key) or ``@a.b[*].c`` (a list path)."""

    __slots__ = ("segs", "key", "star")

    def __init__(self, segs: tuple[str, ...], at: int):
        self.segs = segs
        self.at = at
        self.paren = False
        self.star = segs.index(STAR) if STAR in segs else -1
        head = segs if self.star < 0 else segs[: self.star]
        self.key = ".".join(head)

    @property
    def text(self) -> str:
        return render_path(self.segs)

    def ev(self, env, loc):
        segs = self.segs
        head = segs[0]
        if head == "tables":
            table = (env.tables or {}).get(segs[1])
            if not isinstance(table, Mapping):
                return None
            return table.get(".".join(segs[2:]))
        if head == "ext":
            return (env.ext or {}).get(".".join(segs[1:]))
        base = env.get(self.key)
        if self.star < 0:
            return base
        if not isinstance(base, list):
            return None
        cur = list(base)
        for seg in segs[self.star + 1 :]:
            _spend(env, len(cur))
            if seg == STAR:
                flat: list = []
                for x in cur:
                    if isinstance(x, list):
                        flat.extend(x)
                cur = flat
            else:
                cur = [_nav(x, seg) for x in cur]
        return cur


class Local(Node):
    __slots__ = ("name", "segs")

    def __init__(self, name: str, segs: tuple[str, ...], at: int):
        self.name = name
        self.segs = segs
        self.at = at
        self.paren = False

    def ev(self, env, loc):
        value = loc.get(self.name) if loc else None
        for seg in self.segs:
            value = _nav(value, seg)
        return value


class Unary(Node):
    __slots__ = ("op", "operand")

    def __init__(self, op: str, operand: Node, at: int):
        self.op = op
        self.operand = operand
        self.at = at
        self.paren = False

    def children(self):
        return (self.operand,)

    def ev(self, env, loc):
        x = to_number(self.operand.ev(env, loc))
        return finite(-x if self.op == "-" else x)


class Not(Node):
    __slots__ = ("operand",)

    def __init__(self, operand: Node, at: int):
        self.operand = operand
        self.at = at
        self.paren = False

    def children(self):
        return (self.operand,)

    def ev(self, env, loc):
        return not truthy(self.operand.ev(env, loc))


class Logic(Node):
    __slots__ = ("op", "left", "right")

    def __init__(self, op: str, left: Node, right: Node, at: int):
        self.op = op
        self.left = left
        self.right = right
        self.at = at
        self.paren = False

    def children(self):
        return (self.left, self.right)

    def ev(self, env, loc):
        # `a or b or c …` is left-deep; walk the spine iteratively so a long
        # chain cannot exhaust the stack.
        spine = []
        node: Node = self
        while isinstance(node, Logic):
            spine.append(node)
            node = node.left
        _spend(env, len(spine))
        acc = truthy(node.ev(env, loc))
        for link in reversed(spine):
            if link.op == "and":
                acc = acc and truthy(link.right.ev(env, loc))
            else:
                acc = acc or truthy(link.right.ev(env, loc))
        return acc


class Binary(Node):
    __slots__ = ("op", "left", "right")

    def __init__(self, op: str, left: Node, right: Node, at: int):
        self.op = op
        self.left = left
        self.right = right
        self.at = at
        self.paren = False

    def children(self):
        return (self.left, self.right)

    def ev(self, env, loc):
        # Left-deep chains (`1 + 2 + 3 …`) are folded iteratively.
        spine = []
        node: Node = self
        while isinstance(node, Binary):
            spine.append(node)
            node = node.left
        _spend(env, len(spine))
        acc = node.ev(env, loc)
        for link in reversed(spine):
            acc = binary_op(link.op, acc, link.right.ev(env, loc))
            if isinstance(acc, str):
                _made(env, acc)
        return acc


def binary_op(op: str, a: Any, b: Any) -> Any:
    if op in COMPARISONS:
        return compare(op, a, b)
    if op == "+" and isinstance(a, str) and isinstance(b, str):
        return a + b
    x, y = to_number(a), to_number(b)
    if op == "+":
        return finite(x + y)
    if op == "-":
        return finite(x - y)
    if op == "*":
        return finite(x * y)
    if op == "/":
        return 0.0 if y == 0 else finite(x / y)
    return floored_mod(x, y)


class Call(Node):
    __slots__ = ("name", "args")

    def __init__(self, name: str, args: list[Node], at: int):
        self.name = name
        self.args = args
        self.at = at
        self.paren = False

    def children(self):
        return tuple(self.args)

    def ev(self, env, loc):
        _spend(env, 1)
        return _CALLS[self.name](self, env, loc)


def render_path(segs: tuple[str, ...]) -> str:
    out = "@"
    for i, seg in enumerate(segs):
        if seg == STAR:
            out += STAR
        else:
            out += ("." if i else "") + seg
    return out


# ── Functions ────────────────────────────────────────────────────────────────


def _numbers_of(values: list) -> list[float]:
    """min/max arguments: list arguments are flattened one level, nulls are
    ignored, everything else coerced to a number."""
    out: list[float] = []
    for v in values:
        items = v if isinstance(v, list) else [v]
        for item in items:
            if item is not None:
                out.append(to_number(item))
    return out


def _fn_min(call, env, loc):
    nums = _numbers_of([a.ev(env, loc) for a in call.args])
    return min(nums) if nums else None


def _fn_max(call, env, loc):
    nums = _numbers_of([a.ev(env, loc) for a in call.args])
    return max(nums) if nums else None


def _fn_clamp(call, env, loc):
    x, lo, hi = (a.ev(env, loc) for a in call.args)
    inner = _numbers_of([x, lo])
    low = max(inner) if inner else None
    outer = _numbers_of([low, hi])
    return min(outer) if outer else None


def _fn_floor(call, env, loc):
    x = to_number(call.args[0].ev(env, loc))
    return float(math.floor(x)) if math.isfinite(x) else None


def _fn_ceil(call, env, loc):
    x = to_number(call.args[0].ev(env, loc))
    return float(math.ceil(x)) if math.isfinite(x) else None


def _fn_abs(call, env, loc):
    return finite(abs(to_number(call.args[0].ev(env, loc))))


def _fn_round(call, env, loc):
    return finite(round_half_away(to_number(call.args[0].ev(env, loc))))


def _fn_if(call, env, loc):
    cond, then, other = call.args
    return then.ev(env, loc) if truthy(cond.ev(env, loc)) else other.ev(env, loc)


def _table(env, call) -> Mapping | None:
    table = (env.tables or {}).get(call.args[0].value)
    return table if isinstance(table, Mapping) else None


def _fn_lookup(call, env, loc):
    table = _table(env, call)
    key = lookup_key(call.args[1].ev(env, loc))
    if table is not None and key is not None and key in table:
        return table[key]
    return call.args[2].ev(env, loc) if len(call.args) == 3 else None


_NUMERIC_KEY = re.compile(r"-?[0-9]+(?:\.[0-9]+)?")


def _fn_step(call, env, loc):
    table = _table(env, call)
    raw = call.args[1].ev(env, loc)
    if table is None or raw is None:
        return None
    key = to_number(raw)
    best: float | None = None
    found = None
    for k, v in table.items():
        if not isinstance(k, str) or not _NUMERIC_KEY.fullmatch(k):
            continue
        kv = float(k)
        if kv <= key and (best is None or kv > best):
            best, found = kv, v
    return found


def _rank_ordinal(call, env, loc) -> tuple[Mapping | None, int | None]:
    arg = call.args[0]
    if len(call.args) == 2:
        scale_name = call.args[1].value
    else:
        scale_name = env.rank_scale(arg.key) if isinstance(arg, Path) else None
    scale = (env.scales or {}).get(scale_name) if scale_name is not None else None
    if not isinstance(scale, Mapping):
        return None, None
    value = arg.ev(env, loc)
    names = scale.get("names") or []
    if isinstance(value, str):
        return scale, names.index(value) if value in names else None
    # A non-finite number is not a rank (math.floor would raise on it).
    if (
        is_number(value)
        and math.isfinite(to_number(value))
        and value == math.floor(value)
        and value >= 0
    ):
        return scale, int(value)
    return scale, None


def _fn_rank(call, env, loc):
    scale, ordinal = _rank_ordinal(call, env, loc)
    if scale is None or ordinal is None:
        return None
    bonus = scale.get("bonus") or []
    return bonus[ordinal] if ordinal < len(bonus) else None


def _fn_rank_name(call, env, loc):
    scale, ordinal = _rank_ordinal(call, env, loc)
    if scale is None or ordinal is None:
        return None
    names = scale.get("names") or []
    return names[ordinal] if ordinal < len(names) else None


def _per_element(call, env, loc):
    items = as_list(call.args[0].ev(env, loc))
    _spend(env, len(items))
    if len(call.args) < 2:
        return [(item, item) for item in items]
    body = call.args[1]
    out = []
    for item in items:
        scope = dict(loc or {})
        scope.update(bind_element(item))
        out.append((item, body.ev(env, scope)))
    return out


def _fn_sum(call, env, loc):
    total = 0.0
    for _, v in _per_element(call, env, loc):
        total += to_number(v)
    return finite(total)


def _fn_count(call, env, loc):
    pairs = _per_element(call, env, loc)
    if len(call.args) < 2:
        return float(len(pairs))
    return float(sum(1 for _, v in pairs if truthy(v)))


def _fn_any(call, env, loc):
    return any(truthy(v) for _, v in _per_element(call, env, loc))


def _fn_all(call, env, loc):
    return all(truthy(v) for _, v in _per_element(call, env, loc))


def _fn_has(call, env, loc):
    kind = call.args[0].ev(env, loc)
    slug = call.args[1].ev(env, loc)
    if not isinstance(kind, str) or not isinstance(slug, str):
        return False
    return bool(env.has(kind, slug))


def _fn_concat(call, env, loc):
    return _made(env, "".join(to_text(a.ev(env, loc)) for a in call.args))


def _fn_str(call, env, loc):
    return to_text(call.args[0].ev(env, loc))


def _fn_without_suffix(call, env, loc):
    """The text without a closing word it already ends in (case aside), so a
    label that adds one ("Sailing" + " Lore") does not say it twice."""
    text = to_text(call.args[0].ev(env, loc))
    suffix = to_text(call.args[1].ev(env, loc))
    if suffix and text.lower().endswith(suffix.lower()) and len(text) > len(suffix):
        return text[: -len(suffix)].rstrip()
    return text


def _fn_signed(call, env, loc):
    value = call.args[0].ev(env, loc)
    if value is None:
        return ""
    x = to_number(value)
    if not math.isfinite(x):
        return ""
    text = format_number(x)
    return text if text.startswith("-") else "+" + text


def _fn_first(call, env, loc):
    """The first element of a list (null is an empty list, a non-list a
    one-element list); null when there is none."""
    items = as_list(call.args[0].ev(env, loc))
    return items[0] if items else None


def _fn_last(call, env, loc):
    items = as_list(call.args[0].ev(env, loc))
    return items[-1] if items else None


def _fn_join(call, env, loc):
    """The text of every non-null element, joined by ``sep`` (default
    ", "); null is an empty list, so ""."""
    items = as_list(call.args[0].ev(env, loc))
    sep = to_text(call.args[1].ev(env, loc)) if len(call.args) == 2 else ", "
    _spend(env, len(items))
    return _made(env, sep.join(to_text(item) for item in items if item is not None))


_CALLS = {
    "floor": _fn_floor,
    "ceil": _fn_ceil,
    "abs": _fn_abs,
    "round": _fn_round,
    "min": _fn_min,
    "max": _fn_max,
    "clamp": _fn_clamp,
    "if": _fn_if,
    "lookup": _fn_lookup,
    "step": _fn_step,
    "rank": _fn_rank,
    "rank_name": _fn_rank_name,
    "sum": _fn_sum,
    "count": _fn_count,
    "any": _fn_any,
    "all": _fn_all,
    "has": _fn_has,
    "concat": _fn_concat,
    "str": _fn_str,
    "without_suffix": _fn_without_suffix,
    "signed": _fn_signed,
    "first": _fn_first,
    "last": _fn_last,
    "join": _fn_join,
}


# ── Parser ───────────────────────────────────────────────────────────────────


class _Parser:
    def __init__(self, tokens: list[Token], bound: frozenset[str]):
        self.tokens = tokens
        self.i = 0
        self.bound = [bound]
        self.depth = 0

    def peek(self) -> Token:
        return self.tokens[self.i]

    def take(self) -> Token:
        tok = self.tokens[self.i]
        self.i += 1
        return tok

    def enter(self, at: int) -> None:
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise ExprError("parse", f"nested more than {MAX_DEPTH} deep", at)

    def leave(self) -> None:
        self.depth -= 1

    @staticmethod
    def is_op(tok: Token, *ops: str) -> bool:
        return tok.kind == "OP" and tok.value in ops

    @staticmethod
    def is_word(tok: Token, word: str) -> bool:
        return tok.kind == "IDENT" and tok.value == word

    def parse(self) -> Node:
        node = self.parse_or()
        tok = self.peek()
        if tok.kind != "EOF":
            raise ExprError("parse", f"unexpected {tok.describe()}", tok.at)
        return node

    def parse_or(self) -> Node:
        left = self.parse_and()
        while self.is_word(self.peek(), "or"):
            tok = self.take()
            left = Logic("or", left, self.parse_and(), tok.at)
        return left

    def parse_and(self) -> Node:
        left = self.parse_not()
        while self.is_word(self.peek(), "and"):
            tok = self.take()
            left = Logic("and", left, self.parse_not(), tok.at)
        return left

    def parse_not(self) -> Node:
        if self.is_word(self.peek(), "not"):
            tok = self.take()
            self.enter(tok.at)
            operand = self.parse_not()
            self.leave()
            return Not(operand, tok.at)
        return self.parse_cmp()

    def parse_cmp(self) -> Node:
        left = self.parse_add()
        tok = self.peek()
        if self.is_op(tok, *COMPARISONS):
            self.take()
            node = Binary(tok.value, left, self.parse_add(), tok.at)
            nxt = self.peek()
            if self.is_op(nxt, *COMPARISONS):
                raise ExprError("parse", "comparisons cannot be chained", nxt.at)
            return node
        return left

    def parse_add(self) -> Node:
        left = self.parse_mul()
        while self.is_op(self.peek(), "+", "-"):
            tok = self.take()
            left = Binary(tok.value, left, self.parse_mul(), tok.at)
        return left

    def parse_mul(self) -> Node:
        left = self.parse_unary()
        while self.is_op(self.peek(), "*", "/", "%"):
            tok = self.take()
            left = Binary(tok.value, left, self.parse_unary(), tok.at)
        return left

    def parse_unary(self) -> Node:
        tok = self.peek()
        if self.is_op(tok, "-", "+"):
            self.take()
            self.enter(tok.at)
            operand = self.parse_unary()
            self.leave()
            return Unary(tok.value, operand, tok.at)
        return self.parse_primary()

    def parse_primary(self) -> Node:
        tok = self.take()
        kind = tok.kind
        if kind == "NUM":
            return Lit(tok.value, tok.at)
        if kind == "STR":
            return Lit(tok.value, tok.at)
        if kind == "PATH":
            return _check_path(Path(tok.value, tok.at))
        if kind == "LOCAL":
            name, segs = tok.value
            if name not in self.bound[-1]:
                raise ExprError(
                    "bad_path",
                    f"'{name}' only means something inside a list function, a filter or a row",
                    tok.at,
                )
            return Local(name, segs, tok.at)
        if kind == "IDENT":
            word = tok.value
            if word == "true":
                return Lit(True, tok.at)
            if word == "false":
                return Lit(False, tok.at)
            if word == "null":
                return Lit(None, tok.at)
            if word in KEYWORDS:
                raise ExprError("parse", f"unexpected '{word}'", tok.at)
            if self.is_op(self.peek(), "("):
                return self.parse_call(tok)
            if _DICE_IDENT.fullmatch(word):
                raise ExprError(
                    "dice_not_allowed", "dice are rolled only by generators", tok.at
                )
            raise ExprError(
                "parse", f"unknown name '{word}' (paths start with @)", tok.at
            )
        if kind == "OP" and tok.value == "(":
            self.enter(tok.at)
            node = self.parse_or()
            close = self.take()
            if not self.is_op(close, ")"):
                raise ExprError(
                    "parse", f"expected ')' but found {close.describe()}", close.at
                )
            self.leave()
            node.paren = True
            return node
        if kind == "EOF":
            raise ExprError("parse", "expected a value", tok.at)
        raise ExprError("parse", f"expected a value but found {tok.describe()}", tok.at)

    def parse_call(self, name_tok: Token) -> Node:
        name = name_tok.value
        if name not in FUNCTIONS:
            exc = ExprError(
                "unknown_function", f"there is no function '{name}'", name_tok.at
            )
            exc.subject = name
            raise exc
        self.take()  # "("
        self.enter(name_tok.at)
        args: list[Node] = []
        if not self.is_op(self.peek(), ")"):
            while True:
                binds = name in BINDING_FUNCTIONS and len(args) == 1
                if binds:
                    self.bound.append(ALL_LOCALS)
                args.append(self.parse_or())
                if binds:
                    self.bound.pop()
                if self.is_op(self.peek(), ","):
                    self.take()
                    continue
                break
        close = self.take()
        if not self.is_op(close, ")"):
            raise ExprError(
                "parse", f"expected ',' or ')' but found {close.describe()}", close.at
            )
        self.leave()
        low, high = FUNCTIONS[name]
        if len(args) < low or (high is not None and len(args) > high):
            want = (
                str(low)
                if low == high
                else (f"{low} or more" if high is None else f"{low} to {high}")
            )
            raise ExprError(
                "arity",
                f"{name}() takes {want} arguments, not {len(args)}",
                name_tok.at,
            )
        if name in ("rank", "rank_name"):
            arg = args[0]
            if len(args) == 1 and not (isinstance(arg, Path) and arg.star < 0):
                raise ExprError(
                    "not_a_rank", f"{name}() takes a rank field's path", arg.at
                )
            if len(args) == 2 and not (
                isinstance(args[1], Lit) and isinstance(args[1].value, str)
            ):
                raise ExprError(
                    "not_a_rank",
                    f"{name}()'s second argument names a scale",
                    args[1].at,
                )
        if name in ("lookup", "step"):
            arg = args[0]
            if not (isinstance(arg, Lit) and isinstance(arg.value, str)):
                raise ExprError(
                    "unknown_table", f"{name}() names its table as a string", arg.at
                )
        return Call(name, args, name_tok.at)


def _check_path(path: Path) -> Path:
    segs = path.segs
    head = segs[0]
    if head == "tables" and (len(segs) < 3 or path.star >= 0):
        raise ExprError("bad_path", "a table path is @tables.<table>.<key>", path.at)
    if head == "ext" and (len(segs) < 2 or path.star >= 0):
        raise ExprError("bad_path", "an ext path is @ext.<name>", path.at)
    if head == "conditions" and (len(segs) != 3 or segs[2] != "value"):
        raise ExprError(
            "bad_path", "a condition path is @conditions.<slug>.value", path.at
        )
    if head == "entries" and (path.star == 1 or len(segs) < 2):
        raise ExprError("bad_path", "an entries path is @entries.<field>[*]…", path.at)
    return path


# ── Compiled expressions ─────────────────────────────────────────────────────


class Expr:
    """A parsed expression. ``evaluate`` never raises."""

    __slots__ = ("src", "ast", "bound")

    def __init__(self, src: str, ast: Node, bound: frozenset[str]):
        self.src = src
        self.ast = ast
        self.bound = bound

    def evaluate(self, env: Any, loc: Mapping[str, Any] | None = None) -> Any:
        return self.ast.ev(env, loc)

    def walk(self):
        """Every node, pre-order, left to right."""
        stack = [self.ast]
        while stack:
            node = stack.pop()
            yield node
            stack.extend(reversed(node.children()))

    def paths(self) -> list[Path]:
        return [n for n in self.walk() if isinstance(n, Path)]

    def calls(self, *names: str) -> list[Call]:
        return [
            n
            for n in self.walk()
            if isinstance(n, Call) and (not names or n.name in names)
        ]

    def terms(self) -> list[tuple[int, Node]]:
        """The top-level ``+``/``-`` terms as (sign, node): the terms a
        derivation names. A parenthesised sum is one term."""
        out: list[tuple[int, Node]] = []
        node = self.ast
        while isinstance(node, Binary) and node.op in ("+", "-") and not node.paren:
            out.append((1 if node.op == "+" else -1, node.right))
            node = node.left
        out.append((1, node))
        out.reverse()
        return out


def compile_expr(
    src: str | int | float,
    *,
    repeat: RepeatBinding | None = None,
    bound: frozenset[str] | set[str] = frozenset(),
) -> Expr:
    """Parse ``src``; raises ``ExprError`` (parse, unknown_function, arity,
    dice_not_allowed, bad_path, and the structural halves of not_a_rank and
    unknown_table)."""
    if isinstance(src, bool):
        src = "true" if src else "false"
    elif isinstance(src, (int, float)):
        src = format_number(src)
    if not isinstance(src, str):
        raise ExprError("parse", "an expression is a string", 0)
    if len(src) > MAX_LENGTH:
        raise ExprError("parse", f"longer than {MAX_LENGTH} characters", MAX_LENGTH)
    bound = frozenset(bound)
    tokens = tokenize(src, repeat)
    ast = _Parser(tokens, bound).parse()
    return Expr(src, ast, bound)


def check_names(
    expr: Expr,
    *,
    tables: Mapping[str, Any],
    rank_fields: Mapping[str, str],
    scales: Mapping[str, Any],
) -> list[ExprError]:
    """The name checks that need a definition (or a fixture context):
    tables named by ``lookup``/``step``/``@tables`` exist, ``rank(@p)``
    names a rank field, ``rank(x, "scale")`` a scale. Pre-order."""
    out: list[ExprError] = []
    for node in expr.walk():
        if (
            isinstance(node, Path)
            and node.segs[0] == "tables"
            and node.segs[1] not in tables
        ):
            out.append(
                ExprError(
                    "unknown_table", f"there is no table '{node.segs[1]}'", node.at
                )
            )
        elif isinstance(node, Call):
            if node.name in ("lookup", "step") and node.args[0].value not in tables:
                out.append(
                    ExprError(
                        "unknown_table",
                        f"there is no table '{node.args[0].value}'",
                        node.args[0].at,
                    )
                )
            elif node.name in ("rank", "rank_name"):
                if len(node.args) == 2:
                    if node.args[1].value not in scales:
                        out.append(
                            ExprError(
                                "not_a_rank",
                                f"there is no scale '{node.args[1].value}'",
                                node.args[1].at,
                            )
                        )
                elif node.args[0].key not in rank_fields:
                    out.append(
                        ExprError(
                            "not_a_rank",
                            f"{node.args[0].text} is not a rank field",
                            node.args[0].at,
                            path=node.args[0].text,
                        )
                    )
    return out


# ── A context for expression-level evaluation (the conformance fixtures) ────


class ContextEnv:
    """The environment of an expression-level fixture: ``data`` is a flat
    map of path -> value; ``tables``, ``scales``, ``ext`` as in a definition;
    ``fields`` declares rank fields (``{path: {"type": "rank", "scale": s}}``);
    ``has`` lists ``{kind, slug}`` pairs for ``has()``."""

    def __init__(self, context: Mapping[str, Any] | None):
        context = context or {}
        self.data = dict(context.get("data") or {})
        self.tables = dict(context.get("tables") or {})
        self.scales = dict(context.get("scales") or {})
        self.ext = dict(context.get("ext") or {})
        self.fields = dict(context.get("fields") or {})
        self._has = {(h.get("kind"), h.get("slug")) for h in context.get("has") or []}
        self.work_left = MAX_WORK

    def get(self, path: str) -> Any:
        return self.data.get(path)

    def rank_scale(self, path: str) -> str | None:
        spec = self.fields.get(path)
        if isinstance(spec, Mapping) and spec.get("type") == "rank":
            return spec.get("scale")
        return None

    def has(self, kind: str, slug: str) -> bool:
        return (kind, slug) in self._has

    def rank_fields(self) -> dict[str, str]:
        return {
            p: f.get("scale")
            for p, f in self.fields.items()
            if isinstance(f, Mapping) and f.get("type") == "rank"
        }


def evaluate_in_context(src: str, context: Mapping[str, Any] | None = None) -> Any:
    """Compile and evaluate one expression the way an expression fixture
    does; raises the first ``ExprError`` (compile errors, then name checks
    in pre-order). The result is normalised; None past the limits on work
    and text, as any other that can't be worked out."""
    context = context or {}
    env = ContextEnv(context)
    repeat = context.get("repeat")
    binding = (
        RepeatBinding(repeat["key"], repeat.get("label"), repeat.get("params"))
        if isinstance(repeat, Mapping)
        else None
    )
    locals_ = context.get("locals")
    bound = frozenset(k for k in (locals_ or {}) if k in ALL_LOCALS)
    expr = compile_expr(src, repeat=binding, bound=bound)
    problems = check_names(
        expr, tables=env.tables, rank_fields=env.rank_fields(), scales=env.scales
    )
    if problems:
        raise problems[0]
    try:
        return normalise(expr.evaluate(env, dict(locals_) if locals_ else None))
    except TooMuchWork:
        return None
