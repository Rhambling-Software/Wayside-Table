"""Links, references and names in the wiki's text (lane 8 PR 2a, #734).

**Links** (IS-033) are written ``[[Odile Marsh]]``, ``[[Odile Marsh|the
surveyor]]``, ``[[Odile Marsh#Wants]]``, and ``![[Blackfen adder]]`` to embed
one. **References** (IS-042, IS-130 to IS-134) are Markdown footnotes with a
typed target::

    [^1]: https://example.org/the-survey
    [^2]: thread:<id>          (or post:<id> — "decided in")
    [^3]: session:<id>@0:42:10
    [^4]: rule:<reference_entry_id>

Both live and hide with the block they are written in: a link inside a
``:::gm`` block is the GMs' only, wherever it is used.

Two ways they are read:

* **A page's own links and footnotes** are parsed from the text *as the
  reader reads it* (``render_for``'s output) every time it is read, so they
  can never disagree with the text in front of them (:func:`links_for`,
  :func:`references_for`).
* **Across pages** — "Mentioned in", the rename rewrite, Wiki health — they
  are records: ``lore_links`` and ``lore_references``, rewritten from the
  stored text on every save in the same transaction (:func:`index_page`),
  each remembering the block it sat in, which is resolved when *read*
  (:func:`app.services.wiki_text.blocks_visible`).

**Names (D72).** A link's name means the page with that title, else the page
with that other name (an alias, or the title without its "(kind)": the bare
name of *Kettlebridge (town)* is *Kettlebridge*), else nothing yet (a dashed,
wanted link). A name two pages share opens the disambiguation page
(:func:`pages_named`) unless a GM has pointed it at one
(``lore_name_targets``). Matching ignores case and runs of spaces. Every
reader gets it among the pages *they* can see: a link to a page they can't
see is plain text, never "wanted".

**The server never fetches a URL.** Only ``http`` and ``https`` addresses are
kept as links at all; anything else is a footnote of words.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field


from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession


from app.models.lore_entry import (
    LoreEntry,
    LoreEntryAlias,
    LoreLink,
    LoreNameTarget,
    LoreReference,
)
from app.services import wiki_audience, wiki_text
from app.services import audience_service
from app.services.audience_service import Roster, Viewer

# ── Parsing ──────────────────────────────────────────────────────────────────

#: ``[[target]]``, ``[[target|shown]]``, ``[[target#section]]``, ``![[embed]]``.
LINK = re.compile(r"(?<!\\)(!?)\[\[([^\[\]\n]+?)\]\]")
#: A footnote's definition: ``[^label]: target``.
#: Match it with :func:`footnote`, which leaves out the spaces at the end.
_FOOTNOTE = re.compile(r"^ {0,3}\[\^([^\]\s]+)\]:[ \t]*(.*)$")
#: Inline code, where ``[[`` is text.
INLINE_CODE = re.compile(r"(`+)[^`\n]*?\1")
URL = re.compile(r"^https?://[^\s<>\"']+$", re.IGNORECASE)
TYPED = re.compile(r"^(thread|post|rule|session):([0-9a-fA-F-]{32,36})(?:@(\S+))?$")
TIME = re.compile(r"^(?:(\d{1,9}):)?(\d{1,2}):(\d{1,2})$|^(\d{1,18})$")
#: The most ``lore_references.at_seconds`` holds.
MAX_SECONDS = 2**31 - 1
#: The trailing "(kind)" D72 adds: the bare name of "Kettlebridge (town)".
QUALIFIED = re.compile(r"^(.*\S)\s*\([^()]*\)\s*$")


@dataclass(frozen=True)
class ParsedLink:
    title: str
    section: str | None
    display: str | None
    embed: bool
    block: str | None
    """The opening lines of the blocks the link is inside, joined by a
    newline; None in the open text."""
    line: int
    position: int


@dataclass(frozen=True)
class ParsedReference:
    label: str
    kind: str
    url: str | None
    target_id: uuid.UUID | None
    at_seconds: int | None
    note: str | None
    block: str | None
    line: int
    position: int


def key(name: str | None) -> str:
    """How names are matched: case and runs of spaces ignored."""
    return " ".join((name or "").casefold().split())


def bare_name(title: str | None) -> str | None:
    """The title without a trailing "(…)", or None if it has none."""
    m = QUALIFIED.match((title or "").strip())
    return m.group(1).strip() if m else None


def _seconds(value: str | None) -> int | None:
    if not value:
        return None
    m = TIME.match(value)
    if not m:
        return None
    if m.group(4) is not None:
        seconds = int(m.group(4))
    else:
        hours = int(m.group(1) or 0)
        seconds = hours * 3600 + int(m.group(2)) * 60 + int(m.group(3))
    # No recording is that long, and the column can't hold it (#1651).
    return seconds if seconds <= MAX_SECONDS else None


def parse_target(raw: str) -> tuple[str, str | None, uuid.UUID | None, int | None]:
    """A footnote's target as ``(kind, url, target_id, at_seconds)``."""
    text = raw.strip()
    first = text.split(None, 1)[0] if text else ""
    if URL.match(first):
        return "url", first, None, None
    m = TYPED.match(first)
    if m:
        try:
            target = uuid.UUID(m.group(2))
        except ValueError:
            return "note", None, None, None
        kind = m.group(1)
        at = _seconds(m.group(3)) if kind == "session" else None
        return kind, None, target, at
    return "note", None, None, None


