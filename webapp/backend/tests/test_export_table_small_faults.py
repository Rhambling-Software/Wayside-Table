# ruff: noqa: F811
"""Smaller faults in the export (#1657) and at the table (#1665)."""

import asyncio
import json
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import limiter
from app.models.discussion import DiscussionPost, DiscussionRead, DiscussionThread
from app.models.lore_entry import LoreEntry, LoreEntryAlias, LoreReference, LoreType
from app.models.prep_item import PrepItem
from app.models.prep_sheet import PrepSheet
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.shelf_card import ShelfCard
from app.models.shelf_pin import ShelfPin
from app.schemas.prep import PrepItemCreate
from app.services import (
    discussion_service,
    party_service,
    prep_service,
    setup_archive,
    shelf_service,
    wiki_links,
)
from tests.discussions.world import api, world  # noqa: F401
from tests.export.test_export_bin import _export, _import
from tests.test_poll_marker_claims import _Committed
from tests.test_shelf_card_kinds import _add_rule, _rule
from tests.test_shelf_copies import _add, _another
from tests.test_shelf_removal import _add_lore, _entry, _shelf_url, _three_sessions

NOW = datetime(2026, 12, 25, 12, tzinfo=timezone.utc)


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


async def _waits(task: asyncio.Task) -> None:
    done, _ = await asyncio.wait({task}, timeout=0.3)
    assert not done, "it did not wait for the other one"


# ── The export (#1657) ───────────────────────────────────────────────────────


async def test_a_former_names_people_stay_out_of_the_export(api, world, db):
    page = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=LoreType.npc,
        title="Pike",
        body="Text.",
    )
    db.add(page)
    await db.flush()
    who = str(world.id("priya"))
    kinds = {
        "Kept": {"kind": "table"},
        "Theirs": {"kind": "chosen", "people": [{"user_id": who}]},
        "Party": {"kind": "party"},
        "Other party": {"kind": "party", "party_id": str(uuid.uuid4())},
        "Hidden": None,
    }
    for name, audience in kinds.items():
        db.add(
            LoreEntryAlias(
                lore_entry_id=page.id, alias=name, kind="former", audience=audience
            )
        )
    await db.flush()

    content, archive, data = await _export(api, world)
    assert who not in archive.read("data.json").decode()

    async def came_in(file):
        new = await _import(api, file)
        return dict(
            (
                await db.execute(
                    select(LoreEntryAlias.alias, LoreEntryAlias.audience)
                    .join(LoreEntry, LoreEntry.id == LoreEntryAlias.lore_entry_id)
                    .where(LoreEntry.campaign_id == new)
                )
            ).all()
        )

    narrowed = {
        "Kept": {"kind": "table"},
        "Theirs": {"kind": "gm"},
        "Party": {"kind": "party"},
        "Other party": {"kind": "gm"},
        "Hidden": None,
    }
    assert await came_in(content) == narrowed
    # A file from before, with the ids in it.
    from tests.export.test_export_bin import _zip

    [entry] = [e for e in data["lore_entries"] if e["title"] == "Pike"]
    for alias in entry["aliases"]:
        alias["audience"] = kinds[alias["alias"]]
    assert await came_in(_zip(data)) == narrowed


