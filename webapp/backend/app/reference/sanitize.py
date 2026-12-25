"""Turning imported description text into safe Markdown (#553).

Imported content is arbitrary third-party HTML — Foundry stores creature
descriptions as HTML, 5etools ships its own markup, and a hand-written pack can
contain anything at all. Wayside Table renders `body_md` as Markdown, and every
Markdown renderer worth using passes raw HTML through, so "it is only
Markdown" is not a defence. The text is therefore cleaned on the way *in*, once,
and what is stored is what is rendered.

Two paths, because one would damage the other's input:

- **Text containing tags** goes through ``nh3.clean`` (an allowlist — anything
  not named is dropped, and ``<script>``/``<style>``/``<iframe>`` lose their
  contents as well as their tags) and then ``markdownify``, which turns the
  surviving structural tags into Markdown.
- **Text with no tags at all** is left alone. It is already Markdown or plain
  prose, and running it through ``markdownify`` would wreck it: measured, the
  converter escapes ``**bold**`` to ``\\*\\*bold\\*\\*`` and collapses the blank
  lines that separate Markdown paragraphs and lists.

Both paths then have unsafe URL schemes scrubbed out of Markdown links, which
``nh3`` cannot help with — ``[click](javascript:...)`` contains no HTML for it
to clean, and a renderer will happily emit it as an anchor.
"""

from __future__ import annotations

import re

import nh3

#: Structural tags worth keeping. No ``img`` (a pack's images live in
#: ``assets/`` and are resolved by the exporter, not fetched from the internet
#: at render time), no ``style``, no ``span``/``div`` — a creature description
#: does not need them and every one kept is a class of injection to reason
#: about.
ALLOWED_TAGS: frozenset[str] = frozenset(
    {
        "a",
        "b",
        "blockquote",
        "br",
        "code",
        "dd",
        "dl",
        "dt",
        "em",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "hr",
        "i",
        "li",
        "ol",
        "p",
        "pre",
        "s",
        "strong",
        "sub",
        "sup",
        "table",
        "tbody",
        "td",
        "tfoot",
        "th",
        "thead",
        "tr",
        "u",
        "ul",
    }
)

ALLOWED_ATTRIBUTES: dict[str, set[str]] = {
    "a": {"href", "title"},
    "td": {"colspan", "rowspan"},
    "th": {"colspan", "rowspan"},
}

#: Only these may appear as a link target, in HTML or in Markdown.
ALLOWED_URL_SCHEMES: frozenset[str] = frozenset({"http", "https", "mailto"})

#: One line, plain text. 200 is the spec's cap (#553 §4).
MAX_SUMMARY_CHARS = 200

#: 64 KiB of Markdown per record. A long stat block is a few kilobytes; this is
#: a bound on pathology, not a budget.
MAX_BODY_BYTES = 64 * 1024

_TRUNCATION_MARK = "\n\n…"

#: How much of one piece of raw text is read at all. Markup is heavier than the
#: Markdown it becomes, so this is a few times the body cap; what the regexes
#: and the HTML parser below cost grows with it, not with the size of a file.
MAX_RAW_CHARS = 4 * MAX_BODY_BYTES

#: Tags open at once. Real descriptions stay in single figures. Past this both
#: the parser and the converter slow down badly (and the converter recurses), so
#: the text is kept and its tags are not.
MAX_NESTING = 100

# Anything that could open a tag. Deliberately broader than "a well-formed
# tag": if the text contains something a parser might read as markup, it goes
# down the sanitising path rather than being trusted as prose.
_LOOKS_LIKE_MARKUP = re.compile(r"<[!/a-zA-Z]")

# `[text](javascript:...)`, `[text]: javascript:...` and `<javascript:...>`.
#
# Every pattern here is bounded per starting point: an unclosed bracket must
# not make each later one scan to the end of the text (#1738).
_BAD_SCHEMES = "javascript|data|vbscript|file|about"
_MD_INLINE_LINK = re.compile(rf"(?i)(\]\(\s*)(?:{_BAD_SCHEMES}):[^)]*", re.DOTALL)
_MD_REFERENCE_LINK = re.compile(
    rf"(?im)^([^\S\n]*\[[^\]]{{1,999}}\]:\s*)(?:{_BAD_SCHEMES}):\S*"
)
_MD_AUTOLINK = re.compile(rf"(?i)<\s*(?:{_BAD_SCHEMES}):[^<>]*>")