def footnote(line: str) -> re.Match[str] | None:
    """The line as a footnote's definition: group 1 its label, group 2 its
    target without the spaces around it."""
    return _FOOTNOTE.match(line.rstrip(" \t"))


_TYPED_HISTORY = re.compile(
    r"^(thread|post|session):([0-9a-fA-F-]{32,36})((?:@\S+)?)\s*(.*)$",
    re.IGNORECASE,
)


def moved_footnote(
    found: re.Match[str], moved: dict[tuple[str, uuid.UUID], uuid.UUID]
) -> str | None:
    """A :func:`footnote` that names a session, thread or post of another
    campaign, naming this one's instead. *moved* is ``(kind, old id)`` to the
    new id. One that isn't in it is its words alone. ``None`` for a footnote
    that names none of the three."""
    target = _TYPED_HISTORY.match(found.group(2).strip())
    if target is None:
        return None
    kind, old, at, said = target.groups()
    try:
        new = moved.get((kind.lower(), uuid.UUID(old)))
    except ValueError:
        new = None
    if new is None:
        text = said.strip() or "A reference that was not copied."
    else:
        text = f"{kind}:{new}{at} {said}".rstrip()
    return f"[^{found.group(1)}]: {text}"


def move_footnotes(text: str, moved: dict[tuple[str, uuid.UUID], uuid.UUID]) -> str:
    """*text* from another campaign with its footnotes as
    :func:`moved_footnote` has them, and otherwise as it was."""
    if "[^" not in text:
        return text
    lines = wiki_text.normalise(text).split("\n")
    fenced = wiki_text._fenced(lines)
    out = []
    for i, line in enumerate(lines):
        found = None if fenced[i] else footnote(line)
        out.append((found and moved_footnote(found, moved)) or line)
    new = "\n".join(out)
    return text if new == wiki_text.normalise(text) else new


def _scan(text: str | None):
    """Each footnote and link in *text*, in order, as ``(line index,
    footnote match, link match)`` with one of the two matches None.

    The one reading of "what is a link here", for :func:`parse` and for
    :func:`count`. Marker lines hold neither. Lines in a fenced code block,
    and inline code, are text: ``[[`` there is not a link.
    """
    lines = wiki_text.normalise(text).split("\n")
    fenced = wiki_text._fenced(lines)
    for i, line in enumerate(lines):
        if fenced[i] or wiki_text.is_marker(line) or "[" not in line:
            continue
        f = footnote(line)
        if f:
            yield i, f, None
            continue
        for m in _links_in(line):
            target, _, _shown = m.group(2).partition("|")
            if target.partition("#")[0].strip():
                yield i, None, m


def _links_in(line: str):
    """Each ``[[…]]`` / ``![[…]]`` match in one line, outside inline code."""
    return LINK.finditer(INLINE_CODE.sub(lambda c: " " * len(c.group(0)), line))


def plain_text(text: str | None) -> str:
    """*text* as a reader should see it where wiki markup is not drawn: a
    recap, a note or a fact quoted in an email, a post, a list (#1135).

    ``[[T|shown]]`` is ``shown``; ``[[T]]`` and ``[[T#Section]]`` are ``T``
    (what the article shows for a link with no text of its own, section
    dropped); ``![[file]]`` is nothing, with no doubled space left behind; an
    escaped ``\\[[x]]`` is ``[[x]]`` as typed; a ``:::`` marker line is never
    shown. Everything else is left exactly as written. The same cases are run
    by the frontend's ``plainWikiText`` (``conformance/wiki_plain/``).

    This is not a projection: it decides nothing about who may read a block,
    and a session's summary or a note is not block text.
    """
    if not text:
        return text or ""
    out: list[str] = []
    for line in wiki_text.normalise(text).split("\n"):
        if wiki_text.is_marker(line):
            continue
        embedded = False
        if "[[" in line:
            parts: list[str] = []
            at = 0
            for m in _links_in(line):
                parts.append(line[at : m.start()])
                at = m.end()
                if m.group(1) == "!":
                    embedded = True
                    continue
                target, _, shown = m.group(2).partition("|")
                parts.append(shown.strip() or target.partition("#")[0].strip())
            parts.append(line[at:])
            line = "".join(parts).replace("\\[[", "[[")
        if embedded:
            line = re.sub(r"[ \t]{2,}", " ", line).strip()
            if not line:
                continue
        out.append(line)
    return "\n".join(out)


