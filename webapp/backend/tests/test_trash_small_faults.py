"""Deleting accounts, sessions and pages: the smaller faults (#1585, #1593,
#1599), and two notes saved at once (#1663)."""

import asyncio
import uuid
from datetime import date, datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.foundry import FoundryUser, FoundryWorld
from app.models.loot import GoldLedgerEntry, LootEntry
from app.models.party import LootCustody
from app.models.lore_entry import LoreEntry, LoreRelationship, LoreType
from app.models.party import PartyMember
from app.models.safety import SafetySubmission
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_attendance import SessionAttendance
from app.models.user import User
from app.routers import sessions as session_routes
from app.services import (
    account_deletion_service,
    campaign_character_service,
    foundry_ledger,
    foundry_members,
    lore_service,
    loot_service,
    party_service,
    relationship_service,
    safety_service,
    session_deletion,
    session_note_service,
    shelf_service,
    user_service,
    world_calendar_service,
)
from tests.test_poll_marker_claims import _Committed
from tests.test_shelf_removal import (
    _add_lore,
    _entry,
    _shelf,
    _shelf_url,
    _three_sessions,
)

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


# ── Accounts (#1585) ─────────────────────────────────────────────────────────


async def test_two_administrators_leaving_are_counted_one_after_the_other(
    rows, factory
):
    for name in ("Dana", "Priya"):
        uid = await rows.user(name)
        async with factory() as db:
            (await db.get(User, uid)).is_admin = True
            await db.commit()
    async with factory() as first, factory() as second:
        before = await user_service.count_admins(first, lock=True)
        waiting = asyncio.create_task(user_service.count_admins(second, lock=True))
        done, _ = await asyncio.wait({waiting}, timeout=0.3)
        assert not done
        (await first.get(User, uid)).is_admin = False
        await first.commit()
        assert await asyncio.wait_for(waiting, 10) == before - 1


async def test_a_deleted_account_is_forgotten_in_every_campaign(
    db, campaign, gm_user, player_user
):
    world = FoundryWorld(
        campaign_id=campaign.id,
        world_id="w",
        world_title="W",
        system_id="pf2e",
        system_version="1",
        core_version="14",
        module_version="1",
    )
    db.add(world)
    await db.flush()
    pid = str(player_user.id)
    for name, extra in (
        ("theirs", {"member_user_id": player_user.id, "link_source": "gm"}),
        ("maybe", {"erasure_member_user_ids": [pid, str(gm_user.id)]}),
    ):
        db.add(
            FoundryUser(
                campaign_id=campaign.id,
                world_id=world.id,
                user_id=name,
                name=name,
                whisper_access=name == "theirs",
                synced_at=NOW,
                **extra,
            )
        )
    await db.flush()
    cid, keeps = campaign.id, str(gm_user.id)
    await foundry_members.forget_member(db, None, player_user.id)
    db.expire_all()
    got = {
        u.user_id: u
        for u in await db.scalars(
            select(FoundryUser).where(FoundryUser.campaign_id == cid)
        )
    }
    assert got["theirs"].member_user_id is None
    assert (got["theirs"].link_source, got["theirs"].whisper_access) == (None, False)
    assert got["maybe"].erasure_member_user_ids == [keeps]


async def test_deleting_an_account_counts_the_admins_held_and_tells_foundry(
    db, player_user, monkeypatch
):
    player_user.is_admin = True
    await db.flush()
    count = AsyncMock(return_value=2)
    forget = AsyncMock()
    monkeypatch.setattr(user_service, "count_admins", count)
    monkeypatch.setattr(foundry_members, "forget_member", forget)
    uid = player_user.id
    await account_deletion_service.delete_user_account(db, player_user, actor_id=uid)
    assert count.await_args.kwargs == {"lock": True}
    forget.assert_awaited_once_with(db, None, uid)


async def test_a_session_its_series_made_was_not_posted(db, campaign):
    campaign.guild_id = "g"
    await db.flush()
    made = Session(
        campaign_id=campaign.id,
        series_id=uuid.uuid4(),
        status=SessionStatus.confirmed,
        confirmed_time=NOW,
    )
    assert not await session_deletion._posted_to_discord(db, made)


# ── Empty sessions (#1593) ───────────────────────────────────────────────────


