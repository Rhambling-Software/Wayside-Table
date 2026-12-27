"""The wiki's text: blocks in the body, and the one renderer (lane 8, #734).

Until lane 8 a page's body was public by design, and its secrets lived in two
other columns (``gm_notes``, ``player_private_notes``). Now the secrets are
**blocks inside the text** (IS-028, IS-127), so every path that hands a body,
or anything made from one, to someone must go through this module. A test
(``tests/wiki/test_body_readers.py``) lists the few places allowed to read the
stored text raw; everything else reads :func:`render_for`'s output.

The syntax (drawn in ``shared/wiki.js``'s ``blocks``)::

    :::gm
    Only the GMs read this.
    :::

    :::for Ossian Vale, Nix Tallow
    The GMs, and whoever plays Ossian Vale or Nix Tallow now.
    :::

    :::for @Priya
    The GMs and Priya, whichever character she plays (W13).
    :::

    :::party
    The GMs and the campaign's main party (D168: "the party" names one).
    :::

    :::party The Tuesday Watch
    The GMs and that party, by name (lane 8 PR 3).
    :::

A marker is any line whose first characters, after spaces, tabs or a
quotation's ``>``, are ``:::``. A block that opens inside a quotation closes
inside it, at the same depth (``> :::``); the page draws it the same way
(``wikiText.js``), and the two must stay in step. A line starting ``\\:::`` is text (that is how a literal ``:::`` is
written, and how old bodies were escaped by the migration). Markers are
recognised everywhere, code fences included: a fence a writer adds must never
be able to turn a GM's block into visible text.

**Reading fails closed.** A block nobody can resolve (an unknown kind, a name
that matches no character, a name two characters share) is the GMs' only. A
block that is never closed runs to the end. A block inside a block is seen only
by someone inside both. Nothing a writer typed can widen who reads a line.

**Writing is strict** (:func:`check_writable`): no nesting, every block closed,
no stray closer, known kinds, every name resolving to exactly one character or
player, and only audiences the writer is inside. The errors carry a line
number and are 422s.

**Three operations:**

* :func:`render_for` — the text as one reader may read it. Every block they are
  outside is removed **without a trace**: no placeholder, and the blank line
  that separated it goes with it. Blocks they are inside stay, markers and
  all, so a page can label them. A GM's view is the stored text, exactly.
* :func:`merge_edit` — a writer's side. The writer edited *their view*; this
  puts back every block they could not see, each after the visible line it
  followed, and refuses anything that would open, close or re-scope one. It
  never drops a hidden block, and checks that the result renders back to
  exactly what the writer saved.
* The legacy split (:func:`split_legacy`, :func:`compose_legacy`): the old
  article page (``WikiArticle.jsx``) edits the body and two notes boxes. The
  migration put the GM's notes in a ``:::gm`` block at the top and a player's
  private notes in a ``:::for`` block at the foot, so the old page keeps
  working by reading those two blocks as its boxes, until lane 8's editor
  replaces it.
"""

from __future__ import annotations

import difflib
import re
import uuid
from bisect import bisect_left
from collections import Counter
from dataclasses import dataclass

from app.services.audience_service import (
    AUDIENCE_CHOSEN,
    AUDIENCE_GM,
    AUDIENCE_PARTY,
    Audience,
    Roster,
    Viewer,
)

__all__ = [
    "KIND_FOR",
    "KIND_GM",
    "KIND_PARTY",
    "TABLE_VIEWER",
    "Header",
    "Section",
    "WikiTextError",
    "append_gm_note",
    "as_read",
    "blocks_visible",
    "check_writable",
    "compare_cost",
    "compose_legacy",
    "equal_runs",
    "escape_markers",
    "header_for",
    "line_blocks",
    "merge_edit",
    "normalise",
    "parse_header",
    "render_for",
    "replace_section",
    "section_text",
    "sections",
    "split_legacy",
    "strip_markers",
    "unescape_markers",
]

#: A marker line: ``:::`` after optional spaces, tabs and quotation marks
#: (``>``). Group 1 is what follows ``:::``; see :func:`marker_lead`.
MARKER = re.compile(r"^(?:[ \t]*>)*[ \t]*:::(.*)$")
#: An escaped marker: ``\:::`` where a marker's ``:::`` could be.
ESCAPED = re.compile(r"^((?:[ \t]*>)*[ \t]*)\\(\\*:::.*)$")
#: A line escaping touches: ``:::`` where a marker's could be, after any
#: number of backslashes. Escaping adds one backslash and unescaping takes one
#: away, so a line that already read ``\:::`` survives the round trip.
MARKER_LIKE = re.compile(r"^((?:[ \t]*>)*[ \t]*)(\\*:::.*)$")

KIND_GM = "gm"
KIND_PARTY = "party"
KIND_FOR = "for"
KIND_UNKNOWN = "unknown"