async def test_a_pages_citations_follow_what_they_cite(api, world, db):
    thread = await api.start(
        "dana",
        kind="question",
        title="Which landing?",
        body="?",
        audience={"kind": "table"},
    )
    reply = await api.reply("dana", thread["id"], "The ferry.")
    session = Session(
        campaign_id=world.campaign.id,
        title="Slack water",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        confirmed_time=NOW,
        created_by=world.id("dana"),
    )
    db.add(session)
    await db.flush()
    gone = uuid.uuid4()
    code = f"```\n[^9]: session:{session.id}\n```"
    db.add(
        LoreEntry(
            campaign_id=world.campaign.id,
            entry_type=LoreType.concept,
            title="Cited",
            body=(
                f"A.[^1] B.[^2] C.[^3] D.[^4]\n\n"
                f"[^1]: session:{session.id}@0:42:10 At the ferry\n"
                f"[^2]: thread:{thread['id']}\n[^3]: post:{reply['id']}\n"
                f"[^4]: session:{gone} An old one\n[^5]: session:{gone}\n{code}"
            ),
        )
    )
    await db.flush()
    content, _archive, _data = await _export(api, world)
    new = await _import(api, content)

    page = await db.scalar(
        select(LoreEntry).where(
            LoreEntry.campaign_id == new, LoreEntry.title == "Cited"
        )
    )
    s, t, p = [
        await db.scalar(q)
        for q in (
            select(Session.id).where(
                Session.campaign_id == new, Session.title == "Slack water"
            ),
            select(DiscussionThread.id).where(DiscussionThread.campaign_id == new),
            select(DiscussionPost.id)
            .join(DiscussionThread, DiscussionThread.id == DiscussionPost.thread_id)
            .where(DiscussionThread.campaign_id == new, DiscussionPost.body != "?"),
        )
    ]
    assert page.body.split("\n\n", 1)[1] == (
        f"[^1]: session:{s}@0:42:10 At the ferry\n[^2]: thread:{t}\n[^3]: post:{p}\n"
        f"[^4]: An old one\n[^5]: A reference that was not copied.\n{code}"
    )
    targets = set(
        await db.scalars(
            select(LoreReference.target_id).where(
                LoreReference.lore_entry_id == page.id,
                LoreReference.target_id.is_not(None),
            )
        )
    )
    assert targets == {s, t, p}


def test_moving_footnotes_leaves_the_rest_alone():
    text = "A.[^1]\r\n\r\n[^1]: https://example.com a source\r\n"
    assert wiki_links.move_footnotes(text, {}) == text
    assert wiki_links.move_footnotes("none", {}) == "none"


async def test_the_readable_pages_say_who_can_read_a_fact(api, world, db):
    def item(i, audience=None, **more):
        extra = {"audience": audience} if audience else {}
        return {"id": str(i), **extra, **more}

    who = {"kind": "chosen", "people": [{"user_id": str(world.id("priya"))}]}
    db.add(
        LoreEntry(
            campaign_id=world.campaign.id,
            entry_type=LoreType.npc,
            title="Pike",
            body="Text.",
            sidebar_fields=[
                item(1, {"kind": "gm"}, label="One", value="1"),
                item(2, {"kind": "table"}, label="Two", value="2"),
                item(3, who, label="Three", value="3"),
                item(4, {"kind": "party"}, label="Four", value="4"),
                item(5, label="Five", value="5", visibility="gm"),
                item(6, label="Six", value="6"),
                item(8, label="Eight", value="8", visibility="player_private"),
            ],
            timeline_events=[item(7, {"kind": "gm"}, title="Seven")],
        )
    )
    await db.flush()
    _content, archive, _data = await _export(api, world)
    [name] = [n for n in archive.namelist() if n.lower().endswith("pike.md")]
    lines = archive.read(name).decode().split("\n")

    def after(start):
        i = next(i for i, line in enumerate(lines) if line.startswith(start))
        return lines[i + 1]

    assert after("- **One:**") == "  - Visibility: GMs only"
    assert after("- **Two:**").startswith("- **Three:**")
    assert after("- **Three:**") == "  - Visibility: chosen people and the GMs"
    assert after("- **Four:**") == "  - Visibility: a party and the GMs"
    assert after("- **Five:**") == "  - Visibility: GMs only"
    assert "Visibility" not in after("- **Six:**")
    assert after("- **Eight:**") == "  - Visibility: chosen people and the GMs"
    assert after("- **Seven**") == "  - Visibility: GMs only"


@pytest.mark.parametrize(
    "line, copied",
    [
        ("    - ask [[Odile]] about it", "    - ask Odile about it"),
        ("    - see ![[Map]] and [[Odile]]", "    - see and Odile"),
        ("    ![[Map]] text", "    text"),
        ("- two  spaces [[Odile]]  kept", "- two  spaces Odile  kept"),
        ("a![[Map]] b", "a b"),
    ],
)
def test_copying_a_page_keeps_its_indents(line, copied):
    text = f"![[Map]]\n{line}"
    out = setup_archive.delink(text, set(), {"map", "odile"})
    assert out.split("\n")[1] == copied


# ── Cards (#1665) ────────────────────────────────────────────────────────────


