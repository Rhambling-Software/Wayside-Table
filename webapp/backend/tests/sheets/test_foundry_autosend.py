"""What goes to Foundry by itself (#1464, D374): a new sheet version of a
linked, chosen character, and a character page's new picture.

The test database aliases ``commit`` to ``flush``, so the after-commit hook is
called by hand where a test is about it. Who is who: as in
``test_foundry_sheets`` (Priya plays Ossian Vale, Dana is a GM).
"""

from __future__ import annotations

import uuid
from unittest.mock import patch

from sqlalchemy import select

from app.models.foundry import FoundryCommand
from app.models.sheet import CharacterSheet
from app.services import foundry_autosend, foundry_sheets
from app.tasks import foundry_tasks
from tests.sheets.test_foundry_sheets import (  # noqa: F401 - the redis fixture
    NOW,
    chosen,
    link_of,
    observe,
    redis,
    setup,
    url,
)


async def _commands(db, **where):
    q = select(FoundryCommand).execution_options(populate_existing=True)
    for k, v in where.items():
        q = q.where(getattr(FoundryCommand, k) == v)
    return (await db.scalars(q)).all()


def _sheet_id(sheet) -> uuid.UUID:
    return uuid.UUID(str(sheet["id"]))


# ── The hook: noted in the transaction, queued after the commit ──────────────


async def test_a_build_version_is_queued_after_the_commit(db):
    sid, author = uuid.uuid4(), uuid.uuid4()
    foundry_autosend.note_version(db, sid, "save", author)
    with patch.object(foundry_tasks.auto_send_sheet, "delay") as delay:
        foundry_autosend._after_commit(db.sync_session)
    delay.assert_called_once_with(str(sid), str(author))


async def test_a_version_foundry_caused_never_sends_in_that_commit(db):
    sid, author = uuid.uuid4(), uuid.uuid4()
    foundry_autosend.note_version(db, sid, "level_before", author)
    foundry_autosend.note_version(db, sid, "foundry", author)
    foundry_autosend.note_version(db, sid, "save", author)
    other = uuid.uuid4()
    foundry_autosend.note_version(db, other, "migration", author)
    with patch.object(foundry_tasks.auto_send_sheet, "delay") as delay:
        foundry_autosend._after_commit(db.sync_session)
    delay.assert_not_called()


async def test_a_rollback_forgets_what_was_noted(db):
    foundry_autosend.note_version(db, uuid.uuid4(), "save", uuid.uuid4())
    foundry_autosend._after_rollback(db.sync_session)
    with patch.object(foundry_tasks.auto_send_sheet, "delay") as delay:
        foundry_autosend._after_commit(db.sync_session)
    delay.assert_not_called()


async def test_a_broker_that_is_down_never_reaches_the_save(db):
    foundry_autosend.note_version(db, uuid.uuid4(), "save", uuid.uuid4())
    with patch.object(
        foundry_tasks.auto_send_sheet, "delay", side_effect=RuntimeError("down")
    ):
        foundry_autosend._after_commit(db.sync_session)  # does not raise


async def test_saving_a_sheet_notes_it(api, world, db, redis):
    page, sheet, row, character = await chosen(db, world)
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
    page, sheet, row, character = await chosen(db, world)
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
    page, sheet, row, character = await chosen(db, world)
    author = world.users["priya"].id
    sid = _sheet_id(sheet)
    out = await foundry_sheets.auto_send(db, redis, sid, author, now=NOW)
    assert out == "queued"
    cmds = await _commands(db, kind="update_character")
    assert len(cmds) == 1 and cmds[0].payload["document_id"] == character.foundry_document_id
    # a second version while the first still waits for the world: one command
    assert await foundry_sheets.auto_send(db, redis, sid, author, now=NOW) == "coalesced"
    assert len(await _commands(db, kind="update_character")) == 1
    # one already with Foundry: the next is tried later
    cmds[0].status = "sent"
    await db.flush()
    assert await foundry_sheets.auto_send(db, redis, sid, author, now=NOW) == "busy"


