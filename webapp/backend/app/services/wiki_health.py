"""Wiki health: lists a GM can act on (lane 8 PR 2b, #734, IS-055 to
IS-060).

GM-only (``GET /campaigns/{id}/wiki/health``), so nothing here filters by
audience — a GM reads every page. Each list is capped; a campaign with more
than the cap has bigger problems than this page can show at once.

* **Wanted** — a link whose target doesn't exist yet (``lore_links.to_entry_id
  IS NULL``), grouped by the name it wants, with how many pages want it.
* **Unlinked mentions** — a page's title or alias appearing as plain text in
  another page's visible body, with no ``[[link]]`` already there. Read both
  ways: ``A mentions B`` and ``B mentions A`` are two different findings.
  :func:`link_mention` (``POST ...lore/{id}/link-mention``, D301) makes the
  link a row's "Link it" stands for, using the very same matcher
  (:func:`find_mention` over :func:`_bare_text`) so the two cannot disagree.
* **Possible duplicates** — two pages whose titles (or a title and an alias)
  are the same once normalised, or close enough (:func:`difflib.SequenceMatcher`)
  to be worth a look.
* **Orphans** — a live page nothing links to.
* **Stale** — a page last edited before a session it appeared in: the story
  moved past it without anyone going back to update it.
* **Outside pictures** — a page showing a picture from another site, which
  :func:`bring_pictures_in` can copy here.
"""

from __future__ import annotations

import difflib
import re
import uuid
from dataclasses import dataclass, field

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.addons import policy
from app.models.lore_entry import (
    LoreEntry,
    LoreEntryAlias,
    LoreLink,
    LoreSessionAppearance,
)
from app.models.session import Session
from app.services import wiki_audience, wiki_links, wiki_text

#: Above this many live pages, a duplicate scan (O(n^2) over titles) is
#: skipped rather than made to pay for itself with a slow request; the GM
#: still gets every other list.
_DUPLICATE_SCAN_CAP = 400
#: A near-duplicate needs at least this close a match to be worth a look.
_DUPLICATE_RATIO = 0.85
#: How many rows each list returns at most.
_LIST_CAP = 100

_WORD = re.compile(r"\w+")


@dataclass
class HealthReport:
    wanted: list[dict] = field(default_factory=list)
    unlinked_mentions: list[dict] = field(default_factory=list)
    possible_duplicates: list[dict] = field(default_factory=list)
    orphans: list[dict] = field(default_factory=list)
    stale: list[dict] = field(default_factory=list)
    outside_pictures: list[dict] = field(default_factory=list)


def _page_out(entry: LoreEntry) -> dict:
    return {
        "id": str(entry.id),
        "title": entry.title,
        "entry_type": getattr(entry.entry_type, "value", entry.entry_type),
    }


async def _live_pages(db: AsyncSession, campaign_id: uuid.UUID) -> list[LoreEntry]:
    return list(
        (
            await db.execute(
                select(LoreEntry)
                .where(
                    LoreEntry.campaign_id == campaign_id,
                    LoreEntry.deleted_at.is_(None),
                    LoreEntry.proposed_by_bot.is_(False),
                )
                .order_by(LoreEntry.title, LoreEntry.id)
            )
        )
        .scalars()
        .all()
    )


async def _wanted(db: AsyncSession, campaign_id: uuid.UUID) -> list[dict]:
    rows = (
        await db.execute(
            select(LoreLink.to_title, LoreLink.to_key, LoreLink.from_entry_id)
            .join(LoreEntry, LoreEntry.id == LoreLink.from_entry_id)
            .where(
                LoreLink.campaign_id == campaign_id,
                LoreLink.to_entry_id.is_(None),
                LoreEntry.deleted_at.is_(None),
                LoreEntry.proposed_by_bot.is_(False),
            )
        )
    ).all()
    by_key: dict[str, dict] = {}
    for row in rows:
        item = by_key.setdefault(
            row.to_key, {"title": row.to_title, "wanted_by": set()}
        )
        item["wanted_by"].add(row.from_entry_id)
    out = [
        {
            "title": item["title"],
            "wanted_by": [str(i) for i in sorted(item["wanted_by"], key=str)],
            "count": len(item["wanted_by"]),
        }
        for item in by_key.values()
    ]
    out.sort(key=lambda r: (-r["count"], r["title"].casefold()))
    return out[:_LIST_CAP]