def substitute_links(text: str | None, render) -> str:
    """*text* with each ``[[…]]`` / ``![[…]]`` (outside inline code) replaced
    by ``render(embed, title, display)``: ``title`` is the target without its
    ``#section``, ``display`` the ``|shown`` text or None, both stripped.
    Everything else is left exactly as written. For a copy of a page that
    goes somewhere wiki markup is not drawn (a Foundry journal, D365)."""
    if not text or "[[" not in text:
        return text or ""
    out: list[str] = []
    for line in text.split("\n"):
        if "[[" in line:
            parts: list[str] = []
            at = 0
            for m in _links_in(line):
                parts.append(line[at : m.start()])
                at = m.end()
                target, _, shown = m.group(2).partition("|")
                parts.append(
                    render(
                        m.group(1) == "!",
                        target.partition("#")[0].strip(),
                        shown.strip() or None,
                    )
                )
            parts.append(line[at:])
            line = "".join(parts)
        out.append(line)
    return "\n".join(out)


def count(text: str | None) -> int:
    """How many links and footnotes :func:`parse` finds in *text*, without
    making them: the rows :func:`index_page` would write for a page with
    this text. For the count an import takes before it builds anything
    (``import_bounds``, #1105)."""
    if not text or "[" not in text:
        return 0
    return sum(1 for _found in _scan(text))


def parse(text: str | None) -> tuple[list[ParsedLink], list[ParsedReference]]:
    """Every link and footnote in *text*, in order, each with its block."""
    blocks = wiki_text.line_blocks(text)
    links: list[ParsedLink] = []
    refs: list[ParsedReference] = []
    position = 0
    for i, f, m in _scan(text):
        block = "\n".join(blocks[i]) if blocks[i] else None
        if f:
            kind, url, target, at = parse_target(f.group(2))
            refs.append(
                ParsedReference(
                    label=f.group(1),
                    kind=kind,
                    url=url,
                    target_id=target,
                    at_seconds=at,
                    note=(f.group(2).strip() or None) if kind == "note" else None,
                    block=block,
                    line=i + 1,
                    position=position,
                )
            )
            position += 1
            continue
        target, _, shown = m.group(2).partition("|")
        title, _, section = target.partition("#")
        links.append(
            ParsedLink(
                title=title.strip(),
                section=section.strip() or None,
                display=shown.strip() or None,
                embed=m.group(1) == "!",
                block=block,
                line=i + 1,
                position=position,
            )
        )
        position += 1
    return links, refs


_OPEN_TAIL = re.compile(r"!?\[\[[^\[\]\n]*$")
_CLOSE_HEAD = re.compile(r"^[^\[\]\n]*\]\]")


def plain_fragment(text: str | None) -> str:
    """:func:`plain_text` for a piece cut out of a longer text (a search
    headline): a link whose opening or closing brackets fell outside the
    cut goes with them, so the piece never starts or ends in half a link."""
    if not text:
        return text or ""
    text = _CLOSE_HEAD.sub("", text, count=1) if "]]" in text else text
    text = _OPEN_TAIL.sub("", text, count=1) if "[[" in text else text
    return plain_text(text).strip()


# ── Names ────────────────────────────────────────────────────────────────────


@dataclass
class NameIndex:
    """One campaign's names: which live pages each name could mean."""

    titles: dict[str, list[uuid.UUID]] = field(default_factory=dict)
    others: dict[str, list[uuid.UUID]] = field(default_factory=dict)
    targets: dict[str, uuid.UUID] = field(default_factory=dict)
    pages: dict[uuid.UUID, tuple[str, str]] = field(default_factory=dict)
    """``{id: (title, entry_type)}`` for every live page."""
    unidentified: dict[uuid.UUID, str] = field(default_factory=dict)
    """An unidentified item's name as the party knows it (IS-122): to anyone
    but a GM the page is never found by its own names, and is called this."""

    def hidden_from(self, viewer: Viewer) -> set[uuid.UUID]:
        """The pages *viewer* may not find by their names."""
        return set() if viewer.is_gm else set(self.unidentified)

    def title_for(self, entry_id: uuid.UUID, viewer: Viewer) -> str:
        if not viewer.is_gm and entry_id in self.unidentified:
            return self.unidentified[entry_id]
        return self.pages[entry_id][0]

    def add(self, entry_id: uuid.UUID, title: str, entry_type: str) -> None:
        self.pages[entry_id] = (title, entry_type)
        self.titles.setdefault(key(title), []).append(entry_id)
        bare = bare_name(title)
        if bare:
            self._other(key(bare), entry_id)

    def _other(self, name_key: str, entry_id: uuid.UUID) -> None:
        ids = self.others.setdefault(name_key, [])
        if entry_id not in ids:
            ids.append(entry_id)

    def resolve(self, name_key: str) -> uuid.UUID | None:
        """The one page a name means for everyone, or None (wanted, or a
        name pages share)."""
        target = self.targets.get(name_key)
        if target is not None and target in self.pages:
            return target
        titled = self.titles.get(name_key, [])
        if titled:
            return titled[0] if len(titled) == 1 else None
        others = self.others.get(name_key, [])
        return others[0] if len(others) == 1 else None

    def candidates(self, name_key: str) -> list[uuid.UUID]:
        """Every page the name could mean, before anyone's audience."""
        target = self.targets.get(name_key)
        found: list[uuid.UUID] = []
        if target is not None and target in self.pages:
            found.append(target)
        for entry_id in self.titles.get(name_key, []) + self.others.get(name_key, []):
            if entry_id not in found:
                found.append(entry_id)
        return found

    def for_reader(
        self, name_key: str, visible: set[uuid.UUID]
    ) -> tuple[str, list[uuid.UUID]]:
        """What a name means to one reader, among the pages they can see:
        ``("page", [id])``, ``("name", [ids…])`` for the disambiguation page,
        ``("plain", [])`` when it means only pages they can't see, or
        ``("wanted", [])`` when it means nothing yet."""
        if not self.candidates(name_key):
            return "wanted", []
        target = self.targets.get(name_key)
        if target is not None and target in visible:
            return "page", [target]
        titled = [e for e in self.titles.get(name_key, []) if e in visible]
        found = titled or [e for e in self.others.get(name_key, []) if e in visible]
        if not found:
            return "plain", []
        return ("page", found) if len(found) == 1 else ("name", found)