async def test_nothing_new_sends_nothing(db, world, redis):
    page, sheet, row, character = await chosen(db, world)
    author = world.users["priya"].id
    sid = _sheet_id(sheet)
    assert await foundry_sheets.auto_send(db, redis, sid, author, now=NOW) == "queued"
    cmd = (await _commands(db, kind="update_character"))[0]
    link = await link_of(db, row, character)
    link.last_push_hash = foundry_sheets.push_hash(cmd.payload)
    cmd.status = "done"
    await db.flush()
    assert await foundry_sheets.auto_send(db, redis, sid, author, now=NOW) == "unchanged"
    assert len(await _commands(db, kind="update_character")) == 1


async def test_never_a_first_send_or_one_before_the_choice(db, world, redis):
    page, sheet, row = await setup(db, world, link=False)
    author = world.users["priya"].id
    sid = _sheet_id(sheet)
    assert await foundry_sheets.auto_send(db, redis, sid, author) == "not_linked"
    character = world.characters["Ossian Vale"]
    character.foundry_document_id = "3HEoe8SqQ0mhL4pv"
    await db.flush()
    await observe(db, row, character, level=3)
    assert await foundry_sheets.auto_send(db, redis, sid, author) == "pending"
    assert not await _commands(db)


async def test_an_old_module_gets_nothing(db, world, redis):
    page, sheet, row, character = await chosen(db, world)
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


# ── The picture ──────────────────────────────────────────────────────────────

PICTURE = "https://pictures.example/ossian.png"


async def _pictured(db, world, *, module="5.1.0-rc1"):
    page, sheet, row, character = await chosen(db, world)
    row.module_version = module
    page.image_url = PICTURE
    await db.flush()
    return page, row, character


async def test_a_new_picture_goes_to_the_portrait_and_token(db, world, redis):
    page, row, character = await _pictured(db, world)
    assert await foundry_sheets.auto_picture(db, redis, page.id, now=NOW) == "queued"
    (cmd,) = await _commands(db, kind="set_play")
    assert cmd.source_index == foundry_sheets.PICTURE_INDEX
    assert cmd.payload == {
        "document_id": character.foundry_document_id,
        "values": [],
        "picture": {"img": PICTURE},
    }
    # a hero point reset's stale check never drops it
    kept = await foundry_sheets.drop_stale_resets(db, row.campaign_id, [cmd], NOW)
    assert kept == [cmd]
    # replaced again before the world opens: still one
    page.image_url = "https://pictures.example/ossian-2.png"
    await db.flush()
    assert await foundry_sheets.auto_picture(db, redis, page.id, now=NOW) == "coalesced"
    (cmd,) = await _commands(db, kind="set_play")
    assert cmd.payload["picture"]["img"].endswith("ossian-2.png")


async def test_a_removed_picture_leaves_foundrys_alone(db, world, redis):
    page, row, character = await _pictured(db, world)
    page.image_url = None
    await db.flush()
    assert await foundry_sheets.auto_picture(db, redis, page.id) == "removed"
    assert not await _commands(db, kind="set_play")


async def test_a_picture_brought_in_from_foundry_is_never_sent_back(db, world, redis):
    page, row, character = await _pictured(db, world)
    row.origin = "https://foundry.example:30000"
    page.image_source_url = "https://foundry.example:30000/worlds/w1/ossian.webp"
    await db.flush()
    assert await foundry_sheets.auto_picture(db, redis, page.id) == "from_foundry"
    assert not await _commands(db, kind="set_play")


async def test_a_picture_needs_the_new_module_and_a_chosen_link(db, world, redis):
    page, row, character = await _pictured(db, world, module="5.0.0")
    assert await foundry_sheets.auto_picture(db, redis, page.id) == "old_module"
    assert not await _commands(db, kind="set_play")


async def test_a_page_picture_change_is_noted_for_after_the_commit(db, world, redis):
    page, row, character = await _pictured(db, world)
    db.sync_session.info.pop(foundry_autosend._PICTURES, None)
    page.image_url = "https://pictures.example/new.png"
    await db.flush()
    with patch.object(foundry_tasks.auto_send_picture, "delay") as delay:
        foundry_autosend._after_commit(db.sync_session)
    delay.assert_called_once_with(str(page.id))