async def _orphans(
    db: AsyncSession, campaign_id: uuid.UUID, pages: list[LoreEntry]
) -> list[dict]:
    linked = set(
        (
            await db.execute(
                select(LoreLink.to_entry_id.distinct()).where(
                    LoreLink.campaign_id == campaign_id,
                    LoreLink.to_entry_id.is_not(None),
                )
            )
        )
        .scalars()
        .all()
    )
    return [_page_out(p) for p in pages if p.id not in linked][:_LIST_CAP]


def _blank(m: re.Match) -> str:
    return " " * len(m.group(0))


#: What the page draws as something other than prose, **in the order the
#: article renderer reads it** (``frontend/src/wiki/wikiText.js``,
#: ``extractAtoms``): a code span, a ``[[link]]`` or ``![[embed]]``, a footnote
#: reference, a picture, a web link. A paragraph is read as one run (its lines
#: joined by a space), so a construct may start on one line and end on the
#: next; :func:`_bare_text` reads each paragraph the same way. Each atom is
#: blanked whole, and once an atom is taken the later ones cannot start inside
#: it, as in the renderer. The server's own reading of a link and of code
#: (``wiki_links``) is blanked as well, so the two can only ever blank more.
#:
#: Every run is **bounded** (a member writes this text, and an unmatched opener
#: must not scan to the end of the paragraph for every opener after it). A
#: construct longer than its bound is not recognised, so a name inside it
#: counts as a bare mention; :func:`link_mention` checks what it writes.
_PH = ""
_RENDERER_CODE = re.compile(r"`[^`\n]{1,2000}`")
_RENDERER_LINK = re.compile(r"!?\[\[[^\[\]\n]{1,300}?\]\]")
_RENDERER_FOOTNOTE = re.compile(r"\[\^[^\]\s]{1,100}\]")
_RENDERER_IMAGE = re.compile(r"!\[[^\]\n]{0,200}\]\([^()\s]{1,1000}\)")
_RENDERER_WEBLINK = re.compile(r"\[[^\]\n]{1,200}\]\([^()\s]{1,1000}\)")
_ATOMS = (
    _RENDERER_CODE,
    _RENDERER_LINK,
    _RENDERER_FOOTNOTE,
    _RENDERER_IMAGE,
    _RENDERER_WEBLINK,
)
#: And what the server or a stray piece of a construct leaves behind: a
#: multi-backtick span, a web link's address whose label was too long, a bare
#: address, a footnote label, a heading's anchor.
_CODE = re.compile(r"(?<!`)(`{1,8})(?!`)[^`\n]{0,500}?(?<!`)\1(?!`)")
_WEB_TARGET = re.compile(r"(?<=\])\([^)\n]{0,200}\)")
_BARE_URL = re.compile(r"https?://\S{1,500}", re.IGNORECASE)
_FOOTNOTE_LABEL = re.compile(r"\[\^[^\]\n]{0,100}\]")
_HEADING_ANCHOR = re.compile(r"\{#[^}\n]{0,100}\}")
_OVER_URL = re.compile(r"https?://\S{501}", re.IGNORECASE)
#: How the frontend's ``parseBlocks`` sees a line (``wikiText.js``, on the
#: trimmed line, any indent). A line it calls any of these is **not prose**:
#: the server's own reading may differ, so where the two could disagree the
#: line is blanked, never linked.
_FE_HEADING = re.compile(r"^#{1,6}\s+\S")
_FE_HR = re.compile(r"^(-{3,}|\*{3,})\s*$")
_FE_FENCE_OPEN = re.compile(r"^(`{3,}|~{3,})(.*)$")
_FE_FENCE_CLOSE = re.compile(r"^(`{3,}|~{3,})\s*$")
_FE_FOOTNOTE_DEF = re.compile(r"^ {0,3}\[\^[^\]\s]+\]:")
_FE_LIST = re.compile(r"^([-*+]|\d+[.)])\s+(.*)$")
_FE_TABLE_ROW = re.compile(r"^\|.*\|$")
_EOL = re.compile(r"(\r\n|\r|\n)")
#: A page longer than this is not searched at all, and a paragraph longer than
#: the second is not searched either (it is no prose): the work stays linear.
_BODY_SCAN_CAP = 500_000
_PARAGRAPH_SCAN_CAP = 20_000


