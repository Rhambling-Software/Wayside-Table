"""The headers nginx sends with the app and with the files it serves.

The content policy is the second wall behind the HTML cleaner. The journeys run
behind it, so they notice one that is too tight and never one that is too loose:
this is what notices that. The files have ``add_header`` lines of their own, so
they inherit none of the server's and must bring the shared ones in themselves.
"""

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
FRONTEND = REPO / "webapp" / "frontend"
INCLUDE = "include /etc/nginx/security-headers.conf;"
FILES = ["location /media/ {", "location /internal-files/ {"]


def _read(path: Path) -> str:
    if not path.is_file():
        pytest.skip(f"{path.name} not found in this checkout layout")
    text = path.read_text(encoding="utf-8")
    return "\n".join(line for line in text.splitlines() if line.strip()[:1] != "#")


def _headers(text: str) -> dict[str, str]:
    found = re.findall(r'add_header (\S+) "([^"]*)" always;', text)
    assert len(found) == len(dict(found)), "a header is set twice"
    return dict(found)


def _server() -> str:
    """The server block's own lines, before its first location."""
    return _read(FRONTEND / "nginx.conf").split("location ", 1)[0]


def _location(opening: str) -> str:
    return _read(FRONTEND / "nginx.conf").split(opening, 1)[1].split("}", 1)[0]


def _policy(text: str) -> dict[str, str]:
    parts = _headers(text)["Content-Security-Policy"].split(";")
    return dict(part.strip().split(" ", 1) for part in parts)


def test_the_apps_content_policy():
    assert _policy(_server()) == {
        "default-src": "'self'",
        "script-src": "'self'",
        "style-src": "'self' 'unsafe-inline'",
        "img-src": "'self'",
        "connect-src": "'self' https://pathbuilder2e.com",
        "font-src": "'self'",
        "object-src": "'none'",
        "base-uri": "'self'",
        "form-action": "'self'",
        "frame-ancestors": "'none'",
    }
    assert _headers(_server())["X-Frame-Options"] == "DENY"


@pytest.mark.parametrize("opening", FILES)
def test_a_files_content_policy(opening):
    """Nothing in it runs, and only the app may frame it: a handout's PDF is
    shown in a same-origin frame, which DENY would leave blank."""
    block = _location(opening)
    assert _policy(block) == {"default-src": "'none'", "frame-ancestors": "'self'"}
    assert _headers(block)["X-Frame-Options"] == "SAMEORIGIN"


def test_the_shared_headers():
    shared = _headers(_read(FRONTEND / "nginx-security-headers.conf"))
    assert shared["X-Content-Type-Options"] == "nosniff"
    assert shared["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert shared["Strict-Transport-Security"].startswith("max-age=63072000")
    assert "Permissions-Policy" in shared


def test_whatever_sets_a_header_brings_in_the_shared_ones():
    assert INCLUDE in _server()
    conf = _read(FRONTEND / "nginx.conf")
    own = [
        block
        for block in re.findall(r"location [^{]*\{[^}]*\}", conf)
        if "add_header" in block
    ]
    assert len(own) == len(FILES)
    assert all(INCLUDE in block for block in own)


def test_the_image_has_the_shared_file():
    dockerfile = _read(REPO / "Dockerfile")
    assert (
        "COPY webapp/frontend/nginx-security-headers.conf"
        " /etc/nginx/security-headers.conf"
    ) in dockerfile
