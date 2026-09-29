"""Reading and validating the writers' files (``content/``).

Two kinds of file, both specified with worked examples in ``CONTENT.md``:

* ``content/wiki/<slug>.md`` — one wiki article. ``<slug>`` must be one of the
  slugs in ``world.WIKI`` (the list in ``BIBLE.md``).
* ``content/sessions/session-NN.md`` — one played session's scripted scenes,
  its recap, and optionally its notes and star-and-wish lines.

Validation is strict and happens **before anything touches the database**. An
unknown speaker, a wiki link to a title that is not in the list, a missing
field or a malformed line raises :class:`ContentError` naming the file and the
line, and the seed writes nothing. A file that is simply absent is not an
error: the seed runs with whatever content exists and reports what is missing.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from demo import world

CONTENT_DIR = Path(__file__).resolve().parent / "content"

#: ``[[Title]]``, ``[[Title|shown text]]`` and ``[[Title#Section|shown text]]``.
LINK_RE = re.compile(r"\[\[([^\[\]|#]+)(?:#[^\[\]|]*)?(?:\|[^\[\]]*)?\]\]")

VISIBILITIES = {"public": "public", "gm": "gm", "private": "player_private"}

#: The beat kinds the pipeline itself uses (``beat_service.BEAT_TYPES``) plus
#: ``table_admin``. Checked against the service at import time below, so a new
#: kind there cannot silently be refused here.
BEAT_KINDS = (
    "combat",
    "decision",
    "reveal",
    "travel",
    "social",
    "other",
    "table_admin",
)

#: The pf2e stat schema kinds an article may carry stats for, and the file.
_PF2E_SCHEMA = (
    Path(__file__).resolve().parent.parent / "app/game_systems/pf2e/schema_v1.json"
)
_STAT_KINDS = {"npc": "npc", "creature": "creature"}

MIN_SCRIPT_LINES = 20
MAX_SCRIPT_LINES = 60


class ContentError(ValueError):
    """A content file is malformed. The message names the file and line."""


def _fail(path: Path, line: int | None, message: str) -> ContentError:
    where = f"{path.as_posix()}:{line}" if line else path.as_posix()
    return ContentError(f"{where}: {message}")


# ── Shared pieces ─────────────────────────────────────────────────────────────


def _split_front_matter(
    path: Path, text: str
) -> tuple[dict[str, tuple[str, int]], list[tuple[int, str]]]:
    """``(front matter, body lines)``. Front matter values keep their line numbers."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise _fail(path, 1, "must start with a '---' front-matter block")
    front: dict[str, tuple[str, int]] = {}
    end = None
    for index in range(1, len(lines)):
        raw = lines[index]
        if raw.strip() == "---":
            end = index
            break
        if not raw.strip():
            continue
        key, sep, value = raw.partition(":")
        if not sep:
            raise _fail(
                path, index + 1, f"front matter line is not 'key: value': {raw!r}"
            )
        key = key.strip()
        if key in front:
            raise _fail(path, index + 1, f"front matter repeats {key!r}")
        front[key] = (value.strip(), index + 1)
    if end is None:
        raise _fail(path, 1, "front-matter block is not closed with '---'")
    body = [(number + 1, lines[number]) for number in range(end + 1, len(lines))]
    return front, body


def _require(
    path: Path, front: dict[str, tuple[str, int]], key: str
) -> tuple[str, int]:
    if key not in front or not front[key][0]:
        raise _fail(path, 1, f"front matter is missing {key!r}")
    return front[key]


def _reject_unknown(
    path: Path, front: dict[str, tuple[str, int]], allowed: set[str]
) -> None:
    for key, (_, line) in front.items():
        if key not in allowed:
            raise _fail(
                path,
                line,
                f"unknown front-matter key {key!r} (allowed: {', '.join(sorted(allowed))})",
            )


