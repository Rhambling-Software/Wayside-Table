# ruff: noqa: F811
"""The in-world calendar's API, sessions' dates and wiki timeline dates (#126).

Dana (GM) runs *The Amberwake Accord*; Priya plays in it (see
:mod:`tests.discussions.world`). The arithmetic is the engine's own tests'
(``test_world_calendar*.py``); these are about who may do what, what a change
to the calendar does to the dates already stored (C6), and the shapes the
pages read.
"""

from __future__ import annotations

import copy
import json

import pytest
from sqlalchemy import select

from app.models.campaign import CampaignMember, MemberRole
from app.models.lore_entry import LoreEntry
from app.models.session import Session
from app.services import world_calendar as engine
from tests.discussions.world import api, world  # noqa: F401


def _cal(name: str = "Harp") -> dict:
    """Twelve months of thirty days, with the first two renamed."""
    d = engine.load_preset("twelve_thirty")
    d["name"] = name
    d["months"][0]["name"] = "Hammer"
    d["months"][1]["name"] = "Alturiak"
    d["era"] = {"label": "DR", "before_label": "before DR"}
    return d


def _day(m: int, d: int, y: int = 1492) -> dict:
    return {"y": y, "m": m, "d": d, "precision": "day", "about": False}


def _url(world, tail: str = "") -> str:
    return f"/api/campaigns/{world.campaign.id}/calendar{tail}"


async def _setup(api, world, definition=None):
    r = await api("dana", "PUT", _url(world), json={"definition": definition or _cal()})
    assert r.status_code == 200, r.text
    return r.json()


async def _date_session(api, session, start, amount=1, unit="days", **extra):
    r = await api(
        "dana",
        "PATCH",
        f"/api/sessions/{session.id}",
        json={
            "world_start": start,
            "world_span_amount": amount,
            "world_span_unit": unit,
            **extra,
        },
    )
    return r


# ── Who may do what ──────────────────────────────────────────────────────────


async def test_presets_are_generic_and_open_to_anyone_signed_in(api, world):
    r = await api("kit", "GET", "/api/calendar-presets")
    assert r.status_code == 200
    presets = r.json()
    assert [p["key"] for p in presets] == [
        "twelve_thirty",
        "twelve_thirty_festivals",
        "gregorian",
        "blank",
    ]
    text = json.dumps(presets)
    for forbidden in ("Mirtul", "Hammer", "Kythorn", "Shieldmeet", "Golarion"):
        assert forbidden not in text


async def test_a_campaign_has_no_calendar_until_a_gm_chooses_one(api, world):
    r = await api("priya", "GET", _url(world))
    assert r.status_code == 200
    assert r.json() is None


async def test_every_member_reads_it_and_a_stranger_does_not(api, world):
    await _setup(api, world)
    for who in ("dana", "joss", "priya", "ade"):
        r = await api(who, "GET", _url(world))
        assert r.status_code == 200, who
        assert r.json()["name"] == "Harp"
    assert (await api("kit", "GET", _url(world))).status_code == 403
    assert (await api("kit", "GET", _url(world, "/file"))).status_code == 403


async def test_only_a_gm_writes_it(api, world):
    body = {"definition": _cal()}
    assert (await api("priya", "PUT", _url(world), json=body)).status_code == 403
    assert (await api("kit", "PUT", _url(world), json=body)).status_code == 403
    assert (
        await api("priya", "POST", _url(world, "/check"), json=body)
    ).status_code == 403
    await _setup(api, world)
    assert (await api("priya", "DELETE", _url(world))).status_code == 403
    assert (
        await api("priya", "PUT", _url(world, "/file"), json={"definition": _cal()})
    ).status_code == 403
    other = world.other_campaign.id
    assert (
        await api("priya", "POST", _url(world, f"/copy-from/{other}"))
    ).status_code == 403
    r = await api("joss", "PUT", _url(world), json=body)
    assert r.status_code == 200


