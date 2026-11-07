"""Update to version n (#958, D83; contract §5.8).

Every built-in definition is still version 1, so these tests carry their own:
a test system whose version 2 has one op of each kind (rename, move, default,
drop, compute) and whose version 3 renames again, to chain. None of it ships.

The campaign is the discussions tests' Amberwake: Dana is a GM, Priya plays
Ossian Vale, Marcus is another player.
"""

from __future__ import annotations

import copy
import uuid

import pytest
from sqlalchemy import select

from app.models.game_system import GameSystem
from app.models.sheet import CharacterSheet, CharacterSheetVersion, SheetDefinition
from app.services import sheet_upgrade
from app.sheets import migrate
from app.sheets.definition_model import Migration, digest
from app.sheets.validator import validate
from tests.sheets.test_sheets_server import (
    TEST_CHARACTER,
    _base,
    _make,
    _ossian,
    _patch,
    _read,
)

# ── The test system's three versions ─────────────────────────────────────────

V1 = copy.deepcopy(TEST_CHARACTER)
V1["fields"].update(
    {
        "old_notes": {"type": "text", "label": "Old notes"},
        "legacy_bonus": {"type": "int", "label": "Legacy bonus"},
    }
)

V2 = copy.deepcopy(TEST_CHARACTER)
V2["sheet"]["version"] = 2
del V2["fields"]["concept"]
V2["fields"].update(
    {
        "background": {"type": "text", "label": "Background"},
        "journal": {"type": "text", "label": "Journal"},
        "speed": {"type": "int", "label": "Speed", "min": 0},
        "perception": {"type": "int", "label": "Perception"},
        "stash": {"type": "entries", "label": "Stash", "kinds": ["item", "weapon"]},
    }
)
V2["views"]["block"][2]["field"] = "background"
V2["migrations"] = [
    {
        "from": 1,
        "to": 2,
        "note": "Concept is now Background.",
        "ops": [
            {"op": "rename", "from_path": "concept", "to_path": "background"},
            {"op": "move", "from_path": "old_notes", "to_path": "journal"},
            {
                "op": "move",
                "from_path": "inventory",
                "to_path": "stash",
                "kinds": ["weapon"],
            },
            {"op": "default", "path": "speed", "value": 25},
            {"op": "drop", "path": "legacy_bonus"},
            {"op": "compute", "path": "perception", "expr": "@dex * 2 + @level"},
        ],
    }
]

V3 = copy.deepcopy(V2)
V3["sheet"]["version"] = 3
del V3["fields"]["speed"]
V3["fields"]["land_speed"] = {"type": "int", "label": "Land speed", "min": 0}
V3["migrations"] = [
    {
        "from": 2,
        "to": 3,
        "ops": [{"op": "rename", "from_path": "speed", "to_path": "land_speed"}],
    }
]


def _row(version: int, document: dict, system: GameSystem, status="active"):
    return SheetDefinition(
        system_id=system.id,
        entity_kind="character",
        version=version,
        status=status,
        source="pack",
        key=document["sheet"]["id"],
        name=document["sheet"]["name"],
        licence=document["sheet"]["licence"],
        definition=document,
        digest=digest(document),
    )


async def _system(db, world) -> GameSystem:
    """The test system with version 1 only, as the campaign plays it."""
    system = GameSystem(
        key=f"testsys-{uuid.uuid4().hex[:6]}",
        name="Test system",
        short_name="Test",
        is_builtin=False,
        is_active=True,
    )
    db.add(system)
    await db.flush()
    db.add(_row(1, V1, system))
    world.campaign.game_system_id = system.id
    await db.flush()
    return system


async def _publish(db, system, *versions) -> None:
    """A pack update: the newer versions arrive; version 1 stays, as it was."""
    for number, document in versions:
        db.add(_row(number, document, system))
    await db.flush()


async def _ossian_v1(api, world, db):
    """Ossian's sheet, made on version 1 and filled in."""
    system = await _system(db, world)
    page = await _ossian(db, world)
    sheet = await _make(api, "priya", page)
    assert sheet["definition"]["version"] == 1
    r = await _patch(
        api,
        "priya",
        sheet,
        data={
            "concept": "A thief who owes the Survey Office",
            "old_notes": "Check the ledger",
            "legacy_bonus": 3,
            "dex": 3,
            "level": 4,
        },
        visibility={"concept": {"kind": "mine"}},
    )
    assert r.status_code == 200, r.text
    row = await db.get(CharacterSheet, uuid.UUID(sheet["id"]))
    rope = {
        "id": str(uuid.uuid4()),
        "field": "inventory",
        "ref": {"kind": "item", "name": "Rope"},
    }
    sword = {
        "id": str(uuid.uuid4()),
        "field": "inventory",
        "ref": {"kind": "weapon", "name": "Short sword"},
    }
    row.entries = [rope, sword]
    await db.flush()
    return system, page, r.json(), row


