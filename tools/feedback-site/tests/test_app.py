"""Tests for the feedback site: round one must keep working unchanged while
round two's mockups, form, and per-audience validation get exercised fresh.

Each test gets its own throwaway DATA_DIR (tmp_path) and reloads app.py with
SHARE_KEY/ADMIN_KEY set, so tests never touch a real deployment's data and
never share state with each other.
"""

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

SHARE_KEY = "test-share-key"
ADMIN_KEY = "test-admin-key"


@pytest.fixture()
def app_module(tmp_path, monkeypatch):
    monkeypatch.setenv("SHARE_KEY", SHARE_KEY)
    monkeypatch.setenv("ADMIN_KEY", ADMIN_KEY)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    import app as mod

    importlib.reload(mod)
    yield mod


@pytest.fixture()
def client(app_module):
    with TestClient(app_module.app) as c:
        yield c


def share_headers():
    return {"X-Share-Key": SHARE_KEY}


def admin_headers():
    return {"X-Admin-Key": ADMIN_KEY}


EXTERNAL_KEY = "test-external-key"


@pytest.fixture()
def labelled_client(tmp_path, monkeypatch):
    # The owner's group keeps SHARE_KEY; outside reviewers get a second,
    # labelled key. Both must save, and each response must say which link.
    monkeypatch.setenv("SHARE_KEY", SHARE_KEY)
    monkeypatch.setenv("SHARE_KEYS", f"external:{EXTERNAL_KEY}")
    monkeypatch.setenv("ADMIN_KEY", ADMIN_KEY)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    import app as mod

    importlib.reload(mod)
    with TestClient(mod.app) as c:
        yield c


# ── round one: unchanged behaviour ──────────────────────────────────────────

def test_round_one_document_still_loads_and_exports(client, app_module):
    # A document shaped like the ones already on disk in production: no
    # "choice" field, ratings keyed by concept, top-two picks, four answers.
    doc = {
        "audience": "players",
        "name": "Ada",
        "ratings": {"C0": 3, "C6": 5},
        "comments": {"C6": "Loved the book metaphor"},
        "top": ["C6", "C1"],
        "answers": {"q1": "Discord", "q2": "Notes", "q3": "Nothing", "q4": "Faster search"},
        "id": "abc123",
        "firstSeenAt": "2026-01-01T00:00:00+00:00",
        "receivedAt": "2026-01-01T00:00:00+00:00",
        "version": 2,
    }
    (app_module.DATA_DIR).mkdir(parents=True, exist_ok=True)
    (app_module.DATA_DIR / "players-abc123.json").write_text(json.dumps(doc), encoding="utf-8")

    res = client.get("/api/responses/players/abc123", headers=share_headers())
    assert res.status_code == 200
    assert res.json()["ratings"] == {"C0": 3, "C6": 5}
    assert res.json()["top"] == ["C6", "C1"]

    csv_res = client.get("/api/export.csv", headers=admin_headers())
    assert csv_res.status_code == 200
    body = csv_res.text
    assert "players,Ada" in body
    assert "Loved the book metaphor" in body
    # Round-two columns exist but are blank for a round-one row.
    header = body.splitlines()[0]
    assert "choice" in header and "rating_a_find" in header and "round2_change" in header


def test_round_one_write_still_succeeds(client):
    payload = {
        "audience": "gms",
        "name": "Bo",
        "ratings": {"C2": 4},
        "comments": {},
        "top": ["C2"],
        "answers": {"q1": "Prep"},
        "version": 2,
    }
    res = client.put("/api/responses/gms/def456xyz", json=payload, headers=share_headers())
    assert res.status_code == 200


# ── round two: writes ────────────────────────────────────────────────────

def test_round2_write_with_valid_key_succeeds(client):
    payload = {
        "audience": "round2",
        "name": "Cato",
        "choice": "a",
        "ratings": {"a_find": 4, "a_table": 5, "b_find": 3, "b_table": 2},
        "comments": {"a": "Loved the layout", "b": "Too busy"},
        "answers": {"change": "Bigger buttons"},
        "version": 2,
    }
    res = client.put("/api/responses/round2/rid00001", json=payload, headers=share_headers())
    assert res.status_code == 200

    got = client.get("/api/responses/round2/rid00001", headers=share_headers())
    assert got.status_code == 200
    body = got.json()
    assert body["choice"] == "a"
    assert body["ratings"]["a_find"] == 4


def test_round2_write_without_key_refused(client):
    payload = {"audience": "round2", "name": "Cato", "choice": "a"}
    res = client.put("/api/responses/round2/rid00002", json=payload)
    assert res.status_code == 403