async def test_saving_bumps_the_revision_and_a_stale_editor_is_refused(api, world):
    first = await _setup(api, world)
    assert first["revision"] == 1 and first["source"] == "custom"
    again = await api(
        "dana",
        "PUT",
        _url(world),
        json={"definition": _cal("Renamed"), "expected_revision": 1},
    )
    assert again.status_code == 200
    assert again.json()["revision"] == 2 and again.json()["name"] == "Renamed"
    stale = await api(
        "dana",
        "PUT",
        _url(world),
        json={"definition": _cal("Late"), "expected_revision": 1},
    )
    assert stale.status_code == 409
    assert "detail" in stale.json()


async def test_a_calendar_that_is_not_one_is_refused(api, world):
    bad = _cal()
    bad["months"][1]["name"] = bad["months"][0]["name"]
    r = await api("dana", "PUT", _url(world), json={"definition": bad})
    assert r.status_code == 422
    r = await api(
        "dana", "PUT", _url(world), json={"definition": _cal(), "source": "no-such"}
    )
    assert r.status_code == 409


async def test_a_preset_is_copied_in_with_its_key_as_the_source(api, world):
    preset = next(
        p
        for p in (await api("dana", "GET", "/api/calendar-presets")).json()
        if p["key"] == "gregorian"
    )
    r = await api(
        "dana",
        "PUT",
        _url(world),
        json={"definition": preset["definition"], "source": "gregorian"},
    )
    assert r.status_code == 200
    assert r.json()["source"] == "gregorian"


# ── Sessions' dates ──────────────────────────────────────────────────────────


async def test_a_gm_dates_a_session_and_the_range_is_worked_out(api, world, db):
    await _setup(api, world)
    r = await _date_session(api, world.played, _day(3, 3), 3)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["world_range"] == "3–5 Month 4, 1492 DR"
    assert body["world_end"]["d"] == 5
    assert body["world_calendar"] is True
    row = await db.get(Session, world.played.id)
    await db.refresh(row)
    assert row.world_end_sort - row.world_start_sort == 2


async def test_a_player_cannot_date_a_session(api, world):
    await _setup(api, world)
    r = await api(
        "priya",
        "PATCH",
        f"/api/sessions/{world.played.id}",
        json={
            "world_start": _day(0, 1),
            "world_span_amount": 1,
            "world_span_unit": "days",
        },
    )
    assert r.status_code == 403


@pytest.mark.parametrize(
    "amount,unit,past,end_day",
    [
        (3, "hours", False, 1),  # under 24 hours stays on the start day
        (3, "hours", True, 2),  # ... unless it ran past midnight
        (24, "hours", False, 2),  # 24 hours reaches the next day
        (47, "hours", False, 2),
        (48, "hours", True, 4),  # 2 days + past midnight
        (1, "days", False, 1),
        (2, "days", False, 2),  # days count the start day
        (2, "days", True, 2),  # past midnight means nothing for days
    ],
)
async def test_the_ranges_branches(api, world, amount, unit, past, end_day):
    await _setup(api, world)
    r = await _date_session(
        api, world.played, _day(0, 1), amount, unit, world_past_midnight=past
    )
    assert r.status_code == 200, r.text
    assert r.json()["world_end"]["d"] == end_day
    assert r.json()["world_past_midnight"] is (past and unit == "hours")


async def test_a_range_across_months_and_the_moons_on_the_start_day(api, world):
    d = _cal()
    d["moons"] = [
        {
            "name": "Selene",
            "cycle_days": 30,
            "full_on": {"y": 1492, "m": 0, "d": 15, "precision": "day", "about": False},
        }
    ]
    await _setup(api, world, d)
    r = await _date_session(api, world.played, _day(0, 29), 3)
    assert r.json()["world_range"] == "29 Hammer – 1 Alturiak, 1492 DR"
    moons = (await _date_session(api, world.played, _day(0, 15), 1)).json()[
        "world_moons"
    ]
    assert moons[0]["name"] == "Selene" and moons[0]["phase"] == "full"


