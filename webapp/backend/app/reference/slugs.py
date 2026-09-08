"""Slug derivation for reference entries (#553).

Kept out of ``adapters/base.py`` deliberately: that file is the frozen contract
lanes 2-4 build against, and helpers that may want to change should not live in
it. Every adapter should call :func:`slugify` so a record imported from Foundry
and the same record imported from 5etools land on the same slug, which is what
makes "the campaign pack overrides the instance pack for this slug" mean
anything.
"""

from __future__ import annotations

import re
import unicodedata

_NON_SLUG = re.compile(r"[^a-z0-9]+")

#: Long enough for the longest real creature name with room to spare, short
#: enough that a slug is never the reason a row is wide.
MAX_SLUG_LENGTH = 120


def slugify(raw: str | None, *, fallback: str = "entry") -> str:
    """Return an ASCII, lowercase, dash-separated slug for *raw*.

    Non-ASCII characters are transliterated where Unicode decomposition can do
    it (``Ätherlicht`` → ``atherlicht``) and dropped where it cannot, so a
    non-Latin name degrades to *fallback* rather than to an empty string.
    """
    text = unicodedata.normalize("NFKD", str(raw or ""))
    text = text.encode("ascii", "ignore").decode("ascii").lower()
    slug = _NON_SLUG.sub("-", text).strip("-")
    if not slug:
        return fallback
    return slug[:MAX_SLUG_LENGTH].strip("-") or fallback


def suffixed(slug: str, n: int) -> str:
    """Return the *n*-th variant of *slug* (``-2``, ``-3``, ...), length-capped."""
    suffix = f"-{n}"
    return f"{slug[: MAX_SLUG_LENGTH - len(suffix)].rstrip('-')}{suffix}"