#: Everyone at the table and nobody more: a member with no character, who is
#: not a GM. What an AI prompt, a summary, a shelf card's face, ``/ask`` and
#: Whisper's vocabulary are given (headline 2's readers).
TABLE_VIEWER = Viewer(user_id=uuid.UUID(int=0), is_member=True)
#: The server reading as a GM does: its own tasks, and the GM's own tools.
GM_VIEWER = Viewer(user_id=uuid.UUID(int=0), is_member=True, is_gm=True)


class WikiTextError(Exception):
    """A text a writer may not save. ``status`` is 422 (or 409, when the
    blocks they can't see could not be kept, which should never happen)."""

    def __init__(
        self,
        detail: str,
        status: int = 422,
        line: int | None = None,
        reason: str | None = None,
    ):
        super().__init__(detail)
        self.detail = detail
        self.status = status
        self.line = line
        self.reason = reason
        """For a 409: ``nested`` (a hidden block sits inside a block the
        writer can see) or ``kept`` (the guard)."""


# ── Headers ──────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Header:
    """A block's opening line, parsed."""

    kind: str
    names: tuple[str, ...] = ()
    """``for``: the names as written, ``@`` kept on a player's."""


def parse_header(rest: str) -> Header | None:
    """What follows ``:::`` on a marker line. ``None`` is a closer."""
    parts = rest.split(None, 1)
    if not parts:
        return None
    kind = parts[0].lower()
    tail = parts[1].strip() if len(parts) > 1 else ""
    if kind == KIND_GM and not tail:
        return Header(KIND_GM)
    if kind == KIND_PARTY:
        # "The party" names one party (D168): the main one, or one by name.
        return Header(KIND_PARTY, (tail,) if tail else ())
    if kind == KIND_FOR:
        names = tuple(n.strip() for n in tail.split(",") if n.strip())
        if names:
            return Header(KIND_FOR, names)
    return Header(KIND_UNKNOWN)


def header_for(
    *, character_names: tuple[str, ...] = (), player_names: tuple[str, ...] = ()
) -> str:
    """A ``:::for`` line naming characters, then players."""
    names = [*character_names, *(f"@{n}" for n in player_names)]
    return ":::for " + ", ".join(names)


def _key(name: str) -> str:
    return " ".join(name.casefold().split())


def _resolve(header: Header, roster: Roster | None) -> tuple[Audience, list[str]]:
    """The audience a header names, and what was wrong with it (for a
    writer's 422). Anything unresolvable resolves to nobody: GMs only."""
    if header.kind == KIND_GM:
        return Audience(AUDIENCE_GM), []
    if header.kind == KIND_PARTY:
        if not header.names:
            # The main party: what every block written before a campaign could
            # have two parties meant.
            return Audience(AUDIENCE_PARTY), []
        name = header.names[0]
        found = roster.party_named(name) if roster else []
        if len(found) == 1:
            return Audience(AUDIENCE_PARTY, party_id=found[0].id), []
        if not found:
            return Audience(AUDIENCE_GM), [
                f"No party in this campaign is called {name}."
            ]
        return Audience(AUDIENCE_GM), [
            f"Two parties are called {name}. Rename one of them first."
        ]
    if header.kind != KIND_FOR:
        return Audience(AUDIENCE_GM), [
            "A block starts with :::gm, :::party, or :::for and the names of "
            "the characters (or @players) it is for."
        ]
    problems: list[str] = []
    user_ids: set[uuid.UUID] = set()
    character_ids: set[uuid.UUID] = set()
    for name in header.names:
        if name.startswith("@"):
            wanted = _key(name[1:])
            found = [
                p.user_id
                for p in (roster.people.values() if roster else ())
                if _key(p.name) == wanted
            ]
            if not found:
                problems.append(f"Nobody at this table is called {name[1:].strip()}.")
            elif len(found) > 1:
                problems.append(
                    f"Two people at this table are called {name[1:].strip()}. "
                    "Choose one in the picker."
                )
            else:
                user_ids.add(found[0])
        else:
            wanted = _key(name)
            found = [
                c.id
                for c in (roster.characters.values() if roster else ())
                if _key(c.name) == wanted
            ]
            if not found:
                problems.append(f"No character in this campaign is called {name}.")
            elif len(found) > 1:
                problems.append(
                    f"Two characters are called {name}. Choose one in the picker."
                )
            else:
                character_ids.add(found[0])
    return (
        Audience(
            AUDIENCE_CHOSEN,
            user_ids=frozenset(user_ids),
            character_ids=frozenset(character_ids),
        ),
        problems,
    )


# ── Scanning ─────────────────────────────────────────────────────────────────


def normalise(text: str | None) -> str:
    """Line endings to ``\\n``, and no NUL characters, which some pasted text
    has and the database refuses (#1651). Every comparison here is on
    normalised text."""
    return (text or "").replace("\0", "").replace("\r\n", "\n").replace("\r", "\n")