_CODE_CAP = 2000


_NOT_A_LINK_TITLE = re.compile(r"[\[\]|#\n\r]")


def _fenced_either(lines: list[str]) -> list[bool]:
    """Per line, whether the server's reading *or* the frontend's says it is in
    (or opens or closes) a fenced block. Where they end it in different
    places, the later end wins."""
    server = wiki_text._fenced(lines)
    out: list[bool] = []
    fence: tuple[str, int] | None = None
    for i, line in enumerate(lines):
        t = line.strip()
        if fence is None:
            m = _FE_FENCE_OPEN.match(t)
            if m:
                fence = (m.group(1)[0], len(m.group(1)))
                out.append(True)
            else:
                out.append(server[i])
        else:
            out.append(True)
            m = _FE_FENCE_CLOSE.match(t)
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= fence[1]:
                fence = None
    return [f or s for f, s in zip(out, server, strict=True)]


def _blank_atoms(run: str) -> str | None:
    """*run* (one paragraph, line breaks already spaces) with every construct
    that is not prose blanked to spaces, same length. None when a construct
    was left unrecognised because it was longer than its bound: the caller
    then treats the whole paragraph as not prose."""
    work = run
    for pattern in _ATOMS:
        work = pattern.sub(lambda m: _PH * len(m.group(0)), work)
    for pattern in (_CODE, _WEB_TARGET, _BARE_URL, _FOOTNOTE_LABEL, _HEADING_ANCHOR):
        work = pattern.sub(lambda m: _PH * len(m.group(0)), work)
    # What is left of an opener whose closer is out of reach.
    if _OVER_URL.search(run):
        return None
    for opener, closer in (("[[", "]]"), ("[^", "]"), ("{#", "}"), ("](", ")")):
        at = work.find(opener)
        if at != -1 and work.find(closer, at + 2) != -1:
            return None
    ticks = [m.start() for m in re.finditer("`", work)]
    for x, y in zip(ticks, ticks[1:]):
        if y - x > 1 and "`" not in work[x + 1 : y] and y - x > _CODE_CAP:
            return None
    return "".join(
        " " if w == _PH and r != _PH else r for w, r in zip(work, run, strict=True)
    )


def _quote_prefix(line: str) -> int:
    """How many leading characters of a ``>`` line are the quote mark."""
    n = len(line) - len(line.lstrip())
    n += 1  # the ">"
    if n < len(line) and line[n].isspace():
        n += 1
    return n


