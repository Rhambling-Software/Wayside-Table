"""What goes to Foundry by itself (#1464, D374): a new sheet version of a
linked, chosen character, and a character page's new picture.

The test database aliases ``commit`` to ``flush``, so the after-commit hook is
called by hand where a test is about it. Who is who: as in
``test_foundry_sheets`` (Priya plays Ossian Vale, Dana is a GM).
"""

from __future__ import annotations

import uuid
from unittest.mock import patch

import pytest
from sqlalchemy import select

from app.models.foundry import FoundryCommand
from app.models.sheet import CharacterSheet
from app.services import foundry_autosend, foundry_link, foundry_sheets
from app.tasks import foundry_tasks
from tests.foundry.conftest import ClockedRedis
from tests.sheets.test_foundry_sheets import (
    ACTOR,
    NOW,
    chosen,
    link_of,
    observe,
    seelah,
    setup,
    url,
)


@pytest.fixture
def redis(monkeypatch):
    fake = ClockedRedis()
    monkeypatch.setattr(foundry_link, "redis_client", lambda: fake)
    return fake


async def _commands(db, **where):
    q = select(FoundryCommand).execution_options(populate_existing=True)
    for k, v in where.items():
        q = q.where(getattr(FoundryCommand, k) == v)
    return (await db.scalars(q)).all()


def _sheet_id(sheet) -> uuid.UUID:
    return uuid.UUID(str(sheet["id"]))


# ── The hook: noted in the transaction, queued after the commit ──────────────


async def _note(db, sid, kind, author, *, linked=True):
    async def _linked(_db, _entry):
        return linked

    with patch.object(foundry_autosend, "_is_linked", _linked):
        await foundry_autosend.note_version(db, sid, uuid.uuid4(), kind, author)


def _published(db):
    """Run the after-commit hook and return what it published."""
    with patch.object(foundry_autosend, "queue_autosend_task") as publish:
        foundry_autosend._after_commit(db.sync_session)
    return publish


async def test_a_build_version_is_queued_after_the_commit(db):
    sid, author = uuid.uuid4(), uuid.uuid4()
    await _note(db, sid, "save", author)
    publish = _published(db)
    publish.assert_called_once_with(
        foundry_tasks.auto_send_sheet, str(sid), str(author)
    )


async def test_an_unlinked_character_is_never_noted(db):
    await _note(db, uuid.uuid4(), "save", uuid.uuid4(), linked=False)
    _published(db).assert_not_called()


async def test_a_version_foundry_caused_never_sends_in_that_commit(db):
    sid, author = uuid.uuid4(), uuid.uuid4()
    await _note(db, sid, "level_before", author)
    await _note(db, sid, "foundry", author)
    await _note(db, sid, "save", author)
    await _note(db, uuid.uuid4(), "migration", author)
    _published(db).assert_not_called()


async def test_a_rollback_forgets_what_was_noted(db):
    await _note(db, uuid.uuid4(), "save", uuid.uuid4())
    foundry_autosend._after_rollback(db.sync_session)
    _published(db).assert_not_called()


async def test_a_savepoint_rolled_back_keeps_what_was_noted(db):
    """A SAVEPOINT rolled back inside the transaction (``begin_nested``, as the
    ledger's ``store_build`` uses) is not the transaction rolling back: what was
    noted before it still goes after the commit."""
    sid, author = uuid.uuid4(), uuid.uuid4()
    await _note(db, sid, "save", author)
    savepoint = await db.begin_nested()
    await savepoint.rollback()
    _published(db).assert_called_once_with(
        foundry_tasks.auto_send_sheet, str(sid), str(author)
    )


async def test_only_the_outermost_rollback_forgets():
    class Tx:
        def __init__(self, parent):
            self.parent = parent

    class S:
        info = {}

    s = S()
    s.info[foundry_autosend._SHEETS] = {"x": (True, False, None)}
    foundry_autosend._after_rollback(s, Tx(parent=object()))
    assert foundry_autosend._SHEETS in s.info
    foundry_autosend._after_rollback(s, Tx(parent=None))
    assert foundry_autosend._SHEETS not in s.info


