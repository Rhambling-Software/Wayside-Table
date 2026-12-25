# ruff: noqa: F811
"""Smaller session faults (#1643) and wiki faults (#1651)."""

import asyncio
import base64
import copy
import uuid
from datetime import datetime, time, timedelta, timezone
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.campaign import CampaignMember, MemberRole
from app.models.lore_entry import LoreEntry, LoreReference, LoreType
from app.models.lore_entry_version import LoreEntryVersion
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_attendance import RsvpStatus, SessionAttendance
from app.models.timeslot import TimeSlot
from app.models.user_availability import UserWeeklyAvailability
from app.models.vote import Availability
from app.models.wiki_event import WikiEvent
from app.services import (
    attendance_service,
    availability_service,
    campaign_character_service,
    lore_service,
    session_service,
    vote_service,
    wiki_links,
    wiki_text,
    world_calendar_service,
)
from tests.discussions.world import api, world  # noqa: F401
from tests.test_poll_marker_claims import _Committed
from tests.test_world_calendar_api import _cal, _day, _url

SOON = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(days=9)


@pytest.fixture
def factory(engine):
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


@pytest_asyncio.fixture
async def rows(factory):
    """Rows really in the database, for what one connection sees of another."""
    made = _Committed(factory)
    try:
        yield made
    finally:
        await made.remove()


@pytest.fixture
def quiet(monkeypatch):
    """No notice leaves; what would have been queued is on the mock."""
    sent = AsyncMock()
    monkeypatch.setattr(session_service.Posts, "send", sent)
    return sent


async def _waits(task: asyncio.Task) -> None:
    done, _ = await asyncio.wait({task}, timeout=0.3)
    assert not done, "it did not wait for the other one"


# ── "Everyone has voted" (#1643) ─────────────────────────────────────────────


async def _open_vote(db, campaign, gm_user) -> TimeSlot:
    campaign.vote_notification_mode = "all_voted"
    campaign.guild_id = "g"
    session = Session(
        campaign_id=campaign.id,
        title="S",
        scheduling_mode=SchedulingMode.vote,
        status=SessionStatus.proposed,
        created_by=gm_user.id,
    )
    db.add(session)
    await db.flush()
    slot = TimeSlot(session_id=session.id, proposed_time=SOON)
    db.add(slot)
    await db.flush()
    return slot


async def test_everyone_has_voted_is_sent_once_and_only_for_members(
    db, campaign, gm_user, player_user, admin_user, monkeypatch
):
    queued = AsyncMock()
    monkeypatch.setattr(vote_service, "enqueue", queued)
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    slot = await _open_vote(db, campaign, gm_user)
    session = await db.get(Session, slot.session_id)
    session.updated_at = edited = SOON - timedelta(days=30)
    await db.flush()

    async def vote(user, answer=Availability.yes):
        await vote_service.upsert_vote(db, slot, user.id, answer)
        await vote_service.notify_vote_cast(db, session, voter_name="x")

    # Someone who has left voted, and one of the two members.
    await vote(admin_user)
    await vote(gm_user)
    queued.assert_not_awaited()

    await vote(player_user)
    assert queued.await_count == 1
    await vote(player_user, Availability.no)
    assert queued.await_count == 1

    await db.refresh(session)
    assert session.all_voted_notified_at is not None
    assert session.updated_at == edited


async def test_starting_the_vote_again_lets_the_notice_go_again(
    db, campaign, gm_user, quiet
):
    slot = await _open_vote(db, campaign, gm_user)
    session = await db.get(Session, slot.session_id)
    session.all_voted_notified_at = SOON
    await db.flush()
    await session_service.reopen_session_for_voting(
        db, session, [SOON, SOON + timedelta(days=1)]
    )
    assert session.all_voted_notified_at is None


# ── A session's next status (#1643) ──────────────────────────────────────────


async def test_a_played_session_is_not_canceled(db, campaign, gm_user, quiet):
    session = Session(
        campaign_id=campaign.id,
        title="S",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        confirmed_time=SOON,
        created_by=gm_user.id,
    )
    db.add(session)
    await db.flush()
    with pytest.raises(ValueError, match="has been played"):
        await session_service.cancel_session(db, session)
    assert session.status == SessionStatus.completed
    quiet.assert_not_awaited()


