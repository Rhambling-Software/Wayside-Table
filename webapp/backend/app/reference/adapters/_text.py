"""Small text helpers shared by the 5etools and .orcbrew adapters (#553).

Deliberately dependency-free and deliberately minimal. The import pipeline owns
the real sanitiser (``nh3.clean`` + ``markdownify``, spec section 4); this module
only exists so lane 3 does not have to wait for it. **At merge, swap
``html_to_markdown`` here for ``app.reference.sanitize``** — the pipeline
sanitises every record anyway, so this is belt and braces, not the safety
barrier.

Neither of lane 3's two sources is HTML-first: 5etools carries structured
``entries`` with its own inline tag syntax, and ``.orcbrew`` descriptions are
plain text. Occasional stray markup shows up in homebrew all the same, so
everything a record's body is built from goes through here first.
"""

from __future__ import annotations

import html
import re
import unicodedata

__all__ = [
    "html_to_markdown",
    "plain_text",
    "slugify",
    "summarise",
]

# Whole elements whose *content* is dropped, not just their tags.
_DROP_ELEMENTS = re.compile(
    r"<\s*(script|style|iframe|object|embed|template)\b[^>]*>.*?<\s*/\s*\1\s*>",
    re.IGNORECASE | re.DOTALL,
)
# ...and the unclosed form, which is what an injection attempt usually looks like.
_DROP_OPEN_TAG = re.compile(
    r"<\s*/?\s*(script|style|iframe|object|embed|template)\b[^>]*>",
    re.IGNORECASE,
)
_ANY_TAG = re.compile(r"<[^>]*>")
_BLANK_RUN = re.compile(r"\n{3,}")
_TRAILING_SPACE = re.compile(r"[ \t]+\n")
_WHITESPACE_RUN = re.compile(r"\s+")

# (pattern, replacement) applied in order. Only the handful of inline elements
# that carry meaning in a rules description survive, as Markdown.
_INLINE_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"<\s*br\s*/?\s*>", re.IGNORECASE), "\n"),
    (re.compile(r"<\s*/\s*(p|div|section|h[1-6])\s*>", re.IGNORECASE), "\n\n"),
    (re.compile(r"<\s*(p|div|section)\b[^>]*>", re.IGNORECASE), ""),
    (re.compile(r"<\s*h[1-6]\b[^>]*>", re.IGNORECASE), "\n\n### "),
    (re.compile(r"<\s*/?\s*(b|strong)\s*>", re.IGNORECASE), "**"),
    (re.compile(r"<\s*/?\s*(i|em)\s*>", re.IGNORECASE), "*"),
    (re.compile(r"<\s*li\b[^>]*>", re.IGNORECASE), "\n- "),
    (re.compile(r"<\s*/\s*li\s*>", re.IGNORECASE), ""),
    (re.compile(r"<\s*/?\s*(ul|ol)\b[^>]*>", re.IGNORECASE), "\n"),
    (re.compile(r"<\s*/?\s*(tr|table|tbody|thead)\b[^>]*>", re.IGNORECASE), "\n"),
    (re.compile(r"<\s*/?\s*(td|th)\b[^>]*>", re.IGNORECASE), " "),
)


def html_to_markdown(value: object) -> str:
    """Best-effort Markdown for *value*, which may contain stray HTML.

    Scripts and other executable elements lose their content as well as their
    tags; everything else is either mapped to Markdown or unwrapped. Non-string
    input is coerced with ``str`` so a caller never has to guard.
    """
    if value is None:
        return ""
    text = value if isinstance(value, str) else str(value)
    if not text:
        return ""
    text = _DROP_ELEMENTS.sub(" ", text)
    text = _DROP_OPEN_TAG.sub(" ", text)
    for pattern, replacement in _INLINE_RULES:
        text = pattern.sub(replacement, text)
    text = _ANY_TAG.sub("", text)
    text = html.unescape(text)
    # Unescaping can reveal markup that was double-encoded; drop what is left.
    text = _DROP_ELEMENTS.sub(" ", text)
    text = _ANY_TAG.sub("", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _TRAILING_SPACE.sub("\n", text)
    text = _BLANK_RUN.sub("\n\n", text)
    return text.strip()


def plain_text(value: object) -> str:
    """*value* as a single line of text: no markup, no Markdown, no newlines."""
    text = html_to_markdown(value)
    if not text:
        return ""
    text = text.replace("**", "").replace("`", "")
    # Leading Markdown furniture (headings, bullets, quotes) reads as noise on one line.
    text = re.sub(r"^[#>\-*\s]+", "", text)
    return _WHITESPACE_RUN.sub(" ", text).strip()


def summarise(value: object, limit: int = 200) -> str:
    """A one-line summary of *value*, at most *limit* characters.

    Cuts on a word boundary and appends an ellipsis when it has to cut, so a
    truncated summary is visibly truncated rather than quietly wrong.
    """
    text = plain_text(value)
    if len(text) <= limit:
        return text
    cut = text[: limit - 1]
    space = cut.rfind(" ")
    if space > limit // 2:
        cut = cut[:space]
    return cut.rstrip(" ,;:.") + "…"


def slugify(value: object, *, fallback: str = "entry") -> str:
    """An ASCII, lowercase, dash-separated slug for *value*.

    Accents are folded rather than dropped (``Rôdeur`` → ``rodeur``) so two
    entries that differ only by accent do not collide as ``entry`` and
    ``entry-2``. Returns *fallback* when nothing survives.
    """
    text = value if isinstance(value, str) else ("" if value is None else str(value))
    text = unicodedata.normalize("NFKD", text)
    text = text.encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    text = re.sub(r"-{2,}", "-", text)
    return text or fallback