@pytest.mark.parametrize(
    "guild, webhook, opened, status, told",
    [
        ("g", None, False, SessionStatus.confirmed, True),
        (None, "https://discord.test/hook", False, SessionStatus.confirmed, True),
        ("g", None, True, SessionStatus.proposed, True),
        ("g", None, False, SessionStatus.proposed, False),
        (None, None, False, SessionStatus.confirmed, False),
        (None, None, True, SessionStatus.proposed, False),
    ],
)
async def test_a_session_posted_to_the_channel_is_not_empty(
    db, campaign, gm_user, guild, webhook, opened, status, told
):
    campaign.guild_id, campaign.discord_webhook_url = guild, webhook
    session = Session(
        campaign_id=campaign.id,
        title="S",
        scheduling_mode=SchedulingMode.direct,
        status=status,
        confirmed_time=NOW,
        voting_opened_at=NOW if opened else None,
        created_by=gm_user.id,
    )
    db.add(session)
    await db.flush()
    reason = await session_deletion.not_empty_reason(db, session)
    assert reason == ("posted" if told else None)


async def test_an_answer_cannot_land_between_the_check_and_the_delete(
    rows, factory, monkeypatch
):
    gm_id = await rows.user("Dana")
    campaign_id = await rows.campaign(gm_id)
    player_id = await rows.player(campaign_id, "Priya")
    session_id = await rows.session(campaign_id, gm_id, "S", NOW + timedelta(days=20))
    check = session_deletion.not_empty_reason

    async def _then_an_answer(db, session):
        reason = await check(db, session)
        async with factory() as other:
            await other.execute(text("set local lock_timeout = '200ms'"))
            other.add(SessionAttendance(session_id=session_id, user_id=player_id))
            with pytest.raises(DBAPIError, match="lock timeout"):
                await other.flush()
        return reason

    monkeypatch.setattr(session_deletion, "not_empty_reason", _then_an_answer)
    async with factory() as db:
        await session_routes.delete_empty_session(
            session_id=session_id,
            session=await db.get(Session, session_id),
            current_user=await db.get(User, gm_id),
            db=db,
        )
    assert await rows.scalars(select(Session.id).where(Session.id == session_id)) == []


async def test_a_name_with_a_space_at_its_end_can_be_deleted(gm_client, db, campaign):
    campaign.name = "Padded "
    await db.flush()
    resp = await gm_client.delete(
        f"/api/campaigns/{campaign.id}", params={"confirm_name": "Padded "}
    )
    assert resp.status_code < 300, resp.text


# ── Pages in the trash (#1599) ───────────────────────────────────────────────


async def _page(db, campaign, title="Odile", **fields) -> LoreEntry:
    fields.setdefault("body", "")
    entry = LoreEntry(
        campaign_id=campaign.id, entry_type=LoreType.npc, title=title, **fields
    )
    db.add(entry)
    await db.flush()
    return entry


@pytest.mark.parametrize("how", ["complete", "unpin"])
async def test_notes_stay_on_the_card_of_a_page_in_the_trash(
    gm_client, db, campaign, gm_user, how
):
    a, b, _c = await _three_sessions(db, campaign, gm_user)
    entry = await _entry(db, campaign, gm_user, "Old Maribel")
    card = await _add_lore(gm_client, a, entry)
    pinned = f"{_shelf_url(a)}/{card['id']}"
    await gm_client.post(f"{pinned}/pin")
    (on_b,) = await _shelf(gm_client, b)
    await gm_client.patch(
        f"{_shelf_url(b)}/{on_b}", json={"tonight_notes": "She lies."}
    )
    entry.deleted_at = NOW
    await db.flush()
    if how == "complete":
        await shelf_service.harvest_notes_on_complete(db, b)
    else:
        await gm_client.post(f"{pinned}/unpin")
    await db.flush()
    await db.refresh(entry)
    assert "She lies." not in (entry.body or "")
    kept = await db.get(shelf_service.ShelfCard, uuid.UUID(on_b))
    await db.refresh(kept)
    assert (kept.tonight_notes, kept.notes_harvested_at) == ("She lies.", None)


async def test_a_page_in_the_trash_goes_on_no_shelf_and_is_not_promoted(
    gm_client, db, campaign, gm_user
):
    a, b, _c = await _three_sessions(db, campaign, gm_user)
    entry = await _entry(db, campaign, gm_user, "Old Maribel")
    card = await _add_lore(gm_client, a, entry)
    entry.deleted_at = NOW
    await db.flush()
    added = await gm_client.post(
        _shelf_url(b), json={"card_kind": "lore", "lore_entry_id": str(entry.id)}
    )
    assert 400 <= added.status_code < 500
    assert "in the trash" in added.text
    promoted = await gm_client.post(f"{_shelf_url(a)}/{card['id']}/promote")
    assert promoted.status_code == 422
    assert "in the trash" in promoted.text