async def load_names(db: AsyncSession, campaign_id: uuid.UUID) -> NameIndex:
    """Titles, aliases and GM-chosen targets of a campaign's live pages (not
    trashed, not a proposal). Three queries."""
    names = NameIndex()
    rows = (
        await db.execute(
            select(
                LoreEntry.id,
                LoreEntry.title,
                LoreEntry.entry_type,
                LoreEntry.player_title,
                LoreEntry.identified_at,
            )
            .where(
                LoreEntry.campaign_id == campaign_id,
                LoreEntry.deleted_at.is_(None),
                LoreEntry.proposed_by_bot.is_(False),
            )
            .order_by(LoreEntry.created_at, LoreEntry.id)
        )
    ).all()
    for row in rows:
        names.add(row.id, row.title, getattr(row.entry_type, "value", row.entry_type))
        if wiki_audience.is_unidentified(row):
            names.unidentified[row.id] = row.player_title
    if names.pages:
        # By the campaign, through the pages, and not by a list of the pages'
        # ids: a list is one argument a page, and a statement takes 32,767
        # of them, so a wiki of more pages than that could be neither
        # imported nor saved to (#1105). The same pages as above.
        for alias in (
            await db.execute(
                select(LoreEntryAlias.lore_entry_id, LoreEntryAlias.alias)
                .join(LoreEntry, LoreEntry.id == LoreEntryAlias.lore_entry_id)
                .where(
                    LoreEntry.campaign_id == campaign_id,
                    LoreEntry.deleted_at.is_(None),
                    LoreEntry.proposed_by_bot.is_(False),
                    # A former name is never linked (#1377).
                    LoreEntryAlias.kind == "alias",
                )
            )
        ).all():
            names._other(key(alias.alias), alias.lore_entry_id)
    for target in (
        await db.execute(
            select(LoreNameTarget.name_key, LoreNameTarget.lore_entry_id).where(
                LoreNameTarget.campaign_id == campaign_id
            )
        )
    ).all():
        names.targets[target.name_key] = target.lore_entry_id
    return names


# ── The records ──────────────────────────────────────────────────────────────


async def index_page(
    db: AsyncSession,
    entry: LoreEntry,
    names: NameIndex | None = None,
    *,
    fresh: bool = False,
) -> int:
    """Rewrite *entry*'s ``lore_links`` and ``lore_references`` from its
    stored text, and return how many rows that added. The caller commits
    (the save's own transaction).

    *fresh* is for a page made in this same transaction, which has none to
    clear first (an import's pages, #1105): the two DELETEs are not sent.
    Each one looks through every row the session holds for rows to forget,
    so for an import of N pages they were 2N statements over N rows.
    """
    links, refs = parse(entry.body)
    if not fresh:
        await db.execute(delete(LoreLink).where(LoreLink.from_entry_id == entry.id))
        await db.execute(
            delete(LoreReference).where(LoreReference.lore_entry_id == entry.id)
        )
    if links and names is None:
        names = await load_names(db, entry.campaign_id)
    for link in links:
        name_key = key(link.title)
        db.add(
            LoreLink(
                campaign_id=entry.campaign_id,
                from_entry_id=entry.id,
                to_entry_id=names.resolve(name_key) if names else None,
                to_title=link.title,
                to_key=name_key,
                section=link.section,
                display=link.display,
                embed=link.embed,
                block=link.block,
                position=link.position,
            )
        )
    for ref in refs:
        db.add(
            LoreReference(
                campaign_id=entry.campaign_id,
                lore_entry_id=entry.id,
                label=ref.label,
                kind=ref.kind,
                url=ref.url,
                target_id=ref.target_id,
                at_seconds=ref.at_seconds,
                note=ref.note,
                block=ref.block,
                position=ref.position,
            )
        )
    return len(links) + len(refs)


