"""The companies rating page (#1328): its route, its document, its readout, and
the recipes it rolls from.

The recipes and the engine are JavaScript (they run in the page), so the engine
test runs them in node, as tests/fill_engine_check.js: every trade at every size
it comes in is rolled 2,000 times, and each company is checked against the rules
of the data. See that file for the list.
"""

from __future__ import annotations

import csv
import importlib
import io
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

SHARE_KEY = "test-share-key"
EXTERNAL_KEY = "test-external-key"
ADMIN_KEY = "test-admin-key"
URL = "/api/responses/companies/abc12345"
SUGGESTED_FACTS = HERE.parent.parent.parent / "webapp" / "backend" / "app" / "services" / "suggested_facts.json"
ROLLS = 2000


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SHARE_KEY", SHARE_KEY)
    monkeypatch.setenv("SHARE_KEYS", f"external:{EXTERNAL_KEY}")
    monkeypatch.setenv("ADMIN_KEY", ADMIN_KEY)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    import app as mod

    importlib.reload(mod)
    with TestClient(mod.app) as c:
        yield c


def share(key=SHARE_KEY):
    return {"X-Share-Key": key}


def admin():
    return {"X-Admin-Key": ADMIN_KEY}


def doc(**over):
    base = {
        "audience": "companies",
        "name": "Wren",
        "marks": {"smithy": "up", "bank": "down"},
        "notes": {"bank": "Too many clerks"},
    }
    base.update(over)
    return base


# ── The page and its scripts ────────────────────────────────────────────────