@pytest.mark.parametrize("how", ["made again", "summary changed"])
async def test_a_discarded_suggestion_keeps_its_time_in_the_trash(
    db, campaign, gm_user, how
):
    a, _b, _c = await _three_sessions(db, campaign, gm_user)
    fields = {"linked_session_id": a.id, "proposed_by_bot": True}
    binned = (await _page(db, campaign, deleted_at=NOW, **fields)).id
    waiting = (await _page(db, campaign, "Bram", **fields)).id
    if how == "made again":
        await lore_service.create_bot_lore_proposals(db, campaign.id, a.id, [])
    else:
        await lore_service.clear_pending_bot_proposals(db, campaign.id, a.id)
    left = set(await db.scalars(select(LoreEntry.id).where(LoreEntry.proposed_by_bot)))
    assert binned in left and waiting not in left


async def test_a_suggestion_for_a_page_in_the_trash_is_kept(gm_client, db, campaign):
    target = await _page(db, campaign, body="Old.", deleted_at=NOW)
    idea = await _page(
        db,
        campaign,
        body="New.",
        proposed_by_bot=True,
        proposed_for_entry_id=target.id,
    )
    resp = await gm_client.post(f"/api/campaigns/{campaign.id}/lore/{idea.id}/approve")
    assert resp.status_code == 409, resp.text
    assert "in the trash" in resp.json()["detail"]
    await db.refresh(target)
    assert target.body == "Old."
    assert await db.scalar(select(LoreEntry.id).where(LoreEntry.id == idea.id))


@pytest.mark.parametrize("end", ["from", "to"])
async def test_a_relationship_with_a_page_in_the_trash_does_not_wait(db, campaign, end):
    one, two = await _page(db, campaign), await _page(db, campaign, "Bram")
    db.add(
        LoreRelationship(
            campaign_id=campaign.id,
            from_entry_id=one.id,
            to_entry_id=two.id,
            relation_label="knows",
            proposed_by_bot=True,
        )
    )
    await db.flush()
    assert len(await relationship_service.list_bot_proposals(db, campaign.id)) == 1
    (one if end == "from" else two).deleted_at = NOW
    await db.flush()
    assert await relationship_service.list_bot_proposals(db, campaign.id) == []


async def test_a_calendar_refusal_says_the_page_is_in_the_trash(db, campaign):
    event = [{"title": "Fire", "world_date": {"year": 1, "month": 1, "day": 1}}]
    await _page(db, campaign, timeline_events=event)
    await _page(db, campaign, "Bram", timeline_events=event, deleted_at=NOW)
    uses = await world_calendar_service.collect_uses(db, campaign.id)
    assert {u.label for u in uses} == {"Odile: Fire", "Bram (in the trash): Fire"}


# ── Characters and loot (#1599) ──────────────────────────────────────────────


async def test_the_next_character_takes_the_deleted_ones_place(
    db, campaign_with_player, player_user
):
    cid = campaign_with_player.id
    first, second = [
        await campaign_character_service.create_character(
            db, campaign_id=cid, user_id=player_user.id, name=name
        )
        for name in ("Hessa", "Tam")
    ]
    await db.flush()
    night = await party_service.create_party(db, campaign_id=cid, name="Night Shift")
    membership = await db.scalar(
        select(PartyMember).where(PartyMember.character_id == first.id)
    )
    membership.party_id = night.id
    await db.flush()
    await campaign_character_service.delete_character(db, first)
    assert await party_service.party_of(db, second.id) == night.id


async def test_gold_removed_twice_is_told_to_foundry_once(rows, factory, monkeypatch):
    told = AsyncMock()
    monkeypatch.setattr(foundry_ledger, "note_gold", told)
    campaign_id = await rows.campaign(await rows.user("Dana"))
    async with factory() as db:
        entry = GoldLedgerEntry(campaign_id=campaign_id, amount=5, currency="gp")
        db.add(entry)
        await db.commit()
    for call, sign in (
        (loot_service.delete_gold, -1),
        (loot_service.restore_gold, 1),
    ):
        told.reset_mock()
        async with factory() as one, factory() as two:
            both = [(s, await s.get(GoldLedgerEntry, entry.id)) for s in (one, two)]
            for s, row in both:
                await s.commit()
                await call(s, row)
        assert [c.args[2] for c in told.await_args_list] == [sign]


async def test_a_loot_line_taken_back_is_no_hand_over(
    db, campaign_with_player, gm_user
):
    item = await _page(db, campaign_with_player)
    line = LootEntry(
        campaign_id=campaign_with_player.id, name="Lamp", lore_entry_id=item.id
    )
    db.add(line)
    await db.flush()
    db.add(
        LootCustody(
            campaign_id=campaign_with_player.id,
            loot_entry_id=line.id,
            event="found",
            to_kind="pool",
        )
    )
    await db.flush()

    async def _held():
        return await loot_service.custody_for(
            db, campaign_with_player.id, gm_user.id, lore_entry_id=item.id
        )

    assert len(await _held()) == 1
    line.deleted_at = NOW
    await db.flush()
    assert await _held() == []


