"""What changed between two versions of a wiki page (#1825, D419).

Everything here works on text and rows that were already cut for one reader
(``wiki_text.render_for``, ``wiki_audience.visible_items``). It compares what it
is given and knows nothing of what was left out, so a comparison can't show, or
hint at, a block its reader is outside.

The text is compared by paragraph first, then by word inside a paragraph most
of which stayed. A list item, a heading and a table row each count as a
paragraph, so one changed line of a long list is one change.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass

from app.services import wiki_links, wiki_text

#: How much of a paragraph must have stayed for it to be shown as changed
#: rather than as one paragraph removed and another added.
ALIKE = 0.45
#: Longer than this, a paragraph's words aren't compared.
MAX_WORDS = 1500
#: The most word-by-word steps one comparison may take, over all its paragraphs.
WORD_BUDGET = 10_000_000

SAME, ADDED, REMOVED, CHANGED = "same", "added", "removed", "changed"

#: A line that starts a paragraph of its own: a heading, a list item, a table row.
_OWN_LINE = re.compile(r"^[ \t>]*(?:#{1,6}[ \t]|[-*+][ \t]|\d+[.)][ \t]|\|)")
_FENCE = re.compile(r"^[ \t>]*(?:```|~~~)")


@dataclass(frozen=True)
class Paragraph:
    text: str
    block: str | None = None
    """The opening line of the block it is inside (``:::gm``), if any."""


@dataclass
class Budget:
    """Shared by the comparisons of one answer, so a list of them is bounded
    as one is."""

    left: int = WORD_BUDGET


def paragraphs(text: str | None) -> list[Paragraph]:
    """*text* (as a reader has it) in the pieces a comparison works in."""
    lines = wiki_text.normalise(text).split("\n")
    stacks = wiki_text.line_blocks(text)
    out: list[Paragraph] = []
    held: list[str] = []
    held_block: str | None = None
    fenced = False

    def close() -> None:
        if held:
            out.append(Paragraph("\n".join(held).strip(), held_block))
            held.clear()

    for line, stack in zip(lines, stacks, strict=True):
        if wiki_text.is_marker(line):
            close()
            continue
        block = _narrowest(stack)
        if block != held_block:
            close()
            held_block = block
        if _FENCE.match(line):
            fenced = not fenced
        elif not fenced:
            if not line.strip():
                close()
                continue
            if _OWN_LINE.match(line):
                close()
        held.append(line.rstrip())
    close()
    return [p for p in out if p.text]


def _narrowest(stack: tuple[str, ...]) -> str | None:
    """Which of the blocks a line is inside says who reads it: a GMs' block
    wins, else the innermost."""
    for opener in stack:
        if _header(opener).kind == wiki_text.KIND_GM:
            return opener
    return stack[-1] if stack else None


def compare_text(
    old: str | None, new: str | None, budget: Budget | None = None
) -> list[dict]:
    """The steps from *old* to *new*, in the page's order: runs of unchanged
    paragraphs, and each one added, removed or changed."""
    before, after = paragraphs(old), paragraphs(new)
    budget = budget or Budget()
    out: list[dict] = []
    i = j = 0
    runs = wiki_text.equal_runs(_keys(before), _keys(after))
    for at, to, size in [*runs, (len(before), len(after), 0)]:
        out.extend(_between(before[i:at], after[j:to], budget))
        if size:
            out.append(
                {
                    "op": SAME,
                    "paragraphs": [_shown(p) for p in before[at : at + size]],
                }
            )
        i, j = at + size, to + size
    return out


def _keys(items: list[Paragraph]) -> list[str]:
    # NUL can't be in a stored text (``wiki_text.normalise``).
    return [f"{p.block or ''}\0{p.text}" for p in items]


def _shown(p: Paragraph) -> dict:
    # A paragraph that is only a picture has no plain words: show its markup.
    return {
        "text": wiki_links.plain_text(p.text).strip() or p.text,
        "block": block_out(p.block),
    }


def block_out(opener: str | None) -> dict | None:
    """A block as the page's own label for it is made (``asideLabel``)."""
    if opener is None:
        return None
    header = _header(opener)
    party = header.kind == wiki_text.KIND_PARTY
    return {
        "kind": header.kind,
        "who": [] if party else list(header.names),
        "party": header.names[0] if party and header.names else None,
    }


def _header(opener: str) -> wiki_text.Header:
    return wiki_text.parse_header(
        opener[opener.index(":::") + 3 :]
    ) or wiki_text.Header(wiki_text.KIND_UNKNOWN)