async def relink(db: AsyncSession, campaign_id: uuid.UUID) -> int:
    """Re-resolve every link in the campaign after a name changed: a page
    made, renamed, trashed or put back, an alias, a proposal approved, a
    name's target. Returns how many links now point somewhere else. The
    caller commits."""
    names = await load_names(db, campaign_id)
    rows = (
        await db.execute(
            select(LoreLink.id, LoreLink.to_key, LoreLink.to_entry_id).where(
                LoreLink.campaign_id == campaign_id
            )
        )
    ).all()
    moves: dict[uuid.UUID | None, list[uuid.UUID]] = {}
    for row in rows:
        now = names.resolve(row.to_key)
        if now != row.to_entry_id:
            moves.setdefault(now, []).append(row.id)
    for target, ids in moves.items():
        await db.execute(
            update(LoreLink)
            .where(LoreLink.id.in_(ids))
            .values(to_entry_id=target)
            .execution_options(synchronize_session=False)
        )
    return sum(len(ids) for ids in moves.values())


# ── Reading ──────────────────────────────────────────────────────────────────


def _page_out(names: NameIndex, entry_id: uuid.UUID, viewer: Viewer) -> dict:
    _title, entry_type = names.pages[entry_id]
    return {
        "id": entry_id,
        "title": names.title_for(entry_id, viewer),
        "entry_type": entry_type,
    }


async def links_for(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    rendered: str,
    viewer: Viewer,
    names: NameIndex | None = None,
) -> list[dict]:
    """What each name linked in *rendered* (the text as *viewer* reads it)
    means to them, one row per name in the order first used:
    ``{title, state, entry_id, entry_type, pages}``. ``state`` is ``page``
    (open ``entry_id``), ``name`` (open the disambiguation page, which lists
    ``pages``), ``plain`` (show the words: it means only pages they can't
    see) or ``wanted`` (dashed: nobody has written it)."""
    links, _refs = parse(rendered)
    if not links:
        return []
    names = names or await load_names(db, campaign_id)
    order: list[tuple[str, str]] = []
    seen_keys: set[str] = set()
    for link in links:
        name_key = key(link.title)
        if name_key not in seen_keys:
            seen_keys.add(name_key)
            order.append((name_key, link.title))
    candidates = {e for name_key, _ in order for e in names.candidates(name_key)}
    visible = await wiki_audience.visible_page_ids(db, viewer, candidates)
    visible -= names.hidden_from(viewer)
    out = []
    for name_key, title in order:
        state, found = names.for_reader(name_key, visible)
        row: dict = {"title": title, "state": state, "entry_id": None}
        if state == "page":
            row.update(entry_id=found[0], entry_type=names.pages[found[0]][1])
        elif state == "name":
            row["pages"] = [_page_out(names, e, viewer) for e in found]
        out.append(row)
    return out


async def visible_links(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    viewer: Viewer,
    *texts: str | None,
    names: NameIndex | None = None,
) -> list[dict]:
    """The pages *viewer* may open that the ``[[links]]`` in *texts* mean, as
    ``{"target": <as written>, "id": <entry id>, "campaign_id": …}``, one row a name (#1135).

    For text that is shown as prose outside a page (a recap, a note, a fact):
    the browser draws a link only for a target listed here, and the words for
    every other. A name that means a page the viewer can't see, no page at
    all, or several pages (the disambiguation page is the article's) is
    **left out entirely**, so the answer can't tell the two apart or count
    what is hidden. Embeds are not links. Three queries for the names, one
    for the audience, however many links and texts there are.
    """
    order: dict[str, str] = {}
    for text in texts:
        if not text or "[[" not in text:
            continue
        for link in parse(text)[0]:
            if not link.embed:
                order.setdefault(key(link.title), link.title)
    if not order:
        return []
    names = names or await load_names(db, campaign_id)
    candidates = {e for name_key in order for e in names.candidates(name_key)}
    visible = await wiki_audience.visible_page_ids(db, viewer, candidates)
    visible -= names.hidden_from(viewer)
    out = []
    for name_key, title in order.items():
        state, found = names.for_reader(name_key, visible)
        if state == "page":
            out.append({"target": title, "id": found[0], "campaign_id": campaign_id})
    return out


async def visible_links_for_user(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    *texts: str | None,
) -> list[dict]:
    """:func:`visible_links` for a signed-in user: their audience is read
    from the campaign's roster. Nothing is queried when no text has a link."""
    if not any(t and "[[" in t for t in texts):
        return []
    roster = await audience_service.load_roster(db, campaign_id)
    return await visible_links(db, campaign_id, roster.viewer(user_id), *texts)


async def visible_links_as_gm(
    db: AsyncSession, campaign_id: uuid.UUID, *texts: str | None
) -> list[dict]:
    """:func:`visible_links` for a surface only a GM is ever sent (the prep
    sheet), where every live page is theirs to open."""
    if not any(t and "[[" in t for t in texts):
        return []
    viewer = Viewer(user_id=uuid.UUID(int=0), is_member=True, is_gm=True)
    return await visible_links(db, campaign_id, viewer, *texts)