async def test_two_first_looks_at_a_shelf_add_a_carried_card_once(rows, factory):
    gm_id = await rows.user("Dana")
    campaign_id = await rows.campaign(gm_id)
    first_id = await rows.session(campaign_id, gm_id, "One", NOW)
    second_id = await rows.session(campaign_id, gm_id, "Two", NOW + timedelta(days=7))
    async with factory() as db:
        db.add(
            ShelfPin(
                campaign_id=campaign_id,
                card_kind="note",
                snapshot={"title": "Tides"},
                start_session_id=first_id,
                shelf_start_session_id=first_id,
                created_by=gm_id,
            )
        )
        await db.commit()
    async with factory() as holder, factory() as a, factory() as b:
        await holder.get(Session, second_id, with_for_update=True)
        looks = [
            asyncio.create_task(
                shelf_service.reconcile_pins(db, await db.get(Session, second_id))
            )
            for db in (a, b)
        ]
        # Both have read the empty shelf before either adds to it.
        for look in looks:
            await _waits(look)
        await holder.rollback()
        await asyncio.wait_for(asyncio.gather(*looks), 10)
        count = await a.scalar(
            select(func.count())
            .select_from(ShelfCard)
            .where(ShelfCard.session_id == second_id)
        )
    assert count == 1


async def test_copied_cards_keep_what_is_in_the_wiki_already_and_every_copy(
    gm_client, db, campaign, gm_user
):
    first, second, _third = await _three_sessions(db, campaign, gm_user)
    entry = await _entry(db, campaign, gm_user, "Pike")
    card = await _add_lore(gm_client, first, entry)
    goblin = await _rule(db, name="Goblin", slug="goblin", kind="creature")
    for _ in range(3):
        await _add(gm_client, first, _another(goblin))
    # One is on the other shelf already.
    await _add(gm_client, second, _add_rule(goblin))
    row = await db.get(ShelfCard, uuid.UUID(card["id"]))
    row.tonight_notes = "Paid twice."
    await shelf_service.harvest_notes_on_complete(db, first)
    await db.flush()

    r = await gm_client.post(f"{_shelf_url(second)}/copy-from/{first.id}")
    assert r.status_code == 200, r.text
    copies = [c for c in r.json() if c["reference_entry_id"] == str(goblin.id)]
    assert sorted(c["copy_number"] for c in copies) == [1, 2, 3]
    [pike] = [c for c in r.json() if c["lore_entry_id"] == str(entry.id)]
    assert pike["tonight_notes"] == "Paid twice."

    await shelf_service.harvest_notes_on_complete(db, second)
    await db.refresh(entry)
    assert entry.body.count("Paid twice.") == 1


async def test_a_reputation_change_needs_a_level(db, campaign):
    change = SimpleNamespace(campaign_id=campaign.id)
    with pytest.raises(party_service.PartyError):
        await party_service.update_change(db, change, {"level_position": None})


# ── Prep (#1665) ─────────────────────────────────────────────────────────────


def _item(campaign_id, session_id, **more) -> PrepItem:
    return PrepItem(
        campaign_id=campaign_id,
        session_id=session_id,
        section="wiki",
        kind="note",
        snapshot={"title": "Tides"},
        sort=0,
        **more,
    )


async def test_the_second_of_two_moves_at_once_is_refused(rows, factory):
    gm_id = await rows.user("Dana")
    campaign_id = await rows.campaign(gm_id)
    ids = [await rows.session(campaign_id, gm_id, t, NOW) for t in ("One", "Two")]
    async with factory() as db:
        item = _item(campaign_id, None)
        db.add(item)
        await db.commit()
    async with factory() as a, factory() as b:
        mine, theirs = [await db.get(PrepItem, item.id) for db in (a, b)]
        await a.refresh(mine, with_for_update=True)
        waiting = asyncio.create_task(
            prep_service.move_item(b, theirs, await b.get(Session, ids[1]))
        )
        await _waits(waiting)
        await prep_service.move_item(a, mine, await a.get(Session, ids[0]))
        with pytest.raises(prep_service.Refused):
            await asyncio.wait_for(waiting, 10)


async def test_two_pins_at_once_make_one(rows, factory):
    gm_id = await rows.user("Dana")
    campaign_id = await rows.campaign(gm_id)
    session_id = await rows.session(campaign_id, gm_id, "One", NOW)
    async with factory() as db:
        item = _item(campaign_id, session_id)
        db.add(item)
        await db.commit()
    async with factory() as a, factory() as b:
        mine, theirs = [await db.get(PrepItem, item.id) for db in (a, b)]
        await a.refresh(mine, with_for_update=True)
        waiting = asyncio.create_task(prep_service.pin_item(b, theirs, gm_id))
        await _waits(waiting)
        await prep_service.pin_item(a, mine, gm_id)
        await asyncio.wait_for(waiting, 10)
        pins = await a.scalar(
            select(func.count())
            .select_from(ShelfPin)
            .where(ShelfPin.campaign_id == campaign_id)
        )
    assert pins == 1