def test_round2_write_requires_choice(client):
    payload = {"audience": "round2", "name": "Cato", "ratings": {"a_find": 3}}
    res = client.put("/api/responses/round2/rid00003", json=payload, headers=share_headers())
    assert res.status_code == 400


# ── per-audience rating key validation ──────────────────────────────────────

def test_unknown_rating_key_rejected_for_round2(client):
    payload = {
        "audience": "round2", "name": "Cato", "choice": "a",
        "ratings": {"C0": 3},  # a round-one concept key, not valid for round2
    }
    res = client.put("/api/responses/round2/rid00004", json=payload, headers=share_headers())
    assert res.status_code == 422


def test_unknown_rating_key_rejected_for_players(client):
    payload = {
        "audience": "players", "name": "Dee",
        "ratings": {"a_find": 3},  # a round-two key, not valid for players
    }
    res = client.put("/api/responses/players/rid00005", json=payload, headers=share_headers())
    assert res.status_code == 422


def test_round2_ratings_accept_their_own_keys(client):
    payload = {
        "audience": "round2", "name": "Eve", "choice": "both",
        "ratings": {"a_find": 5, "a_table": 5, "b_find": 5, "b_table": 5},
    }
    res = client.put("/api/responses/round2/rid00006", json=payload, headers=share_headers())
    assert res.status_code == 200


def test_round2_wiki_ratings_and_answer_reach_the_export(client):
    # The wiki screens (#593) added one rating per design and one free-text
    # question. Both must be accepted, stored, and land in their own CSV
    # columns — an answer that saves but never reaches the export is lost.
    payload = {
        "audience": "round2", "name": "Fen", "choice": "b",
        "ratings": {"a_wiki": 2, "b_wiki": 5},
        "answers": {"wiki": "Let me pin a map in my own notes"},
    }
    res = client.put("/api/responses/round2/rid00007", json=payload, headers=share_headers())
    assert res.status_code == 200

    body = client.get("/api/export.csv", headers=admin_headers()).text
    header, row = body.splitlines()[0].split(","), next(r for r in body.splitlines() if "Fen" in r)
    assert "rating_a_wiki" in header and "rating_b_wiki" in header and "round2_wiki" in header
    assert "Let me pin a map in my own notes" in row


# ── mockups and shared assets: no key required, GET and HEAD ───────────────

@pytest.mark.parametrize("path", [
    "/mockups",
    "/mockups/a",
    "/mockups/b",
    "/mockups/shared/kit.css",
    "/mockups/shared/data.js",
    "/mockups/shared/wiki.js",
])
@pytest.mark.parametrize("method", ["GET", "HEAD"])
def test_mockup_routes_answer_with_no_key(client, path, method):
    res = client.request(method, path)
    assert res.status_code == 200, f"{method} {path} -> {res.status_code}"


def test_every_shared_file_a_mockup_loads_has_a_route(client, app_module):
    # Each shared file needs its own route, and nothing but a route list
    # connects the two. A new "shared/x.js" works when the HTML is opened from
    # disk and 404s on the site, which leaves the mockup blank for an outside
    # reader with no error they could report. Read what the pages actually
    # load rather than trusting the parametrised list above to be kept in step.
    import re

    mockups = app_module.STATIC_DIR / "mockups"
    pages = sorted(mockups.glob("*.html"))
    assert len(pages) >= 2, "expected both round-two mockups"
    refs = set()
    for page in pages:
        refs.update(re.findall(r'(?:src|href)="(shared/[^"?#]+)"', page.read_text(encoding="utf-8")))
    assert refs, "the mockups should load at least one shared file"
    for ref in sorted(refs):
        assert (mockups / ref).is_file(), f"{ref} is referenced but not in the repo"
        res = client.get(f"/mockups/{ref}")
        assert res.status_code == 200, f"/mockups/{ref} -> {res.status_code}"


# ── the redesign prototype area (#661): no key required, GET and HEAD ──────