def _url(world, sheet, *, to, **q) -> str:
    extra = "".join(f"&{k}={v}" for k, v in q.items())
    return f"{_base(world)}/sheets/{sheet['id']}/upgrade?to={to}{extra}"


# ── Definitions ──────────────────────────────────────────────────────────────


def test_the_test_versions_are_valid_and_their_migrations_hold():
    assert validate(V1).ok
    assert validate(V2, previous={1: V1}).ok, validate(V2, previous={1: V1}).to_dict()
    assert validate(V3, previous={1: V1, 2: V2}).ok


def _report(document, **kw):
    return validate(document, previous={1: V1}, **kw)


def _with(ops=None, **mig):
    doc = copy.deepcopy(V2)
    doc["migrations"][0].update(mig)
    if ops is not None:
        doc["migrations"][0]["ops"] = ops
    return doc


@pytest.mark.parametrize(
    "ops, fragment",
    [
        (
            [{"op": "rename", "from_path": "concept", "to_path": "nowhere"}],
            "'nowhere' is not a field",
        ),
        (
            [{"op": "rename", "from_path": "ghost", "to_path": "background"}],
            "'ghost' is not a field of version 1",
        ),
        ([{"op": "drop", "path": "background"}], "is not a field of version 1"),
        (
            [{"op": "default", "path": "nowhere", "value": 1}],
            "'nowhere' is not a field",
        ),
        ([{"op": "compute", "path": "perception", "expr": "@dex +"}], ""),
        ([{"op": "compute", "path": "perception", "expr": "roll(1d6)"}], ""),
        ([{"op": "compute", "path": "ac", "expr": "1"}], "worked out by the sheet"),
        (
            [{"op": "compute", "path": "perception", "expr": "lookup('nope', @dex)"}],
            "no table",
        ),
        ([{"op": "rename", "from_path": "concept", "to_path": "concept"}], ""),
        ([{"op": "shuffle", "path": "concept"}], ""),
    ],
)
def test_a_migration_with_a_bad_op_stops_the_definition(ops, fragment):
    report = _report(_with(ops))
    assert not report.ok
    assert fragment in " ".join(e.message for e in report.errors)


def test_a_migration_must_arrive_at_its_own_version_from_a_stored_one():
    report = _report(_with(to=3))
    assert any("arrives at version 3" in e.message for e in report.errors)
    report = _report(V3)
    assert any("no stored version 2" in e.message for e in report.errors)
    report = _report(_with(**{"from": 2, "to": 2}))
    assert not report.ok  # a migration goes up
    report = validate(V2)  # versions of the system not known: source not checked
    assert report.ok
    twice = copy.deepcopy(V2)
    twice["migrations"].append(copy.deepcopy(twice["migrations"][0]))
    assert any("two migrations" in e.message for e in _report(twice).errors)


# ── The engine ───────────────────────────────────────────────────────────────


def _mig(frm, to, *ops):
    return Migration.model_validate({"from": frm, "to": to, "ops": list(ops)})


def test_a_chain_is_the_fewest_steps_in_order():
    a, b, c = _mig(1, 2), _mig(2, 3), _mig(1, 3)
    assert migrate.plan_path({2: [a], 3: [b]}, 1, 3) == [a, b]
    assert migrate.plan_path({2: [a], 3: [b, c]}, 1, 3) == [c]
    assert migrate.plan_path({2: [a]}, 1, 3) is None
    assert migrate.plan_path({3: [b]}, 1, 3) is None
    assert migrate.plan_path({2: [a]}, 2, 2) is None


def _state(**kw):
    base = {"data": {}, "entries": [], "overrides": {}, "visibility": {}, "locked": []}
    return migrate.State(**{**base, **kw})