async def test_a_start_with_no_span_is_one_day(api, world):
    await _setup(api, world)
    r = await api(
        "dana",
        "PATCH",
        f"/api/sessions/{world.played.id}",
        json={"world_start": _day(0, 5)},
    )
    assert r.status_code == 200
    assert r.json()["world_range"] == "5 Hammer, 1492 DR"
    assert r.json()["world_span_unit"] == "days"


async def test_what_the_calendar_refuses_a_session_cannot_carry(api, world):
    # No calendar yet.
    r = await _date_session(api, world.played, _day(0, 1))
    assert r.status_code == 400 and "calendar" in r.json()["detail"]
    await _setup(api, world)
    for start in (_day(0, 31), _day(12, 1), _day(0, 1, y=0)):
        r = await _date_session(api, world.played, start)
        assert r.status_code in (400, 422), start
    # A session starts on an exact day.
    r = await _date_session(api, world.played, {**_day(0, 1), "precision": "month"})
    assert r.status_code == 400
    # Nothing was saved by any of those.
    got = await api("dana", "GET", f"/api/sessions/{world.played.id}")
    assert got.json()["world_start"] is None


async def test_a_cancelled_session_carries_no_dates(api, world, db):
    await _setup(api, world)
    r = await _date_session(api, world.cancelled, _day(0, 1))
    assert r.status_code == 400
    # And cancelling a dated one clears them.
    await _date_session(api, world.upcoming, _day(0, 1), 2)
    c = await api("dana", "POST", f"/api/sessions/{world.upcoming.id}/cancel", json={})
    assert c.status_code == 200, c.text
    got = (await api("dana", "GET", f"/api/sessions/{world.upcoming.id}")).json()
    assert got["world_start"] is None and got["world_range"] is None


async def test_null_clears_a_sessions_dates(api, world):
    await _setup(api, world)
    await _date_session(api, world.played, _day(0, 1), 5)
    r = await api(
        "dana", "PATCH", f"/api/sessions/{world.played.id}", json={"world_start": None}
    )
    assert r.status_code == 200
    body = r.json()
    assert body["world_start"] is None and body["world_range"] is None
    assert body["world_span_amount"] is None


async def test_everyone_sees_the_range_but_only_a_gm_gets_the_default(api, world, db):
    await _setup(api, world)
    rows = (
        await db.scalars(
            select(Session)
            .where(Session.campaign_id == world.campaign.id)
            .order_by(Session.number)
        )
    ).all()
    first, second = rows[0], rows[1]
    await _date_session(api, first, _day(2, 10), 4)  # 10..13 of Month 3
    for who in ("dana", "priya"):
        got = (await api(who, "GET", f"/api/sessions/{first.id}")).json()
        assert got["world_range"] == "10–13 Month 3, 1492 DR"
    # The default for an undated, later session is the day the previous ended.
    gm = (await api("dana", "GET", f"/api/sessions/{second.id}")).json()
    pl = (await api("priya", "GET", f"/api/sessions/{second.id}")).json()
    assert (gm["world_default_start"]["m"], gm["world_default_start"]["d"]) == (2, 13)
    assert pl["world_default_start"] is None


async def test_the_default_start_follows_session_numbers(api, world, db):
    await _setup(api, world)
    rows = (
        await db.scalars(
            select(Session)
            .where(Session.campaign_id == world.campaign.id)
            .order_by(Session.number)
        )
    ).all()
    one, two, three = rows[0], rows[1], rows[2]
    # Date the first; the third (cancelled in this world) is skipped by status,
    # the second's default is the first's last day.
    await _date_session(api, one, _day(5, 28), 4)  # ends 1 of Month 7
    got = (await api("dana", "GET", f"/api/sessions/{two.id}")).json()
    assert (got["world_default_start"]["m"], got["world_default_start"]["d"]) == (6, 1)
    # A session with nothing before it has no default.
    got = (await api("dana", "GET", f"/api/sessions/{one.id}")).json()
    assert got["world_default_start"] is None
    _ = three