@pytest.mark.parametrize("path, media_type", [
    ("/prototype", "text/html; charset=utf-8"),
    ("/prototype/look", "text/html; charset=utf-8"),
    ("/prototype/icons", "text/html; charset=utf-8"),
    ("/prototype/lane1", "text/html; charset=utf-8"),
    ("/prototype/lane2", "text/html; charset=utf-8"),
    ("/prototype/lane2b", "text/html; charset=utf-8"),
    ("/prototype/lane3", "text/html; charset=utf-8"),
    ("/prototype/lane4", "text/html; charset=utf-8"),
    ("/prototype/lane5", "text/html; charset=utf-8"),
    ("/prototype/lane1b", "text/html; charset=utf-8"),
    ("/prototype/lane2c", "text/html; charset=utf-8"),
    ("/prototype/lane6", "text/html; charset=utf-8"),
    ("/prototype/lane6b", "text/html; charset=utf-8"),
    ("/prototype/lane6c", "text/html; charset=utf-8"),
    ("/prototype/lane6d", "text/html; charset=utf-8"),
    ("/prototype/lane6e", "text/html; charset=utf-8"),
    ("/prototype/lane6f", "text/html; charset=utf-8"),
    ("/prototype/lane6g", "text/html; charset=utf-8"),
    ("/prototype/lane6h", "text/html; charset=utf-8"),
    ("/name-styles.js", "application/javascript; charset=utf-8"),
    ("/prototype/lane6i", "text/html; charset=utf-8"),
    ("/prototype/lane6j", "text/html; charset=utf-8"),
    ("/prototype/lane6k", "text/html; charset=utf-8"),
    ("/prototype/lane6l", "text/html; charset=utf-8"),
    ("/prototype/lane6m", "text/html; charset=utf-8"),
    ("/prototype/lane7", "text/html; charset=utf-8"),
    ("/prototype/lane8", "text/html; charset=utf-8"),
    ("/prototype/lane9", "text/html; charset=utf-8"),
    ("/prototype/lane1c", "text/html; charset=utf-8"),
    ("/prototype/lane1d", "text/html; charset=utf-8"),
    ("/prototype/shared/kit.css", "text/css; charset=utf-8"),
    ("/prototype/shared/looks.css", "text/css; charset=utf-8"),
    ("/prototype/shared/shell.css", "text/css; charset=utf-8"),
    ("/prototype/shared/data.js", "application/javascript; charset=utf-8"),
    ("/prototype/shared/wiki.js", "application/javascript; charset=utf-8"),
    ("/prototype/shared/shell.js", "application/javascript; charset=utf-8"),
    ("/prototype/shared/talk.js", "application/javascript; charset=utf-8"),
])
@pytest.mark.parametrize("method", ["GET", "HEAD"])
def test_prototype_routes_answer_with_no_key(client, path, method, media_type):
    res = client.request(method, path)
    assert res.status_code == 200, f"{method} {path} -> {res.status_code}"
    assert res.headers["content-type"] == media_type


def test_prototype_files_are_clean_utf8(app_module):
    # A page edited through a tool that reads UTF-8 as the Windows ANSI
    # codepage and writes it back as UTF-8 comes out double-encoded: every
    # "·" becomes "Â·" and every "—" becomes "â€”". It is valid UTF-8, so
    # nothing errors -- it just renders as mojibake in front of a reviewer.
    # Cheap to assert, and invisible until someone reads the page.
    folder = app_module.STATIC_DIR / "prototype"
    suspects = ("Â", "â€", "Ã¢", "Ã©", "ï»¿")
    files = [p for p in folder.rglob("*") if p.suffix in {".html", ".css", ".js"}]
    assert files, "the prototype folder should hold at least one page"
    for path in files:
        raw = path.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf"), f"{path.name} starts with a UTF-8 BOM"
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:  # pragma: no cover - only on a broken file
            pytest.fail(f"{path.name} is not valid UTF-8: {exc}")
        for bad in suspects:
            assert bad not in text, (
                f"{path.name} contains {bad!r} — it looks double-encoded. "
                f"Re-save it as UTF-8 read as UTF-8."
            )


def _prototype_route_for(stem: str) -> str:
    """Where a static/prototype/<stem>.html is expected to be served."""
    return "/prototype" if stem == "index" else f"/prototype/{stem}"


def test_every_prototype_page_has_a_route(client, app_module):
    # The list above is hand-maintained, and the failure it exists to catch is
    # "page added, route forgotten" -- the same forgetting that would leave the
    # list stale (#673, #675). So derive the expectation from the folder:
    # every page in it must answer, whether or not anyone remembered the list.
    pages = sorted((app_module.STATIC_DIR / "prototype").glob("*.html"))
    assert pages, "the prototype folder should hold at least one page"
    for page in pages:
        path = _prototype_route_for(page.stem)
        res = client.get(path)
        assert res.status_code == 200, (
            f"{page.name} has no route: {path} -> {res.status_code}. "
            f"Add it to app.py."
        )
        assert res.headers["content-type"] == "text/html; charset=utf-8"