def test_a_rename_takes_the_override_audience_and_lock_with_it():
    state = _state(
        data={"a": 1},
        overrides={"a": {"value": 5}},
        visibility={"a": {"kind": "mine"}},
        locked=["a", "z"],
        entries=[{"id": "1", "field": "a"}],
    )
    out, changes = migrate.run(
        [_mig(1, 2, {"op": "rename", "from_path": "a", "to_path": "b"})], state, {}
    )
    assert out.data == {"b": 1}
    assert out.overrides == {"b": {"value": 5}}
    assert out.visibility == {"b": {"kind": "mine"}}
    assert out.locked == ["b", "z"]
    assert out.entries == [{"id": "1", "field": "b"}]
    assert [c.op for c in changes] == ["rename", "rename"]
    assert state.data == {"a": 1}  # the input is not touched


def test_a_move_never_overwrites_what_is_already_there():
    state = _state(data={"a": 1, "b": 2})
    out, changes = migrate.run(
        [_mig(1, 2, {"op": "move", "from_path": "a", "to_path": "b"})], state, {}
    )
    assert out.data == {"b": 2}
    assert [(c.path, c.before, c.dropped) for c in changes] == [("a", 1, True)]


def test_an_op_with_nothing_to_do_is_not_listed():
    out, changes = migrate.run(
        [
            _mig(
                1,
                2,
                {"op": "rename", "from_path": "a", "to_path": "b"},
                {"op": "drop", "path": "c"},
                {"op": "default", "path": "d", "value": 1},
                {"op": "default", "path": "e", "value": 1},
            )
        ],
        _state(data={"e": 9}),
        {},
    )
    assert [c.path for c in changes] == ["d"]
    assert out.data == {"d": 1, "e": 9}


# ── Reading a sheet on an older version ──────────────────────────────────────


async def test_a_sheet_on_version_1_still_reads_after_version_2_is_active(
    api, world, db
):
    system, page, sheet, _row_ = await _ossian_v1(api, world, db)
    await _publish(db, system, (2, V2))
    for who in ("priya", "dana", "marcus"):
        r = await _read(api, who, page)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["definition"]["version"] == 1
        assert body["definition"]["latest_version"] == 2
        assert body["values"]["ac"] == 13  # 10 + @dex, version 1's own
    body = (await _read(api, "priya", page)).json()
    assert body["data"]["concept"] == "A thief who owes the Survey Office"
    # It still saves under its own version.
    r = await _patch(api, "priya", body, data={"concept": "A thief"})
    assert r.status_code == 200
    assert r.json()["definition"]["version"] == 1


# ── Preview ──────────────────────────────────────────────────────────────────


async def test_the_preview_says_what_changes_and_saves_nothing(api, world, db):
    system, page, sheet, row = await _ossian_v1(api, world, db)
    await _publish(db, system, (2, V2))
    before_versions = (
        await db.scalars(
            select(CharacterSheetVersion).where(
                CharacterSheetVersion.sheet_id == row.id
            )
        )
    ).all()
    r = await api("dana", "GET", _url(world, sheet, to=2))
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["from_version"], body["to_version"]) == (1, 2)
    assert body["sheet_version"] == sheet["version"]
    assert body["steps"] == [
        {"from_version": 1, "to_version": 2, "note": "Concept is now Background."}
    ]
    by_op = {}
    for c in body["changes"]:
        by_op.setdefault(c["op"], []).append(c)
    assert by_op["rename"][0]["path"] == "background"
    assert by_op["rename"][0]["from_path"] == "concept"
    assert by_op["rename"][0]["label"] == "Background"
    assert by_op["rename"][0]["after"] == "A thief who owes the Survey Office"
    assert {c["path"] for c in by_op["move"]} == {"journal", "stash"}
    assert sum(c["rows"] for c in by_op["move"]) == 1
    assert by_op["default"][0]["after"] == 25
    assert by_op["drop"][0]["before"] == 3 and by_op["drop"][0]["dropped"] is True
    assert by_op["drop"][0]["label"] == "Legacy bonus"
    assert by_op["compute"][0]["after"] == 3 * 2 + 4
    assert body["dropped"] == by_op["drop"]
    assert body["summary"]

    # Nothing was saved.
    await db.refresh(row)
    assert row.version == sheet["version"]
    assert row.definition_version == 1
    assert row.data["concept"] == "A thief who owes the Survey Office"
    after_versions = (
        await db.scalars(
            select(CharacterSheetVersion).where(
                CharacterSheetVersion.sheet_id == row.id
            )
        )
    ).all()
    assert len(after_versions) == len(before_versions)