async def test_a_broker_that_is_down_never_reaches_the_save():
    # No event loop in this thread: publish sends directly, and swallows.
    import threading

    errors = []

    def run():
        try:
            with patch.object(
                foundry_tasks.auto_send_sheet, "delay", side_effect=RuntimeError("down")
            ):
                foundry_autosend.queue_autosend_task(
                    foundry_tasks.auto_send_sheet, "s", "a"
                )
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    t = threading.Thread(target=run)
    t.start()
    t.join()
    assert errors == []


async def test_under_a_loop_the_publish_leaves_the_loop():
    import threading

    seen = []
    done = threading.Event()

    def delay(*_args):
        seen.append(threading.current_thread().name)
        done.set()

    with patch.object(foundry_tasks.auto_send_sheet, "delay", delay):
        foundry_autosend.queue_autosend_task(foundry_tasks.auto_send_sheet, "s", "a")
        assert done.wait(5)
    assert seen and seen[0].startswith("qb-broker")


async def test_saving_a_sheet_notes_it(api, world, db, redis):
    page, sheet, row, character = await chosen(db, world, level=1)
    db.sync_session.info.pop(foundry_autosend._SHEETS, None)
    sid = _sheet_id(sheet)
    s = await db.scalar(select(CharacterSheet).where(CharacterSheet.id == sid))
    r = await api(
        "priya",
        "PATCH",
        f"/api/campaigns/{world.campaign.id}/sheets/{sid}",
        json={"expected_version": s.version, "data": {"level": 4}},
    )
    assert r.status_code == 200, r.text
    noted = db.sync_session.info.get(foundry_autosend._SHEETS) or {}
    assert sid in noted and noted[sid][0] and not noted[sid][1]


async def test_a_hot_control_change_is_not_a_version_and_notes_nothing(
    api, world, db, redis
):
    page, sheet, row, character = await chosen(db, world, level=1)
    sid = _sheet_id(sheet)
    s = await db.scalar(select(CharacterSheet).where(CharacterSheet.id == sid))
    dagger = next(e for e in s.entries if e["name"] == "Dagger")
    db.sync_session.info.pop(foundry_autosend._SHEETS, None)
    r = await api(
        "priya",
        "POST",
        f"/api/campaigns/{world.campaign.id}/sheets/{sid}/resources",
        json={
            "ops": [
                {
                    "path": "inventory",
                    "row": dagger["id"],
                    "column": "qty",
                    "op": "set",
                    "value": 4,
                }
            ]
        },
    )
    assert r.status_code == 200, r.text
    assert not db.sync_session.info.get(foundry_autosend._SHEETS)


# ── The send itself ──────────────────────────────────────────────────────────


async def test_a_linked_chosen_character_is_sent_and_waiting_ones_fold(
    db, world, redis
):
    page, sheet, row, character = await chosen(db, world, level=1)
    author = world.users["priya"].id
    sid = _sheet_id(sheet)
    out = await foundry_sheets.auto_send(db, redis, sid, author, now=NOW)
    assert out == "queued"
    cmds = await _commands(db, kind="update_character")
    assert (
        len(cmds) == 1
        and cmds[0].payload["document_id"] == character.foundry_document_id
    )
    # a second version while the first still waits for the world: one command
    assert (
        await foundry_sheets.auto_send(db, redis, sid, author, now=NOW) == "coalesced"
    )
    assert len(await _commands(db, kind="update_character")) == 1
    # one already with Foundry: the next is tried later
    cmds[0].status = "sent"
    await db.flush()
    assert await foundry_sheets.auto_send(db, redis, sid, author, now=NOW) == "busy"


async def test_nothing_new_sends_nothing(db, world, redis):
    page, sheet, row, character = await chosen(db, world, level=1)
    author = world.users["priya"].id
    sid = _sheet_id(sheet)
    assert await foundry_sheets.auto_send(db, redis, sid, author, now=NOW) == "queued"
    cmd = (await _commands(db, kind="update_character"))[0]
    link = await link_of(db, row, character)
    link.last_push_hash = foundry_sheets.push_hash(cmd.payload)
    cmd.status = "done"
    await db.flush()
    assert (
        await foundry_sheets.auto_send(db, redis, sid, author, now=NOW) == "unchanged"
    )
    assert len(await _commands(db, kind="update_character")) == 1