_WHITESPACE_RUN = re.compile(r"\s+")

# `![alt](target "title")` and `![alt][ref]`. A picture the reader's browser
# would fetch from another server tells that server who read the page and when
# (#1138, D297), so imported text carries no picture of that kind: it is a link
# to it, the same rule the pages follow. The only addresses a picture keeps are
# this app's own (``image_service.is_own_picture_url``), which an import never
# has. The alt text may hold one level of brackets, as `![a [b] c](…)` does.
# Only the `!` and the opening are matched, never the closing bracket: a picture
# whose end is not found is made harmless all the same.
_ALT = r"((?:[^\[\]\n]|\[[^\[\]\n]*\])*)"
_MD_EMPTY_IMAGE = re.compile(rf"!\[{_ALT}\]\(\s*\)")
#: How far an address is read. Each picture that is never finished costs this
#: much, and a longer address is still turned into a link (#1738).
_ADDRESS_MAX = 1024
_MD_INLINE_IMAGE = re.compile(
    rf"!\[{_ALT}\]\((?:\s*([^)\s]{{1,{_ADDRESS_MAX}}}+)\s+\"[^\"\n]{{0,300}}\"\s*\))?"
)
_IMAGE_PASSES = 5
_MD_IMAGE_TARGET = re.compile(rf"\s*([^)\s]{{0,{_ADDRESS_MAX}}})")
_MD_REFERENCE_IMAGE = re.compile(r"!(\[[^\[\]\n]*\]\[[^\[\]\n]*\])")

# An opening or closing tag of a kind that has to be closed. The ones HTML
# closes by itself (`<p>`, `<li>`, table cells) and the void ones do not nest.
_NESTING_TAG = re.compile(
    r"<(/?)(?!(?:p|li|br|hr|img|input|td|th|tr|dt|dd|wbr|col|link|meta|source)\b)"
    r"[a-zA-Z][^<>]*>"
)
_ANY_TAG = re.compile(r"<[!/?a-zA-Z][^<>]*>?")


def _images_to_links(text: str) -> str:
    """Turn Markdown pictures into links to them (their text is the alt text,
    or the address when there is none)."""
    from app.services.image_service import is_own_picture_url

    def inline(m: re.Match[str]) -> str:
        if titled := m.group(2):
            # The whole picture, title included; a link here carries no title.
            if is_own_picture_url(titled):
                return m.group(0)
            return f"[{m.group(1) or titled}]({titled})"
        found = _MD_IMAGE_TARGET.match(m.string, m.end())
        target = found.group(1) if found else ""
        if is_own_picture_url(target):
            return m.group(0)
        return f"[{m.group(1) or target}]("

    # A picture inside another's alt text comes out on the next pass.
    for _ in range(_IMAGE_PASSES):
        before = text
        text = _MD_EMPTY_IMAGE.sub(r"\1", text)
        text = _MD_INLINE_IMAGE.sub(inline, text)
        text = _MD_REFERENCE_IMAGE.sub(r"\1", text)
        if text == before:
            break
    return text


def _scrub_markdown_urls(text: str) -> str:
    """Neutralise link targets a renderer would turn into script execution."""
    text = _MD_INLINE_LINK.sub(r"\1#", text)
    text = _MD_REFERENCE_LINK.sub(r"\1#", text)
    text = _MD_AUTOLINK.sub("(link removed)", text)
    return text


def cap_raw(text: str) -> tuple[str, bool]:
    """Return (*text* cut to :data:`MAX_RAW_CHARS`, was_truncated)."""
    if len(text) <= MAX_RAW_CHARS:
        return text, False
    cut = text[:MAX_RAW_CHARS]
    # Not through the middle of a tag: the half would read as text.
    tag = cut.rfind("<")
    if tag > cut.rfind(">") and len(cut) - tag < 4096:
        cut = cut[:tag]
    return cut.rstrip() + _TRUNCATION_MARK, True


