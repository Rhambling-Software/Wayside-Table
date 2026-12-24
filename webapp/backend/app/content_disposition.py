"""A download's file name, written so that any title is a legal header (#1639).

An HTTP header is Latin-1. A name with a curly apostrophe or an accent outside
it raised in the header encoder, and the download answered 500.
"""

from __future__ import annotations

import re
import unicodedata
from urllib.parse import quote

#: What phones type for these, and what an ASCII name should say instead.
_PLAIN = str.maketrans({"‘": "'", "’": "'", "“": "", "”": "", "–": "-", "—": "-"})


def attachment(name: str, extension: str, *, fallback: str) -> str:
    """The ``Content-Disposition`` for a download called *name*.*extension*.

    Both forms RFC 6266 describes: a plain ASCII ``filename`` for a client that
    reads nothing else, and the full name in ``filename*``, which browsers
    prefer.
    """
    full = re.sub(r"[\x00-\x1f\x7f/\\\"]", "-", name).strip() or fallback
    ascii_name = (
        unicodedata.normalize("NFKD", full.translate(_PLAIN))
        .encode("ascii", "ignore")
        .decode()
        .strip(" _-.")
    ) or fallback
    return (
        f'attachment; filename="{ascii_name}.{extension}"; '
        f"filename*=UTF-8''{quote(f'{full}.{extension}', safe='')}"
    )