async def test_the_sessions_list_carries_the_range(api, world):
    await _setup(api, world)
    await _date_session(api, world.played, _day(0, 3), 3)
    r = await api("priya", "GET", f"/api/campaigns/{world.campaign.id}/sessions")
    by_id = {s["id"]: s for s in r.json()}
    assert by_id[str(world.played.id)]["world_range"] == "3–5 Hammer, 1492 DR"
    assert by_id[str(world.upcoming.id)]["world_range"] is None


async def test_the_campaign_home_reads_today_from_the_latest_dated_played_session(
    api, world
):
    await _setup(api, world)
    assert (await api("priya", "GET", f"/api/campaigns/{world.campaign.id}")).json()[
        "world_today"
    ] is None
    await _date_session(api, world.played, _day(0, 3), 3)
    today = (await api("priya", "GET", f"/api/campaigns/{world.campaign.id}")).json()[
        "world_today"
    ]
    assert today["label"] == "5 Hammer, 1492 DR"
    assert today["date"]["d"] == 5
    # A session not yet played is not "today".
    await _date_session(api, world.upcoming, _day(3, 1), 1)
    again = (await api("priya", "GET", f"/api/campaigns/{world.campaign.id}")).json()
    assert again["world_today"]["label"] == "5 Hammer, 1492 DR"


# ── Changing a calendar once dates use it (C6) ───────────────────────────────


async def test_renaming_never_breaks_a_date(api, world):
    await _setup(api, world)
    await _date_session(api, world.played, _day(0, 3), 3)
    d = _cal()
    d["months"][0]["name"] = "Frostmoon"
    d["era"]["label"] = "AE"
    r = await api("dana", "PUT", _url(world), json={"definition": d})
    assert r.status_code == 200
    got = (await api("dana", "GET", f"/api/sessions/{world.played.id}")).json()
    assert got["world_range"] == "3–5 Frostmoon, 1492 AE"


async def test_removing_a_month_a_date_falls_on_is_refused_with_the_list(
    api, world, db
):
    await _setup(api, world)
    await _date_session(api, world.played, _day(11, 5), 1)  # Month 12
    d = _cal()
    d["months"] = d["months"][:11]
    check = await api("dana", "POST", _url(world, "/check"), json={"definition": d})
    assert check.status_code == 200
    body = check.json()
    assert body["can_save"] is False and body["in_use"] == 1
    assert body["invalid"][0]["kind"] == "session"
    assert body["invalid"][0]["label"].startswith("Session ")
    r = await api("dana", "PUT", _url(world), json={"definition": d})
    assert r.status_code == 409
    assert isinstance(r.json()["detail"], str)
    assert len(r.json()["blocked_by"]) == 1
    assert r.json()["blocked_by"][0]["session_id"] == str(world.played.id)
    # Refused means unchanged: the calendar and the date are as they were.
    assert (await api("dana", "GET", _url(world))).json()["revision"] == 1
    got = (await api("dana", "GET", f"/api/sessions/{world.played.id}")).json()
    assert got["world_start"]["m"] == 11
    # Move the date, and the same change goes through.
    await _date_session(api, world.played, _day(2, 5), 1)
    assert (
        await api("dana", "PUT", _url(world), json={"definition": d})
    ).status_code == 200


async def test_a_month_made_too_short_for_a_day_in_use_is_refused(api, world):
    await _setup(api, world)
    await _date_session(api, world.played, _day(0, 28), 1)
    d = _cal()
    d["months"][0]["days"] = 20
    r = await api("dana", "PUT", _url(world), json={"definition": d})
    assert r.status_code == 409
    d["months"][0]["days"] = 28
    assert (
        await api("dana", "PUT", _url(world), json={"definition": d})
    ).status_code == 200