def too_deep(text: str) -> bool:
    """True when *text* opens more than :data:`MAX_NESTING` tags at once."""
    depth = 0
    for tag in _NESTING_TAG.finditer(text):
        depth = max(0, depth - 1) if tag.group(1) else depth + 1
        if depth > MAX_NESTING:
            return True
    return False


def _without_tags(text: str) -> str:
    """The words of *text*, with nothing left that could open a tag."""
    return _ANY_TAG.sub(" ", text).replace("<", "&lt;")


def looks_like_markup(text: str) -> bool:
    """True when *text* contains something that might be parsed as a tag."""
    return bool(_LOOKS_LIKE_MARKUP.search(text))


def clean_html(text: str) -> str:
    """Run *text* through the nh3 allowlist. Everything executable is removed."""
    return nh3.clean(
        text,
        tags=set(ALLOWED_TAGS),
        attributes={tag: set(attrs) for tag, attrs in ALLOWED_ATTRIBUTES.items()},
        url_schemes=set(ALLOWED_URL_SCHEMES),
        link_rel="noopener noreferrer",
        strip_comments=True,
    )


def to_markdown(text: str) -> str:
    """Convert cleaned HTML to Markdown without escaping the author's Markdown.

    The escape options are all off on purpose. markdownify's defaults escape
    ``*`` and ``_`` in text nodes, which is right for pure HTML input and wrong
    for the mixed HTML-and-Markdown that real packs contain.
    """
    from markdownify import markdownify as _markdownify

    return _markdownify(
        text,
        heading_style="ATX",
        escape_asterisks=False,
        escape_underscores=False,
        escape_misc=False,
    )


def sanitize_markdown(raw: str | None) -> str:
    """Return safe Markdown for *raw*, whatever mixture it arrived as."""
    text, _ = cap_raw(str(raw or ""))
    if not text.strip():
        return ""
    if looks_like_markup(text) and too_deep(text):
        text = _without_tags(text)
    if looks_like_markup(text):
        text = to_markdown(clean_html(text))
    text = _images_to_links(text)
    text = _scrub_markdown_urls(text)
    return text.strip()


def sanitize_summary(raw: str | None) -> str:
    """Return one line of plain text, at most :data:`MAX_SUMMARY_CHARS`.

    Markdown emphasis is left as written — a summary is rendered as text, and
    stripping ``*`` would mangle names that legitimately contain it — but all
    structure is flattened to a single line so a summary can never break the
    layout of a result list.
    """
    text = sanitize_markdown(raw)
    if not text:
        return ""
    text = _WHITESPACE_RUN.sub(" ", text).strip()
    if len(text) <= MAX_SUMMARY_CHARS:
        return text
    return text[: MAX_SUMMARY_CHARS - 1].rstrip() + "…"


def cap_body(markdown: str) -> tuple[str, bool]:
    """Return (*markdown* capped to :data:`MAX_BODY_BYTES`, was_truncated).

    Cut on a UTF-8 boundary — the cap is in bytes because that is what bounds
    the row, but the result still has to be a string.
    """
    encoded = markdown.encode("utf-8")
    if len(encoded) <= MAX_BODY_BYTES:
        return markdown, False
    budget = MAX_BODY_BYTES - len(_TRUNCATION_MARK.encode("utf-8"))
    cut = encoded[:budget].decode("utf-8", "ignore").rstrip()
    return cut + _TRUNCATION_MARK, True


def sanitize_body(raw: str | None) -> tuple[str, bool]:
    """Sanitise and cap a record body. Returns (markdown, was_truncated)."""
    body, truncated = cap_body(sanitize_markdown(raw))
    return body, truncated or len(str(raw or "")) > MAX_RAW_CHARS


def sanitize_trait(raw: str | None) -> str:
    """Return a trait label as short plain text (traits are facets, not prose)."""
    text, _ = cap_raw(_WHITESPACE_RUN.sub(" ", str(raw or "")).strip())
    if looks_like_markup(text) and too_deep(text):
        text = _WHITESPACE_RUN.sub(" ", _without_tags(text)).strip()
    if looks_like_markup(text):
        text = to_markdown(clean_html(text)).strip()
    return text[:64]