def _sections(
    body: list[tuple[int, str]], special: set[str]
) -> tuple[list[tuple[int, str]], dict[str, tuple[int, list[tuple[int, str]]]]]:
    """Split *body* at ``## Heading`` lines whose heading is in *special*.

    Everything else — including ``##`` headings that are not special — stays in
    the main text. A special heading may carry a parenthesised suffix, e.g.
    ``## Stats (gm)``; the suffix is returned as part of the key after a colon.
    """
    main: list[tuple[int, str]] = []
    found: dict[str, tuple[int, list[tuple[int, str]]]] = {}
    current: list[tuple[int, str]] | None = None
    for number, raw in body:
        match = re.match(r"^##\s+(.+?)\s*$", raw)
        if match:
            heading = match.group(1)
            name, _, suffix = heading.partition(" (")
            if name in special:
                key = name + (":" + suffix.rstrip(")") if suffix else "")
                current = []
                found[key] = (number, current)
                continue
            current = None
        if current is None:
            main.append((number, raw))
        else:
            current.append((number, raw))
    return main, found


def _text(lines: list[tuple[int, str]]) -> str:
    return "\n".join(raw for _, raw in lines).strip()


def _paragraphs(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]


class _Titles:
    """Resolves ``[[wiki links]]`` against the fixed list of titles."""

    def __init__(self) -> None:
        self.by_lower = {a.title.lower(): a for a in world.WIKI}

    def resolve(self, path: Path, line: int, title: str) -> world.Article:
        article = self.by_lower.get(title.strip().lower())
        if article is None:
            raise _fail(
                path,
                line,
                f"wiki link [[{title.strip()}]] is not a title in the article list "
                "(BIBLE.md, 'The wiki'). Use the exact title, or [[Title|shown text]].",
            )
        return article

    def check_links(
        self, path: Path, lines: list[tuple[int, str]]
    ) -> list[world.Article]:
        found = []
        for number, raw in lines:
            for match in LINK_RE.finditer(raw):
                found.append(self.resolve(path, number, match.group(1)))
        return found


_TITLES = _Titles()


# ── Wiki articles ─────────────────────────────────────────────────────────────


@dataclass
class SidebarField:
    visibility: str
    label: str
    value: str


@dataclass
class TimelineEvent:
    session: int | None
    visibility: str
    title: str
    details: str | None


@dataclass
class Relationship:
    label: str
    target: str  # slug
    inverse: str | None


@dataclass
class WikiArticle:
    slug: str
    title: str
    kind: str
    summary: str
    body: str
    path: Path
    pronouns: str | None = None
    aliases: list[str] = field(default_factory=list)
    sessions: list[int] = field(default_factory=list)
    sidebar: list[SidebarField] = field(default_factory=list)
    timeline: list[TimelineEvent] = field(default_factory=list)
    relationships: list[Relationship] = field(default_factory=list)
    stats: dict | None = None
    stats_visibility: str = "gm"
    gm_notes: str | None = None
    player_notes: str | None = None
    links: list[str] = field(default_factory=list)  # slugs linked to


_WIKI_FRONT = {"title", "kind", "summary", "pronouns", "aliases", "sessions"}
_WIKI_SECTIONS = {
    "Sidebar",
    "Timeline",
    "Relationships",
    "Stats",
    "GM notes",
    "Player notes",
}


def _played_numbers() -> set[int]:
    return {p.number for p in world.PLAYED}


def _session_ref(path: Path, line: int, raw: str) -> int | None:
    raw = raw.strip()
    if raw == "-":
        return None
    match = re.fullmatch(r"s(\d+)", raw)
    if not match or int(match.group(1)) not in _played_numbers():
        raise _fail(
            path,
            line,
            f"{raw!r} is not a played session: write s<number> (e.g. s13) or '-'",
        )
    return int(match.group(1))


def _visibility(path: Path, line: int, raw: str) -> str:
    value = VISIBILITIES.get(raw.strip())
    if value is None:
        raise _fail(
            path, line, f"visibility {raw.strip()!r} must be public, gm or private"
        )
    return value