async def test_never_a_first_send_or_one_before_the_choice(db, world, redis):
    page, sheet, row = await setup(db, world, link=False)
    author = world.users["priya"].id
    sid = _sheet_id(sheet)
    assert await foundry_sheets.auto_send(db, redis, sid, author) == "not_linked"
    character = world.characters["Ossian Vale"]
    character.foundry_document_id = "3HEoe8SqQ0mhL4pv"
    await db.flush()
    await observe(db, row, character, level=1)
    assert await foundry_sheets.auto_send(db, redis, sid, author) == "pending"
    assert not await _commands(db)


async def test_an_old_module_gets_nothing(db, world, redis):
    page, sheet, row, character = await chosen(db, world, level=1)
    row.module_version = "4.9.0"
    await db.flush()
    out = await foundry_sheets.auto_send(
        db, redis, _sheet_id(sheet), world.users["priya"].id
    )
    assert out == "not_ready"
    assert not await _commands(db)


async def test_it_waits_while_foundry_has_changes_nobody_has_looked_at(
    api, world, db, redis
):
    page, sheet, row, character = await chosen(db, world, level=1)
    await observe(db, row, character, level=5)
    sid = _sheet_id(sheet)
    out = await foundry_sheets.auto_send(db, redis, sid, world.users["priya"].id)
    assert out == "held"
    assert not await _commands(db, kind="update_character")
    state = (await api("priya", "GET", url(world, character, "sheet"))).json()
    assert state["state"] == "differs" and state["held"] is True
    # Update from Foundry is the GM's answer: the wait ends, and the change
    # made here goes after it.
    diff = (await api("priya", "GET", url(world, character, "diff"))).json()
    version = await db.scalar(
        select(CharacterSheet.version)
        .where(CharacterSheet.id == sid)
        .execution_options(populate_existing=True)
    )
    with patch.object(foundry_tasks.auto_send_sheet, "delay") as delay:
        ok = await api(
            "priya",
            "POST",
            url(world, character, "update"),
            json={
                "confirm": True,
                "expected_version": version,
                "expected_hash": diff["hash"],
            },
        )
    assert ok.status_code == 200, ok.text
    delay.assert_called_once()
    assert delay.call_args.args[0] == str(sid)
    state = (await api("priya", "GET", url(world, character, "sheet"))).json()
    assert state["state"] == "linked" and not state["held"]


async def test_send_again_ends_a_wait(api, world, db, redis):
    page, sheet, row, character = await chosen(db, world, level=1)
    await observe(db, row, character, level=5)
    sid = _sheet_id(sheet)
    await foundry_sheets.auto_send(db, redis, sid, world.users["priya"].id)
    r = await api("priya", "POST", url(world, character, "send"), json={})
    assert r.status_code in (200, 202), r.text
    link = await link_of(db, row, character)
    assert not foundry_sheets._is_held(link)


async def test_a_held_send_goes_when_foundrys_difference_goes_away(
    api, world, db, redis
):
    """rc5 live check: what was picked up in Foundry held a level-up; once it was
    removed again, Foundry's build matched once more but the level-up never
    went, and the sheet no longer said it was held. The hold now remembers the
    send, and the report that shows the difference gone releases it."""
    page, sheet, row, character = await chosen(db, world, level=1)
    await observe(db, row, character, level=5)  # Foundry differs
    sid, author = _sheet_id(sheet), world.users["priya"].id
    assert await foundry_sheets.auto_send(db, redis, sid, author, now=NOW) == "held"
    link = await link_of(db, row, character)
    marker = foundry_sheets._held_marker(link)
    assert marker == {"kind": "held", "sheet": str(sid), "author": str(author)}
    # Foundry is back where both sides agreed: the waiting send is released.
    db.sync_session.info.pop(foundry_autosend._VERIFIED, None)
    await observe(db, row, character, level=1)
    _published(db).assert_called_once_with(
        foundry_tasks.auto_send_sheet, str(sid), str(author), 0, True
    )
    link = await link_of(db, row, character)
    assert not foundry_sheets._is_held(link)
    state = (await api("priya", "GET", url(world, character, "sheet"))).json()
    assert state["state"] == "linked" and not state["held"]


async def test_a_report_that_still_differs_keeps_the_hold(db, world, redis):
    page, sheet, row, character = await chosen(db, world, level=1)
    await observe(db, row, character, level=5)
    sid, author = _sheet_id(sheet), world.users["priya"].id
    await foundry_sheets.auto_send(db, redis, sid, author, now=NOW)
    db.sync_session.info.pop(foundry_autosend._VERIFIED, None)
    await observe(db, row, character, level=5)  # another report, still different
    _published(db).assert_not_called()
    assert foundry_sheets._is_held(await link_of(db, row, character))


