"""A wiki page as a Foundry journal (#13, D362).

Contract: ``docs/design/foundry-journals-images.md``. Pure, like an adapter: the
push service reads the page (its audience, its text, its facts) into a
:class:`JournalSource` and this builds the document the module creates. A
journal is Foundry core, so no game system's adapter is involved.

One journal, two pages, named so the module finds them again:

* ``For the table``: the picture, the table's text and the public facts.
  Observable by players only when the page is the whole table's.
* ``GM notes``: the ``:::gm`` text and the GM-only facts. Always GM only, and
  left out when it would be empty.

Ownership is only ever ``0`` (nobody but GMs) or ``2`` (observer). Players'
``:::for`` and ``:::party`` text never gets here: the service reads only
``table_text`` and ``gm_text``, and this module has no other input.
"""

from __future__ import annotations

import html
from dataclasses import dataclass, field
from typing import Any

from app.foundry.adapters.markup import cap_bytes, markdown_to_html

TABLE_PAGE = "For the table"
GM_PAGE = "GM notes"
NAME_MAX = 200
#: One page's HTML, in bytes. The module accepts up to 200 KiB.
PAGE_MAX_BYTES = 200 * 1024
#: Room kept under the cap for the picture line that is added after the text.
_PICTURE_ROOM = 2048

OWNER_NONE = 0
OWNER_OBSERVER = 2


@dataclass
class JournalSource:
    """One page as the service read it. ``table_md`` is what everyone at the
    table reads, ``gm_md`` what only GMs read; each fact is
    ``{label, value}``. ``image`` is a URL already checked (a signed link of
    ours or an ``https:`` address). ``observable`` is true when the wiki page's
    audience is the whole table."""

    title: str = ""
    table_md: str = ""
    gm_md: str = ""
    public_facts: list[dict[str, Any]] = field(default_factory=list)
    gm_facts: list[dict[str, Any]] = field(default_factory=list)
    image: str | None = None
    observable: bool = False
    #: Wiki links the world can open, per reader (D365).
    table_links: dict[str, tuple[str, str]] = field(default_factory=dict)
    gm_links: dict[str, tuple[str, str]] = field(default_factory=dict)


def _facts_html(rows: list[dict[str, Any]], links: dict | None = None) -> str:
    lines: list[str] = []
    for row in rows:
        label = str(row.get("label") or "").strip()
        raw = row.get("value")
        value = "" if raw is None else str(raw).strip()
        if label and value:
            lines.append(f"- **{label}:** {value}")
    return markdown_to_html("\n".join(lines), links) if lines else ""


def _page(name: str, html_text: str, ownership: int) -> dict[str, Any]:
    return {"name": name, "html": html_text, "ownership": {"default": ownership}}


def journal(source: JournalSource) -> dict[str, Any]:
    """The journal document: ``{name, ownership, pages}``. The service adds the
    link flag."""
    name = (source.title or "").strip()[:NAME_MAX] or "Unnamed"
    level = OWNER_OBSERVER if source.observable else OWNER_NONE

    table = cap_bytes(
        markdown_to_html(source.table_md, source.table_links)
        + _facts_html(source.public_facts, source.table_links),
        PAGE_MAX_BYTES - _PICTURE_ROOM,
    )
    if source.image:
        # ``img`` is not on the HTML allowlist, so the picture line is added
        # after cleaning. Its address is ours or an ``https:`` one, and is
        # escaped for an attribute here.
        picture = (
            f'<p><img src="{html.escape(source.image, quote=True)}" '
            f'alt="{html.escape(name, quote=True)}"></p>'
        )
        table = picture + table

    pages = [_page(TABLE_PAGE, table, level)]
    gm = cap_bytes(
        markdown_to_html(source.gm_md, source.gm_links)
        + _facts_html(source.gm_facts, source.gm_links),
        PAGE_MAX_BYTES,
    )
    if gm:
        pages.append(_page(GM_PAGE, gm, OWNER_NONE))
    return {"name": name, "ownership": {"default": level}, "pages": pages}