# ── Two people at once (#1599, #1663) ────────────────────────────────────────


async def test_a_safety_suggestion_is_settled_once(rows, factory):
    gm_id = await rows.user("Dana")
    campaign_id = await rows.campaign(gm_id)
    async with factory() as db:
        waiting = SafetySubmission(
            campaign_id=campaign_id,
            kind="line",
            text="Spiders",
            submitted_on=date.today(),
        )
        db.add(waiting)
        await db.commit()
    async with factory() as one, factory() as two:
        first = await safety_service.get_submission(one, campaign_id, waiting.id)
        other = asyncio.create_task(
            safety_service.get_submission(two, campaign_id, waiting.id)
        )
        done, _ = await asyncio.wait({other}, timeout=0.3)
        assert not done
        await safety_service.accept_submission(
            one, first, kind="line", text=None, accepted_by=gm_id
        )
        await one.commit()
        assert await asyncio.wait_for(other, 10) is None


@pytest_asyncio.fixture
async def note(rows, factory):
    """A GMs' note, and two connections that have both read it."""
    gm_id = await rows.user("Dana")
    campaign_id = await rows.campaign(gm_id)
    session_id = await rows.session(campaign_id, gm_id, "S", NOW)
    async with factory() as one, factory() as two:
        readers = []
        first = await session_note_service.save(
            one, await one.get(Session, session_id), "gm", "Start.", actor_id=gm_id
        )
        for db in (one, two):
            session = await db.get(Session, session_id)
            row = await session_note_service.get_note(db, session_id, "gm", gm_id)
            await db.commit()
            readers.append((db, session, row))
        yield gm_id, first.updated_at, readers


@pytest.mark.parametrize("how", ["append", "append_quick"])
async def test_two_lines_at_once_are_both_kept(note, how):
    gm_id, _seen, readers = note
    write = getattr(session_note_service, how)
    for line, (db, session, _row) in zip(("One.", "Two."), readers):
        saved = await write(db, session, "gm", line, actor_id=gm_id)
    assert saved.content == "Start.\nOne.\nTwo."


async def test_a_line_added_to_a_note_made_meanwhile_keeps_both(note, monkeypatch):
    gm_id, _seen, ((one, session, _), (two, theirs, _)) = note
    locked = session_note_service._locked_note
    calls = []

    async def _made_just_after(db, *args):
        found = await locked(db, *args)
        calls.append(found)
        if len(calls) == 1:
            await session_note_service.save(
                one, session, "mine", "One.", actor_id=gm_id
            )
        return found

    monkeypatch.setattr(session_note_service, "_locked_note", _made_just_after)
    saved = await session_note_service.append(
        two, theirs, "mine", "Two.", actor_id=gm_id
    )
    assert saved.content == "One.\nTwo."


async def test_a_note_is_held_while_a_line_is_added(note, monkeypatch):
    gm_id, _seen, ((one, session, _), (two, theirs, _)) = note
    held, go = asyncio.Event(), asyncio.Event()
    commit = one.commit

    async def _slowly():
        held.set()
        await go.wait()
        await commit()

    monkeypatch.setattr(one, "commit", _slowly)
    append = session_note_service.append
    first = asyncio.create_task(append(one, session, "gm", "One.", actor_id=gm_id))
    await asyncio.wait_for(held.wait(), 10)
    second = asyncio.create_task(append(two, theirs, "gm", "Two.", actor_id=gm_id))
    done, _ = await asyncio.wait({second}, timeout=0.3)
    assert not done
    go.set()
    await asyncio.wait_for(first, 10)
    assert (await asyncio.wait_for(second, 10)).content == "Start.\nOne.\nTwo."


@pytest.mark.parametrize("how", ["save", "put back"])
async def test_the_second_of_two_edits_is_told(note, how):
    gm_id, seen, ((one, session, _), (two, theirs, stale)) = note
    version = await two.scalar(
        select(session_note_service.SessionNoteVersion.id).where(
            session_note_service.SessionNoteVersion.note_id == stale.id
        )
    )
    await two.commit()
    save = session_note_service.save
    await save(
        one,
        session,
        "gm",
        "Dana's.",
        actor_id=gm_id,
        check=True,
        expected_updated_at=seen,
    )
    with pytest.raises(session_note_service.NoteConflict) as told:
        if how == "save":
            await save(
                two,
                theirs,
                "gm",
                "Priya's.",
                actor_id=gm_id,
                check=True,
                expected_updated_at=seen,
            )
        else:
            await session_note_service.put_back(
                two, stale, version, actor_id=gm_id, expected_updated_at=seen
            )
    assert told.value.current.content == "Dana's."
