"""docs/API.md has an entry for every route, and none for a route that is gone
(#1576). An entry is a heading or a table row that names the method and path."""

import re
from pathlib import Path

from app.main import app

API_MD = Path(__file__).resolve().parents[3] / "docs/API.md"
METHODS = "GET|POST|PUT|PATCH|DELETE"
ENTRY = re.compile(rf"((?:(?:{METHODS})(?:[ `,/·|]|and)*)+)(/api/[^\s`|)?]+)")


def _plain(path: str) -> str:
    """The path with its parameters' names left out."""
    return re.sub(r"\{[^}]*\}", "{}", path.rstrip("/"))


def _documented() -> set[tuple[str, str]]:
    found = set()
    for line in API_MD.read_text("utf-8").splitlines():
        if not line.startswith(("#", "|")):
            continue
        for m in ENTRY.finditer(line):
            for method in re.findall(METHODS, m[1]):
                found.add((method, _plain(m[2])))
    return found


def _served() -> set[tuple[str, str]]:
    return {
        (method.upper(), _plain(path))
        for path, methods in app.openapi()["paths"].items()
        for method in methods
        if path.startswith("/api/") and method.upper() in METHODS.split("|")
    }


def test_every_route_is_in_the_api_document():
    assert sorted(_served() - _documented()) == []


#: Served, and left out of the schema on purpose.
UNLISTED = {("GET", "/api/email/stop/one-click")}


def test_the_api_document_names_no_route_that_is_gone():
    assert sorted(_documented() - _served() - UNLISTED) == []