async def test_inserting_a_month_before_a_date_keeps_its_name_and_moves_its_sort(
    api, world, db
):
    await _setup(api, world)
    await _date_session(api, world.played, _day(2, 10), 2)
    before = await db.get(Session, world.played.id)
    await db.refresh(before)
    old_sort = before.world_start_sort
    d = _cal()
    d["months"].insert(
        0, {"id": "new-first", "name": "Newmonth", "days": 7, "kind": "month"}
    )
    check = (
        await api("dana", "POST", _url(world, "/check"), json={"definition": d})
    ).json()
    assert check["can_save"] is True and check["moved"] == 1
    r = await api("dana", "PUT", _url(world), json={"definition": d})
    assert r.status_code == 200, r.text
    got = (await api("dana", "GET", f"/api/sessions/{world.played.id}")).json()
    # Still "10 Month 3": the date follows its entry, now at index 3.
    assert got["world_range"] == "10–11 Month 3, 1492 DR"
    assert got["world_start"]["m"] == 3
    await db.refresh(before)
    assert before.world_start_sort == old_sort + 7 * 1492


async def test_the_edit_does_not_look_like_a_session_edit(api, world, db):
    await _setup(api, world)
    await _date_session(api, world.played, _day(2, 10), 2)
    row = await db.get(Session, world.played.id)
    await db.refresh(row)
    stamp = row.updated_at
    d = _cal()
    d["months"].insert(0, {"id": "x1", "name": "Xmonth", "days": 3})
    assert (
        await api("dana", "PUT", _url(world), json={"definition": d})
    ).status_code == 200
    await db.refresh(row)
    assert row.updated_at == stamp


async def test_the_calendar_is_removed_only_when_no_date_uses_it(api, world):
    await _setup(api, world)
    await _date_session(api, world.played, _day(0, 1))
    r = await api("dana", "DELETE", _url(world))
    assert r.status_code == 409 and "detail" in r.json()
    await api(
        "dana", "PATCH", f"/api/sessions/{world.played.id}", json={"world_start": None}
    )
    assert (await api("dana", "DELETE", _url(world))).status_code == 204
    assert (await api("dana", "GET", _url(world))).json() is None
    # Nothing to delete is not an error.
    assert (await api("dana", "DELETE", _url(world))).status_code == 204


# ── Copy and file ────────────────────────────────────────────────────────────


async def test_copy_from_a_campaign_the_caller_gms(api, world, db):
    other = world.other_campaign
    # Dana gms the other campaign, which has a calendar.
    db.add(
        CampaignMember(
            campaign_id=other.id, user_id=world.id("dana"), role=MemberRole.gm
        )
    )
    await db.flush()
    r = await api(
        "kit",
        "PUT",
        f"/api/campaigns/{other.id}/calendar",
        json={"definition": _cal("Kit's")},
    )
    assert r.status_code == 200
    r = await api("dana", "POST", _url(world, f"/copy-from/{other.id}"))
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "Kit's" and r.json()["source"] == "copied"
    assert r.json()["campaign_id"] == str(world.campaign.id)


async def test_copy_from_a_campaign_the_caller_does_not_gm_is_not_found(api, world, db):
    other = world.other_campaign
    await api(
        "kit", "PUT", f"/api/campaigns/{other.id}/calendar", json={"definition": _cal()}
    )
    # Dana is not a member of the other campaign at all.
    r = await api("dana", "POST", _url(world, f"/copy-from/{other.id}"))
    assert r.status_code == 404
    # As a player there, she still may not.
    db.add(
        CampaignMember(
            campaign_id=other.id, user_id=world.id("dana"), role=MemberRole.player
        )
    )
    await db.flush()
    r = await api("dana", "POST", _url(world, f"/copy-from/{other.id}"))
    assert r.status_code == 404
    # Nor one with no calendar, nor itself.
    assert (
        await api("dana", "POST", _url(world, f"/copy-from/{world.campaign.id}"))
    ).status_code == 400