CHANGES = {
    "confirm": (
        SessionStatus.proposed,
        SessionStatus.confirmed,
        lambda db, s: session_service.confirm_session(db, s, None),
    ),
    "cancel": (
        SessionStatus.confirmed,
        SessionStatus.cancelled,
        session_service.cancel_session,
    ),
    "complete": (
        SessionStatus.confirmed,
        SessionStatus.completed,
        session_service.complete_session,
    ),
    "uncomplete": (
        SessionStatus.completed,
        SessionStatus.confirmed,
        session_service.uncomplete_session,
    ),
    "uncancel": (
        SessionStatus.cancelled,
        SessionStatus.confirmed,
        session_service.uncancel_session,
    ),
    "reopen": (
        SessionStatus.confirmed,
        SessionStatus.cancelled,
        lambda db, s: session_service.reopen_session_for_voting(
            db, s, [SOON, SOON + timedelta(days=1)]
        ),
    ),
}


@pytest.mark.parametrize("change", CHANGES)
async def test_the_second_of_two_changes_at_once_sees_the_first(
    rows, factory, quiet, change
):
    was, became, act = CHANGES[change]
    gm_id = await rows.user("Dana")
    campaign_id = await rows.campaign(gm_id)
    session_id = await rows.session(campaign_id, gm_id, "S", SOON)
    async with factory() as db:
        session = await db.get(Session, session_id)
        session.status = was
        session.scheduling_mode = SchedulingMode.tentative
        db.add(TimeSlot(session_id=session_id, proposed_time=SOON))
        await db.commit()

    async with factory() as first, factory() as second:
        stale = await session_service.get_session_with_slots(second, session_id)
        assert stale.status == was
        await first.execute(
            update(Session).where(Session.id == session_id).values(status=became)
        )
        waiting = asyncio.create_task(act(second, stale))
        await _waits(waiting)
        await first.commit()
        with pytest.raises(ValueError):
            await asyncio.wait_for(waiting, 10)
    quiet.assert_not_awaited()


async def test_two_first_answers_at_once_make_one_row(rows, factory):
    gm_id = await rows.user("Dana")
    campaign_id = await rows.campaign(gm_id)
    session_id = await rows.session(campaign_id, gm_id, "S", SOON)
    async with factory() as first, factory() as second:
        await attendance_service._get_or_create_row(first, session_id, gm_id)
        waiting = asyncio.create_task(
            attendance_service.upsert_rsvp(second, session_id, gm_id, RsvpStatus.yes)
        )
        await _waits(waiting)
        await first.commit()
        assert (await asyncio.wait_for(waiting, 10)).rsvp_status == RsvpStatus.yes
        count = await second.scalar(
            select(func.count()).where(SessionAttendance.session_id == session_id)
        )
        assert count == 1


# ── Playing past midnight (#1643) ────────────────────────────────────────────


@pytest.mark.parametrize(
    "day, hour, minute, free",
    [
        (4, 19, 59, False),
        (4, 20, 0, True),
        (4, 23, 59, True),
        (5, 0, 0, True),
        (5, 1, 0, True),
        (5, 1, 1, False),
        (4, 0, 30, False),
        (5, 21, 0, False),
    ],
)
def test_a_weekly_time_past_midnight(day, hour, minute, free):
    window = UserWeeklyAvailability(
        weekday=4, start_time=time(20), end_time=time(1)
    )  # Friday 20:00 to Saturday 01:00
    at = datetime(2026, 12, 21 + day, hour, minute, tzinfo=timezone.utc)
    verdict = availability_service.verdict_for_user("UTC", [window], [], at)
    assert (verdict == availability_service.AVAILABLE) is free


def test_a_time_on_sunday_night_runs_into_monday():
    window = UserWeeklyAvailability(weekday=6, start_time=time(20), end_time=time(1))
    at = datetime(2026, 12, 28, 0, 30, tzinfo=timezone.utc)
    assert (
        availability_service.verdict_for_user("UTC", [window], [], at)
        == availability_service.AVAILABLE
    )


async def test_a_time_past_midnight_is_saved_and_one_with_no_length_is_not(gm_client):
    late = {"weekday": 5, "start_time": "20:00:00", "end_time": "01:00:00"}
    r = await gm_client.put("/api/me/availability", json={"windows": [late]})
    assert (r.status_code, r.json()["windows"]) == (200, [late])
    r = await gm_client.put(
        "/api/me/availability", json={"windows": [{**late, "end_time": "20:00:00"}]}
    )
    assert r.status_code == 422


# ── The calendar and the pages' old versions (#1651) ─────────────────────────


def _with_first_month(defn: dict) -> dict:
    out = copy.deepcopy(defn)
    out["months"].insert(0, {"id": "newmonth", "name": "Dawn", "days": 30})
    return out