def test_every_prototype_shared_file_is_reachable(client, app_module):
    # /prototype/shared/{name} whitelists by extension, so a shared file added
    # with an extension nobody thought about is a silent 404 on a page that
    # needs it.
    shared = sorted(
        p for p in (app_module.STATIC_DIR / "prototype" / "shared").iterdir() if p.is_file()
    )
    assert shared, "the shared folder should hold at least one file"
    for path in shared:
        res = client.get(f"/prototype/shared/{path.name}")
        assert res.status_code == 200, (
            f"{path.name} is in static/prototype/shared/ but /prototype/shared/"
            f"{path.name} -> {res.status_code}. Its extension is probably not on "
            f"_PROTOTYPE_SHARED_MEDIA_TYPES."
        )


@pytest.mark.parametrize("path", [
    "/prototype/shared/../app.py",  # path traversal out of the shared folder
    "/prototype/shared/kit.CSS",  # extension not on the whitelist (case-sensitive)
    "/prototype/shared/kit.txt",  # extension not on the whitelist at all
    "/prototype/shared/Kit.css",  # uppercase name
    "/prototype/shared/.hidden.css",  # doesn't start with a lowercase alnum
    "/prototype/shared/nope.css",  # extension allowed, file missing
])
def test_prototype_shared_rejects_bad_names(client, path):
    res = client.get(path)
    assert res.status_code == 404, f"{path} -> {res.status_code}"


# ── labelled share keys: telling the group from outside reviewers ──────────


def _r2(name, **extra):
    return {"audience": "round2", "name": name, "choice": "a", **extra}


def test_each_share_key_labels_the_responses_it_saves(labelled_client):
    group = labelled_client.put("/api/responses/round2/grp00001", json=_r2("Gwen"), headers={"X-Share-Key": SHARE_KEY})
    external = labelled_client.put("/api/responses/round2/ext00001", json=_r2("Olu"), headers={"X-Share-Key": EXTERNAL_KEY})
    assert group.status_code == 200 and external.status_code == 200
    rows = labelled_client.get("/api/responses", headers=admin_headers()).json()
    assert {d["name"]: d["source"] for d in rows} == {"Gwen": "group", "Olu": "external"}


def test_a_respondent_cannot_relabel_their_own_answers(labelled_client):
    # The label comes from the key that saved the answers, never from the body.
    res = labelled_client.put(
        "/api/responses/round2/grp00002", json=_r2("Hal", source="external"), headers={"X-Share-Key": SHARE_KEY}
    )
    assert res.status_code == 200
    saved = labelled_client.get("/api/responses/round2/grp00002", headers={"X-Share-Key": SHARE_KEY}).json()
    assert saved["source"] == "group"


def test_an_unknown_share_key_is_still_refused(labelled_client):
    res = labelled_client.put("/api/responses/round2/bad00001", json=_r2("Ivo"), headers={"X-Share-Key": "not-a-key"})
    assert res.status_code == 403


def test_responses_from_before_labels_read_as_group(labelled_client, tmp_path):
    # Everything saved before this change came through the only key there was.
    old = {**_r2("Jo"), "id": "old00001", "receivedAt": "2026-09-10T00:00:00+00:00"}
    (tmp_path / "round2-old00001.json").write_text(json.dumps(old), encoding="utf-8")
    rows = labelled_client.get("/api/responses", headers=admin_headers()).json()
    assert [d["source"] for d in rows if d["name"] == "Jo"] == ["group"]
    lines = labelled_client.get("/api/export.csv", headers=admin_headers()).text.splitlines()
    row = next(r for r in lines if ",Jo," in r)
    assert lines[0].split(",")[-1] == "source" and row.endswith(",group")


@pytest.mark.parametrize("bad", ["external", "external:", ":abc", "Has Space:abc", "x:dup,y:dup"])
def test_a_malformed_share_keys_setting_stops_the_app(monkeypatch, tmp_path, bad):
    # A skipped entry would leave its link refusing everyone with a 403, which
    # looks like the respondent's fault. Refuse to start instead, and never
    # repeat key material in the message.
    monkeypatch.setenv("SHARE_KEY", SHARE_KEY)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SHARE_KEYS", bad)
    import app as mod

    try:
        with pytest.raises(ValueError) as err:
            importlib.reload(mod)
        assert "abc" not in str(err.value) and "dup" not in str(err.value)
    finally:
        # Leave a working module behind for whichever test imports it next.
        monkeypatch.setenv("SHARE_KEYS", "")
        importlib.reload(mod)