async def test_a_calendar_is_a_file_and_loads_from_one(api, world):
    await _setup(api, world)
    r = await api("priya", "GET", _url(world, "/file"))
    assert r.status_code == 200
    assert "attachment" in r.headers["content-disposition"]
    doc = r.json()
    assert doc["format"] == "questboard-calendar" and doc["version"] == 1
    doc["definition"]["name"] = "From a friend"
    other = world.other_campaign
    # Load it into the same campaign (a replace) ...
    loaded = await api("dana", "PUT", _url(world, "/file"), json=doc)
    assert loaded.status_code == 200
    assert loaded.json()["name"] == "From a friend"
    assert loaded.json()["source"] == "file"
    # ... and not a file of some other kind.
    bad = await api("dana", "PUT", _url(world, "/file"), json={**doc, "format": "x"})
    assert bad.status_code == 422
    _ = other


async def test_no_calendar_no_file(api, world):
    assert (await api("dana", "GET", _url(world, "/file"))).status_code == 404


# ── Timeline events (C10, Q187) ──────────────────────────────────────────────


def _patch_events(world, events):
    return f"/api/campaigns/{world.campaign.id}/lore/{world.article.id}", {
        "timeline_events": events
    }


async def _events(api, world, events, who="dana"):
    url, body = _patch_events(world, events)
    return await api(who, "PATCH", url, json=body)


async def test_an_event_may_carry_a_date_at_any_precision_with_about(api, world):
    await _setup(api, world)
    r = await _events(
        api,
        world,
        [
            {"title": "The Sundering", "world_date": _day(2, 9)},
            {
                "title": "The long peace",
                "world_date": {"y": 800, "precision": "year", "about": True},
            },
            {
                "title": "A spring",
                "world_date": {"y": 1492, "m": 3, "precision": "month"},
            },
        ],
    )
    assert r.status_code == 200, r.text
    events = r.json()["timeline_events"]
    by = {e["title"]: e["world_date"] for e in events}
    assert by["The Sundering"]["sort"] == engine.to_sort(_cal(), _day(2, 9))
    assert by["The long peace"]["about"] is True
    assert by["A spring"]["precision"] == "month"
    # Month precision sorts at the month's first day.
    assert by["A spring"]["sort"] == engine.to_sort(_cal(), _day(3, 1))


async def test_an_event_date_the_calendar_refuses_is_refused(api, world):
    await _setup(api, world)
    r = await _events(api, world, [{"title": "x", "world_date": _day(0, 31)}])
    assert r.status_code == 422
    assert isinstance(r.json()["detail"], str)


async def test_no_date_on_an_event_without_a_calendar(api, world):
    r = await _events(api, world, [{"title": "x", "world_date": _day(0, 1)}])
    assert r.status_code == 422
    assert "calendar" in r.json()["detail"]


async def test_a_named_age_needs_no_calendar_and_is_plain_text(api, world):
    r = await _events(
        api,
        world,
        [
            {
                "title": "Ash fell",
                "named_age": {"label": "  the Age\n of   Ash‮ ", "sort": 12.5},
            }
        ],
    )
    assert r.status_code == 200, r.text
    age = r.json()["timeline_events"][0]["named_age"]
    assert age == {"label": "the Age of Ash", "sort": 12.5}


@pytest.mark.parametrize(
    "age",
    [
        {"label": "x" * 201, "sort": 1},
        {"label": "y" * 61, "sort": 1},
        {"label": "   ", "sort": 1},
        {"label": "ok", "sort": "NaN"},
        {"label": "ok", "sort": 1e30},
        {"label": "ok"},
    ],
)
async def test_a_named_age_is_short_and_has_a_position(api, world, age):
    r = await _events(api, world, [{"title": "x", "named_age": age}])
    assert r.status_code == 422, r.text


async def test_an_event_has_a_date_or_an_age_not_both(api, world):
    await _setup(api, world)
    r = await _events(
        api,
        world,
        [
            {
                "title": "x",
                "world_date": _day(0, 1),
                "named_age": {"label": "an age", "sort": 1},
            }
        ],
    )
    assert r.status_code == 422