async def test_a_double_click_on_insert_makes_one_item(rows, factory):
    gm_id = await rows.user("Dana")
    campaign_id = await rows.campaign(gm_id)
    session_id = await rows.session(campaign_id, gm_id, "One", NOW)
    async with factory() as db:
        page = LoreEntry(
            campaign_id=campaign_id, entry_type=LoreType.npc, title="Pike", body="T"
        )
        db.add(page)
        await db.commit()

    async def insert():
        async with factory() as db:
            payload = PrepItemCreate(kind="lore", lore_entry_id=page.id)
            made = await prep_service.insert_item(
                db, campaign_id, session_id, payload, gm_id
            )
            return made.id

    got = await asyncio.wait_for(asyncio.gather(*(insert() for _ in range(4))), 20)
    assert len(set(got)) == 1


@pytest.mark.parametrize("by", ["item", "sheet"])
async def test_pinning_again_never_leaves_two_open_pins(db, campaign, gm_user, by):
    first, second, _third = await _three_sessions(db, campaign, gm_user)
    entry = await _entry(db, campaign, gm_user, "Pike")

    def pin(**more):
        return ShelfPin(
            campaign_id=campaign.id,
            card_kind="lore",
            lore_entry_id=entry.id,
            snapshot={},
            start_session_id=first.id,
            created_by=gm_user.id,
            **more,
        )

    ended, open_ = pin(end_session_id=second.id), pin()
    db.add_all([ended, open_])
    await db.flush()
    item = _item(campaign.id, second.id, lore_entry_id=entry.id, pin_id=ended.id)
    db.add(item)
    await db.flush()

    async def again():
        if by == "item":
            await prep_service.pin_item(db, item, gm_user.id)
        else:
            await prep_service.pin_again_on_sheet(db, second, ended.id)

    await again()
    assert ended.end_session_id == second.id
    if by == "item":
        assert item.pin_id == open_.id
    # With the other one over, it is the pin again.
    open_.end_session_id = first.id
    item.pin_id = ended.id
    await db.flush()
    await again()
    assert ended.end_session_id is None


async def test_a_plans_part_reaches_the_shelf_in_one_commit(
    db, campaign, gm_user, monkeypatch
):
    first, *_ = await _three_sessions(db, campaign, gm_user)
    sheet = PrepSheet(
        campaign_id=campaign.id,
        session_id=first.id,
        plan={"scenes": [{"text": "The ferry is stuck."}]},
    )
    db.add(sheet)
    await db.flush()
    seen = []
    commit = db.commit

    async def counted():
        seen.append(bool(sheet.plan["scenes"][0].get("shelf_card_id")))
        await commit()

    monkeypatch.setattr(db, "commit", counted)
    await prep_service.plan_part_to_shelf(db, first, "scenes", 0, None, gm_user.id)
    assert seen == [True]


# ── Discussions (#1665) ──────────────────────────────────────────────────────


async def _thread_row(db, thread) -> DiscussionThread:
    return await db.scalar(
        select(DiscussionThread)
        .where(DiscussionThread.id == uuid.UUID(thread["id"]))
        .execution_options(populate_existing=True)
    )


async def _start(api):
    return await api.start(
        "priya",
        kind="question",
        title="Which landing?",
        body="?",
        audience={"kind": "table"},
    )


async def test_a_private_note_does_not_move_the_thread(api, db):
    thread = await _start(api)
    at = (await _thread_row(db, thread)).last_post_at
    await api.reply("dana", thread["id"], "Between us.", audience={"kind": "gm"})
    assert (await _thread_row(db, thread)).last_post_at == at
    await api.reply("dana", thread["id"], "For everyone.")
    assert (await _thread_row(db, thread)).last_post_at > at


async def test_deleting_the_newest_post_puts_the_thread_back(api, db):
    thread = await _start(api)
    await api.reply("dana", thread["id"], "One.")
    at = (await _thread_row(db, thread)).last_post_at
    await api.reply("dana", thread["id"], "A note.", audience={"kind": "gm"})
    last = await api.reply("dana", thread["id"], "Two.")
    r = await api("dana", "DELETE", f"/api/discussion-posts/{last['id']}")
    assert r.status_code in (200, 204), r.text
    assert (await _thread_row(db, thread)).last_post_at == at


