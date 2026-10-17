"""The in-world calendar in a campaign's export and import (#126; export schema 21).

A campaign's calendar, its sessions' dates and its wiki timeline events' dates
travel in the file. The sort numbers do not: they are derived, so an import
works them out from the calendar the file carries. A file from before schema 21
has no calendar, and one that says otherwise is not read as if it did.
"""

from __future__ import annotations

import io
import json
import zipfile

from sqlalchemy import select

from app.models.lore_entry import LoreEntry
from app.models.session import Session
from app.models.world_calendar import WorldCalendar
from app.routers import campaigns as campaigns_router
from app.services import import_service
from app.services import world_calendar as engine
from tests.export.test_export_bin import _export, _import, _ok, _zip
from tests.import_answer import import_answer


def _cal() -> dict:
    d = engine.load_preset("twelve_thirty_festivals")
    d["name"] = "Harp"
    d["months"][0]["name"] = "Hammer"
    d["era"] = {"label": "DR", "before_label": "before DR"}
    return d


def _day(m: int, d: int, y: int = 1492) -> dict:
    return {"y": y, "m": m, "d": d, "precision": "day", "about": False}


async def _dated_campaign(api, world):
    """Calendar, a dated session, a dated event, a year-precision event and an age."""
    base = f"/api/campaigns/{world.campaign.id}"
    await _ok(await api("dana", "PUT", f"{base}/calendar", json={"definition": _cal()}))
    await _ok(
        await api(
            "dana",
            "PATCH",
            f"/api/sessions/{world.played.id}",
            json={
                "world_start": _day(2, 10),
                "world_span_amount": 30,
                "world_span_unit": "hours",
                "world_past_midnight": True,
            },
        )
    )
    await _ok(
        await api(
            "dana",
            "PATCH",
            f"{base}/lore/{world.article.id}",
            json={
                "timeline_events": [
                    {"title": "The fall", "world_date": _day(2, 9)},
                    {
                        "title": "The long peace",
                        "world_date": {"y": 800, "precision": "year", "about": True},
                    },
                    {
                        "title": "Ash",
                        "named_age": {"label": "the Age of Ash", "sort": 7.25},
                    },
                ]
            },
        )
    )


def test_the_export_is_schema_21_and_an_import_reads_it():
    assert campaigns_router.EXPORT_SCHEMA_VERSION == "21"
    assert "21" in import_service.SUPPORTED_SCHEMA_VERSIONS
    assert "20" in import_service.SUPPORTED_SCHEMA_VERSIONS
    assert import_service.WORLD_CALENDAR_SINCE == 21


async def test_the_file_holds_the_calendar_and_every_date_but_no_sort_number(
    api, world
):
    await _dated_campaign(api, world)
    _, _, data = await _export(api, world)
    assert data["schema_version"] == "21"
    assert data["world_calendar"]["definition"]["name"] == "Harp"
    assert data["world_calendar"]["source"] == "custom"
    dated = [s for s in data["sessions"] if s["world_start"]]
    assert len(dated) == 1
    s = dated[0]
    assert (s["world_span_amount"], s["world_span_unit"], s["world_past_midnight"]) == (
        30,
        "hours",
        True,
    )
    entry = next(e for e in data["lore_entries"] if e["title"] == world.article.title)
    by = {e["title"]: e for e in entry["timeline_events"]}
    assert by["The fall"]["world_date"] == _day(2, 9)  # no "sort"
    assert by["The long peace"]["world_date"]["about"] is True
    assert by["Ash"]["named_age"] == {"label": "the Age of Ash", "sort": 7.25}
    assert "world_start_sort" not in json.dumps(data)
    assert '"sort"' in json.dumps(by["Ash"]) and '"sort"' not in json.dumps(
        by["The fall"]
    )


async def test_a_campaign_without_a_calendar_exports_none(api, world):
    _, _, data = await _export(api, world)
    assert data["world_calendar"] is None
    assert all(s["world_start"] is None for s in data["sessions"])


async def test_the_round_trip_brings_the_calendar_and_the_dates_back(api, world, db):
    await _dated_campaign(api, world)
    content, _, _ = await _export(api, world)
    new_id = await _import(api, content)

    cal = (await api("dana", "GET", f"/api/campaigns/{new_id}/calendar")).json()
    assert cal["name"] == "Harp" and cal["source"] == "custom"
    old = (
        await api("dana", "GET", f"/api/campaigns/{world.campaign.id}/calendar")
    ).json()
    assert cal["definition"] == old["definition"]

    sessions = (
        await db.scalars(select(Session).where(Session.campaign_id == new_id))
    ).all()
    dated = [s for s in sessions if s.world_start]
    assert len(dated) == 1
    got = (await api("dana", "GET", f"/api/sessions/{dated[0].id}")).json()
    want = (await api("dana", "GET", f"/api/sessions/{world.played.id}")).json()
    assert got["world_range"] == want["world_range"] == "10–12 Month 2, 1492 DR"
    old_row = await db.get(Session, world.played.id)
    await db.refresh(old_row)
    assert (dated[0].world_start_sort, dated[0].world_end_sort) == (
        old_row.world_start_sort,
        old_row.world_end_sort,
    )

    entries = (
        await db.scalars(select(LoreEntry).where(LoreEntry.campaign_id == new_id))
    ).all()
    events = {
        e["title"]: e
        for entry in entries
        for e in (entry.timeline_events or [])
        if e.get("title") in ("The fall", "The long peace", "Ash")
    }
    assert events["The fall"]["world_date"]["sort"] == engine.to_sort(
        _cal(), _day(2, 9)
    )
    assert events["The long peace"]["world_date"]["about"] is True
    assert events["Ash"]["named_age"] == {"label": "the Age of Ash", "sort": 7.25}