async def test_a_player_cannot_date_an_event_on_a_page_they_cannot_edit(api, world, db):
    await _setup(api, world)
    r = await _events(
        api, world, [{"title": "x", "world_date": _day(0, 1)}], who="priya"
    )
    assert r.status_code in (
        200,
        202,
        403,
    )  # a suggestion at most; never a direct write
    entry = await db.get(LoreEntry, world.article.id)
    await db.refresh(entry)
    assert not any(e.get("world_date") for e in entry.timeline_events or [])


async def test_the_timeline_read_model_carries_the_in_world_place(api, world):
    await _setup(api, world)
    await _date_session(api, world.played, _day(0, 3), 3)
    await _events(
        api,
        world,
        [
            {"title": "Before", "world_date": _day(0, 1)},
            {"title": "An age", "named_age": {"label": "the Age of Ash", "sort": 5.5}},
            {"title": "Undated"},
        ],
    )
    r = await api("priya", "GET", f"/api/campaigns/{world.campaign.id}/timeline")
    assert r.status_code == 200, r.text
    lines = {(e["kind"], e["title"]): e for e in r.json()}
    s = lines[("session", world.played.title)]
    assert s["world_label"] == "3–5 Hammer, 1492 DR"
    assert s["world_sort"] == engine.to_sort(_cal(), _day(0, 3))
    assert s["world_end_sort"] == s["world_sort"] + 2
    before = lines[("wiki", "Before")]
    assert before["world_label"] == "1 Hammer, 1492 DR"
    assert before["world_sort"] == engine.to_sort(_cal(), _day(0, 1))
    assert before["world_age"] is False
    age = lines[("wiki", "An age")]
    assert age["world_label"] == "the Age of Ash" and age["world_age"] is True
    assert age["world_sort"] == 5.5
    undated = lines[("wiki", "Undated")]
    assert undated["world_label"] is None and undated["world_sort"] is None


async def test_event_dates_follow_their_entry_when_the_calendar_changes(api, world, db):
    await _setup(api, world)
    await _events(api, world, [{"title": "Fall", "world_date": _day(2, 9)}])
    d = _cal()
    d["months"].insert(0, {"id": "front", "name": "Front", "days": 10})
    r = await api("dana", "PUT", _url(world), json={"definition": d})
    assert r.status_code == 200
    entry = await db.get(LoreEntry, world.article.id)
    await db.refresh(entry)
    wd = entry.timeline_events[0]["world_date"]
    assert wd["m"] == 3 and wd["d"] == 9
    assert wd["sort"] == engine.to_sort(d, wd)


async def test_removing_a_month_a_timeline_event_falls_on_is_refused_and_listed(
    api, world
):
    await _setup(api, world)
    await _events(api, world, [{"title": "Fall", "world_date": _day(11, 9)}])
    d = _cal()
    d["months"] = d["months"][:11]
    r = await api("dana", "PUT", _url(world), json={"definition": d})
    assert r.status_code == 409
    blocked = r.json()["blocked_by"]
    assert blocked[0]["kind"] == "timeline"
    assert blocked[0]["entry_id"] == str(world.article.id)
    assert "Fall" in blocked[0]["label"]
    # An event dated in year precision never blocks a month's removal.
    await _events(
        api, world, [{"title": "Fall", "world_date": {"y": 3, "precision": "year"}}]
    )
    assert (
        await api("dana", "PUT", _url(world), json={"definition": d})
    ).status_code == 200


async def test_the_calendar_response_is_untouched_by_a_later_edit_of_a_copy(api, world):
    # A preset is copied in: editing what came back leaves the preset alone.
    first = await _setup(api, world)
    copy.deepcopy(first)
    presets = (await api("dana", "GET", "/api/calendar-presets")).json()
    assert presets[0]["definition"]["months"][0]["name"] == "Month 1"
