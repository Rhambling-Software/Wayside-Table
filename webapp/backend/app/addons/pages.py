"""An add-on's own pages (docs/design/add-on-seam.md, section 6).

The add-on brings a script, already built. The app shows its pages at
``/addon/<path>`` inside its own frame, and the script draws them.

The script is an ES module with one export::

    export function mount(element, { path, api, navigate, theme }) {
      return { update(props) {}, unmount() {} };   // both optional
    }

``path`` is the page's own, with whatever follows it. ``api(path, options)`` is
the app's client: it returns the answer, or throws an error whose message can be
shown. ``navigate(to)`` goes to a page of the app. ``theme`` is ``light`` or
``dark``. When one of these changes the app calls ``update``, or mounts again.
"""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal

from starlette.responses import Response
from starlette.staticfiles import StaticFiles

UI = "/api/addon/ui"
_PATH = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


@dataclass(frozen=True)
class Page:
    #: ``account``: a row in everyone's account menu. ``admin``: one in Admin,
    #: for administrators. The add-on's own routes still check who is asking.
    slot: Literal["account", "admin"]
    #: One segment: ``/addon/<path>``. What follows it is the script's.
    path: str
    label: str


@dataclass(frozen=True)
class Pages:
    #: A folder of built files. Anyone can read them, signed in or not.
    folder: Path
    items: Sequence[Page]
    script: str = "index.js"
    style: str | None = None

    def wrong(self) -> str | None:
        """What is wrong with them, for whoever runs the server."""
        for name in filter(None, (self.script, self.style)):
            if not (self.folder / name).is_file():
                return f"there is no file {self.folder / name}."
        seen = set()
        for page in self.items:
            if page.slot not in ("account", "admin"):
                return f"{page.slot!r} isn't a place for a page."
            if not _PATH.fullmatch(page.path):
                return (
                    f"{page.path!r} isn't a path of small letters, digits and hyphens."
                )
            if page.path in seen:
                return f"two pages have the path {page.path!r}."
            if not page.label.strip():
                return f"the page {page.path!r} has no label."
            seen.add(page.path)
        return None

    def _url(self, name: str) -> str:
        """Changes with the file, so a browser never keeps the one before."""
        return f"{UI}/{name}?v={_version(self.folder / name)}"

    def shown_to(self, *, is_admin: bool) -> dict:
        pages = [
            {"slot": page.slot, "path": page.path, "label": page.label}
            for page in self.items
            if is_admin or page.slot != "admin"
        ]
        return {
            "pages": pages,
            "script": self._url(self.script) if pages else None,
            "style": self._url(self.style) if pages and self.style else None,
        }

    def files(self) -> StaticFiles:
        return _Files(directory=self.folder)


@lru_cache(maxsize=None)
def _version(file: Path) -> str:
    return hashlib.sha256(file.read_bytes()).hexdigest()[:12]


class _Files(StaticFiles):
    """Asked about again each time, so what the script itself loads is never an
    old release's."""

    def file_response(
        self, full_path: str | os.PathLike[str], *args, **kwargs
    ) -> Response:
        response = super().file_response(full_path, *args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response