def marker_lead(line: str) -> str:
    """What a marker line has before its ``:::``: spaces, tabs, ``>``."""
    return line[: line.index(":::")]


@dataclass
class _Block:
    header: Header
    start: int
    depth: int = 0
    """How many quotations deep it opened: only a closer there closes it."""
    end: int | None = None


@dataclass
class _Scan:
    lines: list[str]
    blocks: list[_Block]
    stacks: list[tuple[int, ...]]
    """Per line, the blocks it is inside (an opener and a closer are inside
    the block they open and close)."""
    problems: list[tuple[int, str]]


def _scan(lines: list[str]) -> _Scan:
    blocks: list[_Block] = []
    stacks: list[tuple[int, ...]] = []
    problems: list[tuple[int, str]] = []
    stack: list[int] = []
    for i, line in enumerate(lines):
        m = MARKER.match(line)
        if m is None:
            stacks.append(tuple(stack))
            continue
        header = parse_header(m.group(1))
        depth = marker_lead(line).count(">")
        if header is None:
            if stack and blocks[stack[-1]].depth == depth:
                stacks.append(tuple(stack))
                blocks[stack.pop()].end = i
            else:
                # Nothing is open here: a stray closer is only text, and
                # harmless. One at another depth of quotation leaves the
                # block open, as the page draws it.
                problems.append((i, "stray"))
                stacks.append(tuple(stack))
            continue
        if stack:
            problems.append((i, "nested"))
        if header.kind == KIND_UNKNOWN:
            problems.append((i, "unknown"))
        blocks.append(_Block(header, i, depth))
        stack.append(len(blocks) - 1)
        stacks.append(tuple(stack))
    for index in stack:
        kind = "unclosed_quote" if blocks[index].depth else "unclosed"
        problems.append((blocks[index].start, kind))
    return _Scan(lines, blocks, stacks, problems)


def _block_seen(scan: _Scan, viewer: Viewer, roster: Roster | None) -> list[bool]:
    if viewer.is_gm and viewer.is_member:
        return [True] * len(scan.blocks)
    return [viewer.can_see(_resolve(b.header, roster)[0]) for b in scan.blocks]


def _visibility(scan: _Scan, viewer: Viewer, roster: Roster | None) -> list[bool]:
    seen = _block_seen(scan, viewer, roster)
    return [all(seen[b] for b in stack) for stack in scan.stacks]


def _blank(line: str) -> bool:
    return not line.strip()


def _units(lines: list[str], visible: list[bool]) -> list[tuple[str, object]]:
    """The text as a reader's lines (``("v", line)``) and the runs they may
    not read (``("h", [lines])``).

    A hidden run takes one blank line with it, so removing it leaves exactly the
    spacing the text would have had without it, and nothing says a secret was
    there: the one after it, or at the end of the text the one before. Text
    straight after the run needs the one before, or two paragraphs would run
    together (#1820).
    """
    n = len(lines)
    runs: list[list[int]] = []
    i = 0
    while i < n:
        if visible[i]:
            i += 1
            continue
        start = i
        while i < n and not visible[i]:
            i += 1
        runs.append([start, i])
    taken: set[int] = set()
    extent: dict[int, tuple[int, int]] = {}
    for start, end in runs:
        lo, hi = start, end
        if end < n and _blank(lines[end]) and end not in taken:
            taken.add(end)
            hi = end + 1
        elif (
            end == n
            and start > 0
            and _blank(lines[start - 1])
            and start - 1 not in taken
        ):
            taken.add(start - 1)
            lo = start - 1
        extent[lo] = (lo, hi)
    units: list[tuple[str, object]] = []
    i = 0
    while i < n:
        if i in extent:
            lo, hi = extent[i]
            units.append(("h", lines[lo:hi]))
            i = hi
        else:
            units.append(("v", lines[i]))
            i += 1
    return units


# ── Reading ──────────────────────────────────────────────────────────────────


def render_for(text: str | None, viewer: Viewer, roster: Roster | None = None) -> str:
    """The text as *viewer* may read it.

    A GM's view is the stored text unchanged. Anyone else loses every block
    they are outside, without a trace. *roster* resolves ``:::for`` names; with
    none, a ``:::for`` block reaches nobody but the GMs (which is exact for
    :data:`TABLE_VIEWER`, who is named by no block).
    """
    if not viewer.is_member:
        return ""
    if viewer.is_gm:
        return text or ""
    body = normalise(text)
    if ":::" not in body:
        return body
    lines = body.split("\n")
    scan = _scan(lines)
    units = _units(lines, _visibility(scan, viewer, roster))
    return "\n".join(line for kind, line in units if kind == "v")