def _bullets(
    path: Path, lines: list[tuple[int, str]], what: str
) -> list[tuple[int, str]]:
    out = []
    for number, raw in lines:
        if not raw.strip():
            continue
        if not raw.startswith("- "):
            raise _fail(path, number, f"every line under {what} must be a '- ' bullet")
        out.append((number, raw[2:].strip()))
    return out


def _load_schema() -> dict:
    return json.loads(_PF2E_SCHEMA.read_text(encoding="utf-8"))


def _parse_stats(path: Path, kind: str, lines: list[tuple[int, str]]) -> dict:
    if kind not in _STAT_KINDS:
        raise _fail(
            path,
            lines[0][0] if lines else None,
            f"only npc and creature articles may have ## Stats (this is {kind})",
        )
    schema = _load_schema()[_STAT_KINDS[kind]]
    fields = {f["key"]: f for g in schema["groups"] for f in g["fields"]}
    values: dict = {}
    for number, item in _bullets(path, lines, "## Stats"):
        key, sep, raw = item.partition(":")
        key = key.strip()
        if not sep or key not in fields:
            raise _fail(
                path,
                number,
                f"stat {key!r} is not in the pf2e {kind} schema ({', '.join(fields)})",
            )
        spec = fields[key]
        raw = raw.strip()
        if spec["type"] == "int":
            try:
                value = int(raw)
            except ValueError:
                raise _fail(
                    path, number, f"stat {key} must be a whole number"
                ) from None
            if not spec.get("min", value) <= value <= spec.get("max", value):
                raise _fail(
                    path,
                    number,
                    f"stat {key} must be between {spec['min']} and {spec['max']}",
                )
        elif spec["type"] == "enum":
            if raw not in spec["choices"]:
                raise _fail(
                    path,
                    number,
                    f"stat {key} must be one of {', '.join(spec['choices'])}",
                )
            value = raw
        else:
            value = raw
        values[key] = value
    return values


def _check_blocks(path: Path, lines: list[tuple[int, str]]) -> None:
    """Blocks in an article's body (lane 8, #734): ``:::gm``, ``:::for
    <character>, …`` and ``:::party [party]``, each closed by a line of
    ``:::``, none inside another. Every name must be a character in the cast
    and every party one the seed makes, because the renderer fails closed: a
    name it cannot resolve would quietly make a block the GMs' only."""
    from app.services import wiki_text

    characters = {
        wiki_text._key(c.name) for c in (*world.CHARACTERS, world.HESPER)
    }
    parties = {wiki_text._key(p.name) for p in world.PARTIES}
    opened: int | None = None
    for number, raw in lines:
        stripped = raw.lstrip(" \t")
        if not stripped.startswith(":::"):
            if ":::" in raw:
                raise _fail(path, number, "':::' may only start a line (a block)")
            continue
        header = wiki_text.parse_header(stripped[3:])
        if header is None:
            if opened is None:
                raise _fail(path, number, "':::' closes a block that was never opened")
            opened = None
            continue
        if opened is not None:
            raise _fail(
                path, number, f"a block inside the block opened on line {opened}"
            )
        if header.kind == wiki_text.KIND_FOR:
            for name in header.names:
                if name.startswith("@") or wiki_text._key(name) not in characters:
                    raise _fail(
                        path,
                        number,
                        f":::for {name!r} is not a character in the cast (BIBLE.md)",
                    )
        elif header.kind == wiki_text.KIND_PARTY:
            for name in header.names:
                if wiki_text._key(name) not in parties:
                    raise _fail(
                        path, number, f":::party {name!r} is not one of the parties"
                    )
        elif header.kind != wiki_text.KIND_GM:
            raise _fail(
                path,
                number,
                "a block opens with ':::gm', ':::for <character>' or ':::party'",
            )
        opened = number
    if opened is not None:
        raise _fail(path, opened, "the block opened here is never closed with ':::'")