async def test_a_second_trip_changes_nothing(api, world):
    await _dated_campaign(api, world)
    content, _, first = await _export(api, world)
    new_id = await _import(api, content)
    again = await api("dana", "GET", f"/api/campaigns/{new_id}/export")
    assert again.status_code == 200
    second = json.loads(zipfile.ZipFile(io.BytesIO(again.content)).read("data.json"))
    assert second["world_calendar"] == first["world_calendar"]
    assert sorted(
        (s["world_start"] or {}).get("d", 0) for s in second["sessions"]
    ) == sorted((s["world_start"] or {}).get("d", 0) for s in first["sessions"])


async def test_a_version_20_file_imports_with_no_calendar_and_no_dates(api, world, db):
    await _dated_campaign(api, world)
    _, _, data = await _export(api, world)
    data["schema_version"] = "20"
    new_id = await _import(api, _zip(data))
    assert (
        await db.scalar(
            select(WorldCalendar).where(WorldCalendar.campaign_id == new_id)
        )
    ) is None
    sessions = (
        await db.scalars(select(Session).where(Session.campaign_id == new_id))
    ).all()
    assert all(s.world_start is None and s.world_start_sort is None for s in sessions)
    entries = (
        await db.scalars(select(LoreEntry).where(LoreEntry.campaign_id == new_id))
    ).all()
    for entry in entries:
        for e in entry.timeline_events or []:
            assert "world_date" not in e and "named_age" not in e


async def test_a_file_from_a_newer_version_is_refused_by_name(api, world):
    _, _, data = await _export(api, world)
    data["schema_version"] = "22"
    response = import_answer(
        await api(
            "dana",
            "POST",
            "/api/campaigns/import",
            files={"file": ("export.zip", _zip(data), "application/zip")},
        )
    )
    assert response.status_code == 422
    assert "up to version 21" in response.json()["detail"]


async def _refused(api, data) -> str:
    response = import_answer(
        await api(
            "dana",
            "POST",
            "/api/campaigns/import",
            files={"file": ("export.zip", _zip(data), "application/zip")},
        )
    )
    assert response.status_code == 422, response.text
    return response.json()["detail"]


async def test_a_calendar_that_is_not_one_refuses_the_import(api, world, db):
    await _dated_campaign(api, world)
    _, _, data = await _export(api, world)
    data["world_calendar"]["definition"]["months"] = []
    assert "calendar" in await _refused(api, data)
    data["world_calendar"] = "nope"
    assert "calendar" in await _refused(api, data)


async def test_a_session_date_the_files_calendar_does_not_have_refuses_it(api, world):
    await _dated_campaign(api, world)
    _, _, data = await _export(api, world)
    dated = next(s for s in data["sessions"] if s["world_start"])
    dated["world_start"]["d"] = 31
    assert "do not fit the calendar" in await _refused(api, data)


async def test_an_event_date_the_files_calendar_does_not_have_refuses_it(api, world):
    await _dated_campaign(api, world)
    _, _, data = await _export(api, world)
    entry = next(e for e in data["lore_entries"] if e["title"] == world.article.title)
    next(e for e in entry["timeline_events"] if e["title"] == "The fall")["world_date"][
        "m"
    ] = 99
    assert "does not fit the calendar" in await _refused(api, data)


async def test_a_cancelled_sessions_dates_in_a_file_are_dropped(api, world, db):
    await _dated_campaign(api, world)
    _, _, data = await _export(api, world)
    cancelled = next(s for s in data["sessions"] if s["status"] == "cancelled")
    cancelled["world_start"] = _day(0, 1)
    cancelled["world_span_amount"] = 1
    cancelled["world_span_unit"] = "days"
    new_id = await _import(api, _zip(data))
    rows = (
        await db.scalars(
            select(Session).where(
                Session.campaign_id == new_id, Session.status == "cancelled"
            )
        )
    ).all()
    assert rows and all(s.world_start is None for s in rows)


async def test_dates_in_a_file_with_no_calendar_are_not_read(api, world, db):
    await _dated_campaign(api, world)
    _, _, data = await _export(api, world)
    data["world_calendar"] = None
    new_id = await _import(api, _zip(data))
    assert (
        await db.scalar(
            select(WorldCalendar).where(WorldCalendar.campaign_id == new_id)
        )
    ) is None
    sessions = (
        await db.scalars(select(Session).where(Session.campaign_id == new_id))
    ).all()
    assert all(s.world_start is None for s in sessions)
    entries = (
        await db.scalars(select(LoreEntry).where(LoreEntry.campaign_id == new_id))
    ).all()
    for entry in entries:
        for e in entry.timeline_events or []:
            assert "world_date" not in e