def gm_block_text(text: str | None) -> str:
    """Only the lines inside ``:::gm`` blocks, markers dropped: what is the
    GMs' and nobody else's. Not ``:::for`` or ``:::party`` (a GM reads those,
    but they are players' text), and not the table's open text. A block that
    can't be resolved reads as the GMs' (reading fails closed). For a copy that
    goes only to GMs, such as a Foundry actor's private notes (#9)."""
    lines = normalise(text).split("\n")
    scan = _scan(lines)
    gm_kinds = (KIND_GM, KIND_UNKNOWN)
    out = []
    for i, line in enumerate(lines):
        stack = scan.stacks[i]
        if not stack or MARKER.match(line):
            continue
        if all(scan.blocks[b].header.kind in gm_kinds for b in stack):
            out.append(line)
    return "\n".join(out).strip()


_BLANK_LINES = re.compile(r"\n(?:[ \t]*\n){2,}")


def as_read(text: str | None, viewer: Viewer, roster: Roster | None = None) -> str:
    """:func:`render_for`, for telling whether two versions differ to *viewer*.

    A block they are outside can leave the blank lines that were around it.
    Those draw as nothing, but compared as they are they say something was
    there (#1825), so for anyone but a GM a run of them counts as one.
    """
    rendered = render_for(text, viewer, roster)
    if viewer.is_gm:
        return rendered
    return _BLANK_LINES.sub("\n\n", rendered).strip("\n")


def strip_markers(text: str | None) -> str:
    """A rendered text without its marker lines: for a search haystack, an
    excerpt, or a prompt, where ``:::for Ossian Vale`` is not prose."""
    return "\n".join(
        line for line in normalise(text).split("\n") if MARKER.match(line) is None
    )


def escape_markers(text: str | None) -> str:
    """Text that must not open or close a block (an old body, a model's
    output, an answer made canon): every marker line gets a backslash."""
    return "\n".join(
        MARKER_LIKE.sub(r"\1\\\2", line) for line in normalise(text).split("\n")
    )


def unescape_markers(text: str | None) -> str:
    """The inverse of :func:`escape_markers`, for a block's content read back
    into a notes box."""
    return "\n".join(ESCAPED.sub(r"\1\2", line) for line in normalise(text).split("\n"))


# ── Writing ──────────────────────────────────────────────────────────────────

_PROBLEM_TEXT = {
    "nested": "A block can't go inside another block (line {n}).",
    "stray": "Line {n} closes a block that isn't open.",
    "unclosed": "The block that starts on line {n} is never closed with :::.",
    "unclosed_quote": (
        "The block that starts on line {n} is inside a quotation and is never "
        "closed there. End it with > :::."
    ),
}


def check_writable(
    text: str,
    roster: Roster | None,
    writer: Viewer,
    *,
    known_headers: frozenset[str] = frozenset(),
) -> None:
    """Refuse a text *writer* may not save, with the first problem and its
    line. *known_headers* are opening lines already in the stored text: a
    block kept as it was is not re-judged on its names (a character renamed
    since only makes it the GMs', which is safe)."""
    lines = normalise(text).split("\n")
    scan = _scan(lines)
    for index, problem in sorted(scan.problems):
        if problem == "unknown":
            detail = _resolve(Header(KIND_UNKNOWN), roster)[1][0]
            raise WikiTextError(f"Line {index + 1}: {detail}", line=index + 1)
        raise WikiTextError(_PROBLEM_TEXT[problem].format(n=index + 1), line=index + 1)
    for block in scan.blocks:
        audience, problems = _resolve(block.header, roster)
        raw = lines[block.start].strip()
        if problems and raw not in known_headers:
            raise WikiTextError(
                f"Line {block.start + 1}: {problems[0]}", line=block.start + 1
            )
        if not writer.can_see(audience):
            if block.header.kind == KIND_GM:
                detail = "Only a GM can write a block for GMs only."
            else:
                detail = (
                    "You can only write a block for people who include you "
                    f"(line {block.start + 1})."
                )
            raise WikiTextError(detail, line=block.start + 1)


#: How much comparing one save may cost, in steps of the longest-match search.
#: An ordinary page is far below it.
_COMPARE_BUDGET = 5_000_000


def compare_cost(old: list[str], new: list[str]) -> int:
    """The most steps the longest-match search could take over these lines."""
    counts = Counter(new)
    pairs = sum(counts[line] for line in old)
    return min(len(old), len(new)) * (len(old) + pairs)


def _unique_anchors(old: list[str], new: list[str]) -> list[tuple[int, int]]:
    """The lines found exactly once on both sides that kept their order: the
    longest such run, as (place in *old*, place in *new*)."""
    old_counts, new_counts = Counter(old), Counter(new)
    place = {line: j for j, line in enumerate(new) if new_counts[line] == 1}
    pairs = [
        (i, place[line])
        for i, line in enumerate(old)
        if old_counts[line] == 1 and line in place
    ]
    # Longest increasing run of the second number.
    tails: list[int] = []
    tail_at: list[int] = []
    before: list[int] = []
    for at, (_, j) in enumerate(pairs):
        k = bisect_left(tails, j)
        before.append(tail_at[k - 1] if k else -1)
        if k == len(tails):
            tails.append(j)
            tail_at.append(at)
        else:
            tails[k] = j
            tail_at[k] = at
    out: list[tuple[int, int]] = []
    at = tail_at[-1] if tail_at else -1
    while at >= 0:
        out.append(pairs[at])
        at = before[at]
    out.reverse()
    return out