def _bare_text(body: str | None) -> str:
    """*body* with everything that is not a bare mention blanked to spaces,
    **the same length** and with the same line breaks, so a position found in
    it is a position in the stored text.

    Blanked: ``:::`` marker lines (text inside a block stays); fenced code by
    either reading; headings, footnote definitions, rules; and in each
    paragraph (a run of plain lines, or of ``>`` lines with the mark taken
    off, as the renderer reads them) the constructs of :data:`_ATOMS` and
    their leftovers. List items and table rows stand alone and the line after
    one starts a new paragraph. A paragraph holding a construct longer than
    its bound, a paragraph over ``_PARAGRAPH_SCAN_CAP`` and a page over
    ``_BODY_SCAN_CAP`` are blanked whole: nothing in them is a mention.
    """
    body = body or ""
    if len(body) > _BODY_SCAN_CAP:
        return re.sub(r"[^\r\n]", " ", body)
    parts = _EOL.split(body)
    lines = parts[0::2]
    breaks = parts[1::2]
    fenced = _fenced_either(lines)
    out = list(lines)
    group: list[tuple[int, int]] = []  # (line index, characters to skip)

    def gap(i: int) -> int:
        return len(breaks[i]) if i < len(breaks) else 0

    def flush() -> None:
        if not group:
            return
        run = "".join(lines[i][skip:] + " " * gap(i) for i, skip in group)
        blanked = None if len(run) > _PARAGRAPH_SCAN_CAP else _blank_atoms(run)
        if blanked is None:
            blanked = " " * len(run)
        at = 0
        for i, skip in group:
            width = len(lines[i]) - skip
            out[i] = " " * skip + blanked[at : at + width]
            at += width + gap(i)
        group.clear()

    quoting = False
    for i, line in enumerate(lines):
        t = line.strip()
        if fenced[i] or wiki_text.MARKER.match(line):
            flush()
            quoting = False
            out[i] = " " * len(line)
            continue
        if not t:
            flush()
            quoting = False
            continue
        alone = (
            _FE_HEADING.match(t)
            or _FE_FOOTNOTE_DEF.match(t)
            or _FE_HR.match(t)
            or _FE_LIST.match(t)
            or _FE_TABLE_ROW.match(t)
            or t.startswith("|")
        )
        if t.startswith(">"):
            if not quoting:
                flush()
            quoting = True
            skip = _quote_prefix(line)
            inner = line[skip:].strip()
            if (
                not inner
                or inner.startswith(">")
                or _FE_HEADING.match(inner)
                or _FE_FOOTNOTE_DEF.match(inner)
                or _FE_HR.match(inner)
                or _FE_LIST.match(inner)
                or inner.startswith("|")
                or _FE_FENCE_OPEN.match(inner)
            ):
                out[i] = " " * len(line)
            else:
                group.append((i, skip))
            continue
        if quoting or alone:
            flush()
        quoting = False
        if alone:
            # A heading, a footnote definition and a rule are not prose; a
            # list item or table row is drawn by its own rules, so it is
            # read by itself and nothing after it joins it.
            if _FE_LIST.match(t) and not (
                _FE_HEADING.match(t) or _FE_FOOTNOTE_DEF.match(t) or _FE_HR.match(t)
            ):
                group.append((i, 0))
                flush()
            else:
                out[i] = " " * len(line)
            if t.startswith("|"):
                out[i] = " " * len(line)
            continue
        group.append((i, 0))
        # A plain line continues the paragraph until a blank or another block.
    flush()
    parts[0::2] = out
    return "".join(parts)


def _matches(text: str, name: str):
    """Each place *name* appears as its own word(s) in *text*, ignoring case,
    in order, **skipping** one that would become something else if linked: the
    character before it is ``!`` (``![[…]]`` is an embed) or ``\\`` (an escape)."""
    if not name.strip():
        return
    pattern = r"(?<!\w)" + re.escape(name.strip()) + r"(?!\w)"
    for m in re.finditer(pattern, text, re.IGNORECASE):
        if m.start() > 0 and text[m.start() - 1] in "!\\":
            continue
        yield m


def _mentions(text: str, name: str) -> bool:
    """Whether *name* appears as its own word(s) in *text*, ignoring case."""
    return next(_matches(text, name), None) is not None


#: How many places one name is tried at before :func:`link_mention` gives up.
_TRIES = 200


def find_mention(text: str, names: list[str]) -> list[re.Match]:
    """The places any of *names* appears in *text* (already
    :func:`_bare_text`), earliest first, the longer name first where two start
    together; at most ``_TRIES`` in all. Not only the first: the caller takes
    the first one it can write a link over."""
    import heapq
    from itertools import islice

    streams = [_matches(text, name) for name in names]
    merged = heapq.merge(*streams, key=lambda m: (m.start(), -(m.end() - m.start())))
    return list(islice(merged, _TRIES))