async def test_only_the_gm_may_preview_or_apply(api, world, db):
    system, page, sheet, row = await _ossian_v1(api, world, db)
    await _publish(db, system, (2, V2))
    for who in ("priya", "marcus"):
        r = await api(who, "GET", _url(world, sheet, to=2))
        assert r.status_code == 403
        assert r.json() == {"detail": "Only a GM can update a sheet to a new version."}
        r = await api(
            who, "POST", _url(world, sheet, to=2, expected_version=sheet["version"])
        )
        assert r.status_code == 403
    await db.refresh(row)
    assert row.definition_version == 1 and row.version == sheet["version"]
    me = (await _read(api, "priya", page)).json()
    assert me["access"]["can_upgrade"] is False
    gm = (await _read(api, "dana", page)).json()
    assert gm["access"]["can_upgrade"] is True


async def test_no_such_version_and_no_way_to_get_there(api, world, db):
    system, _page, sheet, _row_ = await _ossian_v1(api, world, db)
    await _publish(db, system, (2, V2))
    r = await api("dana", "GET", _url(world, sheet, to=9))
    assert r.status_code == 404
    assert "no version 9" in r.json()["detail"]
    r = await api("dana", "GET", _url(world, sheet, to=1))
    assert r.status_code == 422  # to>=2 is the route's own floor
    # A version 3 that says nothing about how to reach it: version 2's
    # migration alone is not a way to get to 3.
    bare = copy.deepcopy(V3)
    bare["migrations"] = []
    await _publish(db, system, (3, bare))
    r = await api("dana", "GET", _url(world, sheet, to=3))
    assert r.status_code == 422


async def test_a_version_with_no_migration_is_not_offered(api, world, db):
    system, _page, sheet, _row_ = await _ossian_v1(api, world, db)
    bare = copy.deepcopy(V2)
    bare["migrations"] = []
    await _publish(db, system, (2, bare))
    r = await api("dana", "GET", _url(world, sheet, to=2))
    assert r.status_code == 422
    assert "doesn't say how to update a sheet from version 1" in r.json()["detail"]
    r = await api(
        "dana", "POST", _url(world, sheet, to=2, expected_version=sheet["version"])
    )
    assert r.status_code == 422


async def test_a_deprecated_version_is_not_one_to_move_to(api, world, db):
    system, _page, sheet, _row_ = await _ossian_v1(api, world, db)
    db.add(_row(2, V2, system, status="deprecated"))
    await db.flush()
    r = await api("dana", "GET", _url(world, sheet, to=2))
    assert r.status_code == 404


# ── Apply ────────────────────────────────────────────────────────────────────