def equal_runs(old: list[str], new: list[str]) -> list[tuple[int, int, int]]:
    """The runs of lines *old* and *new* share, in order, as (place in *old*,
    place in *new*, length).

    The time is bounded whatever the two texts are. A text too large to compare
    line by line is first split at the lines it holds only once; a stretch still
    too large after that counts as rewritten.
    """
    if compare_cost(old, new) <= _COMPARE_BUDGET:
        matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
        return [(m.a, m.b, m.size) for m in matcher.get_matching_blocks() if m.size]
    runs: list[tuple[int, int, int]] = []
    budget = _COMPARE_BUDGET

    def compare(i1: int, i2: int, j1: int, j2: int, split: bool) -> None:
        nonlocal budget
        head = 0
        while i1 + head < i2 and j1 + head < j2 and old[i1 + head] == new[j1 + head]:
            head += 1
        if head:
            runs.append((i1, j1, head))
        i1, j1 = i1 + head, j1 + head
        tail = 0
        while (
            i1 < i2 - tail
            and j1 < j2 - tail
            and old[i2 - tail - 1] == new[j2 - tail - 1]
        ):
            tail += 1
        i2, j2 = i2 - tail, j2 - tail
        if i1 < i2 and j1 < j2:
            a, b = old[i1:i2], new[j1:j2]
            cost = compare_cost(a, b)
            if cost <= budget:
                budget -= cost
                matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
                runs.extend(
                    (i1 + m.a, j1 + m.b, m.size)
                    for m in matcher.get_matching_blocks()
                    if m.size
                )
            elif split:
                i, j = i1, j1
                for at, to in _unique_anchors(a, b):
                    compare(i, i1 + at, j, j1 + to, False)
                    runs.append((i1 + at, j1 + to, 1))
                    i, j = i1 + at + 1, j1 + to + 1
                compare(i, i2, j, j2, False)
        if tail:
            runs.append((i2, j2, tail))

    compare(0, len(old), 0, len(new), True)
    return runs


def _position_map(old: list[str], new: list[str]) -> list[int]:
    """For each place between *old*'s lines (0..len), the place in *new*
    where it ended up. A place inside a changed stretch goes to the end of
    what replaced it; the place just before a change stays before it."""
    where = [0] * (len(old) + 1)
    i = j = 0
    for at, to, size in [*equal_runs(old, new), (len(old), len(new), 0)]:
        if at > i:
            where[i] = j
            for p in range(i + 1, at + 1):
                where[p] = to
        for p in range(size + 1):
            where[at + p] = to + p
        i, j = at + size, to + size
    # What was at the very end stays at the very end: a block at a page's
    # foot (a player's private notes) is not pushed up by text appended
    # after it.
    where[len(old)] = len(new)
    return where


def _balanced(lines: list[str]) -> list[str]:
    """A hidden run that never closes (an unclosed block at the very end) is
    closed where it ends, so whatever a writer adds after it stays theirs."""
    open_blocks = [b for b in _scan(lines).blocks if b.end is None]
    return lines + [f"{'> ' * block.depth}:::" for block in reversed(open_blocks)]