async def _unlinked_mentions(
    db: AsyncSession, campaign_id: uuid.UUID, pages: list[LoreEntry]
) -> list[dict]:
    if len(pages) > _DUPLICATE_SCAN_CAP:
        return []
    names: dict[uuid.UUID, list[str]] = {p.id: [p.title] for p in pages}
    for alias in (
        await db.execute(
            select(LoreEntryAlias.lore_entry_id, LoreEntryAlias.alias).where(
                LoreEntryAlias.lore_entry_id.in_([p.id for p in pages]),
                # A former name is never offered as a link (#1377).
                LoreEntryAlias.kind == "alias",
            )
        )
    ).all():
        names.setdefault(alias.lore_entry_id, []).append(alias.alias)

    already_linked: set[tuple[uuid.UUID, uuid.UUID]] = set(
        (r.from_entry_id, r.to_entry_id)
        for r in (
            await db.execute(
                select(LoreLink.from_entry_id, LoreLink.to_entry_id).where(
                    LoreLink.campaign_id == campaign_id,
                    LoreLink.to_entry_id.is_not(None),
                )
            )
        ).all()
    )

    out: list[dict] = []
    for mentioner in pages:
        # The body with everything that is not a bare mention blanked (an
        # existing [[link]], code, a marker line, an address), so a name
        # spelled there isn't flagged; :func:`link_mention` reads it the same.
        haystack = _bare_text(mentioner.body)
        for target in pages:
            if target.id == mentioner.id:
                continue
            if (mentioner.id, target.id) in already_linked:
                continue
            if _NOT_A_LINK_TITLE.search(target.title):
                continue  # no link can be written to it from here
            if any(_mentions(haystack, name) for name in names.get(target.id, [])):
                out.append(
                    {
                        "from": _page_out(mentioner),
                        "to": _page_out(target),
                    }
                )
                if len(out) >= _LIST_CAP:
                    return out
    return out


async def _possible_duplicates(pages: list[LoreEntry]) -> list[dict]:
    if len(pages) > _DUPLICATE_SCAN_CAP:
        return []
    seen: set[frozenset[uuid.UUID]] = set()
    out: list[dict] = []
    for i, a in enumerate(pages):
        key_a = wiki_links.key(a.title)
        for b in pages[i + 1 :]:
            key_b = wiki_links.key(b.title)
            pair = frozenset({a.id, b.id})
            if pair in seen:
                continue
            if key_a == key_b:
                ratio = 1.0
            else:
                ratio = difflib.SequenceMatcher(None, key_a, key_b).ratio()
                if ratio < _DUPLICATE_RATIO:
                    continue
            seen.add(pair)
            out.append({"a": _page_out(a), "b": _page_out(b), "exact": key_a == key_b})
            if len(out) >= _LIST_CAP:
                return out
    return out


async def _stale(
    db: AsyncSession, campaign_id: uuid.UUID, pages: list[LoreEntry]
) -> list[dict]:
    if not pages:
        return []
    appearances = (
        await db.execute(
            select(
                LoreSessionAppearance.lore_entry_id,
                Session.id,
                Session.number,
                Session.confirmed_time,
                Session.created_at,
            )
            .join(Session, Session.id == LoreSessionAppearance.session_id)
            .where(
                LoreSessionAppearance.lore_entry_id.in_([p.id for p in pages]),
                Session.campaign_id == campaign_id,
            )
        )
    ).all()
    latest: dict[uuid.UUID, tuple] = {}
    for row in appearances:
        at = row.confirmed_time or row.created_at
        current = latest.get(row.lore_entry_id)
        if current is None or at > current[0]:
            latest[row.lore_entry_id] = (at, row.number)
    out = []
    for p in pages:
        seen = latest.get(p.id)
        if seen is None:
            continue
        at, number = seen
        if at > p.updated_at:
            out.append({**_page_out(p), "appeared_in_session": number})
    out.sort(key=lambda r: -r["appeared_in_session"])
    return out[:_LIST_CAP]


async def report(db: AsyncSession, campaign_id: uuid.UUID) -> HealthReport:
    pages = await _live_pages(db, campaign_id)
    return HealthReport(
        wanted=await _wanted(db, campaign_id),
        unlinked_mentions=await _unlinked_mentions(db, campaign_id, pages),
        possible_duplicates=await _possible_duplicates(pages),
        orphans=await _orphans(db, campaign_id, pages),
        stale=await _stale(db, campaign_id, pages),
        outside_pictures=_outside_picture_pages(pages),
    )