async def pages_named(
    db: AsyncSession, campaign_id: uuid.UUID, name: str, viewer: Viewer
) -> list[dict]:
    """``GET /lore/by-name/{name}`` (D72): the pages *name* means to this
    reader — one to open, or several for the disambiguation page, each with
    its summary. Empty when it means nothing they can see."""
    names = await load_names(db, campaign_id)
    name_key = key(name)
    visible = await wiki_audience.visible_page_ids(
        db, viewer, names.candidates(name_key)
    )
    visible -= names.hidden_from(viewer)
    state, found = names.for_reader(name_key, visible)
    if state not in ("page", "name"):
        return []
    summaries = dict(
        (
            await db.execute(
                select(LoreEntry.id, LoreEntry.summary).where(LoreEntry.id.in_(found))
            )
        ).all()
    )
    return [{**_page_out(names, e, viewer), "summary": summaries.get(e)} for e in found]


async def fact_links(
    db: AsyncSession, viewer: Viewer, items: list[dict] | None, names: NameIndex
) -> list[dict]:
    """The pages the facts *items* (already as *viewer* reads them) link to
    by ``related_entry_id`` and *viewer* may open, as ``links_for`` rows
    (``state`` ``page``), so the margin can draw them as links. A page they
    can't see is left out, so the answer says nothing about it."""
    ids: set[uuid.UUID] = set()
    for item in items or []:
        raw = item.get("related_entry_id") if isinstance(item, dict) else None
        if raw:
            try:
                ids.add(uuid.UUID(str(raw)))
            except ValueError:
                continue
    ids &= set(names.pages)
    if not ids:
        return []
    visible = await wiki_audience.visible_page_ids(db, viewer, ids)
    return [
        {
            "title": names.title_for(e, viewer),
            "state": "page",
            "entry_id": e,
            "entry_type": names.pages[e][1],
        }
        for e in sorted(visible, key=str)
    ]


async def mentioned_in(
    db: AsyncSession, entry: LoreEntry, viewer: Viewer, roster: Roster | None
) -> list[dict]:
    """The pages that link to *entry* where *viewer* can read the link: the
    page itself visible to them, and the link outside every block they
    aren't in, or a fact of theirs they can read that points here by
    ``related_entry_id``. Sorted by title."""
    rows = (
        await db.execute(
            select(LoreLink.from_entry_id, LoreLink.block).where(
                LoreLink.to_entry_id == entry.id,
                LoreLink.from_entry_id != entry.id,
            )
        )
    ).all()
    readable = {
        row.from_entry_id
        for row in rows
        if wiki_text.blocks_visible(
            row.block.split("\n") if row.block else (), viewer, roster
        )
    }
    # A page whose facts point here mentions it too (a settlement's Ruler, a
    # Fill it in page's Allegiance), where the reader can read that fact.
    by_fact = (
        await db.scalars(
            select(LoreEntry).where(
                LoreEntry.campaign_id == entry.campaign_id,
                LoreEntry.id != entry.id,
                LoreEntry.deleted_at.is_(None),
                LoreEntry.sidebar_fields.contains(
                    [{"related_entry_id": str(entry.id)}]
                ),
            )
        )
    ).all()
    for page in by_fact:
        if any(
            str(item.get("related_entry_id")) == str(entry.id)
            for item in wiki_audience.visible_items(
                viewer, page.sidebar_fields or [], page
            )
        ):
            readable.add(page.id)
    if not readable:
        return []
    visible = await wiki_audience.visible_page_ids(db, viewer, readable)
    if not visible:
        return []
    pages = (
        await db.execute(
            select(
                LoreEntry.id,
                LoreEntry.title,
                LoreEntry.entry_type,
                LoreEntry.player_title,
                LoreEntry.identified_at,
            )
            .where(LoreEntry.id.in_(visible), LoreEntry.proposed_by_bot.is_(False))
            .order_by(LoreEntry.title, LoreEntry.id)
        )
    ).all()
    out = [
        {
            "id": p.id,
            "title": wiki_audience.title_for(p, viewer),
            "entry_type": getattr(p.entry_type, "value", p.entry_type),
        }
        for p in pages
    ]
    return sorted(out, key=lambda p: (p["title"].casefold(), str(p["id"])))


