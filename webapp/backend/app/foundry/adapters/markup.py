"""Safe Markdown to HTML for an actor's notes (#9).

The text arrives as Markdown (a wiki page, a model's NPC) and goes out as the
HTML Foundry's notes fields hold. Three steps, in this order, because each one
covers what the one before cannot:

1. ``sanitize_markdown`` (``app/reference/sanitize.py``) removes tags, images
   and unsafe link schemes from whatever mixture came in;
2. what is left is HTML-escaped, and only then are the few Markdown forms we
   support (paragraphs, headings, lists, bold, italic, links) turned into tags;
3. the result goes through ``clean_html``, the allowlist, so a mistake in step 2
   still cannot emit anything executable.

Never raw model output: nothing reaches Foundry without passing all three.
"""

from __future__ import annotations

import html
import re
from collections.abc import Mapping

from app.reference.sanitize import clean_html, sanitize_markdown
from app.services import wiki_links

#: The Foundry documents a wiki link may become, as the push service resolved
#: them for one reader: ``wiki_links.key(title)`` -> ``(document_type,
#: document_id)``. A title not in it is plain text (D365).
FoundryLinks = Mapping[str, tuple[str, str]]

_DOC_TYPES = frozenset({"Actor", "JournalEntry"})
_DOC_ID = re.compile(r"\A[A-Za-z0-9]{1,64}\Z")
#: What would break out of ``@UUID[...]{...}`` or start a tag or entity.
_SHOWN_UNSAFE = re.compile(r"[\[\]{}<>\x00-\x1f]")

#: Each notes field, in bytes (the contract: 64 KiB).
MAX_NOTES_BYTES = 64 * 1024

_BOLD = re.compile(r"\*\*(.+?)\*\*", re.S)
_ITALIC = re.compile(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", re.S)
_LINK = re.compile(r"\[([^\]\n]+)\]\((https?://[^\s)]+)\)")
_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_BULLET = re.compile(r"^\s*[-*+]\s+(.*)$")


def _inline(text: str) -> str:
    out = html.escape(text, quote=True)
    out = _LINK.sub(lambda m: f'<a href="{m.group(2)}">{m.group(1)}</a>', out)
    out = _BOLD.sub(r"<strong>\1</strong>", out)
    return _ITALIC.sub(r"<em>\1</em>", out)


def _shown(text: str) -> str:
    return " ".join(_SHOWN_UNSAFE.sub(" ", text).split())


def foundry_links(text: str, links: FoundryLinks | None) -> str:
    """Each wiki link in *text* as Foundry shows it (D365): an
    ``@UUID[Actor.<id>]{shown}`` / ``@UUID[JournalEntry.<id>]{shown}`` for a
    page the world already holds and *links* names, else just the words (the
    display text, else the title, never the ``#section``). An embed is its
    words, never a link. Whatever the push service left out of *links*, the
    reader may not be given."""
    links = links or {}

    def render(embed: bool, title: str, display: str | None) -> str:
        shown = _shown(display or title)
        found = None if embed else links.get(wiki_links.key(title))
        if found is None or not shown:
            return shown
        doc_type, doc_id = found
        if doc_type not in _DOC_TYPES or not _DOC_ID.match(doc_id):
            return shown
        return f"@UUID[{doc_type}.{doc_id}]{{{shown}}}"

    return wiki_links.substitute_links(text, render)


def markdown_to_html(raw: str | None, links: FoundryLinks | None = None) -> str:
    text = sanitize_markdown(raw)
    if not text:
        return ""
    text = foundry_links(text, links)
    blocks: list[str] = []
    for chunk in re.split(r"\n\s*\n", text.replace("\r\n", "\n")):
        lines = [line for line in chunk.split("\n") if line.strip()]
        if not lines:
            continue
        if all(_BULLET.match(line) for line in lines):
            items = "".join(
                f"<li>{_inline(_BULLET.match(line).group(1))}</li>" for line in lines
            )
            blocks.append(f"<ul>{items}</ul>")
            continue
        heading = _HEADING.match(lines[0])
        if heading and len(lines) == 1:
            level = min(len(heading.group(1)) + 1, 6)
            blocks.append(f"<h{level}>{_inline(heading.group(2))}</h{level}>")
            continue
        blocks.append(
            "<p>" + "<br>".join(_inline(line.strip()) for line in lines) + "</p>"
        )
    return clean_html("".join(blocks))


def cap_bytes(value: str, limit: int = MAX_NOTES_BYTES) -> str:
    """*value* cut to *limit* bytes on a character boundary. A cut can leave an
    open tag, so the cut text is cleaned again (the allowlist closes it)."""
    encoded = value.encode("utf-8")
    if len(encoded) <= limit:
        return value
    # Leave room for the closing tags the allowlist adds back.
    return clean_html(encoded[: limit - 256].decode("utf-8", "ignore"))