__all__ = ["HealthReport", "report", "bring_pictures_in"]


# -- "Link it" (D301) ---------------------------------------------------------


class LinkMentionError(Exception):
    """Why a mention was not linked; ``status`` is the HTTP answer."""

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


MENTION_GONE = "That mention is gone; the page has changed."
#: The longest a page's text may be (the editor's own limit).
MAX_BODY = 100_000
_NOT_IN_A_LINK = re.compile(r"[\[\]|#\n\r]")


@dataclass
class LinkedMention:
    mentioner: LoreEntry
    target: LoreEntry
    written: str
    version_id: uuid.UUID
    """The page's version now (its ``version_id``)."""
    undo_version_id: uuid.UUID
    """The snapshot of the page as it was: ``.../versions/{id}/restore``."""


def _link_text(
    names: wiki_links.NameIndex, target: LoreEntry, matched: str, aliases: list[str]
) -> str | None:
    """The link to write for *matched*, in the form that reaches *target*:
    its title, else (a title two pages share) an alias that is only its own.
    ``[[Title]]`` when *matched* reads exactly as that; else
    ``[[Title|matched]]``, so the sentence keeps its own words."""
    for name in [target.title, *aliases]:
        if _NOT_IN_A_LINK.search(name) or _NOT_IN_A_LINK.search(matched):
            continue
        if names.resolve(wiki_links.key(name)) != target.id:
            continue
        return f"[[{name}]]" if name == matched else f"[[{name}|{matched}]]"
    return None


async def link_mention(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    from_id: uuid.UUID,
    to_id: uuid.UUID,
    *,
    editor_id: uuid.UUID,
) -> LinkedMention:
    """Link the first bare mention of *to_id* in *from_id*'s text, as that
    editor's ordinary edit (:func:`lore_service.update_lore_entry`: version,
    link index, Recent changes, summary). GM-only; the caller checks that."""
    from app.services import lore_service

    if from_id == to_id:
        raise LinkMentionError(404, "Wayside Table can't find that page.")
    # Both pages must be this campaign's before anything is locked.
    mentioner = await lore_service.get_lore_entry(db, from_id, campaign_id)
    target = await lore_service.get_lore_entry(db, to_id, campaign_id)
    if (
        mentioner is None
        or target is None
        or mentioner.proposed_by_bot
        or target.proposed_by_bot
    ):
        raise LinkMentionError(404, "Wayside Table can't find that page.")
    if wiki_audience.is_unidentified(target) or not wiki_audience.can_see_page(
        wiki_text.TABLE_VIEWER, target
    ):
        # The link writes the page's name into this page's text, which anyone
        # who may edit or read it as source sees; a page the whole table may
        # not know of keeps its name out of it. (A GM links it by hand.)
        raise LinkMentionError(422, "Not shared with everyone. Link it in the editor.")
    # Held until this request ends: the text read below is the text saved over.
    await db.execute(
        select(LoreEntry.version_id).where(LoreEntry.id == from_id).with_for_update()
    )
    mentioner = await lore_service.get_lore_entry(db, from_id, campaign_id, fresh=True)
    if mentioner is None:
        raise LinkMentionError(404, "Wayside Table can't find that page.")

    already = await db.scalar(
        select(LoreLink.id)
        .where(
            LoreLink.campaign_id == campaign_id,
            LoreLink.from_entry_id == mentioner.id,
            LoreLink.to_entry_id == target.id,
        )
        .limit(1)
    )
    if already is not None:
        raise LinkMentionError(409, MENTION_GONE)

    body = mentioner.body or ""
    aliases = list(
        (
            await db.execute(
                select(LoreEntryAlias.alias).where(
                    LoreEntryAlias.lore_entry_id == target.id,
                    LoreEntryAlias.kind == "alias",
                )
            )
        )
        .scalars()
        .all()
    )
    names = await wiki_links.load_names(db, campaign_id)
    haystack = _bare_text(body)
    mentions = find_mention(haystack, [target.title, *aliases])
    chosen: tuple[int, int, str, re.Match] | None = None
    for m in mentions:
        written = _link_text(names, target, body[m.start() : m.end()], aliases)
        if written is not None:
            chosen = (m.start(), m.end(), written, m)
            break
    if chosen is None:
        if mentions:
            raise LinkMentionError(
                422, "More than one page has that name. Link it in the editor."
            )
        raise LinkMentionError(409, MENTION_GONE)
    start, end, written, found = chosen
    # The offset is into the stored text: the blanked copy is the same length,
    # the characters there are the name as written, and the link that results
    # is read by the server's own parser as exactly one more link. Otherwise
    # nothing is saved.
    new_body = body[:start] + written + body[end:]
    if len(new_body) > MAX_BODY:
        raise LinkMentionError(422, "The page is too long to add a link.")
    if (
        len(haystack) != len(body)
        or haystack[start:end] != body[start:end]
        or not found.re.fullmatch(body[start:end])
        or len(wiki_links.parse(new_body)[0]) != len(wiki_links.parse(body)[0]) + 1
    ):
        raise LinkMentionError(409, MENTION_GONE)

    made: dict = {}
    updated = await lore_service.update_lore_entry(
        db, mentioner, {"body": new_body}, editor_id=editor_id, made=made
    )
    return LinkedMention(
        mentioner=updated,
        target=target,
        written=written,
        version_id=made["version_id"],
        undo_version_id=made["snapshot_id"],
    )