async def references_for(
    db: AsyncSession, campaign_id: uuid.UUID, rendered: str, viewer: Viewer
) -> list[dict]:
    """The footnotes in *rendered* (the text as *viewer* reads it) that
    they may open, numbered for them: a thread or a post they can't read is
    dropped, and the numbers close up (IS-130 to IS-134).

    ``{number, label, kind, url?, thread_id?, post_id?, title?, session_id?,
    at_seconds?, rule_id?, note?}``. ``url`` is only ever ``http``/``https``,
    and never fetched (#593).
    """
    _links, refs = parse(rendered)
    if not refs:
        return []
    by_kind: dict[str, set[uuid.UUID]] = {}
    for ref in refs:
        if ref.target_id is not None:
            by_kind.setdefault(ref.kind, set()).add(ref.target_id)
    # Lane 7's own rule decides which threads and posts they may open; the
    # discussion tables are read only there (tests/test_discussions_no_ai).
    from app.services import discussion_service

    threads = await discussion_service.open_thread_titles(
        db, campaign_id, viewer, by_kind.get("thread", set())
    )
    posts = await discussion_service.open_post_threads(
        db, campaign_id, viewer, by_kind.get("post", set())
    )
    sessions: dict[uuid.UUID, str | None] = {}
    if by_kind.get("session"):
        from app.models.session import Session

        sessions = dict(
            (
                await db.execute(
                    select(Session.id, Session.title).where(
                        Session.id.in_(list(by_kind["session"])),
                        Session.campaign_id == campaign_id,
                    )
                )
            ).all()
        )
    out: list[dict] = []
    for ref in refs:
        row: dict = {"label": ref.label, "kind": ref.kind}
        if ref.kind == "url":
            row["url"] = ref.url
        elif ref.kind == "thread":
            if ref.target_id not in threads:
                continue
            row.update(thread_id=ref.target_id, title=threads[ref.target_id])
        elif ref.kind == "post":
            if ref.target_id not in posts:
                continue
            thread_id, title = posts[ref.target_id]
            row.update(post_id=ref.target_id, thread_id=thread_id, title=title)
        elif ref.kind == "session":
            if ref.target_id not in sessions:
                continue
            row.update(
                session_id=ref.target_id,
                title=sessions[ref.target_id],
                at_seconds=ref.at_seconds,
            )
        elif ref.kind == "rule":
            # The rules record's own endpoint decides who may open it; only
            # its id is given here.
            row["rule_id"] = ref.target_id
        else:
            row["note"] = ref.note
        row["number"] = len(out) + 1
        out.append(row)
    return out


# ── Renaming (IS-036, IS-037) ────────────────────────────────────────────────


def rewrite_link_names(text: str | None, old_title: str, new_title: str) -> str:
    """*text* with every link to *old_title* (by name, any case) pointing at
    *new_title* instead; sections, what is shown, and embeds kept. Fenced code
    and marker lines are left alone; inline code is not."""
    old_key = key(old_title)
    lines = wiki_text.normalise(text).split("\n")
    fenced = wiki_text._fenced(lines)

    def swap(m: re.Match) -> str:
        inner = m.group(2)
        target, bar, shown = inner.partition("|")
        title, hash_, section = target.partition("#")
        if key(title) != old_key:
            return m.group(0)
        return f"{m.group(1)}[[{new_title}{hash_}{section}{bar}{shown}]]"

    out = []
    for i, line in enumerate(lines):
        if fenced[i] or wiki_text.is_marker(line) or "[[" not in line:
            out.append(line)
            continue
        out.append(LINK.sub(swap, line))
    return "\n".join(out)


def rewrite_block_names(text: str | None, old_name: str, new_name: str) -> str:
    """*text* with every ``:::for`` line that names the character
    *old_name* naming *new_name* instead (a renamed character keeps their
    blocks, rather than the blocks failing closed to the GMs)."""
    old_key = key(old_name)
    lines = wiki_text.normalise(text).split("\n")
    out = []
    for line in lines:
        m = wiki_text.MARKER.match(line)
        header = wiki_text.parse_header(m.group(1)) if m else None
        if header is None or header.kind != wiki_text.KIND_FOR:
            out.append(line)
            continue
        names = [new_name if key(n) == old_key else n for n in header.names]
        if list(names) == list(header.names):
            out.append(line)
            continue
        out.append(wiki_text.marker_lead(line) + ":::for " + ", ".join(names))
    return "\n".join(out)


def rewrite_party_blocks(text: str | None, old_name: str, new_name: str) -> str:
    """*text* with every ``:::party <old_name>`` line naming *new_name*
    instead (a renamed party keeps its blocks; lane 8 PR 3)."""
    from app.services.audience_service import party_key

    old_key = party_key(old_name)
    lines = wiki_text.normalise(text).split("\n")
    out = []
    for line in lines:
        m = wiki_text.MARKER.match(line)
        header = wiki_text.parse_header(m.group(1)) if m else None
        if (
            header is None
            or header.kind != wiki_text.KIND_PARTY
            or not header.names
            or party_key(header.names[0]) != old_key
        ):
            out.append(line)
            continue
        out.append(f"{wiki_text.marker_lead(line)}:::party {new_name}")
    return "\n".join(out)