async def _old_version(db, world, *dates) -> LoreEntryVersion:
    """A page whose old version names these days, and which now names none."""
    defn = await world_calendar_service.get_definition(db, world.campaign.id)
    page = await lore_service.create_lore_entry(
        db,
        world.campaign.id,
        world.id("dana"),
        LoreType.concept,
        "The flood",
        "Text.",
        linked_session_id=None,
    )
    page.timeline_events = [
        {
            "id": str(i),
            "title": f"Event {i}",
            "world_date": world_calendar_service.event_date(defn, d),
        }
        for i, d in enumerate(dates)
    ]
    await db.flush()
    await lore_service.update_lore_entry(
        db, page, {"timeline_events": []}, editor_id=world.id("dana")
    )
    return (
        await db.scalars(
            select(LoreEntryVersion).where(LoreEntryVersion.lore_entry_id == page.id)
        )
    ).one()


async def test_an_old_version_keeps_the_day_it_named(api, world, db):
    defn = _cal()
    r = await api("dana", "PUT", _url(world), json={"definition": defn})
    assert r.status_code == 200, r.text
    version = await _old_version(db, world, _day(2, 5), _day(1, 7))
    before = copy.deepcopy(version.timeline_events)

    # A month added before them, and the month of the second one taken away.
    changed = _with_first_month(r.json()["definition"])
    del changed["months"][2]
    r = await api("dana", "PUT", _url(world), json={"definition": changed})
    assert r.status_code == 200, r.text

    await db.refresh(version)
    kept, gone = version.timeline_events
    saved = await world_calendar_service.get_definition(db, world.campaign.id)
    assert kept["world_date"]["d"] == 5
    assert (
        saved["months"][kept["world_date"]["m"]]["name"]
        == (defn["months"][before[0]["world_date"]["m"]]["name"])
    )
    assert kept["world_date"] == world_calendar_service.event_date(
        saved, kept["world_date"]
    )
    assert "world_date" not in gone
    assert gone["title"] == "Event 1"
    assert defn["months"][1]["name"] in gone["named_age"]["label"]
    assert gone["named_age"]["sort"] == before[1]["world_date"]["sort"]


async def test_an_old_version_keeps_its_date_in_words_without_a_calendar(
    api, world, db
):
    r = await api("dana", "PUT", _url(world), json={"definition": _cal()})
    assert r.status_code == 200, r.text
    version = await _old_version(db, world, _day(1, 7))
    assert await world_calendar_service.delete_calendar(db, world.campaign.id)
    await db.refresh(version)
    [event] = version.timeline_events
    assert "world_date" not in event
    assert "Alturiak" in event["named_age"]["label"]


@pytest.mark.parametrize("first_ever", [False, True])
async def test_the_second_of_two_calendar_saves_at_once_is_refused(
    rows, factory, first_ever
):
    gm_id = await rows.user("Dana")
    campaign_id = await rows.campaign(gm_id)

    def save(db, name, revision):
        return world_calendar_service.save_calendar(
            db,
            campaign_id,
            _cal(name),
            source="custom",
            user_id=gm_id,
            expected_revision=revision,
        )

    revision = None
    if not first_ever:
        async with factory() as db:
            revision = (await save(db, "Start", None)).revision
            await db.commit()
    async with factory() as first, factory() as second:
        # Both have read it before either saves.
        await world_calendar_service.get_calendar(second, campaign_id)
        await save(first, "Dana's", revision)
        waiting = asyncio.create_task(save(second, "Joss's", revision))
        await _waits(waiting)
        await first.commit()
        with pytest.raises(ValueError, match="changed since you opened it"):
            await asyncio.wait_for(waiting, 10)


# ── Names, recent changes and odd text (#1651) ───────────────────────────────


async def test_a_character_cannot_be_renamed_to_another_players(
    db, campaign, gm_user, player_user
):
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    await db.flush()
    make = campaign_character_service.create_character
    wren = await make(db, campaign.id, gm_user.id, name="Wren Halloway")
    ossian = await make(db, campaign.id, player_user.id, name="Ossian Vale")
    page = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.concept,
        title="Kept",
        body=":::for Ossian Vale\nPriya only.\n:::",
        created_by=gm_user.id,
    )
    db.add(page)
    await db.flush()

    rename = campaign_character_service.update_character
    with pytest.raises(ValueError, match="already called wren  halloway"):
        await rename(db, ossian, fields={"name": "wren  halloway"})
    assert ossian.name == "Ossian Vale"
    # The blocks stay too, whoever asks for them to be renamed.
    assert not await wiki_links.rename_character_in_blocks(
        db, campaign.id, ossian.id, "Ossian Vale", "Wren Halloway"
    )
    assert "Ossian Vale" in page.body

    # Two that share a name already can still be told apart, and another
    # capital is not another name.
    wren.name = "Ossian Vale"
    await db.flush()
    await rename(db, ossian, fields={"name": "ossian vale"})
    await rename(db, wren, fields={"name": "Wren"})