def merge_edit(
    stored: str | None,
    edited: str,
    viewer: Viewer,
    roster: Roster | None,
    *,
    writer: Viewer | None = None,
) -> str:
    """*stored* with *viewer*'s view of it replaced by *edited*.

    Every block *viewer* could not see is put back, whole, after the visible
    line it followed (or where that line was, if it was deleted; never inside
    a block of the writer's). *writer* (default *viewer*) is whose rights the
    new blocks are checked against: an LLM draft edits the table's view
    (``viewer=TABLE_VIEWER``) on a GM's behalf (``writer`` the GM).

    Raises :class:`WikiTextError` for a text the writer may not save, and a 409
    one if the hidden blocks could not be kept exactly (a guard that should
    never fire).
    """
    writer = writer or viewer
    stored_text = normalise(stored)
    edited_text = normalise(edited)
    stored_lines = stored_text.split("\n")
    scan = _scan(stored_lines)
    known = frozenset(stored_lines[b.start].strip() for b in scan.blocks)
    check_writable(edited_text, roster, writer, known_headers=known)
    if viewer.is_gm and viewer.is_member:
        return edited_text

    seen = _block_seen(scan, viewer, roster)
    visible = [all(seen[b] for b in stack) for stack in scan.stacks]
    # A block the writer can't see, inside one they can (only an old or raw
    # text holds one: saving refuses nesting), reads as the intersection of
    # the two. Put back on its own it would read wider, and inside the
    # writer's block it would read however the writer rescoped that — so the
    # save is refused, and a GM untangles it.
    for i, is_visible in enumerate(visible):
        if not is_visible and (i == 0 or visible[i - 1]):
            if any(seen[b] for b in scan.stacks[i]):
                raise WikiTextError(
                    "Part of this page is a block inside another block, which "
                    "only a GM can untangle. Ask a GM to fix it, then save.",
                    status=409,
                    line=i + 1,
                    reason="nested",
                )
    units = _units(stored_lines, visible)
    old_visible: list[str] = []
    hidden: list[tuple[int, list[str]]] = []
    for kind, payload in units:
        if kind == "v":
            old_visible.append(payload)  # type: ignore[arg-type]
        else:
            hidden.append((len(old_visible), _balanced(list(payload))))  # type: ignore[arg-type]
    if not hidden:
        return edited_text

    # "" is both "no lines" and "one blank line": read it as whichever the
    # reader was shown, so saving an empty view unchanged changes nothing.
    if edited_text:
        new_lines = edited_text.split("\n")
    else:
        new_lines = [""] if old_visible == [""] else []
    where = _position_map(old_visible, new_lines)
    writer_blocks = [
        (b.start, b.end) for b in _scan(new_lines).blocks if b.end is not None
    ]
    placed: list[tuple[int, list[str]]] = []
    for anchor, lines in hidden:
        q = where[anchor]
        for start, end in writer_blocks:
            if start < q <= end:
                q = end + 1
        placed.append((q, lines))
    placed.sort(key=lambda item: item[0])  # stable: hidden order is kept

    # The guarantee, checked rather than assumed: the reader reads back
    # exactly what was saved (less any new block a writer made for someone
    # narrower than the view, as a GM may in a draft), and every hidden run
    # is in the result, whole and in order. The blocks go back with the
    # blank lines they took with them; where the writer's edit put a blank
    # line of their own beside one, the spacing is laid out afresh so the
    # renderer takes the block's blank line and never the writer's.
    #
    # Only when a writer adds a block the view itself can't show (a GM's
    # block in a draft of the table's view) can two hidden runs sit together
    # and share a blank line; then the spacing may differ by blank lines,
    # which is accepted, since no line of text moves in or out of view.
    target = render_for(edited_text, viewer, roster)
    layouts = [
        "\n".join(_lay_out(new_lines, placed, canonical=canonical))
        for canonical in (False, True)
    ]
    for merged in layouts:
        if render_for(merged, viewer, roster) == target and _all_kept(merged, placed):
            return merged
    for merged in layouts:
        if _prose(render_for(merged, viewer, roster)) == _prose(target) and _all_kept(
            merged, placed
        ):
            return merged
    raise WikiTextError(
        "Couldn't keep the parts of this page you can't see, so nothing "
        "was saved. Reload the page and try again.",
        status=409,
        reason="kept",
    )


def _prose(text: str) -> list[str]:
    """A text's lines that aren't blank."""
    return [line for line in text.split("\n") if not _blank(line)]


def _core(lines: list[str]) -> list[str]:
    """A hidden run without the blank lines it carried."""
    lo, hi = 0, len(lines)
    while lo < hi and _blank(lines[lo]):
        lo += 1
    while hi > lo and _blank(lines[hi - 1]):
        hi -= 1
    return lines[lo:hi]


def _lay_out(
    new_lines: list[str], placed: list[tuple[int, list[str]]], *, canonical: bool
) -> list[str]:
    """The writer's lines with the hidden runs put back at their places.

    As they were, or (*canonical*) with the spacing chosen so that each run
    takes a blank line of its own: a single blank between runs placed
    together, and one after the last (or before a lone run) when the
    writer's neighbouring line is blank.
    """
    groups: dict[int, list[list[str]]] = {}
    for q, lines in placed:
        groups.setdefault(q, []).append(lines)
    out: list[str] = []
    for j in range(len(new_lines) + 1):
        runs = groups.get(j)
        if runs:
            if not canonical:
                for lines in runs:
                    out.extend(lines)
            else:
                cores = [_core(lines) for lines in runs]
                seq: list[str] = []
                for i, core in enumerate(cores):
                    seq.extend(core)
                    if i < len(cores) - 1:
                        seq.append("")
                if j < len(new_lines) and _blank(new_lines[j]):
                    seq.append("")
                elif j > 0 and _blank(new_lines[j - 1]) and len(cores) == 1:
                    seq.insert(0, "")
                out.extend(seq)
        if j < len(new_lines):
            out.append(new_lines[j])
    return out


def _all_kept(merged: str, placed: list[tuple[int, list[str]]]) -> bool:
    """Every hidden run is in *merged*, whole and in order."""
    rest = merged
    for _, lines in placed:
        chunk = "\n".join(_core(lines))
        at = rest.find(chunk)
        if at < 0:
            return False
        rest = rest[at + len(chunk) :]
    return True


