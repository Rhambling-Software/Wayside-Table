"""Which result comes first: the one the reader named (#1020).

Searching "Odile" listed Bastian Crowe, whose page mentions her, above Odile
Marsh, whose page it is. Nothing ranked a wiki search at all: its results came
back in the wiki's browsing order (kind, then title), and a character is an
earlier kind than an NPC. Most searches are for a name, so a name match comes
first, everywhere a person types a query:

0. the name **is** the query;
1. the name starts with it;
2. a word in the name starts with it;
3. an alias is it;
4. an alias starts with it;
5. a word in an alias starts with it;
6. everything else (the text, the summary, the facts).

Case, accents and surrounding or doubled whitespace are folded on both sides
(:func:`fold`). The sort is **stable**: inside a tier the rows keep the order
they arrived in, which is the order each search had before this.

**This module is the only place the rule is written.** The wiki's search
(``lore_service.list_lore_entries``, behind ``GET /lore?search=`` and the
``wiki`` kind of ``search-all``), the rules' (``reference.search_service``,
behind ``GET /game-systems/{key}/reference``, the ``rule`` kind of
``search-all`` and a sheet's pickers), and ``search-all``'s people and
sessions all hand their rows to :func:`rank`.

**What it is given decides what it can say.** It never loads anything: the
caller passes the rows the reader may see and, for each, the name *this*
reader knows it by. So a page a player can't see is not in the list to be
ranked, and an unidentified item is ranked by what the party calls it — its
true name and its aliases are simply never passed in for a player
(``wiki_audience.title_for``). A rank is a position among visible rows, and
is not returned as a number, so there is no gap for a hidden row to show
through.

**Before any limit.** A caller that pages or caps its results ranks first and
cuts after, or the exact match could be the row the cut drops.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Hashable, Iterable, Sequence
from typing import TypeVar

T = TypeVar("T")

NAME_IS = 0
NAME_STARTS = 1
NAME_WORD_STARTS = 2
ALIAS_IS = 3
ALIAS_STARTS = 4
ALIAS_WORD_STARTS = 5
ELSEWHERE = 6

#: The combining marks NFKD leaves beside a letter (Unicode's five blocks of
#: them). A pattern rather than ``unicodedata.combining`` per character: the
#: wiki's search folds every page's whole text on each query.
_ACCENTS = re.compile("[̀-ͯ᪰-᫿᷀-᷿⃐-⃿︠-︯]")


def fold(text: str | None) -> str:
    """*text* as a search compares it: no case, no accents, single spaces.

    "Odilé  Marsh " and "odile marsh" are the same name to somebody typing
    one of them. NFKD splits a letter from its accent and the accent is
    dropped; a letter with no decomposition (ł, ø, æ) stays as it is.
    """
    if not text:
        return ""
    if not text.isascii():
        text = _ACCENTS.sub("", unicodedata.normalize("NFKD", text))
    return " ".join(text.casefold().split())


def _match(needle: str, name: str) -> int | None:
    """0 for the whole name, 1 for its start, 2 for the start of a word in
    it, None for none of those. Both already folded."""
    if not name:
        return None
    if name == needle:
        return 0
    if name.startswith(needle):
        return 1
    at = name.find(needle, 1)
    while at != -1:
        # A word starts where a letter or digit follows something that is
        # neither: a space, a hyphen, an apostrophe, a bracket.
        if needle[0].isalnum() and not name[at - 1].isalnum():
            return 2
        at = name.find(needle, at + 1)
    return None


def tier(query: str, name: str | None, aliases: Iterable[str | None] = ()) -> int:
    """Which of the seven tiers a row is in for *query*. Lower is first."""
    needle = fold(query)
    if not needle:
        return ELSEWHERE
    hit = _match(needle, fold(name))
    if hit is not None:
        return NAME_IS + hit
    best: int | None = None
    for alias in aliases:
        hit = _match(needle, fold(alias))
        if hit is not None and (best is None or hit < best):
            best = hit
    return ELSEWHERE if best is None else ALIAS_IS + best


def rank(
    rows: Sequence[T],
    query: str | None,
    *,
    name: Callable[[T], str | None],
    aliases: Callable[[T], Iterable[str | None]] | None = None,
    group: Callable[[T], Hashable] | None = None,
) -> list[T]:
    """*rows* with the best name matches for *query* first.

    *name* and *aliases* say what each row is called **to the reader the
    rows are for**; see the module docstring. With *group*, rows that share
    a key are one answer (the rules' campaign and instance versions of one
    record): they take the best tier among them and stay together.
    """
    rows = list(rows)
    if not fold(query):
        return rows
    tiers = [tier(query, name(row), aliases(row) if aliases else ()) for row in rows]
    if group is not None:
        best: dict[Hashable, int] = {}
        keys = [group(row) for row in rows]
        for key, row_tier in zip(keys, tiers):
            best[key] = min(row_tier, best.get(key, ELSEWHERE))
        tiers = [best[key] for key in keys]
    order = sorted(range(len(rows)), key=tiers.__getitem__)
    return [rows[i] for i in order]
