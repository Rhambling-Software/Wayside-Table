"""What another player's read of a sheet leaves out, and what a player's Put
back leaves alone (#1709).

A sheet has six parts beside its values that can name a hidden field: its
entries, resources, overrides, workings, live rows and versions. Each is
filtered on its own, so each is checked on its own.
"""

import uuid

import pytest
from sqlalchemy import select

from app.models.sheet import CharacterSheetVersion
from tests.sheets.test_sheets_hot_half import _base, _read, _set_hot, _wren


@pytest.fixture
def hidden(api, db, world):
    """Marcus's sheet with spells, armor, hit points and focus shown to him and
    the GMs only."""

    async def make():
        sheet = await _wren(api, db, world)
        r = await api(
            "marcus",
            "PATCH",
            f"{_base(world)}/sheets/{sheet['id']}",
            json={
                "expected_version": sheet["version"],
                "overrides": {"ac": {"value": 27, "reason": "Secret ward"}},
                "visibility": {
                    p: {"kind": "mine"} for p in ("spells", "ac", "hp", "focus")
                },
            },
        )
        assert r.status_code == 200, r.text
        await _set_hot(db, r.json(), {"hp": {"current": 3}})
        return r.json()

    return make


@pytest.mark.parametrize(
    "part, key",
    [("resources", "hp"), ("overrides", "ac"), ("derivations", "ac")],
)
async def test_another_player_is_not_sent_a_hidden_field(api, hidden, part, key):
    sheet = await hidden()
    assert key in (await _read(api, "marcus", sheet))[part]
    assert key not in ((await _read(api, "priya", sheet)).get(part) or {})


async def test_nor_the_rows_of_a_hidden_list(api, world, hidden):
    sheet = await hidden()
    assert "Lightning Bolt" in str(await _read(api, "marcus", sheet))
    theirs = str(await _read(api, "priya", sheet))
    assert "Lightning Bolt" not in theirs and "Secret ward" not in theirs
    url = f"{_base(world)}/sheets/{sheet['id']}/resources"
    assert (await api("marcus", "GET", url)).json()["rows"].get("spells")
    assert not (await api("priya", "GET", url)).json()["rows"].get("spells")


async def test_a_players_put_back_keeps_what_the_gm_locked(api, world, db):
    sheet = await _wren(api, db, world)
    first = await db.scalar(
        select(CharacterSheetVersion.id).where(
            CharacterSheetVersion.sheet_id == uuid.UUID(sheet["id"])
        )
    )
    url = f"{_base(world)}/sheets/{sheet['id']}"
    heal = [e["id"] for e in sheet["entries"] if e["name"] == "Heal"]
    kept = [
        e["name"]
        for e in sheet["entries"]
        if e["field"] == "spells" and e["name"] != "Heal"
    ]
    assert heal and kept
    r = await api(
        "dana",
        "PATCH",
        url,
        json={
            "expected_version": sheet["version"],
            "entries": {"remove": heal},
            "overrides": {"ac": {"value": 27, "reason": "GM's ruling"}},
            "data": {"level": sheet["data"]["level"] + 1},
            "locks": {"spells": True, "ac": True, "level": True},
        },
    )
    assert r.status_code == 200, r.text
    locked = r.json()
    r = await api(
        "marcus",
        "POST",
        f"{url}/versions/{first}/restore",
        json={"expected_version": locked["version"]},
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert set(out["locked_paths"]) == set(locked["locked_paths"])
    assert out["overrides"]["ac"]["value"] == 27
    assert out["data"]["level"] == sheet["data"]["level"] + 1
    assert [e["name"] for e in out["entries"] if e["field"] == "spells"] == kept