# ── The old page's two notes boxes ───────────────────────────────────────────


@dataclass(frozen=True)
class LegacySplit:
    gm_notes: str | None
    body: str
    private_notes: str | None
    private_header: str | None


def split_legacy(text: str | None, *, foot: bool = True) -> LegacySplit:
    """Read the old page's three boxes out of a (rendered) text: a ``:::gm``
    block at the very top is the GM notes, and (with *foot*, a player
    character's page) a ``:::for`` block at the very end is the private
    notes. Everything else is the body, blocks and all."""
    lines = normalise(text).split("\n")
    scan = _scan(lines)
    gm_notes = None
    private = None
    private_header = None
    lo, hi = 0, len(lines)

    # Only exactly what compose_legacy writes is read as a box, so reading
    # the boxes and writing them back never changes a text: a block on the
    # first (or last) line, spelled as compose writes it, with content whose
    # first and last lines aren't empty, and one blank line between it and a
    # body with something in it.
    def _notes_shaped(block: _Block, opener: str) -> bool:
        content = lines[block.start + 1 : block.end]
        return (
            block.end is not None
            and len(scan.stacks[block.start]) == 1
            and lines[block.start] == opener
            and lines[block.end] == ":::"
            and bool(content)
            and content[0] != ""
            and content[-1] != ""
            and any(not _blank(line) for line in content)
        )

    top = next((b for b in scan.blocks if b.start == 0), None)
    if top is not None and top.header.kind == KIND_GM and _notes_shaped(top, ":::gm"):
        after = lines[top.end + 1 :]
        if not after or (
            _blank(after[0]) and any(not _blank(line) for line in after[1:])
        ):
            gm_notes = unescape_markers("\n".join(lines[top.start + 1 : top.end]))
            lo = min(top.end + 2, hi)

    if foot:
        bottom = next((b for b in scan.blocks if b.end == hi - 1), None)
        if (
            bottom is not None
            and bottom.header.kind == KIND_FOR
            and bottom.start >= lo
            and _notes_shaped(bottom, lines[bottom.start].strip())
        ):
            before = lines[lo : bottom.start]
            if not before or (
                _blank(before[-1]) and any(not _blank(line) for line in before[:-1])
            ):
                private = unescape_markers(
                    "\n".join(lines[bottom.start + 1 : bottom.end])
                )
                private_header = lines[bottom.start]
                hi = max(bottom.start - 1, lo)
    return LegacySplit(gm_notes, "\n".join(lines[lo:hi]), private, private_header)


def compose_legacy(
    gm_notes: str | None,
    body: str | None,
    private_notes: str | None = None,
    private_header: str | None = None,
) -> str:
    """The inverse of :func:`split_legacy`: the GM notes as a top ``:::gm``
    block, the body, and the private notes as a foot block under
    *private_header*. Empty notes make no block. The notes' own ``:::`` lines
    are escaped, so a notes box can't open or close anything."""
    parts: list[str] = []
    notes = normalise(gm_notes).strip("\n")
    if notes.strip():
        parts.append(f":::gm\n{escape_markers(notes)}\n:::")
    text = normalise(body)
    if text.strip():
        parts.append(text)
    private = normalise(private_notes).strip("\n")
    if private.strip() and private_header:
        parts.append(f"{private_header}\n{escape_markers(private)}\n:::")
    return "\n\n".join(parts)


_UNSET = object()


def replace_legacy(
    text: str | None,
    *,
    body: object = _UNSET,
    gm_notes: object = _UNSET,
    private_notes: object = _UNSET,
    private_header: str | None = None,
    foot: bool = True,
) -> str:
    """*text* with some of the old page's boxes replaced (the rest kept).
    A new private-notes block, where there was none, goes under
    *private_header*."""
    split = split_legacy(text, foot=foot)
    return compose_legacy(
        split.gm_notes if gm_notes is _UNSET else gm_notes,  # type: ignore[arg-type]
        split.body if body is _UNSET else body,  # type: ignore[arg-type]
        split.private_notes if private_notes is _UNSET else private_notes,  # type: ignore[arg-type]
        split.private_header or private_header,
    )


def table_view(text: str | None) -> str:
    """What everyone at the table reads of a text, without marker lines."""
    return strip_markers(render_for(text, TABLE_VIEWER))


def append_gm_note(text: str | None, note: str) -> str:
    """*note* added to the end of the top ``:::gm`` block, which is made if
    there is none (the shelf's harvest, which used to write ``gm_notes``)."""
    split = split_legacy(text, foot=False)
    note = note.strip()
    notes = f"{split.gm_notes}\n\n{note}" if (split.gm_notes or "").strip() else note
    return compose_legacy(notes, split.body)


# ── Where a line sits (lane 8 PR 2a) ─────────────────────────────────────────