async def test_reading_a_thread_leaves_what_came_after_unread(api, db, world):
    thread = await _start(api)
    shown = (await api("marcus", "GET", f"/api/discussions/{thread['id']}")).json()
    last_shown = shown["posts"][-1]["created_at"]
    await api.reply("dana", thread["id"], "Just now.")
    url = f"/api/discussions/{thread['id']}/read"

    async def read(**kwargs):
        r = await api("marcus", "POST", url, **kwargs)
        assert r.status_code == 204, r.text
        return await db.scalar(
            select(DiscussionRead.read_at).where(
                DiscussionRead.user_id == world.id("marcus"),
                DiscussionRead.thread_id == uuid.UUID(thread["id"]),
            )
        )

    when = await read(json={"up_to": last_shown})
    assert when == datetime.fromisoformat(last_shown)
    now = await read()  # A page from before this sends nothing.
    assert now > when
    # Never back, and never ahead of the clock.
    assert await read(json={"up_to": last_shown}) == now
    ahead = await read(json={"up_to": "2099-01-01T00:00:00Z"})
    assert now <= ahead < datetime(2099, 1, 1, tzinfo=timezone.utc)
    r = await api("marcus", "POST", url, json={"up_to": "2026-01-01T00:00:00"})
    assert r.status_code == 422


async def test_making_canon_holds_the_post_and_saves_once(api, db, monkeypatch):
    thread = await _start(api)
    reply = await api.reply("dana", thread["id"], "The ferry.")
    r = await api(
        "priya",
        "POST",
        f"/api/discussions/{thread['id']}/answer",
        json={"post_id": reply["id"]},
    )
    assert r.status_code == 200
    held = []
    refresh = db.refresh

    async def watched(obj, *args, **kwargs):
        if isinstance(obj, DiscussionPost) and kwargs.get("with_for_update"):
            held.append("held")
        await refresh(obj, *args, **kwargs)

    commit = db.commit

    async def counted():
        held.append("saved")
        await commit()

    told = []

    async def summary(entry):
        told.append(entry.id)

    monkeypatch.setattr(db, "refresh", watched)
    monkeypatch.setattr(db, "commit", counted)
    monkeypatch.setattr(
        discussion_service.telling, "replied", None
    )  # nothing is told here
    from app.services import lore_service

    monkeypatch.setattr(lore_service, "enqueue_lore_entry_summary", summary)
    r = await api(
        "dana",
        "POST",
        f"/api/discussion-posts/{reply['id']}/canon",
        json={"target": "new", "title": "The landing", "entry_type": "concept"},
    )
    assert r.status_code == 201, r.text
    assert held == ["held", "saved"]
    assert told == [uuid.UUID(r.json()["lore_entry_id"])]


# ── The limit on private messages (#1665) ────────────────────────────────────


def _request(body: bytes | None):
    request = SimpleNamespace(client=SimpleNamespace(host="10.0.0.9"), headers={})
    if body is not None:
        request._body = body
    return request


def test_each_discord_person_has_their_own_limit():
    def key(sender):
        body = json.dumps({"discord_user_id": sender, "text": "x"}).encode()
        return limiter.get_discord_sender_key(_request(body))

    assert key("111") == key("111") != key("222")
    # The key is written to the log when the limit is reached.
    import hashlib

    for plain in (b"111", b"discord:111"):
        assert hashlib.sha256(plain).hexdigest()[:32] not in key("111")
    assert "111" not in key("111")[:12]
    for odd in (None, b"", b"[]", b"{}"):
        assert limiter.get_discord_sender_key(_request(odd)) == "10.0.0.9"


async def test_the_limit_reads_who_a_bot_request_is_for(bot_client, monkeypatch):
    from app.limiter import limiter as shared

    monkeypatch.setattr(shared, "enabled", True)
    shared.reset()

    async def send(who):
        r = await bot_client.post(
            "/api/bot/safety/submissions", json={"discord_user_id": who, "text": "x"}
        )
        return r.status_code

    try:
        assert {await send("one") for _ in range(30)} == {404}
        assert await send("one") == 429
        assert await send("two") == 404
    finally:
        shared.reset()