def _between(
    gone: list[Paragraph], come: list[Paragraph], budget: Budget
) -> list[dict]:
    """A stretch where nothing is the same: pair the paragraphs that are
    versions of each other, in order, and list the rest."""
    out: list[dict] = []
    j = 0
    for old in gone:
        match = None
        # A paragraph's new version is near its old one. Looking further would
        # cost more and read worse.
        for at in range(j, min(j + 8, len(come))):
            words = _compare_words(old, come[at], budget)
            if words is not None:
                match = (at, words)
                break
        if match is None:
            out.append({"op": REMOVED, **_shown(old)})
            continue
        at, words = match
        out.extend({"op": ADDED, **_shown(p)} for p in come[j:at])
        out.append(
            {
                "op": CHANGED,
                "words": words,
                "block": block_out(come[at].block),
                "was_block": block_out(old.block),
            }
        )
        j = at + 1
    out.extend({"op": ADDED, **_shown(p)} for p in come[j:])
    return out


def _compare_words(old: Paragraph, new: Paragraph, budget: Budget) -> list[dict] | None:
    """The words of *new* as changes to *old*'s, or None when they aren't the
    same paragraph (or are too long to say)."""
    a, b = wiki_links.plain_text(old.text), wiki_links.plain_text(new.text)
    if a == b and old.text != new.text:
        # Only where a link goes changed: show the markup, or it looks the same.
        a, b = old.text, new.text
    before, after = a.split(), b.split()
    longest = max(len(before), len(after))
    if not longest or longest > MAX_WORDS:
        return None
    if min(len(before), len(after)) / longest <= ALIKE:
        return None
    cost = wiki_text.compare_cost(before, after)
    if cost > budget.left:
        return None
    budget.left -= cost
    matcher = difflib.SequenceMatcher(None, before, after, autojunk=False)
    steps = matcher.get_opcodes()
    kept = sum(i2 - i1 for tag, i1, i2, _, _ in steps if tag == "equal")
    if kept / longest <= ALIKE:
        return None
    words: list[dict] = []
    for tag, i1, i2, j1, j2 in steps:
        if tag == "equal":
            words.append({"op": SAME, "text": " ".join(before[i1:i2])})
            continue
        if i2 > i1:
            words.append({"op": REMOVED, "text": " ".join(before[i1:i2])})
        if j2 > j1:
            words.append({"op": ADDED, "text": " ".join(after[j1:j2])})
    return words


# ── Facts and the timeline ───────────────────────────────────────────────────

#: What isn't part of what a fact or an event says.
_NOT_SAID = ("id", "audience", "visibility")


def _said(item: dict) -> dict:
    return {k: v for k, v in item.items() if k not in _NOT_SAID and v not in (None, "")}


def compare_items(
    old: list[dict], new: list[dict], *, name: str, value: str
) -> list[dict]:
    """The rows (facts, or timeline events) added, removed or changed, in the
    new page's order, then the removed. Each row is whole, for the page to
    draw. *name* is the key a row is called by, *value* the one it says.

    ``was`` and ``now`` differ in ``audience`` too, where the caller left one in
    (a GM's copy only)."""
    left = list(old)
    out: list[dict] = []

    def take(test) -> dict | None:
        for i, item in enumerate(left):
            if test(item):
                return left.pop(i)
        return None

    pairs: list[tuple[dict | None, dict]] = []
    waiting: list[int] = []
    for item in new:
        found = (
            take(lambda x, i=item: x.get("id") == i["id"]) if item.get("id") else None
        )
        if found is None:
            waiting.append(len(pairs))
        pairs.append((found, item))
    # A row written again has a new id: the same words, else the same name.
    for test in (
        lambda x, i: _said(x) == _said(i),
        lambda x, i: _same_name(x.get(name), i.get(name)),
    ):
        for at in list(waiting):
            item = pairs[at][1]
            found = take(lambda x, i=item, t=test: t(x, i))
            if found is not None:
                pairs[at] = (found, item)
                waiting.remove(at)

    for was, now in pairs:
        if was is None:
            out.append({"op": ADDED, "was": None, "now": now})
        elif _said(was) != _said(now) or was.get("audience") != now.get("audience"):
            out.append({"op": CHANGED, "was": was, "now": now})
    out.extend({"op": REMOVED, "was": was, "now": None} for was in left)
    for row in out:
        if row["op"] == CHANGED:
            row["only_details"] = _same_words(row["was"], row["now"], name, value)
    return out


def _same_name(a: str | None, b: str | None) -> bool:
    return bool(a) and " ".join(a.casefold().split()) == " ".join(
        (b or "").casefold().split()
    )


def _same_words(was: dict, now: dict, name: str, value: str) -> bool:
    """Whether the change is in none of what the row says: what it links to,
    or who can see it."""
    return all(
        (was.get(k) or None) == (now.get(k) or None)
        for k in (name, value, "world_date", "named_age")
    )


def tally(steps: list[dict]) -> dict[str, int]:
    """How many paragraphs were added, removed and changed."""
    counts = {ADDED: 0, REMOVED: 0, CHANGED: 0}
    for step in steps:
        if step["op"] in counts:
            counts[step["op"]] += 1
    return counts


__all__ = [
    "ADDED",
    "CHANGED",
    "REMOVED",
    "SAME",
    "Budget",
    "Paragraph",
    "block_out",
    "compare_items",
    "compare_text",
    "paragraphs",
    "tally",
]