def load_wiki_article(path: Path) -> WikiArticle:
    slug = path.stem
    article = world.WIKI_BY_SLUG.get(slug)
    if article is None:
        raise _fail(
            path,
            None,
            f"{slug!r} is not a slug in the article list (BIBLE.md, 'The wiki')",
        )
    text = path.read_text(encoding="utf-8")
    front, body = _split_front_matter(path, text)
    _reject_unknown(path, front, _WIKI_FRONT)
    title, title_line = _require(path, front, "title")
    if title != article.title:
        raise _fail(
            path, title_line, f"title must be {article.title!r}, as in the article list"
        )
    kind, kind_line = _require(path, front, "kind")
    if kind != article.kind:
        raise _fail(
            path, kind_line, f"kind must be {article.kind!r}, as in the article list"
        )
    summary, summary_line = _require(path, front, "summary")
    if len(summary) > 300:
        raise _fail(path, summary_line, "summary is longer than 300 characters")

    out = WikiArticle(
        slug=slug, title=title, kind=kind, summary=summary, body="", path=path
    )
    if "pronouns" in front:
        out.pronouns = front["pronouns"][0] or None
        if out.pronouns and len(out.pronouns) > 40:
            raise _fail(
                path, front["pronouns"][1], "pronouns are longer than 40 characters"
            )
    if "aliases" in front:
        out.aliases = [a.strip() for a in front["aliases"][0].split(",") if a.strip()]
    if "sessions" in front:
        value, line = front["sessions"]
        for part in (p.strip() for p in value.split(",") if p.strip()):
            if not part.isdigit() or int(part) not in _played_numbers():
                raise _fail(
                    path, line, f"sessions: {part!r} is not a played session number"
                )
            out.sessions.append(int(part))

    main, sections = _sections(body, _WIKI_SECTIONS)
    out.body = _text(main)
    if not out.body:
        raise _fail(path, None, "the article has no body text")
    _check_blocks(path, main)
    links = _TITLES.check_links(path, main)

    for key, (heading_line, lines) in sections.items():
        name, _, suffix = key.partition(":")
        if name == "Sidebar":
            for number, item in _bullets(path, lines, "## Sidebar"):
                parts = [p.strip() for p in item.split("|")]
                if len(parts) != 3 or not parts[1] or not parts[2]:
                    raise _fail(
                        path,
                        number,
                        "a sidebar line is '- <public|gm|private> | Label | Value'",
                    )
                if len(parts[1]) > 80 or len(parts[2]) > 300:
                    raise _fail(
                        path,
                        number,
                        "sidebar label is at most 80 characters, value 300",
                    )
                links += _TITLES.check_links(path, [(number, parts[2])])
                out.sidebar.append(
                    SidebarField(
                        _visibility(path, number, parts[0]), parts[1], parts[2]
                    )
                )
        elif name == "Timeline":
            for number, item in _bullets(path, lines, "## Timeline"):
                parts = [p.strip() for p in item.split("|")]
                if len(parts) not in (3, 4) or not parts[2]:
                    raise _fail(
                        path,
                        number,
                        "a timeline line is '- <sN or -> | <public|gm|private> | Title | details (optional)'",
                    )
                if len(parts[2]) > 120:
                    raise _fail(
                        path, number, "timeline title is at most 120 characters"
                    )
                details = parts[3] if len(parts) == 4 and parts[3] else None
                out.timeline.append(
                    TimelineEvent(
                        _session_ref(path, number, parts[0]),
                        _visibility(path, number, parts[1]),
                        parts[2],
                        details,
                    )
                )
        elif name == "Relationships":
            for number, item in _bullets(path, lines, "## Relationships"):
                parts = [p.strip() for p in item.split("|")]
                if len(parts) not in (2, 3) or not parts[0]:
                    raise _fail(
                        path,
                        number,
                        "a relationship line is '- label | [[Target]] | inverse label (optional)'",
                    )
                match = LINK_RE.fullmatch(parts[1])
                if not match:
                    raise _fail(
                        path,
                        number,
                        "the relationship target must be one [[wiki link]]",
                    )
                target = _TITLES.resolve(path, number, match.group(1))
                if target.slug == slug:
                    raise _fail(path, number, "an article cannot be related to itself")
                inverse = parts[2] if len(parts) == 3 and parts[2] else None
                out.relationships.append(Relationship(parts[0], target.slug, inverse))
        elif name == "Stats":
            out.stats = _parse_stats(path, kind, lines)
            out.stats_visibility = "public" if suffix == "public" else "gm"
        elif name == "GM notes":
            out.gm_notes = _text(lines) or None
            links += _TITLES.check_links(path, lines)
        elif name == "Player notes":
            if kind != "player_character":
                raise _fail(
                    path,
                    heading_line,
                    "only player_character articles have '## Player notes'",
                )
            out.player_notes = _text(lines) or None
    out.links = sorted({a.slug for a in links if a.slug != slug})
    return out