def line_blocks(text: str | None) -> list[tuple[str, ...]]:
    """Per line of *text*, the opening lines (stripped) of the blocks it is
    inside, outermost first. A link or a footnote on that line lives and
    hides with those blocks (``wiki_links``)."""
    lines = normalise(text).split("\n")
    scan = _scan(lines)
    return [
        tuple(lines[scan.blocks[b].start].strip() for b in stack)
        for stack in scan.stacks
    ]


def is_marker(line: str) -> bool:
    return MARKER.match(line) is not None


def blocks_visible(
    headers: tuple[str, ...] | list[str] | None,
    viewer: Viewer,
    roster: Roster | None,
) -> bool:
    """Whether *viewer* is inside every block whose opening line is in
    *headers* — resolved now, exactly as :func:`render_for` resolves them,
    so a record kept of a line (a link, a footnote) is read by whoever reads
    the line, and nobody else. Anything unreadable is the GMs' only."""
    if not viewer.is_member:
        return False
    if viewer.is_gm:
        return True
    for line in headers or ():
        m = MARKER.match(line)
        header = parse_header(m.group(1)) if m else None
        if header is None:
            header = Header(KIND_UNKNOWN)
        if not viewer.can_see(_resolve(header, roster)[0]):
            return False
    return True


# ── Sections (IS-048: a phone edits one heading's section at a time) ────────

#: An ATX heading: ``## Personality``.
_HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t](.+)$")
#: A fenced code block's fence.
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")


@dataclass(frozen=True)
class Section:
    """One heading's section of a text.

    ``index`` counts headings from 1; section 0 is the lead, the text before
    the first heading. ``start`` is the heading's line and ``end`` one past
    the section's last line.
    """

    index: int
    level: int
    title: str
    start: int
    end: int


def heading(line: str) -> tuple[int, str] | None:
    """A heading line's level and title, or ``None`` for any other line."""
    m = _HEADING.match(line)
    if m is None:
        return None
    title = m.group(2).strip(" \t")
    # A closing run of ``#`` is not part of the title.
    opened = title.rstrip("#")
    if opened != title and opened.endswith((" ", "\t")):
        title = opened
    return len(m.group(1)), title.strip()


def _fenced(lines: list[str]) -> list[bool]:
    """Per line, whether it is inside (or is) a fenced code block."""
    out: list[bool] = []
    fence: str | None = None
    for line in lines:
        m = FENCE.match(line)
        if fence is None:
            if m is not None:
                fence = m.group(1)
                out.append(True)
                continue
            out.append(False)
        else:
            out.append(True)
            if (
                m is not None
                and m.group(1)[0] == fence[0]
                and len(m.group(1)) >= len(fence)
            ):
                fence = None
    return out


def sections(text: str | None) -> list[Section]:
    """The text's sections: the lead (index 0), then one per heading.

    A heading's section runs to the next heading of the same or a higher
    level, as a wiki's does, with two rules so that a section never splits a
    block: a heading inside a block ends at that block's closing line, and a
    section that would end inside a block it opened runs on to the block's
    end. Headings in code fences and marker lines are not headings.
    """
    lines = normalise(text).split("\n")
    n = len(lines)
    scan = _scan(lines)
    fenced = _fenced(lines)
    heads: list[tuple[int, int, str]] = []
    for i, line in enumerate(lines):
        if fenced[i] or MARKER.match(line):
            continue
        found = heading(line)
        if found:
            heads.append((i, *found))

    def closer(block: int) -> int:
        end = scan.blocks[block].end
        return n if end is None else end

    out = [Section(0, 0, "", 0, heads[0][0] if heads else n)]
    for k, (i, level, title) in enumerate(heads):
        end = next((j for j, lv, _ in heads[k + 1 :] if lv <= level), n)
        stack = scan.stacks[i]
        if stack:
            end = min(end, closer(stack[-1]))
        while i + 1 < end < n:
            opened = [b for b in scan.stacks[end - 1] if b not in stack]
            if not opened:
                break
            further = min(max(closer(b) + 1 for b in opened), n)
            if further <= end:
                break
            end = further
        out.append(Section(k + 1, level, title, i, end))
    return out


def section_text(text: str | None, index: int) -> str | None:
    """Section *index*'s lines, or None if there is no such section."""
    found = [s for s in sections(text) if s.index == index]
    if not found:
        return None
    lines = normalise(text).split("\n")
    return "\n".join(lines[found[0].start : found[0].end])


def replace_section(text: str | None, index: int, new: str) -> str:
    """*text* with section *index* replaced by *new* (``KeyError`` if there
    is no such section)."""
    found = [s for s in sections(text) if s.index == index]
    if not found:
        raise KeyError(index)
    section = found[0]
    lines = normalise(text).split("\n")
    replacement = normalise(new).split("\n") if new != "" else []
    return "\n".join(lines[: section.start] + replacement + lines[section.end :])
