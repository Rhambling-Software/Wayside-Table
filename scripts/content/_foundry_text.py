"""Foundry rich text → Markdown, standard library only (#553).

Foundry stores descriptions as HTML sprinkled with its own enricher syntax:
`@UUID[Compendium…]{Frightened}`, `@Check[fortitude|dc:30|basic:true]`,
`@Damage[(2d6)[fire]]`, `[[/r 1d20+17]]{+17}`. None of that means anything
outside Foundry, so a pack that shipped it raw would be full of noise.

This is a *best-effort* renderer for the build scripts, not the import
pipeline's sanitiser: the pipeline still runs `nh3` + `markdownify` over
whatever a pack contains (spec section 4), so anything missed here is caught
there. It exists because the build scripts are standard-library-only and must
not pull the backend's HTML dependencies into a release step.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser

_ENRICHER_HEAD = re.compile(r"@([A-Za-z]+)\[")
_ROLL = re.compile(r"\[\[(.*?)\]\](?!\])(?:\{(.*?)\})?", re.S)
_DAMAGE_TYPE = re.compile(r"\[([^\[\]]*)\]")
_ROLL_COMMAND = re.compile(r"^/(?:[a-z]+)\s+")
_ROLL_COMMENT = re.compile(r"#.*$")


def _read_balanced(
    text: str, start: int, opener: str, closer: str
) -> tuple[str | None, int]:
    """Read a balanced `opener…closer` span beginning at `start`.

    Returns `(inner, index_after_closer)`, or `(None, start)` when the span is
    unterminated. Needed because Foundry nests brackets — `@Damage[2d6[fire]]`
    defeats a non-greedy regex.
    """
    if start >= len(text) or text[start] != opener:
        return None, start
    depth = 0
    for index in range(start, len(text)):
        char = text[index]
        if char == opener:
            depth += 1
        elif char == closer:
            depth -= 1
            if depth == 0:
                return text[start + 1 : index], index + 1
    return None, start


def _clean_formula(inner: str) -> str:
    """`(2d6)[fire]` → `2d6 fire`; `1d20+17` → `1d20+17`."""
    text = _DAMAGE_TYPE.sub(lambda m: f" {m.group(1)}", inner)
    text = text.replace("(", "").replace(")", "")
    return " ".join(text.split())


def _enricher_text(name: str, inner: str) -> str:
    """What an unlabelled enricher should read as in prose."""
    parts = [part.strip() for part in inner.split("|") if part.strip()]
    if not parts:
        return ""
    if name == "UUID":
        # Compendium.pf2e.conditions-item.Item.Frightened → Frightened
        return parts[0].rsplit(".", 1)[-1].replace("-", " ").strip()
    if name == "Check":
        options = {
            key.strip().lower(): value.strip()
            for key, _, value in (part.partition(":") for part in parts[1:])
            if value
        }
        dc = options.get("dc")
        if parts[0].strip().lower() == "flat":
            return f"DC {dc} flat check" if dc else "flat check"
        statistic = parts[0].replace("-", " ").title()
        basic = "basic " if options.get("basic", "").lower() == "true" else ""
        return f"DC {dc} {basic}{statistic}" if dc else f"{basic}{statistic}"
    if name in {"Damage", "Healing"}:
        return _clean_formula(parts[0])
    if name == "Template":
        distance = next(
            (
                part.partition(":")[2]
                for part in parts[1:]
                if part.lower().startswith("distance:")
            ),
            "",
        )
        return f"{distance}-foot {parts[0]}" if distance else parts[0]
    return _clean_formula(parts[0])


def strip_enrichers(text: str) -> str:
    """Replace Foundry enrichers and inline rolls with their plain reading."""
    out: list[str] = []
    index = 0
    while index < len(text):
        match = _ENRICHER_HEAD.search(text, index)
        if match is None:
            out.append(text[index:])
            break
        out.append(text[index : match.start()])
        inner, after = _read_balanced(text, match.end() - 1, "[", "]")
        if inner is None:
            out.append(text[match.start() : match.end()])
            index = match.end()
            continue
        label = None
        if after < len(text) and text[after] == "{":
            label, after_label = _read_balanced(text, after, "{", "}")
            if label is not None:
                after = after_label
        out.append(
            label if label is not None else _enricher_text(match.group(1), inner)
        )
        index = after

    def _roll(match: re.Match[str]) -> str:
        label = match.group(2)
        if label:
            return label
        formula = _ROLL_COMMENT.sub("", match.group(1))
        return _clean_formula(_ROLL_COMMAND.sub("", formula.strip()))

    return _ROLL.sub(_roll, "".join(out))


class _MarkdownWriter(HTMLParser):
    """A very small HTML → Markdown renderer for Foundry descriptions."""

    _SKIP = {"script", "style"}
    _EMPHASIS = {"strong": "**", "b": "**", "em": "_", "i": "_"}
    _BLOCK = {
        "p",
        "div",
        "section",
        "article",
        "header",
        "footer",
        "ul",
        "ol",
        "table",
        "thead",
        "tbody",
        "blockquote",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in self._SKIP:
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if tag == "br":
            self.parts.append("\n")
        elif tag == "hr":
            self.parts.append("\n\n---\n\n")
        elif tag == "li":
            self.parts.append("\n- ")
        elif tag == "tr":
            self.parts.append("\n")
        elif tag in ("td", "th"):
            self.parts.append(" ")
        elif tag in self._EMPHASIS:
            self.parts.append(self._EMPHASIS[tag])
        elif len(tag) == 2 and tag[0] == "h" and tag[1].isdigit():
            # Descriptions live under our own "## …" headings, so push the
            # source's levels down one to keep the hierarchy readable.
            level = min(6, int(tag[1]) + 1)
            self.parts.append("\n\n" + "#" * level + " ")
        elif tag in self._BLOCK:
            self.parts.append("\n\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._SKIP:
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if self._skip_depth:
            return
        if tag in self._EMPHASIS:
            self.parts.append(self._EMPHASIS[tag])
        elif tag == "li":
            self.parts.append("\n")
        elif tag in self._BLOCK or (
            len(tag) == 2 and tag[0] == "h" and tag[1].isdigit()
        ):
            self.parts.append("\n\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        self.parts.append(re.sub(r"[ \t\r\f\v]+", " ", data.replace("\n", " ")))


def html_to_markdown(value: str | None) -> str:
    """Foundry HTML (with enrichers) → tidy Markdown. Empty in, empty out."""
    if not value:
        return ""
    parser = _MarkdownWriter()
    # Entities are decoded by the parser (convert_charrefs), not up front: a
    # pre-pass would turn deliberately escaped markup back into live tags.
    parser.feed(strip_enrichers(value))
    parser.close()
    text = "".join(parser.parts)
    text = re.sub(r"[ \t]+", " ", text)
    text = "\n".join(line.strip() for line in text.split("\n"))
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()