# ── Session scripts ───────────────────────────────────────────────────────────


@dataclass
class ScriptEvent:
    kind: str
    actors: list[str]
    summary: str
    failed: bool = False


@dataclass
class ScriptLine:
    number: int  # line number in the file, for messages
    character: str | None  # character key, or None for the GM
    text: str
    scene: str
    quote: bool = False
    moment: str | None = None
    events: list[ScriptEvent] = field(default_factory=list)


@dataclass
class SessionScript:
    number: int
    title: str
    path: Path
    lines: list[ScriptLine]
    scenes: list[str]
    recap: str
    table_note: str | None = None
    gm_note: str | None = None
    #: character key -> note text
    private_notes: dict[str, str] = field(default_factory=dict)
    #: (character key, star, wish, "signed" | "unsigned" | "dismissed")
    stars: list[tuple[str, str | None, str | None, str]] = field(default_factory=list)


_SCRIPT_FRONT = {"number", "title"}
_SCRIPT_SECTIONS = {
    "Recap",
    "Table note",
    "GM note",
    "Private notes",
    "Stars and wishes",
}


def _speakers(number: int) -> dict[str, str | None]:
    """Name a script may use -> character key (None for the GM), for *number*."""
    played = world.PLAYED_BY_NUMBER[number]
    names: dict[str, str | None] = {"GM": None}
    for character in world.characters_at(number):
        if character.key in played.absent:
            continue
        names[character.short] = character.key
        names[character.name] = character.key
    return names


