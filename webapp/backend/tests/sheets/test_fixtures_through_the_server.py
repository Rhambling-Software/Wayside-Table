"""Every built-in fixture, written through the server's routes (lane 11).

The conformance suite runs each fixture through the evaluator directly. This
writes the same sheet the way a person would — make the sheet (route #4) with
the fixture's ``data`` and ``entries``, set its ``overrides`` (route #5), then
its hot half (route #7) — and holds the server's evaluated ``values`` to the
fixture's ``expect.values``. Anything the server refuses that the fixture
holds, or stores differently, fails here.

How the fixture's pieces become server state:

* ``reference`` records become real rules records in an instance pack of the
  fixture's system; a row's symbolic ``ref.entry_id`` is mapped to the real
  id. A row whose ``ref`` names a record the fixture doesn't load (a *gone*
  row, read from its ``snapshot``) is added from a record carrying that
  snapshot, which is then deleted — so the server keeps the snapshot and
  reads the row as gone, as the fixture does.
* ``ext`` (``@ext.xp_awarded``…) is what the server injects rather than
  stores; ``sheet_service.ext_for`` is its one seam, patched to the
  fixture's here.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import pytest
from sqlalchemy import delete

from app.models.content_pack import ContentPack
from app.models.lore_entry import LoreEntry, LoreType
from app.models.reference_entry import ReferenceEntry
from app.services import game_system_service, sheet_service
from app.sheets.evaluator import values_equal

BUILTIN = Path(sheet_service.__file__).resolve().parent.parent / "sheets" / "builtin"
FIXTURES = sorted(BUILTIN.glob("*/fixtures/*.json"))


def _id(path: Path) -> str:
    return f"{path.parent.parent.name}/{path.stem}"


def test_there_are_fixtures_for_every_builtin_system():
    assert {p.parent.parent.name for p in FIXTURES} >= {"pf2e", "dnd5e", "generic"}


async def _records(db, system_id, doc) -> tuple[dict[str, uuid.UUID], list[uuid.UUID]]:
    """``(symbolic id → real id, the ids to delete once added)``."""
    live = ContentPack(
        scope="instance",
        system_id=system_id,
        key=f"fixture-live-{uuid.uuid4().hex[:8]}",
        name="Fixture rules",
        format="questboard",
        status="active",
        licence={"id": "orc", "notice": "Fixture."},
    )
    gone = ContentPack(
        scope="instance",
        system_id=system_id,
        key=f"fixture-gone-{uuid.uuid4().hex[:8]}",
        name="Fixture rules, since removed",
        format="questboard",
        status="active",
        licence={},
    )
    db.add_all([live, gone])
    await db.flush()
    reference = doc.get("reference") or {}
    ids: dict[str, uuid.UUID] = {}
    doomed: list[uuid.UUID] = []
    for symbol, rec in reference.items():
        entry = ReferenceEntry(
            pack_id=live.id,
            system_id=system_id,
            kind=rec["kind"],
            slug=rec.get("slug") or symbol,
            name=rec.get("name") or symbol,
            fields=rec.get("fields") or {},
        )
        db.add(entry)
        await db.flush()
        ids[symbol] = entry.id
    for row in doc.get("entries") or []:
        ref = row.get("ref")
        if not isinstance(ref, dict) or ref.get("entry_id") in ids:
            continue
        snapshot = row.get("snapshot") or {}
        entry = ReferenceEntry(
            pack_id=gone.id,
            system_id=system_id,
            kind=ref.get("kind") or row["kind"],
            slug=ref.get("slug") or ref["entry_id"],
            name=ref.get("name") or row.get("name") or ref["entry_id"],
            level=snapshot.get("level"),
            traits=snapshot.get("traits") or [],
            summary=snapshot.get("summary") or "",
            fields=snapshot.get("fields") or {},
        )
        db.add(entry)
        await db.flush()
        ids[ref["entry_id"]] = entry.id
        doomed.append(entry.id)
    return ids, doomed


def _ops(doc) -> list[dict]:
    ops: list[dict] = []
    for path, value in (doc.get("resources") or {}).items():
        if path == "conditions":
            for slug, cond in value.items():
                cond = cond if isinstance(cond, dict) else {"value": cond}
                ops.append(
                    {
                        "path": f"conditions.{slug}",
                        "op": "set",
                        "value": {"value": cond.get("value")},
                    }
                )
        elif isinstance(value, dict) and "value" in value:
            ops.append({"path": path, "op": "set", "value": value["value"]})
        elif isinstance(value, dict):
            for part in ("current", "temp"):
                if part in value:
                    ops.append(
                        {"path": path, "op": "set", "part": part, "value": value[part]}
                    )
        else:
            ops.append({"path": path, "op": "set", "value": value})
    return ops


@pytest.mark.parametrize("fixture", FIXTURES, ids=_id)
async def test_the_fixture_through_the_server(api, world, db, monkeypatch, fixture):
    doc = json.loads(fixture.read_text(encoding="utf-8"))
    system_key, kind = doc["definition"].split("/")
    system_id = game_system_service.BUILTIN_SYSTEMS[system_key]["id"]
    await game_system_service.ensure_builtin_systems(db)
    # A generic sheet is what a campaign with no system gets (L2).
    world.campaign.game_system_id = None if system_key == "generic" else system_id
    await db.flush()
    monkeypatch.setattr(
        sheet_service, "ext_for", lambda ctx: dict(doc.get("ext") or {})
    )

    ids, doomed = await _records(db, system_id, doc)
    page = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=LoreType.player_character if kind == "character" else LoreType.npc,
        title=doc.get("data", {}).get("name") or "Fixture",
        body="",
    )
    db.add(page)
    await db.flush()

    entries = []
    for row in doc.get("entries") or []:
        ref = row.get("ref")
        item = {
            "field": row["field"],
            "kind": row.get("kind"),
            "fields": row.get("fields") or {},
            "overrides": row.get("overrides") or {},
        }
        if row.get("name"):
            item["name"] = row["name"]
        if isinstance(ref, dict):
            item["ref"] = {"entry_id": str(ids[ref["entry_id"]])}
        elif (row.get("snapshot") or {}).get("fields"):
            # A row typed by hand (L8) has no record to snapshot: the numbers
            # typed for it are the row's own overrides, which the evaluator
            # merges over the (empty) snapshot — the same effective fields.
            item["overrides"] = {**row["snapshot"]["fields"], **item["overrides"]}
        entries.append(item)
    base = f"/api/campaigns/{world.campaign.id}"
    r = await api(
        "dana",
        "POST",
        f"{base}/lore/{page.id}/sheet",
        json={"data": doc.get("data") or {}, "entries": entries},
    )
    assert r.status_code == 201, r.text
    sheet = r.json()
    assert sheet["system"]["key"] == system_key

    if doomed:
        await db.execute(delete(ReferenceEntry).where(ReferenceEntry.id.in_(doomed)))
    if doc.get("overrides"):
        r = await api(
            "dana",
            "PATCH",
            f"{base}/sheets/{sheet['id']}",
            json={"expected_version": sheet["version"], "overrides": doc["overrides"]},
        )
        assert r.status_code == 200, r.text
    ops = _ops(doc)
    if ops:
        r = await api(
            "dana", "POST", f"{base}/sheets/{sheet['id']}/resources", json={"ops": ops}
        )
        assert r.status_code == 200, r.text

    got = (await api("dana", "GET", f"{base}/lore/{page.id}/sheet")).json()
    values = got["values"]
    wrong = {
        path: {"expected": want, "got": values.get(path)}
        for path, want in (doc.get("expect", {}).get("values") or {}).items()
        if not values_equal(want, values.get(path))
    }
    assert not wrong, json.dumps(wrong, indent=1, default=str)
    for path in doc.get("expect", {}).get("absent") or []:
        assert path in got["absent"], path
