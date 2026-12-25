"""Every page must link within the prefix it is served under.

The site runs behind a reverse proxy at ``/feedback/``, so a root-relative link
(``href="/mockups/a"``) leaves the site altogether and lands in whatever else
the host serves. On questboard-dev that is the Wayside Table app, which sends a
signed-out reader to its login page. That is exactly how round two's design
links broke, and every route test still passed, because a test client requests
paths directly and never follows a link a person would click.

Links must be relative, or built in script from the page's own path the way
``index.html`` builds its cards. Protocol-relative (``//host``) and absolute
URLs are fine; only a single leading slash escapes.
"""

import re
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parent.parent / "static"
ROOT_RELATIVE = re.compile(r'\b(?:href|src|action)\s*=\s*"/(?!/)([^"]*)"', re.I)


def _pages() -> list[Path]:
    return sorted(STATIC.rglob("*.html"))


def test_there_are_pages_to_check():
    # Guards against the glob silently matching nothing and every case passing.
    assert len(_pages()) >= 5


@pytest.mark.parametrize("page", _pages(), ids=lambda p: str(p.relative_to(STATIC)))
def test_no_page_links_outside_its_prefix(page: Path):
    hits = ROOT_RELATIVE.findall(page.read_text(encoding="utf-8"))
    assert not hits, (
        f"{page.relative_to(STATIC)} has root-relative links that escape the "
        f"/feedback/ prefix: {hits}"
    )


# ── A trailing slash must not bounce the reader out of the site either ──────


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app import app

    return TestClient(app)


@pytest.mark.parametrize(
    "path, location",
    [
        ("/mockups/", "../mockups"),
        ("/mockups/a/", "../a"),
        ("/mockups/b/", "../b"),
        ("/players/", "../players"),
        ("/names/", "../names"),
    ],
)
def test_a_trailing_slash_redirects_relatively(client, path, location):
    # Relative, so the browser resolves it against the /feedback/... URL it
    # actually requested. An absolute Location built from the proxy-stripped
    # path is what sent readers to the Wayside Table login page.
    r = client.get(path, follow_redirects=False)
    assert r.status_code == 307
    assert r.headers["location"] == location


def test_the_share_key_survives_the_redirect(client):
    r = client.get("/mockups/?k=abc123", follow_redirects=False)
    assert r.headers["location"] == "../mockups?k=abc123"


def test_head_is_redirected_the_same_way(client):
    r = client.head("/mockups/a/", follow_redirects=False)
    assert r.status_code == 307
    assert r.headers["location"] == "../a"


def test_following_the_redirect_lands_on_the_page(client):
    r = client.get("/mockups/a/")
    assert r.status_code == 200
    assert str(r.url).endswith("/mockups/a")


def test_the_root_is_not_redirected(client):
    assert client.get("/", follow_redirects=False).status_code == 200