def load_session_script(path: Path) -> SessionScript:
    match = re.fullmatch(r"session-(\d{2})", path.stem)
    if not match:
        raise _fail(
            path, None, "a session script is named session-NN.md (e.g. session-07.md)"
        )
    number = int(match.group(1))
    played = world.PLAYED_BY_NUMBER.get(number)
    if played is None:
        raise _fail(
            path, None, f"session {number} is not a played session in the bible"
        )
    text = path.read_text(encoding="utf-8")
    front, body = _split_front_matter(path, text)
    _reject_unknown(path, front, _SCRIPT_FRONT)
    declared, line = _require(path, front, "number")
    if declared != str(number):
        raise _fail(path, line, f"number must be {number}, to match the file name")
    title, line = _require(path, front, "title")
    if title != played.title:
        raise _fail(path, line, f"title must be {played.title!r}, as in the bible")

    speakers = _speakers(number)
    present_names = {world.CHAR_BY_KEY[k].name for k in speakers.values() if k}
    main, sections = _sections(body, _SCRIPT_SECTIONS)

    lines: list[ScriptLine] = []
    scenes: list[str] = []
    scene = ""
    for number_in_file, raw in main:
        stripped = raw.strip()
        if not stripped:
            continue
        if stripped.startswith("# "):
            heading = stripped[2:].strip()
            if not heading.startswith("Scene:") or not heading[6:].strip():
                raise _fail(
                    path, number_in_file, "a scene heading is '# Scene: <where>'"
                )
            scene = heading[6:].strip()
            scenes.append(scene)
            continue
        if raw.startswith("  + ") or raw.startswith("\t+ "):
            if not lines:
                raise _fail(
                    path, number_in_file, "an annotation must follow a spoken line"
                )
            _annotate(
                path, number_in_file, stripped[2:].strip(), lines[-1], present_names
            )
            continue
        speaker, sep, said = stripped.partition(":")
        if not sep or not said.strip():
            raise _fail(
                path,
                number_in_file,
                f"expected 'Speaker: what they say', got {stripped!r}",
            )
        speaker = speaker.strip()
        if speaker not in speakers:
            raise _fail(
                path,
                number_in_file,
                f"unknown speaker {speaker!r}. In session {number} the speakers are: "
                + ", ".join(sorted(k for k in speakers if " " not in k or k == "GM")),
            )
        if not scene:
            raise _fail(
                path,
                number_in_file,
                "the first spoken line must come after a '# Scene: ...' heading",
            )
        lines.append(ScriptLine(number_in_file, speakers[speaker], said.strip(), scene))

    if not MIN_SCRIPT_LINES <= len(lines) <= MAX_SCRIPT_LINES:
        raise _fail(
            path,
            None,
            f"has {len(lines)} spoken lines; a script has {MIN_SCRIPT_LINES} to {MAX_SCRIPT_LINES}",
        )
    events = [e for line_ in lines for e in line_.events]
    kinds = {e.kind for e in events}
    if "table_admin" not in kinds:
        raise _fail(
            path,
            None,
            "needs at least one '+ event table_admin | ...' (the table running the game)",
        )
    if not any(e.failed for e in events):
        raise _fail(
            path, None, "needs one '+ event! ...' — an event that failed verification"
        )
    if len(kinds - {"table_admin"}) < 3:
        raise _fail(path, None, "needs events of at least three story kinds")
    if sum(1 for line_ in lines if line_.quote) < 2:
        raise _fail(path, None, "needs at least two '+ quote' lines")
    if not any(line_.moment for line_ in lines):
        raise _fail(path, None, "needs at least one '+ moment | ...'")

    script = SessionScript(
        number=number, title=title, path=path, lines=lines, scenes=scenes, recap=""
    )
    if "Recap" not in sections:
        raise _fail(path, None, "needs a '## Recap' section")
    for key, (heading_line, section) in sections.items():
        if key == "Recap":
            script.recap = _text(section)
            if len(_paragraphs(script.recap)) < 2:
                raise _fail(
                    path, heading_line, "the recap needs at least two paragraphs"
                )
            _TITLES.check_links(path, section)
        elif key == "Table note":
            script.table_note = _text(section) or None
        elif key == "GM note":
            script.gm_note = _text(section) or None
        elif key == "Private notes":
            for number_in_file, item in _bullets(path, section, "## Private notes"):
                who, sep, note = item.partition(":")
                key_ = speakers.get(who.strip())
                if not sep or key_ is None or not note.strip():
                    raise _fail(
                        path,
                        number_in_file,
                        "a private note is '- <character present this session>: note'",
                    )
                script.private_notes[key_] = note.strip()
        elif key == "Stars and wishes":
            for number_in_file, item in _bullets(path, section, "## Stars and wishes"):
                parts = [p.strip() for p in item.split("|")]
                if len(parts) != 4 or parts[3] not in (
                    "signed",
                    "unsigned",
                    "dismissed",
                ):
                    raise _fail(
                        path,
                        number_in_file,
                        "a star line is '- <character> | star | wish | signed, unsigned or dismissed'",
                    )
                key_ = speakers.get(parts[0])
                if key_ is None:
                    raise _fail(
                        path,
                        number_in_file,
                        f"{parts[0]!r} is not a character present this session",
                    )
                if number == world.LAST_PLAYED and key_ == "hollis":
                    raise _fail(
                        path,
                        number_in_file,
                        "the owner's character must not answer the most recent session: "
                        "the owner has to see the star-and-wish prompt",
                    )
                star = parts[1] or None
                wish = parts[2] or None
                if parts[3] != "dismissed" and not (star or wish):
                    raise _fail(
                        path, number_in_file, "an answer needs a star or a wish"
                    )
                if (star and len(star) > 500) or (wish and len(wish) > 500):
                    raise _fail(
                        path, number_in_file, "a star or wish is at most 500 characters"
                    )
                script.stars.append((key_, star, wish, parts[3]))
    return script