# ── A fresh report first, with the world open (rc2 live check) ───────────────
#
# Foundry reports a build change only after 30 s of quiet. Under load, Update
# from Foundry read a report from before a deletion, released the waiting send,
# and the send put the deleted item back. With a GM's world open, an automatic
# send now asks for a fresh report and goes only if that still matches.


async def _open_world(redis, campaign_id):
    await redis.set(foundry_link.holder_key(campaign_id), "worker-1")


async def test_with_the_world_open_a_send_asks_for_a_fresh_build_first(
    db, world, redis
):
    from app.services import foundry_members

    page, sheet, row, character = await chosen(db, world, level=1)
    await _open_world(redis, world.campaign.id)
    sid, author = _sheet_id(sheet), world.users["priya"].id
    assert (
        await foundry_sheets.auto_send(db, redis, sid, author, now=NOW) == "verifying"
    )
    assert not await _commands(db, kind="update_character")
    assert await redis.get(foundry_members.want_actors_key(world.campaign.id))
    # The fresh report matches: the send goes, once, without asking again.
    db.sync_session.info.pop(foundry_autosend._VERIFIED, None)
    await observe(db, row, character, level=1)
    publish = _published(db)
    publish.assert_called_once_with(
        foundry_tasks.auto_send_sheet, str(sid), str(author), 0, True
    )
    out = await foundry_sheets.auto_send(db, redis, sid, author, now=NOW, verified=True)
    assert out == "queued"
    link = await link_of(db, row, character)
    assert foundry_sheets._verifying(link) is None


async def test_a_fresh_build_that_differs_holds_the_send_never_sends_it(
    api, db, world, redis
):
    """The race itself: the report the release read was stale, the fresh one
    shows Foundry changed. The send is held, not sent."""
    page, sheet, row, character = await chosen(db, world, level=1)
    await _open_world(redis, world.campaign.id)
    sid, author = _sheet_id(sheet), world.users["priya"].id
    assert (
        await foundry_sheets.auto_send(db, redis, sid, author, now=NOW) == "verifying"
    )
    db.sync_session.info.pop(foundry_autosend._VERIFIED, None)
    await observe(db, row, character, level=5)  # the newer report differs
    _published(db).assert_not_called()
    assert not await _commands(db, kind="update_character")
    link = await link_of(db, row, character)
    assert foundry_sheets._is_held(link) and foundry_sheets._verifying(link) is None
    state = (await api("priya", "GET", url(world, character, "sheet"))).json()
    assert state["state"] == "differs" and state["held"] is True


async def test_no_fresh_report_in_time_holds_the_send(db, world, redis):
    from datetime import timedelta

    page, sheet, row, character = await chosen(db, world, level=1)
    await _open_world(redis, world.campaign.id)
    sid, author = _sheet_id(sheet), world.users["priya"].id
    await foundry_sheets.auto_send(db, redis, sid, author, now=NOW)
    link = await link_of(db, row, character)
    assert not foundry_sheets._verify_expired(link, NOW + timedelta(seconds=10))
    late = NOW + timedelta(seconds=foundry_sheets.VERIFY_SECONDS + 1)
    assert foundry_sheets._verify_expired(link, late)
    # A report that arrives after the wait no longer releases it.
    db.sync_session.info.pop(foundry_autosend._VERIFIED, None)
    await foundry_sheets.store_build(
        db, row.campaign_id, row.id, {"id": ACTOR, "actor": seelah(1)}, late
    )
    _published(db).assert_not_called()
    link = await link_of(db, row, character)
    assert foundry_sheets._is_held(link)


async def test_with_no_world_open_the_send_waits_in_the_queue_as_before(
    db, world, redis
):
    page, sheet, row, character = await chosen(db, world, level=1)
    sid, author = _sheet_id(sheet), world.users["priya"].id
    assert await foundry_sheets.auto_send(db, redis, sid, author, now=NOW) == "queued"


# ── The picture ──────────────────────────────────────────────────────────────

PICTURE = "https://pictures.example/ossian.png"


async def _pictured(db, world, *, module="5.1.0-rc1", by="priya"):
    """Ossian's page gets a picture, set by *by* (the routes record who)."""
    page, sheet, row, character = await chosen(db, world, level=1)
    row.module_version = module
    page.image_url = PICTURE
    page.image_added_by_id = world.users[by].id if by else None
    await db.flush()
    return page, row, character