def test_the_page_answers_with_and_without_a_slash(client):
    assert client.get("/companies").status_code == 200
    assert client.head("/companies").status_code == 200
    r = client.get("/companies/?k=abc", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "../companies?k=abc"


@pytest.mark.parametrize("path, marker", [
    ("/fill-data.js", "QB_FILL"),
    ("/fill-engine.js", "QB_FILL_ENGINE"),
    ("/name-engine.js", "QB_NAME_ENGINE"),
    ("/name-styles.js", "QB_NAME_STYLES"),
])
def test_the_scripts_the_page_loads_are_served(client, path, marker):
    r = client.get(path)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/javascript")
    assert marker in r.text


def test_the_page_loads_its_scripts_relatively_and_in_order():
    html = (HERE.parent / "static" / "companies.html").read_text(encoding="utf-8")
    order = ["name-styles.js", "name-engine.js", "fill-data.js", "fill-engine.js"]
    spots = [html.index(f'<script src="{name}">') for name in order]
    assert spots == sorted(spots)


# ── Saving ──────────────────────────────────────────────────────────────────


def test_valid_save_reads_back(client, tmp_path):
    res = client.put(URL, json=doc(), headers=share())
    assert res.status_code == 200
    assert (tmp_path / "companies-abc12345.json").exists()
    back = client.get(URL, headers=share()).json()
    assert back["name"] == "Wren"
    assert back["marks"] == {"smithy": "up", "bank": "down"}
    assert back["notes"] == {"bank": "Too many clerks"}
    assert back["id"] == "abc12345"
    assert back["audience"] == "companies"


def test_a_second_save_replaces_the_first(client):
    client.put(URL, json=doc(), headers=share())
    client.put(URL, json=doc(marks={}, notes={"mill": "good"}), headers=share())
    back = client.get(URL, headers=share()).json()
    assert back["marks"] == {} and back["notes"] == {"mill": "good"}


def test_no_key_is_refused(client):
    assert client.put(URL, json=doc()).status_code == 403
    assert client.put(URL, json=doc(), headers=share("wrong")).status_code == 403


def test_the_source_is_set_by_the_server(client):
    client.put(URL, json=doc(source="group"), headers=share(EXTERNAL_KEY))
    assert client.get(URL, headers=share()).json()["source"] == "external"
    client.put("/api/responses/companies/grp12345", json=doc(source="external"), headers=share())
    assert client.get("/api/responses/companies/grp12345", headers=share()).json()["source"] == "group"


@pytest.mark.parametrize(
    "bad",
    [
        {"marks": {"vampire": "up"}},
        {"marks": {"smithy": "meh"}},
        {"marks": {"smithy": 5}},
        {"notes": {"vampire": "hello"}},
        {"notes": {"smithy": "x" * 2001}},
        {"name": ""},
        {"name": "x" * 121},
        {"surprise": 1},
        {"audience": "names"},
        {"votes": []},
    ],
    ids=["trade", "mark", "mark-number", "note-trade", "long-note", "no-rater", "long-rater",
         "unknown-field", "audience", "names-shape"],
)
def test_bad_documents_are_rejected(client, bad):
    assert client.put(URL, json=doc(**bad), headers=share()).status_code == 422


def test_every_trade_can_be_marked_and_noted(client):
    import app as mod

    marks = {t: "up" if i % 2 else "down" for i, t in enumerate(mod.COMPANY_TRADES)}
    notes = {t: f"note on {t}" for t in mod.COMPANY_TRADES}
    assert client.put(URL, json=doc(marks=marks, notes=notes), headers=share()).status_code == 200
    back = client.get(URL, headers=share()).json()
    assert back["marks"] == marks and back["notes"] == notes


def test_a_bad_id_is_refused(client):
    assert client.put("/api/responses/companies/BAD!", json=doc(), headers=share()).status_code == 400


def test_the_page_documents_cannot_be_written_as_each_other(client):
    names_doc = {"audience": "names", "name": "Wren", "votes": [{"style": "hearth", "name": "Aldric Ashford", "vote": "up"}]}
    assert client.put("/api/responses/names/abc12345", json=doc(), headers=share()).status_code == 422
    assert client.put(URL, json=names_doc, headers=share()).status_code == 422
    assert client.put("/api/responses/round2/abc12345", json=doc(), headers=share()).status_code == 422


def test_the_saved_file_is_plain_json(client, tmp_path):
    client.put(URL, json=doc(), headers=share())
    saved = json.loads((tmp_path / "companies-abc12345.json").read_text(encoding="utf-8"))
    assert saved["audience"] == "companies" and saved["marks"]["smithy"] == "up"


# ── The readout ─────────────────────────────────────────────────────────────


def test_the_admin_listing_includes_companies_documents(client):
    client.put(URL, json=doc(), headers=share())
    client.put("/api/responses/round2/r2000001", json={"audience": "round2", "name": "Gwen", "choice": "a"}, headers=share())
    rows = client.get("/api/responses", headers=admin()).json()
    companies = [d for d in rows if d["audience"] == "companies"]
    assert len(companies) == 1 and companies[0]["marks"] and companies[0]["source"] == "group"
    assert len(rows) == 2
    assert client.get("/api/responses").status_code == 403


def test_the_round_csv_is_left_alone(client):
    header_before = client.get("/api/export.csv", headers=admin()).text.splitlines()[0]
    client.put(URL, json=doc(), headers=share())
    lines = client.get("/api/export.csv", headers=admin()).text.splitlines()
    assert lines[0] == header_before
    assert len(lines) == 1  # companies documents are not rows of it


def test_the_companies_csv_has_one_row_per_trade_marked_or_noted(client):
    client.put(URL, json=doc(marks={"smithy": "up", "bank": "down"}, notes={"bank": "Too many clerks", "mill": "Needs water"}), headers=share())
    client.put("/api/responses/companies/ext12345", json=doc(name="Ola", marks={"smithy": "down"}, notes={}), headers=share(EXTERNAL_KEY))
    # Another page's document is not a row.
    client.put("/api/responses/names/abc12345", json={"audience": "names", "name": "Wren", "votes": [], "notes": {"elf": "x"}}, headers=share())
    text = client.get("/api/export-companies.csv", headers=admin()).text
    rows = list(csv.reader(io.StringIO(text)))
    assert rows[0] == ["rater", "source", "trade", "mark", "note", "received_at"]
    body = {(r[0], r[2]): r for r in rows[1:]}
    assert set(body) == {("Wren", "smithy"), ("Wren", "bank"), ("Wren", "mill"), ("Ola", "smithy")}
    assert body[("Wren", "bank")][3:5] == ["down", "Too many clerks"]
    assert body[("Wren", "mill")][3:5] == ["", "Needs water"]
    assert body[("Ola", "smithy")][1] == "external"
    assert client.get("/api/export-companies.csv").status_code == 403
    assert client.get(f"/api/export-companies.csv?key={ADMIN_KEY}").status_code == 200


# ── The recipes ─────────────────────────────────────────────────────────────


def _node() -> str | None:
    return shutil.which("node")


@pytest.fixture(scope="module")
def engine_report() -> dict:
    node = _node()
    if node is None:
        # CI has node (its checkout action needs it); a developer's machine may not.
        if os.environ.get("CI"):
            pytest.fail("node is needed to roll the recipes and is not on PATH")
        pytest.skip("node is not installed; the recipes were not rolled")
    out = subprocess.run(
        [node, str(HERE / "fill_engine_check.js"), str(ROLLS), str(SUGGESTED_FACTS)],
        capture_output=True, text=True, timeout=600, cwd=HERE.parent,
    )
    assert out.returncode == 0, out.stderr[-2000:]
    return json.loads(out.stdout)


def test_every_trade_and_size_rolls_cleanly(engine_report):
    """Required jobs, headcount, traits, names, kin, place: see fill_engine_check.js."""
    assert engine_report["failures"] == [], f"{engine_report['failureCount']} problems"
    # 23 trades in 65 trade-and-size pairs, each rolled ROLLS times, plus the mixed passes.
    assert engine_report["rolls"] >= 65 * ROLLS


def test_the_trades_the_server_accepts_are_the_trades_the_recipes_have(engine_report):
    import app as mod

    assert list(mod.COMPANY_TRADES) == engine_report["tradeIds"]
    assert len(set(mod.COMPANY_TRADES)) == 23


def test_the_fact_tables_cover_suggested_facts(engine_report):
    # The check itself ran inside the rolls (checkFacts); this makes sure it ran at all.
    assert engine_report["factTables"] >= 30
    assert SUGGESTED_FACTS.is_file()


def test_family_names_are_neutral_and_need_a_relative(engine_report):
    """No "& Sons" or "& Daughters" (D346: the names cannot yet agree with the
    kin they promise, #1376); a "& Kin" or "& Family" company has a blood
    relative in it. Asserted per roll in fill_engine_check.js; here, that the
    rule was exercised."""
    data = (HERE.parent / "static" / "fill-data.js").read_text(encoding="utf-8")
    assert "& Sons" not in data and "& Daughter" not in data
    assert engine_report["stats"]["familyNames"] > 0


def test_in_laws_keep_their_own_surname(engine_report):
    """An in-law married in: kin, but not the owner's surname (#1328)."""
    data = (HERE.parent / "static" / "fill-data.js").read_text(encoding="utf-8")
    assert "inLaw: true" in data
    assert engine_report["stats"]["inLaws"] > 0


def test_what_it_does_lines_never_repeat(engine_report):
    """The two lines are never the same nor nearly so: checked for every roll and
    every pair in each trade's list by fill_engine_check.js."""
    assert not [f for f in engine_report["failures"] if "nearly the same" in f]