# -- "Pictures still on other sites" (#1181) ----------------------------------

#: A picture in the page's text whose address is on another site. The same
#: shape the renderer reads as a picture (``_RENDERER_IMAGE``), with the
#: address captured. The page draws only pictures stored here (#1138); one of
#: these is shown as a link until it is brought in.
_OUTSIDE_IMAGE = re.compile(r"!\[([^\]\n]{0,200})\]\(([^()\s]{1,1000})\)")
_OUTSIDE_ADDRESS = re.compile(r"https?://", re.IGNORECASE)
#: How many pictures one press of "Bring it in" fetches at most.
BRING_IN_CAP = 10
PICTURE_GONE = "That picture is gone; the page has changed."


def outside_pictures(body: str | None) -> list[tuple[int, int, str]]:
    """``(start, end, address)`` of every picture in *body* whose address is on
    another site, in order; *start* and *end* are the address's own positions
    in *body*. Pictures inside fenced code or an inline code span are text,
    not pictures, and are not found."""
    body = body or ""
    if len(body) > _BODY_SCAN_CAP:
        return []
    parts = _EOL.split(body)
    lines = parts[0::2]
    breaks = parts[1::2]
    fenced = _fenced_either(lines)
    masked_lines = [
        " " * len(line) if inside else _RENDERER_CODE.sub(_blank, line)
        for line, inside in zip(lines, fenced, strict=True)
    ]
    masked = "".join(
        line + (breaks[i] if i < len(breaks) else "")
        for i, line in enumerate(masked_lines)
    )
    return [
        (m.start(2), m.end(2), m.group(2))
        for m in _OUTSIDE_IMAGE.finditer(masked)
        if _OUTSIDE_ADDRESS.match(m.group(2))
    ]


def _host(address: str) -> str:
    from urllib.parse import urlsplit

    try:
        return urlsplit(address).hostname or ""
    except ValueError:
        return ""


def _outside_picture_pages(pages: list[LoreEntry]) -> list[dict]:
    out = []
    for page in pages:
        found = outside_pictures(page.body)
        if not found:
            continue
        addresses = list(dict.fromkeys(a for _s, _e, a in found))
        out.append(
            {
                **_page_out(page),
                "count": len(addresses),
                "pictures": [
                    {"url": a, "host": _host(a)} for a in addresses[:BRING_IN_CAP]
                ],
            }
        )
    return out[:_LIST_CAP]