async def test_recent_changes_pages_through_everything(api, world, db):
    for i in range(7):
        await lore_service.create_lore_entry(
            db,
            world.campaign.id,
            world.id("dana"),
            LoreType.concept,
            f"Page {i}",
            "Text.",
            linked_session_id=None,
        )
    # Some made at the same moment.
    await db.execute(
        update(WikiEvent)
        .where(WikiEvent.campaign_id == world.campaign.id)
        .values(created_at=SOON)
    )
    await db.flush()
    url = f"/api/campaigns/{world.campaign.id}/wiki/recent"
    whole = [i["id"] for i in (await api("ade", "GET", url)).json()["items"]]
    assert len(whole) >= 7

    seen, cursor = [], ""
    for _ in range(len(whole)):
        r = await api("ade", "GET", f"{url}?limit=3{cursor}")
        seen += [i["id"] for i in r.json()["items"]]
        if r.json()["next_cursor"] is None:
            break
        cursor = f"&cursor={r.json()['next_cursor']}"
    assert seen == whole

    naive = f"2026-12-25T00:00:00 {uuid.uuid4()}".encode()
    no_zone = base64.urlsafe_b64encode(naive).decode().rstrip("=")
    for bad in ("nonsense", "MjAyNi0xMi0yNQ", no_zone):
        assert (await api("ade", "GET", f"{url}?cursor={bad}")).status_code == 422


async def test_recent_changes_goes_on_past_the_ones_nobody_may_see(
    api, world, db, monkeypatch
):
    from app.services import wiki_feed

    page = await lore_service.create_lore_entry(
        db,
        world.campaign.id,
        world.id("dana"),
        LoreType.concept,
        "The well",
        "Public.",
        linked_session_id=None,
    )
    for i in range(3):
        await lore_service.update_lore_entry(
            db,
            page,
            {"body": f"Public.\n\n:::gm\nSecret {i}.\n:::"},
            editor_id=world.id("dana"),
        )
    # In the order they were made, whatever this transaction's clock says.
    events = await db.scalars(
        select(WikiEvent).where(WikiEvent.lore_entry_id == page.id)
    )
    for event in events:
        event.created_at = SOON - timedelta(days=event.kind == "created")
    await db.flush()
    monkeypatch.setattr(wiki_feed, "_CANDIDATE_LIMIT", 3)
    url = f"/api/campaigns/{world.campaign.id}/wiki/recent"
    first = (await api("ade", "GET", url)).json()
    assert first["items"] == []
    then = (await api("ade", "GET", f"{url}?cursor={first['next_cursor']}")).json()
    assert "The well" in [i["title"] for i in then["items"]]


@pytest.mark.parametrize(
    "time_text, seconds",
    [("90", 90), ("1:01:01", 3661), (str(2**31 - 1), 2**31 - 1)]
    + [
        (t, None)
        for t in (str(2**31), "9" * 30, "999999999:00:00", "9" * 30 + ":00:00")
    ],
)
def test_a_footnotes_time_fits(time_text, seconds):
    assert wiki_links._seconds(time_text) == seconds


async def test_odd_text_in_a_page_does_not_fail_the_save(api, world, db):
    lore = f"/api/campaigns/{world.campaign.id}/lore"
    body = f"A claim.[^1]\0\n\n[^1]: session:{uuid.uuid4()}@99999999999"
    r = await api(
        "dana", "POST", lore, json={"entry_type": "concept", "title": "P", "body": body}
    )
    assert r.status_code == 201, r.text
    entry_id = r.json()["id"]
    page = await db.get(LoreEntry, uuid.UUID(entry_id))
    assert page.body == body.replace("\0", "")
    assert (
        await db.scalar(
            select(LoreReference.at_seconds).where(
                LoreReference.lore_entry_id == page.id
            )
        )
    ) is None

    r = await api("dana", "PATCH", f"{lore}/{entry_id}", json={"body": "New\0 text."})
    assert (r.status_code, r.json()["body"]) == (200, "New text.")

    # Anywhere else it is refused, with the reason.
    r = await api("dana", "PATCH", f"{lore}/{entry_id}", json={"title": "P\0Q"})
    assert r.status_code == 422, r.text
    assert "hidden character" in r.json()["detail"]


def test_normalising_drops_nul():
    assert wiki_text.normalise("a\0b\r\nc\rd") == "ab\nc\nd"


async def test_any_other_database_error_is_still_a_server_error():
    from types import SimpleNamespace

    from sqlalchemy.exc import DBAPIError

    from app.main import unstorable_text_handler

    clash = DBAPIError("INSERT", {}, SimpleNamespace(sqlstate="23505"))
    with pytest.raises(DBAPIError):
        await unstorable_text_handler(None, clash)