def _by(world, who="priya"):
    return world.users[who].id


async def test_a_new_picture_goes_to_the_portrait_and_token(db, world, redis):
    page, row, character = await _pictured(db, world)
    out = await foundry_sheets.auto_picture(db, redis, page.id, _by(world), now=NOW)
    assert out == "queued"
    (cmd,) = await _commands(db, kind="set_play")
    assert cmd.source_index == foundry_sheets.PICTURE_INDEX
    assert cmd.payload == {
        "document_id": character.foundry_document_id,
        "values": [],
        "picture": {"img": PICTURE},
        "link": str((await link_of(db, row, character)).id),
        "adopt": True,
    }
    # a hero point reset's stale check never drops it
    kept = await foundry_sheets.drop_stale_resets(db, row.campaign_id, [cmd], NOW)
    assert kept == [cmd]
    # replaced again before the world opens: still one
    page.image_url = "https://pictures.example/ossian-2.png"
    await db.flush()
    out = await foundry_sheets.auto_picture(db, redis, page.id, _by(world), now=NOW)
    assert out == "coalesced"
    (cmd,) = await _commands(db, kind="set_play")
    assert cmd.payload["picture"]["img"].endswith("ossian-2.png")


async def test_a_picture_for_an_actor_quest_board_made_needs_no_adopting(
    db, world, redis
):
    page, row, character = await _pictured(db, world)
    character.foundry_link_source = "sent"
    await db.flush()
    await foundry_sheets.auto_picture(db, redis, page.id, _by(world), now=NOW)
    (cmd,) = await _commands(db, kind="set_play")
    assert "adopt" not in cmd.payload


async def test_a_gm_may_set_it_too(db, world, redis):
    page, row, character = await _pictured(db, world, by="dana")
    out = await foundry_sheets.auto_picture(db, redis, page.id, _by(world, "dana"))
    assert out == "queued"


async def test_someone_who_may_not_edit_the_character_sends_nothing(db, world, redis):
    """Marcus is a member who doesn't play Ossian and isn't a GM. A wiki page
    can be open to direct edits by other members (D234), so he may be able to
    change the page's picture, but that changes the page, never Foundry."""
    page, row, character = await _pictured(db, world, by="marcus")
    out = await foundry_sheets.auto_picture(db, redis, page.id, _by(world, "marcus"))
    assert out == "no_access"
    assert not await _commands(db, kind="set_play")


async def test_a_change_replaced_since_by_someone_else_is_superseded(db, world, redis):
    """Priya set a picture; before her run, Marcus (who may not edit Ossian)
    replaced it. Priya's run must not send Marcus's picture on her access,
    and Marcus's own run sends nothing either."""
    page, row, character = await _pictured(db, world, by="priya")
    page.image_url = "https://pictures.example/marcus.png"
    page.image_added_by_id = _by(world, "marcus")
    await db.flush()
    out = await foundry_sheets.auto_picture(db, redis, page.id, _by(world))
    assert out == "superseded"
    out = await foundry_sheets.auto_picture(db, redis, page.id, _by(world, "marcus"))
    assert out == "no_access"
    assert not await _commands(db, kind="set_play")


async def test_the_gate_is_on_the_setter_now_not_the_one_handed_in(db, world, redis):
    """A run with no author handed in still checks whoever set the picture."""
    page, row, character = await _pictured(db, world, by="marcus")
    assert await foundry_sheets.auto_picture(db, redis, page.id, None) == "no_access"
    assert not await _commands(db, kind="set_play")


async def test_a_change_nobody_is_known_to_have_made_sends_nothing(db, world, redis):
    page, row, character = await _pictured(db, world, by=None)
    assert await foundry_sheets.auto_picture(db, redis, page.id, None) == "no_author"
    assert not await _commands(db, kind="set_play")
    # and the hook doesn't even queue it
    db.sync_session.info.pop(foundry_autosend._PICTURES, None)
    page.image_url = "https://pictures.example/other.png"
    await db.flush()
    _published(db).assert_not_called()


async def test_a_removed_picture_leaves_foundrys_alone(db, world, redis):
    page, row, character = await _pictured(db, world)
    page.image_url = None
    await db.flush()
    assert (
        await foundry_sheets.auto_picture(db, redis, page.id, _by(world)) == "removed"
    )
    assert not await _commands(db, kind="set_play")