async def test_apply_updates_the_sheet_and_writes_a_version(api, world, db):
    system, page, sheet, row = await _ossian_v1(api, world, db)
    await _publish(db, system, (2, V2))
    r = await api(
        "dana", "POST", _url(world, sheet, to=2, expected_version=sheet["version"])
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["definition"]["version"] == 2
    assert out["definition"]["latest_version"] == 2
    assert out["version"] == sheet["version"] + 1
    assert out["data"]["background"] == "A thief who owes the Survey Office"
    assert "concept" not in out["data"]
    assert out["data"]["journal"] == "Check the ledger"
    assert "old_notes" not in out["data"]
    assert out["data"]["speed"] == 25
    assert "legacy_bonus" not in out["data"]
    assert out["data"]["perception"] == 10
    # Audience went with the rename; the sword moved, the rope stayed.
    assert out["visibility"]["background"]["kind"] == "mine"
    assert "concept" not in out["visibility"]
    fields = {(r["field"], r["ref"]["name"]) for r in out["entries"]}
    assert fields == {("inventory", "Rope"), ("stash", "Short sword")}

    await db.refresh(row)
    assert row.definition_version == 2
    assert row.definition_id != uuid.UUID(sheet["definition"]["id"])
    versions = (
        await db.scalars(
            select(CharacterSheetVersion)
            .where(CharacterSheetVersion.sheet_id == row.id)
            .order_by(CharacterSheetVersion.number)
        )
    ).all()
    assert [v.kind for v in versions[-2:]] == ["migration", "migration"]
    before, after = versions[-2:]
    assert before.summary == "Version 1, before updating to version 2"
    assert after.summary.startswith("Updated to version 2: ")
    assert after.definition_version == 2 and before.definition_version == 1
    # The dropped value is recoverable from the history.
    assert before.data["legacy_bonus"] == 3
    assert "legacy_bonus" not in after.data
    assert row.source_ref["migrations"][0]["dropped"] == [
        {"path": "legacy_bonus", "rows": 0}
    ]
    # The page's projection and the read agree.
    again = (await _read(api, "priya", page)).json()
    assert again["definition"]["version"] == 2
    assert again["values"]["ac"] == 13
    # Done, so there is nothing more to offer.
    r = await api(
        "dana", "POST", _url(world, sheet, to=2, expected_version=out["version"])
    )
    assert r.status_code == 422


async def test_chained_migrations_run_in_order(api, world, db):
    system, _page, sheet, row = await _ossian_v1(api, world, db)
    await _publish(db, system, (2, V2), (3, V3))
    r = await api("dana", "GET", _url(world, sheet, to=3))
    assert r.status_code == 200, r.text
    assert [(s["from_version"], s["to_version"]) for s in r.json()["steps"]] == [
        (1, 2),
        (2, 3),
    ]
    r = await api(
        "dana", "POST", _url(world, sheet, to=3, expected_version=sheet["version"])
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["definition"]["version"] == 3
    # version 2's default, then version 3's rename of what it made.
    assert out["data"]["land_speed"] == 25 and "speed" not in out["data"]
    assert out["data"]["background"] == "A thief who owes the Survey Office"


async def test_a_stale_version_is_a_409_with_the_current_sheet(api, world, db):
    system, _page, sheet, row = await _ossian_v1(api, world, db)
    await _publish(db, system, (2, V2))
    r = await api(
        "dana", "POST", _url(world, sheet, to=2, expected_version=sheet["version"] - 1)
    )
    assert r.status_code == 409
    body = r.json()
    assert body["current"]["version"] == sheet["version"]
    assert body["current"]["definition"]["version"] == 1
    assert body["detail"]
    await db.refresh(row)
    assert row.definition_version == 1


async def test_an_update_can_be_put_back_with_the_definition_it_had(api, world, db):
    system, page, sheet, row = await _ossian_v1(api, world, db)
    await _publish(db, system, (2, V2))
    out = (
        await api(
            "dana", "POST", _url(world, sheet, to=2, expected_version=sheet["version"])
        )
    ).json()
    versions = (
        await api("dana", "GET", f"{_base(world)}/sheets/{sheet['id']}/versions")
    ).json()
    before = next(v for v in versions if v["summary"].startswith("Version 1, before"))
    # A player cannot put the rules back; the GM can.
    r = await api(
        "priya",
        "POST",
        f"{_base(world)}/sheets/{sheet['id']}/versions/{before['id']}/restore",
        json={"expected_version": out["version"]},
    )
    assert r.status_code == 403
    r = await api(
        "dana",
        "POST",
        f"{_base(world)}/sheets/{sheet['id']}/versions/{before['id']}/restore",
        json={"expected_version": out["version"]},
    )
    assert r.status_code == 200, r.text
    back = r.json()
    assert back["definition"]["version"] == 1
    assert back["data"]["concept"] == "A thief who owes the Survey Office"
    assert back["data"]["legacy_bonus"] == 3
    assert "background" not in back["data"]
    await db.refresh(row)
    assert row.definition_version == 1
    # And it is offered again.
    r = await api("dana", "GET", _url(world, sheet, to=2))
    assert r.status_code == 200


async def test_a_sheet_still_being_started_is_not_updated(api, world, db):
    system, _page, sheet, row = await _ossian_v1(api, world, db)
    await _publish(db, system, (2, V2))
    row.status = "creating"
    await db.flush()
    r = await api("dana", "GET", _url(world, sheet, to=2))
    assert r.status_code == 422
    assert "Finish making" in r.json()["detail"]


async def test_a_compute_that_cannot_be_worked_out_is_a_422_that_saves_nothing(
    api, world, db
):
    system, _page, sheet, row = await _ossian_v1(api, world, db)
    broken = copy.deepcopy(V2)
    broken["migrations"][0]["ops"] = [
        {"op": "compute", "path": "perception", "expr": "lookup('nope', @dex)"}
    ]
    await _publish(db, system, (2, broken))
    r = await api(
        "dana", "POST", _url(world, sheet, to=2, expected_version=sheet["version"])
    )
    assert r.status_code == 422
    assert r.json()["errors"][0]["path"] == "perception"
    await db.refresh(row)
    assert row.definition_version == 1 and row.version == sheet["version"]


def test_the_migration_ops_are_in_the_schema_file():
    from app.sheets.definition_model import SCHEMA_PATH

    text = SCHEMA_PATH.read_text()
    assert "RenameOp" in text and "ComputeOp" in text
    assert sheet_upgrade.NO_PATH