def _annotate(
    path: Path, number: int, text: str, line: ScriptLine, present: set[str]
) -> None:
    if text == "quote":
        line.quote = True
        return
    if text.startswith("moment"):
        _, sep, what = text.partition("|")
        if not sep or not what.strip():
            raise _fail(path, number, "a moment is '+ moment | what happened'")
        line.moment = what.strip()
        return
    match = re.match(r"^event(!?)\s+(\S+)\s*\|(.*)$", text)
    if not match:
        raise _fail(
            path,
            number,
            f"unknown annotation {text!r}: use '+ quote', '+ moment | ...' or '+ event <kind> | actors | summary'",
        )
    failed, kind, rest = match.group(1) == "!", match.group(2), match.group(3)
    if kind not in BEAT_KINDS:
        raise _fail(
            path, number, f"event kind {kind!r} must be one of {', '.join(BEAT_KINDS)}"
        )
    parts = [p.strip() for p in rest.split("|")]
    if len(parts) != 2 or not parts[1]:
        raise _fail(
            path,
            number,
            "an event is '+ event <kind> | actor, actor | one past-tense sentence'",
        )
    actors = [a.strip() for a in parts[0].split(",") if a.strip()]
    allowed = present | {"GM", "the party"}
    for actor in actors:
        if actor not in allowed:
            raise _fail(
                path,
                number,
                f"event actor {actor!r} is not a character present this session, 'GM' or 'the party'",
            )
    line.events.append(ScriptEvent(kind, actors, parts[1], failed))


# ── Loading everything ────────────────────────────────────────────────────────


@dataclass
class Content:
    articles: dict[str, WikiArticle]
    scripts: dict[int, SessionScript]

    @property
    def missing_articles(self) -> list[str]:
        return [a.slug for a in world.WIKI if a.slug not in self.articles]

    @property
    def missing_scripts(self) -> list[int]:
        return [p.number for p in world.PLAYED if p.number not in self.scripts]


def load(content_dir: Path = CONTENT_DIR) -> Content:
    """Read and validate every content file. Raises :class:`ContentError`."""
    articles: dict[str, WikiArticle] = {}
    wiki_dir = content_dir / "wiki"
    if wiki_dir.is_dir():
        for path in sorted(wiki_dir.iterdir()):
            if path.suffix != ".md":
                raise _fail(path, None, "only .md files belong in content/wiki/")
            article = load_wiki_article(path)
            articles[article.slug] = article
    scripts: dict[int, SessionScript] = {}
    sessions_dir = content_dir / "sessions"
    if sessions_dir.is_dir():
        for path in sorted(sessions_dir.iterdir()):
            if path.suffix != ".md":
                raise _fail(path, None, "only .md files belong in content/sessions/")
            script = load_session_script(path)
            scripts[script.number] = script
    return Content(articles=articles, scripts=scripts)


def _check_beat_kinds() -> None:
    from app.services.beat_service import BEAT_TYPES, TABLE_ADMIN

    expected = set(BEAT_TYPES) | {TABLE_ADMIN}
    if expected != set(BEAT_KINDS):
        raise RuntimeError(
            f"demo/content.py BEAT_KINDS {sorted(BEAT_KINDS)} no longer matches "
            f"beat_service {sorted(expected)}; update the seed and CONTENT.md."
        )