async def test_a_picture_brought_in_from_foundry_is_never_sent_back(db, world, redis):
    page, row, character = await _pictured(db, world)
    row.origin = "https://foundry.example:30000"
    page.image_source_url = "https://foundry.example:30000/worlds/w1/ossian.webp"
    await db.flush()
    out = await foundry_sheets.auto_picture(db, redis, page.id, _by(world))
    assert out == "from_foundry"
    assert not await _commands(db, kind="set_play")


async def test_a_picture_needs_the_new_module(db, world, redis):
    page, row, character = await _pictured(db, world, module="5.0.0")
    out = await foundry_sheets.auto_picture(db, redis, page.id, _by(world))
    assert out == "old_module"
    assert not await _commands(db, kind="set_play")


async def test_a_page_picture_change_is_noted_with_who_set_it(db, world, redis):
    page, row, character = await _pictured(db, world)
    db.sync_session.info.pop(foundry_autosend._PICTURES, None)
    page.image_url = "https://pictures.example/new.png"
    await db.flush()
    _published(db).assert_called_once_with(
        foundry_tasks.auto_send_picture, str(page.id), str(_by(world))
    )


# ── A version saved while another send is under way (rc3 live check) ─────────
#
# On dev a level-up saved while an earlier send was with Foundry never reached
# it: that send's result rewrote the link's report and with it the waiting
# send's marker, so the fresh report released nothing.


def _level_in(payload) -> int | None:
    import json

    text = json.dumps(payload)
    for n in range(1, 21):
        if f'"level": {{"value": {n}}}' in text:
            return n
    return None


async def _level_up(db, sid, level):
    from sqlalchemy.orm.attributes import flag_modified

    s = await db.scalar(
        select(CharacterSheet)
        .where(CharacterSheet.id == sid)
        .execution_options(populate_existing=True)
    )
    s.data = {**(s.data or {}), "level": level}
    flag_modified(s, "data")
    await db.flush()


async def _finish(db, row, character, cmd):
    """The module answers *cmd*: the result as apply_result would hand it on."""
    link = await link_of(db, row, character)
    await foundry_sheets.on_result(
        db,
        cmd,
        link,
        {"document_id": character.foundry_document_id, "build": None},
        NOW,
    )
    cmd.status = "done"
    await db.flush()
    return link


async def test_someone_who_can_no_longer_edit_the_sheet_sends_nothing(db, world, redis):
    """A change waits, and goes in its author's name. One who may not edit the
    character by then sends nothing of what they see of it (#1775)."""
    page, sheet, row, character = await chosen(db, world, level=5)
    out = await foundry_sheets.auto_send(
        db, redis, _sheet_id(sheet), world.users["marcus"].id, now=NOW
    )
    assert out == "no_access"
    assert not await _commands(db, kind="update_character")


async def test_the_next_report_is_the_baseline_after_a_send_with_no_read_back(
    db, world, redis
):
    """A large character's read-back is left out, every time (#1772)."""
    page, sheet, row, character = await chosen(db, world, level=1)
    sid, author = _sheet_id(sheet), world.users["priya"].id

    async def report(level):
        await foundry_sheets.store_build(
            db,
            world.campaign.id,
            row.id,
            {"id": character.foundry_document_id, "actor": seelah(level)},
            NOW,
        )
        return await link_of(db, row, character)

    for level, answer in ((5, 5), (3, 1)):
        await _level_up(db, sid, level)
        assert (
            await foundry_sheets.auto_send(db, redis, sid, author, now=NOW) == "queued"
        )
        cmd = (await _commands(db, kind="update_character"))[-1]
        link = await _finish(db, row, character, cmd)
        assert not foundry_sheets._differs(link)
        # Foundry reports what it was sent: that is what both sides agree on.
        assert not foundry_sheets._differs(await report(answer))
    # And from there, a change made in Foundry is seen as one.
    assert foundry_sheets._differs(await report(5))


async def test_a_level_up_saved_while_a_send_waits_rides_on_it(db, world, redis):
    page, sheet, row, character = await chosen(db, world, level=1)
    sid, author = _sheet_id(sheet), world.users["priya"].id
    assert await foundry_sheets.auto_send(db, redis, sid, author, now=NOW) == "queued"
    await _level_up(db, sid, 5)
    assert (
        await foundry_sheets.auto_send(db, redis, sid, author, now=NOW) == "coalesced"
    )
    cmds = await _commands(db, kind="update_character")
    assert len(cmds) == 1 and _level_in(cmds[0].payload) == 5


