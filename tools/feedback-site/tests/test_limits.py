"""What a stranger with the link, or a mistyped key, can do to the site (#1677)."""

from __future__ import annotations

import csv
import io
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from test_app import ADMIN_KEY, admin_headers, app_module, client, share_headers  # noqa: F401

STATIC = Path(__file__).resolve().parent.parent / "static"
URL = "/api/responses/round2/rid00001"


def _doc(**over) -> dict:
    return {"audience": "round2", "name": "Cato", "choice": "a", **over}


def _save(client, **over):  # noqa: F811
    return client.put(URL, json=_doc(**over), headers=share_headers())


# ── how much can be stored ──────────────────────────────────────────────────


def test_a_document_over_the_limit_is_refused_and_not_stored(client, app_module, tmp_path):  # noqa: F811
    body = json.dumps(_doc(padding="x" * app_module.MAX_BODY_BYTES))
    r = client.put(URL, content=body, headers=share_headers())
    assert r.status_code == 413
    assert "Content-Security-Policy" in r.headers
    assert list(tmp_path.iterdir()) == []


def test_the_limit_counts_what_arrives_not_what_was_announced(client, app_module):  # noqa: F811
    def chunks():
        for _ in range(app_module.MAX_BODY_BYTES // 65536 + 1):
            yield b"x" * 65536

    # A generator is sent in pieces, with no Content-Length to go by.
    assert client.put(URL, content=chunks(), headers=share_headers()).status_code == 413


def test_the_largest_names_document_still_fits(client, app_module):  # noqa: F811
    styles = app_module.NAME_STYLES
    votes = [
        {"name": f"{i:04d}" + "n" * 116, "style": styles[i % len(styles)], "vote": "up"}
        for i in range(app_module.NAMES_MAX_VOTES)
    ]
    doc = {
        "audience": "names", "name": "Cato", "votes": votes,
        "notes": {s: "n" * 2000 for s in styles},
    }
    r = client.put("/api/responses/names/rid00001", json=doc, headers=share_headers())
    assert r.status_code == 200, r.text[:300]


def test_a_round_document_holds_only_so_many_answers(client, app_module):  # noqa: F811
    many = {f"k{i}": "x" for i in range(app_module.MAX_TEXTS + 1)}
    assert _save(client, answers=many).status_code == 422
    assert _save(client, comments=many).status_code == 422
    assert _save(client, updatedAt="x" * 41).status_code == 422
    assert _save(client, answers={"q1": "fine"}).status_code == 200


def test_the_sixty_first_save_in_a_minute_is_refused(client):  # noqa: F811
    assert [_save(client).status_code for _ in range(60)] == [200] * 60
    assert _save(client).status_code == 429


def test_only_a_named_proxy_is_believed_about_the_senders_address():
    dockerfile = (STATIC.parent / "Dockerfile").read_text(encoding="utf-8")
    assert "--forwarded-allow-ips" not in dockerfile


# ── keys ────────────────────────────────────────────────────────────────────


def test_reading_one_answer_needs_the_right_key(client):  # noqa: F811
    assert _save(client).status_code == 200
    assert client.get(URL).status_code == 403
    assert client.get(URL, headers={"X-Share-Key": "wrong"}).status_code == 403
    assert client.get(URL, headers=share_headers()).status_code == 200


def test_a_key_outside_ascii_is_only_a_wrong_key(client):  # noqa: F811
    assert client.get("/api/responses?key=é").status_code == 403
    assert client.get(URL, headers={"X-Share-Key": "é".encode()}).status_code == 403


# ── what the owner opens ────────────────────────────────────────────────────


@pytest.mark.parametrize("start", ["=", "+", "-", "@", "\t", "\r"])
def test_an_answer_is_never_a_formula_in_the_export(client, start):  # noqa: F811
    text = start + 'HYPERLINK("https://example.com")'
    assert _save(client, answers={"change": text, "wiki": "plain = fine"}).status_code == 200
    out = client.get("/api/export.csv", headers=admin_headers())
    row = next(csv.DictReader(io.StringIO(out.text, newline="")))
    assert row["round2_change"] == "'" + text
    assert row["round2_wiki"] == "plain = fine"


def test_a_trades_note_is_never_a_formula_either(client):  # noqa: F811
    doc = {"audience": "companies", "name": "=1+1", "marks": {}, "notes": {"tavern": "@SUM(1)"}}
    r = client.put("/api/responses/companies/rid00001", json=doc, headers=share_headers())
    assert r.status_code == 200, r.text
    out = client.get("/api/export-companies.csv", headers=admin_headers())
    row = next(csv.DictReader(io.StringIO(out.text, newline="")))
    assert (row["rater"], row["note"]) == ("'=1+1", "'@SUM(1)")


def test_the_admin_page_escapes_what_testers_type():
    node = shutil.which("node")
    if node is None:
        if os.environ.get("CI"):
            pytest.fail("node is needed to run the page's esc() and is not on PATH")
        pytest.skip("node is not installed")
    page = (STATIC / "admin.html").read_text(encoding="utf-8")
    found = re.findall(r"^\s*(function esc\(s\)\{.*\})$", page, re.M)
    assert len(found) == 1
    typed = """<img src=x onerror="a('b')"> & more"""
    out = subprocess.run(
        [node, "-e", found[0] + "process.stdout.write(esc(process.argv[1]))", typed],
        capture_output=True, text=True, timeout=30, check=True,
    ).stdout
    assert out == "&lt;img src=x onerror=&quot;a('b')&quot;&gt; &amp; more"