@dataclass
class BroughtIn:
    page: LoreEntry
    brought_in: list[dict]
    failed: list[dict]
    remaining: int
    version_id: uuid.UUID
    undo_version_id: uuid.UUID


async def bring_pictures_in(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    *,
    editor_id: uuid.UUID,
    url: str | None = None,
) -> BroughtIn:
    """Bring the page's outside pictures in (all, at most :data:`BRING_IN_CAP`,
    or just *url*): each is downloaded once and stored as the page's
    attachment, and the page's text is rewritten to the stored address as
    *editor_id*'s ordinary edit (a version, the link index, Recent changes), so
    it shows in History and can be undone. GM-only; the caller checks that.

    A picture that cannot be fetched stays a link and is listed in ``failed``
    with the reason. Nothing is saved when none could be brought in, or when
    the page changed while the pictures were downloading (409); a picture
    stored for text that is no longer there is taken back."""
    from app.services import lore_service, picture_import

    page = await lore_service.get_lore_entry(db, entry_id, campaign_id)
    if page is None or page.proposed_by_bot:
        raise LinkMentionError(404, "Wayside Table can't find that page.")
    addresses = list(dict.fromkeys(a for _s, _e, a in outside_pictures(page.body)))
    if url is not None:
        if url not in addresses:
            raise LinkMentionError(409, PICTURE_GONE)
        addresses = [url]
    if not addresses:
        raise LinkMentionError(409, PICTURE_GONE)

    stored: dict[str, object] = {}
    failed: list[dict] = []
    for address in addresses[:BRING_IN_CAP]:
        try:
            stored[address] = await picture_import.fetch_and_attach(
                db, page, address, editor_id
            )
        except picture_import.BringInError as exc:
            failed.append({"url": address, "detail": exc.detail})
        except (HTTPException, policy.AddonRefused, policy.AddonUnavailable):
            # Over the fetch limit (or the counter is down), or the add-on
            # said no: what was stored
            # for this press is taken back, and the refusal is the answer.
            for name in list(stored):
                await picture_import.discard(db, campaign_id, stored[name])
            raise
    if not stored:
        # Every one failed: the first reason is the answer (the rate limit's
        # own refusal has already propagated).
        raise LinkMentionError(422, failed[0]["detail"])

    async def take_back(names: list[str]) -> None:
        for name in names:
            await picture_import.discard(db, campaign_id, stored[name])

    # Held until this request ends: the text read below is the text saved over.
    await db.execute(
        select(LoreEntry.version_id).where(LoreEntry.id == entry_id).with_for_update()
    )
    page = await lore_service.get_lore_entry(db, entry_id, campaign_id, fresh=True)
    if page is None:
        await take_back(list(stored))
        raise LinkMentionError(404, "Wayside Table can't find that page.")
    body = page.body or ""
    new_body = body
    used: set[str] = set()
    for start, end, address in reversed(outside_pictures(body)):
        att = stored.get(address)
        if att is None:
            continue
        stored_address = f"/api/campaigns/{campaign_id}/files/{att.id}"
        new_body = new_body[:start] + stored_address + new_body[end:]
        used.add(address)
    await take_back([a for a in stored if a not in used])
    if not used:
        raise LinkMentionError(409, PICTURE_GONE)
    if len(new_body) > MAX_BODY:
        await take_back(list(used))
        raise LinkMentionError(422, "The page is too long to bring these in.")

    made: dict = {}
    updated = await lore_service.update_lore_entry(
        db, page, {"body": new_body}, editor_id=editor_id, made=made
    )
    failed = [f for f in failed if f["url"] not in used]
    left = len({a for _s, _e, a in outside_pictures(new_body)})
    return BroughtIn(
        page=updated,
        brought_in=[
            {
                "from": address,
                "to": f"/api/campaigns/{campaign_id}/files/{stored[address].id}",
                "attachment_id": str(stored[address].id),
            }
            for address in addresses
            if address in used
        ],
        failed=failed,
        remaining=left,
        version_id=made["version_id"],
        undo_version_id=made["snapshot_id"],
    )
