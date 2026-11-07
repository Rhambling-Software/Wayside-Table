"""A GM's lock that a conversion would not carry over (#958, IS-424).

A conversion moves the page's sheet to another definition. A lock the new
definition has no place for would disappear with it, which would make
converting the way a player sheds a GM's lock. So a player may convert only
when every lock carries over as it is; otherwise the draft says so and the
apply is refused (409), and a GM, who may change anything, converts, with the
original locks recorded in ``source_ref.converted_from``.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from tests.sheets.test_sheet_convert import (
    _accept,
    _row,
    _world,
    llm,  # noqa: F401  (the fixture, used through ``usefixtures``)
)

pytestmark = pytest.mark.usefixtures("llm")


async def test_a_player_cannot_shed_a_gm_lock_by_converting(
    api, world, db, monkeypatch
):
    page, _ = await _world(db, world, api)
    sheet = await _row(db, page)
    # Dexterity's score is a 5e path: the Pathfinder sheet has no such field.
    r = await api(
        "dana",
        "PATCH",
        f"/api/campaigns/{world.campaign.id}/sheets/{sheet.id}",
        json={
            "expected_version": sheet.version,
            "locks": {"abilities.dex.score": True, "level": True},
        },
    )
    assert r.status_code == 200, r.text
    draft, r = await _accept(api, world, page, monkeypatch)
    locks = draft["report"]["locks"]
    assert locks["blocked"] is True and locks["lost"] == ["Dexterity"]
    assert "Ask your GM to convert it" in locks["detail"]
    assert r.status_code == 409 and "Ask your GM to convert it" in r.json()["detail"]
    row = await _row(db, page)
    assert row.system_id == sheet.system_id
    assert set(row.locked_paths) == {"abilities.dex.score", "level"}

    # The GM may: the lock on a path the new sheet has is kept, the other is
    # recorded as the sheet had it, for a GM to look at.
    draft, r = await _accept(api, world, page, monkeypatch, who="dana")
    assert draft["report"]["locks"]["blocked"] is False
    assert draft["report"]["locks"]["lost"] == ["Dexterity"]
    assert r.status_code == 200, r.text
    row = await _row(db, page)
    assert row.locked_paths == ["level"]
    was = row.source_ref["converted_from"]
    assert set(was["locked_paths"]) == {"abilities.dex.score", "level"}
    assert was["locks_not_kept"] == ["Dexterity"]


async def test_a_whole_sheet_lock_is_never_carried_so_a_player_may_not_convert(
    api, world, db, monkeypatch
):
    page, _ = await _world(db, world, api)
    sheet = await _row(db, page)
    sheet.locked_paths = ["*"]
    await db.flush()
    draft, r = await _accept(api, world, page, monkeypatch)
    assert draft["report"]["locks"]["lost"] == ["the whole sheet"]
    assert r.status_code == 409
    _, r = await _accept(api, world, page, monkeypatch, who="dana")
    assert r.status_code == 200


async def test_a_player_may_convert_when_nothing_is_locked(api, world, db, monkeypatch):
    page, _ = await _world(db, world, api)
    draft, r = await _accept(api, world, page, monkeypatch)
    assert draft["report"]["locks"] == {"lost": [], "blocked": False, "detail": None}
    assert r.status_code == 200, r.text


def test_a_lock_the_old_definition_declares_must_be_declared_by_the_new_one():
    from app.services import sheet_convert

    def ctx(fields, locks=()):
        sheet = SimpleNamespace(
            data={}, entries=[], overrides={}, field_visibility={},
            locked_paths=list(locks), source_ref={},
        )  # fmt: skip
        return SimpleNamespace(
            sheet=sheet,
            fields=fields,
            definition={},
            label=lambda p: fields.get(p, {}).get("label", p),
        )

    old = ctx({"hp.max": {"label": "Hit points", "locked": True}, "x": {"label": "X"}})
    kept = ctx({"hp.max": {"label": "HP", "locked": True}})
    dropped = ctx({"hp.max": {"label": "HP"}})
    assert sheet_convert.locks_lost(old, kept) == []
    assert sheet_convert.locks_lost(old, dropped) == ["Hit points"]
