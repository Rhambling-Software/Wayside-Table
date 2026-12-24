""" "Make it ours": what a wiki page made from a rules entry starts with."""

from __future__ import annotations

from app.models.lore_entry import LoreType

#: A longer licence notice (a whole OGL, say) stays on the rules entry, which
#: the page links to.
MAX_NOTICE_CHARS = 500

_TYPES = {"creature": LoreType.creature, "item": LoreType.artifact}


def page_type(kind: str | None) -> LoreType:
    """A spell, a rule or a class is none of the wiki's things and people."""
    return _TYPES.get(kind or "", LoreType.concept)


def page_body(entry: dict) -> str:
    """The entry's text, then where it came from. Empty when it has none."""
    text = (entry.get("body_md") or "").strip()
    if not text:
        return ""
    return f"{text}\n\n{credit(entry)}"


def credit(entry: dict) -> str:
    source = entry.get("source") or {}
    licence = entry.get("licence") or {}
    line = f"From {source.get('pack_name') or 'a content pack'}"
    if source.get("publisher"):
        line += f", {source['publisher']}"
    parts = [f"{line}."]
    named = licence.get("name") or licence.get("id")
    if named:
        url = licence.get("url")
        parts.append(f"License: {named}{f' ({url})' if url else ''}.")
    notice = (licence.get("notice") or "").strip()
    if notice and len(notice) <= MAX_NOTICE_CHARS:
        parts.append(notice)
    return " ".join(parts)