async def rename_party_in_blocks(
    db: AsyncSession, campaign_id: uuid.UUID, old_name: str, new_name: str
) -> int:
    """A party was renamed: every ``:::party <old name>`` block names it
    again. Returns the pages changed; the caller commits."""
    from app.services.audience_service import party_key

    if party_key(old_name) == party_key(new_name):
        return 0
    entries = (
        (
            await db.execute(
                select(LoreEntry).where(
                    LoreEntry.campaign_id == campaign_id,
                    LoreEntry.deleted_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    changed = 0
    names: NameIndex | None = None
    for entry in entries:
        body = rewrite_party_blocks(entry.body, old_name, new_name)
        if body == wiki_text.normalise(entry.body):
            continue
        entry.body = body
        entry.version_id = uuid.uuid4()
        names = names or await load_names(db, campaign_id)
        await index_page(db, entry, names)
        changed += 1
    return changed


def nameable(name: str | None) -> bool:
    """Whether a ``:::for`` line can name *name* (no comma, no leading @)."""
    return bool(name and name.strip()) and "," not in name and not name.startswith("@")


async def rename_character_in_blocks(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    character_id: uuid.UUID,
    old_name: str,
    new_name: str,
) -> int:
    """A character was renamed: every ``:::for`` line in the campaign's
    pages that named them names them again (§3.1), so their player keeps
    their blocks instead of the blocks failing closed to the GMs.

    Only when the old name was theirs alone — a name two characters shared
    reached neither, and must not start reaching one — and the new name can
    be written in a block and is nobody else's, or the other player could read
    them after the next rename (#1651). Returns the pages changed; the caller commits.
    """
    from app.models.campaign_character import CampaignCharacter

    if not nameable(new_name) or key(old_name) == key(new_name):
        return 0
    others = (
        await db.execute(
            select(CampaignCharacter.name).where(
                CampaignCharacter.campaign_id == campaign_id,
                CampaignCharacter.id != character_id,
            )
        )
    ).scalars()
    if any(key(n) in (key(old_name), key(new_name)) for n in others):
        return 0
    entries = (
        (
            await db.execute(
                select(LoreEntry).where(
                    LoreEntry.campaign_id == campaign_id,
                    LoreEntry.deleted_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    changed = 0
    names: NameIndex | None = None
    for entry in entries:
        if ":::" not in (entry.body or ""):
            continue
        body = rewrite_block_names(entry.body, old_name, new_name)
        if body == wiki_text.normalise(entry.body):
            continue
        entry.body = body
        entry.version_id = uuid.uuid4()
        # The records keep each link's block line: they name the new name too.
        names = names or await load_names(db, campaign_id)
        await index_page(db, entry, names)
        changed += 1
    return changed


async def pages_linking(
    db: AsyncSession, entry_id: uuid.UUID, old_title: str
) -> list[uuid.UUID]:
    """The pages whose text links to *entry_id* by *old_title*."""
    rows = (
        await db.execute(
            select(LoreLink.from_entry_id)
            .where(LoreLink.to_entry_id == entry_id, LoreLink.to_key == key(old_title))
            .distinct()
        )
    ).all()
    return [r.from_entry_id for r in rows]


# ── D72: two pages, one name ─────────────────────────────────────────────────

#: The word a page's kind adds after a shared name ("Kettlebridge (town)"
#: in the drawing, where the GM chose the words). The editor may send its own.
KIND_WORDS = {
    "player_character": "character",
    "npc": "person",
    "settlement": "settlement",
    "country": "country",
    "geography": "place",
    "organization": "group",
    "deity": "deity",
    "business": "business",
    "historical_event": "event",
    "artifact": "thing",
    "creature": "creature",
    "concept": "idea",
    "document": "document",
    "quest": "quest",
}


def qualified(title: str, entry_type: str) -> str:
    """``"Kettlebridge (settlement)"``."""
    base = bare_name(title) or title.strip()
    return f"{base} ({KIND_WORDS.get(entry_type, entry_type)})"


async def title_clash(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    title: str,
    viewer: Viewer,
    *,
    exclude: uuid.UUID | None = None,
) -> LoreEntry | None:
    """A live page *viewer* can see whose title is *title* (any case), other
    than *exclude*. A page they can't see is never a clash: it isn't theirs
    to know of, and both names then open the disambiguation page for the
    GMs only. Nor, to anyone but a GM, is an unidentified item (IS-122,
    #877): a player who guessed its true name would be told "another page
    is already called that", with the page's id."""
    rows = (
        await db.execute(
            select(
                LoreEntry.id,
                LoreEntry.title,
                LoreEntry.player_title,
                LoreEntry.identified_at,
            ).where(
                LoreEntry.campaign_id == campaign_id,
                LoreEntry.deleted_at.is_(None),
                LoreEntry.proposed_by_bot.is_(False),
                *([LoreEntry.id != exclude] if exclude else []),
            )
        )
    ).all()
    wanted = key(title)
    matches = [
        row.id
        for row in rows
        if key(row.title) == wanted
        and (viewer.is_gm or not wiki_audience.is_unidentified(row))
    ]
    if not matches:
        return None
    visible = await wiki_audience.visible_page_ids(db, viewer, matches)
    first = next((m for m in matches if m in visible), None)
    return await db.get(LoreEntry, first) if first is not None else None


__all__ = [
    "KIND_WORDS",
    "NameIndex",
    "ParsedLink",
    "ParsedReference",
    "bare_name",
    "index_page",
    "key",
    "links_for",
    "visible_links",
    "visible_links_for_user",
    "visible_links_as_gm",
    "load_names",
    "mentioned_in",
    "pages_linking",
    "pages_named",
    "parse",
    "qualified",
    "references_for",
    "relink",
    "rewrite_block_names",
    "rewrite_link_names",
    "title_clash",
]
