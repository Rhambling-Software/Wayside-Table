"""The names rating page (#1257): its route, its document, and its readout."""

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

SHARE_KEY = "test-share-key"
EXTERNAL_KEY = "test-external-key"
ADMIN_KEY = "test-admin-key"
URL = "/api/responses/names/abc12345"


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
        "audience": "names",
        "name": "Wren",
        "votes": [
            {"style": "hearth", "name": "Aldric Ashford", "vote": "up"},
            {"style": "inn", "name": "The Bald Wyvern", "vote": "down"},
        ],
        "notes": {"elf": "Too many l's"},
    }
    base.update(over)
    return base


def test_the_page_answers_with_and_without_a_slash(client):
    assert client.get("/names").status_code == 200
    assert client.head("/names").status_code == 200
    r = client.get("/names/?k=abc", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "../names?k=abc"


def test_valid_save_reads_back(client, tmp_path):
    res = client.put(URL, json=doc(), headers=share())
    assert res.status_code == 200
    assert (tmp_path / "names-abc12345.json").exists()
    back = client.get(URL, headers=share()).json()
    assert back["name"] == "Wren"
    assert back["votes"] == doc()["votes"]
    assert back["notes"] == {"elf": "Too many l's"}
    assert back["id"] == "abc12345"


def test_a_second_save_replaces_the_first(client):
    client.put(URL, json=doc(), headers=share())
    client.put(URL, json=doc(votes=[], notes={"dwarf": "good"}), headers=share())
    back = client.get(URL, headers=share()).json()
    assert back["votes"] == [] and back["notes"] == {"dwarf": "good"}


def test_no_key_is_refused(client):
    assert client.put(URL, json=doc()).status_code == 403
    assert client.put(URL, json=doc(), headers=share("wrong")).status_code == 403


def test_the_source_is_set_by_the_server(client):
    client.put(URL, json=doc(source="group"), headers=share(EXTERNAL_KEY))
    assert client.get(URL, headers=share()).json()["source"] == "external"
    client.put("/api/responses/names/grp12345", json=doc(source="external"), headers=share())
    assert client.get("/api/responses/names/grp12345", headers=share()).json()["source"] == "group"


@pytest.mark.parametrize(
    "bad",
    [
        {"votes": [{"style": "vampire", "name": "Grish", "vote": "up"}]},
        {"votes": [{"style": "elf", "name": "Lia", "vote": "meh"}]},
        {"votes": [{"style": "elf", "name": "", "vote": "up"}]},
        {"votes": [{"style": "elf", "name": "x" * 121, "vote": "up"}]},
        {"votes": [{"style": "elf", "name": "Lia", "vote": "up"}, {"style": "elf", "name": "Lia", "vote": "down"}]},
        {"votes": [{"style": "elf", "name": f"N{i}", "vote": "up"} for i in range(3001)]},
        {"notes": {"vampire": "hello"}},
        {"notes": {"elf": "x" * 2001}},
        {"name": ""},
        {"name": "x" * 121},
        {"surprise": 1},
        {"audience": "round2"},
    ],
    ids=["style", "vote", "empty-name", "long-name", "duplicate", "too-many", "note-key",
         "long-note", "no-rater", "long-rater", "unknown-field", "audience"],
)
def test_bad_documents_are_rejected(client, bad):
    assert client.put(URL, json=doc(**bad), headers=share()).status_code == 422


def test_the_same_name_in_two_styles_is_fine(client):
    votes = [{"style": "hearth", "name": "Wren", "vote": "up"}, {"style": "town", "name": "Wren", "vote": "up"}]
    assert client.put(URL, json=doc(votes=votes), headers=share()).status_code == 200


def test_a_bad_id_is_refused(client):
    assert client.put("/api/responses/names/BAD!", json=doc(), headers=share()).status_code == 400


def test_the_admin_listing_includes_names_documents(client):
    client.put(URL, json=doc(), headers=share())
    client.put("/api/responses/round2/r2000001", json={"audience": "round2", "name": "Gwen", "choice": "a"}, headers=share())
    rows = client.get("/api/responses", headers=admin()).json()
    names = [d for d in rows if d["audience"] == "names"]
    assert len(names) == 1 and names[0]["votes"] and names[0]["source"] == "group"
    assert len(rows) == 2
    assert client.get("/api/responses").status_code == 403


def test_the_csv_is_left_alone(client):
    header_before = client.get("/api/export.csv", headers=admin()).text.splitlines()[0]
    client.put(URL, json=doc(), headers=share())
    csv_text = client.get("/api/export.csv", headers=admin()).text.splitlines()
    assert csv_text[0] == header_before
    assert len(csv_text) == 1  # names documents are not rows


def test_round_documents_cannot_be_written_as_names_or_the_reverse(client):
    r = client.put("/api/responses/round2/abc12345", json=doc(), headers=share())
    assert r.status_code == 422
    r = client.put(URL, json={"audience": "round2", "name": "Gwen", "choice": "a"}, headers=share())
    assert r.status_code == 422


def test_the_saved_file_is_plain_json(client, tmp_path):
    client.put(URL, json=doc(), headers=share())
    saved = json.loads((tmp_path / "names-abc12345.json").read_text(encoding="utf-8"))
    assert saved["audience"] == "names"



def test_the_styles_added_for_more_scoring_are_accepted(client):
    """Marks and notes on every style the page offers save (#1257, 2 Nov)."""
    added = ["sun", "north", "halfling", "gnome", "orc", "goblin", "geo", "realm", "org", "ship"]
    votes = [{"style": s, "name": f"Name {i}", "vote": "up"} for i, s in enumerate(added)]
    res = client.put(URL, json=doc(votes=votes, notes={"orc": "Harsh in a good way"}), headers=share())
    assert res.status_code == 200, res.text
    back = client.get(URL, headers=share()).json()
    assert {v["style"] for v in back["votes"]} == set(added)


def test_old_marks_save_alongside_the_split_styles(client):
    """A rater who marked Organisations before the 3 Nov split, and Companies
    after, saves both: the retired style stays valid (#1257)."""
    votes = [
        {"style": "org", "name": "The Ninefold Company", "vote": "up"},
        {"style": "company", "name": "Hask & Daughters", "vote": "up"},
        {"style": "inn", "name": "The Bald Wyvern", "vote": "down"},
        {"style": "lodging", "name": "The Wayfarer's Rest", "vote": "up"},
    ]
    notes = {"org": "Too many orders", "company": "Spot on"}
    res = client.put(URL, json=doc(votes=votes, notes=notes), headers=share())
    assert res.status_code == 200, res.text
    back = client.get(URL, headers=share()).json()
    assert {v["style"] for v in back["votes"]} == {"org", "company", "inn", "lodging"}
    assert back["notes"] == notes


def _js_ids(var: str) -> list[str]:
    import re

    src = (Path(__file__).resolve().parent.parent / "static" / "name-styles.js").read_text(encoding="utf-8")
    block = src.split(f"window.{var} = [", 1)[1].split("];", 1)[0]
    return re.findall(r'id: "([a-z]+)"', block)


def test_the_page_list_and_the_server_list_agree(client):
    import app as mod

    offered, retired = _js_ids("QB_NAME_STYLES"), _js_ids("QB_NAME_RETIRED")
    assert len(offered) == len(set(offered))
    assert set(retired) == set(mod.RETIRED_NAME_STYLES)
    assert set(offered) | set(retired) | set(mod.PEOPLE_ROUND_STYLES) == set(
        mod.NAME_STYLES
    )
    assert not set(offered) & set(retired)


def test_every_offered_style_has_a_generator():
    import re

    html = (Path(__file__).resolve().parent.parent / "static" / "name-engine.js").read_text(encoding="utf-8")
    made = set(re.findall(r'^      id: "([a-z]+)", kind:', html, flags=re.M))
    assert made == set(_js_ids("QB_NAME_STYLES"))


def test_the_style_list_is_served(client):
    r = client.get("/name-styles.js")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/javascript")
    assert "QB_NAME_STYLES" in r.text


# ── The people names round (#1376) ──────────────────────────────────────────


def _people_round() -> tuple[list[dict], list[dict]]:
    src = (Path(__file__).resolve().parent.parent / "static" / "names-people.js").read_text(encoding="utf-8")
    names = json.loads(src.split("window.QB_PEOPLE_NAMES = ", 1)[1].split(";\n", 1)[0])
    ids = json.loads(src.split("window.QB_PEOPLE_ROUND = ", 1)[1].split(";\n", 1)[0])
    return names, ids


def test_the_people_round_page_and_its_names_are_served(client):
    r = client.get("/names-people")
    assert r.status_code == 200
    assert "Rate people's names" in r.text
    assert 'src="names-people.js"' in r.text
    js = client.get("/names-people.js")
    assert js.status_code == 200
    assert js.headers["content-type"].startswith("application/javascript")


def test_every_id_the_people_round_offers_is_accepted():
    import app as mod

    names, ids = _people_round()
    assert len(names) == 17
    assert {s["id"] for s in names} == set(mod.PEOPLE_STYLES)
    assert {i["id"] for i in ids} <= set(mod.PEOPLE_ROUND_STYLES)
    for s in names:
        assert s["names"], s["id"]
        for reading, lst in s["names"].items():
            assert reading in ("feminine", "masculine", "either")
            assert len(lst) == len(set(lst)) >= 48, (s["id"], reading)


def test_people_round_marks_save_beside_the_names_pages(client):
    body = doc(
        votes=[
            {"style": "hearth", "name": "Aldric Ashford", "vote": "up"},
            {"style": "hearth-feminine", "name": "Wilfled Cooper", "vote": "up"},
            {"style": "north-either", "name": "Ingar Kolsbur", "vote": "down"},
        ],
        notes={"elf": "Too many l's", "north-people": "-sbur is hard to say"},
    )
    assert client.put(URL, json=body, headers=share()).status_code == 200
    back = client.get(URL, headers=share()).json()
    assert {v["style"] for v in back["votes"]} == {"hearth", "hearth-feminine", "north-either"}
    assert back["notes"]["north-people"] == "-sbur is hard to say"


def test_a_people_round_id_for_no_style_is_refused(client):
    body = doc(votes=[{"style": "village-feminine", "name": "Ashby", "vote": "up"}])
    assert client.put(URL, json=body, headers=share()).status_code == 422