async def test_a_level_up_saved_while_a_send_is_with_foundry_follows_it(
    db, world, redis
):
    page, sheet, row, character = await chosen(db, world, level=1)
    sid, author = _sheet_id(sheet), world.users["priya"].id
    assert await foundry_sheets.auto_send(db, redis, sid, author, now=NOW) == "queued"
    first = (await _commands(db, kind="update_character"))[0]
    first.status = "sent"
    await db.flush()
    await _level_up(db, sid, 5)
    assert await foundry_sheets.auto_send(db, redis, sid, author, now=NOW) == "busy"
    # The first send's result notes one more check, and that one sends level 5.
    db.sync_session.info.pop(foundry_autosend._SHEETS, None)
    await _finish(db, row, character, first)
    noted = db.sync_session.info.get(foundry_autosend._SHEETS) or {}
    assert noted.get(sid) == (True, False, author)
    assert await foundry_sheets.auto_send(db, redis, sid, author, now=NOW) == "queued"
    cmds = await _commands(db, kind="update_character", status="queued")
    assert len(cmds) == 1 and _level_in(cmds[0].payload) == 5


async def test_a_waiting_send_survives_another_sends_result(db, world, redis):
    """The verified path: a marker set while another send was with Foundry
    outlives that send's result, and the fresh report then releases it."""
    page, sheet, row, character = await chosen(db, world, level=1)
    sid, author = _sheet_id(sheet), world.users["priya"].id
    assert await foundry_sheets.auto_send(db, redis, sid, author, now=NOW) == "queued"
    first = (await _commands(db, kind="update_character"))[0]
    first.status = "sent"
    await db.flush()
    await _open_world(redis, world.campaign.id)
    await _level_up(db, sid, 5)
    link = await link_of(db, row, character)
    foundry_sheets._set_verifying(link, sid, author, NOW)
    await db.flush()
    link = await _finish(db, row, character, first)
    assert foundry_sheets._verifying(link) is not None
    db.sync_session.info.pop(foundry_autosend._VERIFIED, None)
    db.sync_session.info.pop(foundry_autosend._SHEETS, None)
    await observe(db, row, character, level=1)  # the fresh report, in step
    _published(db).assert_any_call(
        foundry_tasks.auto_send_sheet, str(sid), str(author), 0, True
    )
    out = await foundry_sheets.auto_send(db, redis, sid, author, now=NOW, verified=True)
    assert out == "queued"
    cmds = await _commands(db, kind="update_character", status="queued")
    assert len(cmds) == 1 and _level_in(cmds[0].payload) == 5


async def test_the_convergence_check_ends_at_unchanged_and_asks_nothing(
    db, world, redis
):
    from app.services import foundry_members

    page, sheet, row, character = await chosen(db, world, level=1)
    sid, author = _sheet_id(sheet), world.users["priya"].id
    assert await foundry_sheets.auto_send(db, redis, sid, author, now=NOW) == "queued"
    cmd = (await _commands(db, kind="update_character"))[0]
    await _finish(db, row, character, cmd)
    # The follow-up, with the world open: nothing newer, so no fresh report is
    # asked for and no command is made. One check, no loop.
    await _open_world(redis, world.campaign.id)
    assert (
        await foundry_sheets.auto_send(db, redis, sid, author, now=NOW) == "unchanged"
    )
    assert not await redis.get(foundry_members.want_actors_key(world.campaign.id))
    assert len(await _commands(db, kind="update_character")) == 1


async def test_no_follow_up_after_a_send_with_no_author(db, world, redis):
    page, sheet, row, character = await chosen(db, world, level=1)
    sid, author = _sheet_id(sheet), world.users["priya"].id
    assert await foundry_sheets.auto_send(db, redis, sid, author, now=NOW) == "queued"
    cmd = (await _commands(db, kind="update_character"))[0]
    cmd.created_by_user_id = None
    await db.flush()
    db.sync_session.info.pop(foundry_autosend._SHEETS, None)
    await _finish(db, row, character, cmd)
    assert not db.sync_session.info.get(foundry_autosend._SHEETS)
