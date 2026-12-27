"""The party ledger and Foundry (#1464, D373, D374).

Foundry is the source of truth: Wayside Table sends *changes* (coins by the
difference, the ledger's own items), coins changed in Foundry come back as
ledger entries by themselves, and items Foundry shows that the ledger doesn't
become suggestions the GM decides.

Who is who: as in ``test_foundry_sheets`` (Priya plays Ossian Vale, Marcus
plays Wren Halloway, Dana is a GM). Seelah's pf2e fixture carries 2 gp and
3 sp (230 copper). The test database aliases ``commit`` to ``flush``.
"""

from __future__ import annotations

import copy
import uuid
from datetime import timedelta
from decimal import Decimal
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select

from app.foundry.adapters import ledger_items as L
from app.foundry.adapters import pf2e_character as C
from app.models.foundry import FoundryCommand, FoundrySuggestion
from app.models.loot import GoldLedgerEntry, LootEntry
from app.services import (
    foundry_autosend,
    foundry_ledger,
    foundry_link,
    foundry_members,
    foundry_push,
    foundry_sheets,
)
from app.tasks import foundry_tasks
from tests.foundry.conftest import ClockedRedis
from tests.sheets.test_foundry_sheets import ACTOR, NOW, chosen, link_of, seelah


@pytest.fixture
def redis(monkeypatch):
    fake = ClockedRedis()
    monkeypatch.setattr(foundry_link, "redis_client", lambda: fake)
    return fake


def coin(slug: str, qty: int, item_id: str) -> dict:
    return {
        "_id": item_id,
        "name": slug.replace("-", " ").title(),
        "type": "treasure",
        "system": {"slug": slug, "category": "coin", "quantity": qty},
    }


def actor_with(*, gp: int | None = None, extra: list | None = None, drop=()) -> dict:
    """Seelah, with her gold set to *gp* (silver kept), *extra* items added and
    the items named in *drop* gone."""
    a = seelah(1)
    items = [i for i in a["items"] if i.get("name") not in drop]
    if gp is not None:
        for i in items:
            if (i.get("system") or {}).get("slug") == "gold-pieces":
                i["system"]["quantity"] = gp
    a["items"] = items + list(extra or [])
    return a


async def report(db, row, actor):
    return await foundry_sheets.store_build(
        db, row.campaign_id, row.id, {"id": ACTOR, "actor": actor}, NOW
    )


async def linked(db, world, *, module="5.1.0-rc1"):
    page, sheet, row, character = await chosen(db, world, level=1)
    row.module_version = module
    await db.flush()
    return page, sheet, row, character


async def movements(db, character, origin=None):
    q = select(GoldLedgerEntry).where(GoldLedgerEntry.character_id == character.id)
    if origin is not None:
        q = q.where(GoldLedgerEntry.foundry_origin == origin)
    return (await db.scalars(q.execution_options(populate_existing=True))).all()


async def ledger_command(db, character):
    return await db.scalar(
        select(FoundryCommand)
        .where(
            FoundryCommand.source_id == character.id,
            FoundryCommand.source_index == foundry_ledger.LEDGER_INDEX,
        )
        # the active one first, when an earlier one failed
        .order_by(FoundryCommand.status != "queued", FoundryCommand.created_at.desc())
        .limit(1)
        .execution_options(populate_existing=True)
    )


async def suggestions(db, character, status="pending"):
    return (
        await db.scalars(
            select(FoundrySuggestion)
            .where(
                FoundrySuggestion.character_id == character.id,
                FoundrySuggestion.status == status,
            )
            .execution_options(populate_existing=True)
        )
    ).all()


def ledger_url(world, tail=""):
    return f"/api/campaigns/{world.campaign.id}/{tail}"


# ── Coins: reading and counting ──────────────────────────────────────────────


def test_coins_are_read_per_system_and_counted_in_copper():
    a = seelah(1)
    assert L.coins_of("pf2e", a) == {"pp": 0, "gp": 2, "sp": 3, "cp": 0}
    assert L.value_cp("pf2e", L.coins_of("pf2e", a)) == 230
    five = {"system": {"currency": {"pp": 1, "gp": 2, "ep": 2, "sp": 0, "cp": 5}}}
    assert L.value_cp("dnd5e", L.coins_of("dnd5e", five)) == 1000 + 200 + 100 + 5
    assert L.coins_of("dnd5e", {"system": {}}) is None, "no coins reported"
    assert L.split_cp("pf2e", -1250) == {"gp": -12, "sp": -5}
    assert L.split_cp("dnd5e", 1250, "sp") == {"sp": 125}


def test_a_ledger_line_is_in_coins_or_not_at_all():
    assert foundry_ledger.entry_cp("pf2e", Decimal("12.5"), None) == 1250
    assert foundry_ledger.entry_cp("pf2e", Decimal("3"), "sp") == 30
    assert foundry_ledger.entry_cp("dnd5e", Decimal("2"), "Electrum") == 100
    assert foundry_ledger.entry_cp("pf2e", Decimal("2"), "ep") is None
    assert foundry_ledger.entry_cp("pf2e", Decimal("2"), "favours") is None


def test_the_ledgers_items_and_coins_are_never_part_of_the_build():
    a = seelah(1)
    plain = C.project_build(a)
    flagged = copy.deepcopy(a)
    flagged["items"].append(
        {
            "_id": "LOOT1",
            "name": "Glittering Idol",
            "type": "treasure",
            "flags": {"quest-board": {"loot": str(uuid.uuid4())}},
            "system": {"quantity": 1},
        }
    )
    assert C.build_hash(C.project_build(flagged)) == C.build_hash(plain)
    carried = L.carried_of("pf2e", flagged)
    assert not any(i["name"] in ("Gold Pieces", "Silver Pieces") for i in carried)
    idol = next(i for i in carried if i["id"] == "LOOT1")
    assert idol["loot"] and not idol["row"]


# ── Coins changed in Foundry become ledger entries ───────────────────────────


async def test_the_first_report_after_linking_opens_the_ledger_with_foundrys_coins(
    world, db, redis
):
    page, sheet, row, character = await linked(db, world)
    db.add(
        GoldLedgerEntry(
            campaign_id=world.campaign.id,
            amount=Decimal("1"),
            currency="gp",
            character_id=character.id,
        )
    )
    await db.flush()
    await report(db, row, actor_with())
    opening = await movements(db, character, "opening")
    assert len(opening) == 1
    # Foundry has 2.30 gp; the ledger had 1 gp: the opening is the difference.
    assert opening[0].amount == Decimal("1.30")
    assert opening[0].description == "Matched to Foundry's coins when linked"
    link = await link_of(db, row, character)
    assert link.ledger["expected_cp"] == 230


async def test_coins_spent_in_foundry_become_one_entry_and_a_repeat_adds_nothing(
    world, db, redis
):
    page, sheet, row, character = await linked(db, world)
    await report(db, row, actor_with())
    await report(db, row, actor_with(gp=1))
    await report(db, row, actor_with(gp=1))  # the same report again
    changes = await movements(db, character, "change")
    assert [c.amount for c in changes] == [Decimal("-1.00")]
    assert changes[0].description == foundry_ledger.DESC_CHANGE
    assert changes[0].character_id == character.id


async def test_a_report_while_quest_boards_coins_are_with_foundry_writes_nothing(
    world, db, redis
):
    page, sheet, row, character = await linked(db, world)
    await report(db, row, actor_with())
    link = await link_of(db, row, character)
    db.add(
        FoundryCommand(
            campaign_id=world.campaign.id,
            kind="set_play",
            payload={
                "document_id": ACTOR,
                "values": [],
                "ledger": {"system": "pf2e", "coins": {"gp": 5}, "coins_cp": 500},
            },
            source_type="character_sheet",
            source_id=character.id,
            source_index=foundry_ledger.LEDGER_INDEX,
            link_id=link.id,
            label="Ossian",
            status="sent",
            created_at=NOW,
            expires_at=NOW + foundry_push.COMMAND_LIFETIME,
        )
    )
    await db.flush()
    await report(db, row, actor_with(gp=7))
    assert await movements(db, character, "change") == []


# ── Wayside Table's gold goes to Foundry as a change ───────────────────────────


async def test_gold_for_a_linked_character_goes_as_a_difference_and_coalesces(
    api, world, db, redis
):
    page, sheet, row, character = await linked(db, world)
    await report(db, row, actor_with())
    for amount in ("50", "-20"):
        r = await api(
            "dana",
            "POST",
            ledger_url(world, "gold"),
            json={
                "amount": amount,
                "currency": "gp",
                "character_id": str(character.id),
            },
        )
        assert r.status_code in (200, 201), r.text
        assert await foundry_ledger.flush(db, redis, character.id, now=NOW) in (
            "queued",
            "coalesced",
        )
    cmd = await ledger_command(db, character)
    assert cmd.kind == "set_play" and cmd.status == "queued"
    assert cmd.payload["ledger"]["coins"] == {"gp": 30}
    assert cmd.payload["values"] == []
    # A ledger change belongs to no session: the hero reset's stale check, run
    # on every claimed batch, never drops it (rc1 live check: it always did).
    kept = await foundry_sheets.drop_stale_resets(db, world.campaign.id, [cmd], NOW)
    assert kept == [cmd]
    cmd = await ledger_command(db, character)
    assert cmd.status == "queued"
    # The answer: Foundry has the 30 gp now, so its report of it is no change.
    await foundry_push.apply_result(
        db,
        world.campaign.id,
        cmd.id,
        {"ok": True, "result": {"document_id": ACTOR, "coins": {"gp": 30}}},
        NOW,
    )
    link = await link_of(db, row, character)
    assert link.ledger["expected_cp"] == 230 + 3000
    await report(db, row, actor_with(gp=32))
    assert await movements(db, character, "change") == []


async def test_gold_before_the_ledger_has_opened_or_made_in_foundry_is_never_sent(
    api, world, db, redis
):
    page, sheet, row, character = await linked(db, world)
    r = await api(
        "dana",
        "POST",
        ledger_url(world, "gold"),
        json={"amount": "5", "character_id": str(character.id)},
    )
    assert r.status_code in (200, 201), r.text
    # No report yet: the opening entry will reconcile it, so nothing is sent.
    assert await foundry_ledger.flush(db, redis, character.id, now=NOW) == "nothing"
    await report(db, row, actor_with())
    change = (await movements(db, character, "opening"))[0]
    await foundry_ledger.note_gold(db, change, -1)
    assert await foundry_ledger.flush(db, redis, character.id, now=NOW) == "nothing"


async def test_an_old_module_gets_no_ledger_command(api, world, db, redis):
    page, sheet, row, character = await linked(db, world, module="5.0.0")
    await report(db, row, actor_with())
    await api(
        "dana",
        "POST",
        ledger_url(world, "gold"),
        json={"amount": "5", "character_id": str(character.id)},
    )
    assert await foundry_ledger.flush(db, redis, character.id, now=NOW) == "old_module"


async def test_a_purse_that_cant_pay_is_kept_for_the_gm(api, world, db, redis):
    page, sheet, row, character = await linked(db, world)
    await report(db, row, actor_with())
    await api(
        "dana",
        "POST",
        ledger_url(world, "gold"),
        json={"amount": "-500", "character_id": str(character.id)},
    )
    await foundry_ledger.flush(db, redis, character.id, now=NOW)
    cmd = await ledger_command(db, character)
    await foundry_push.apply_result(
        db,
        world.campaign.id,
        cmd.id,
        {"ok": False, "error_code": "invalid", "error": "Not enough coins."},
        NOW,
    )
    r = await api(
        "dana",
        "GET",
        ledger_url(world, f"lore/{page.id}/foundry-suggestions"),
    )
    assert r.json()["problem"] == "Not enough coins."
    link = await link_of(db, row, character)
    assert link.ledger["expected_cp"] == 230, "nothing moved"


async def _refused_withdrawal(api, world, db, redis, character, amount="-1000"):
    r = await api(
        "dana",
        "POST",
        ledger_url(world, "gold"),
        json={"amount": amount, "currency": "gp", "character_id": str(character.id)},
    )
    assert r.status_code in (200, 201), r.text
    assert await foundry_ledger.flush(db, redis, character.id, now=NOW) == "queued"
    cmd = await ledger_command(db, character)
    await foundry_push.apply_result(
        db,
        world.campaign.id,
        cmd.id,
        {"ok": False, "error_code": "invalid", "error": "Not enough coins."},
        NOW,
    )
    return r.json()["id"]


async def test_removing_a_refused_line_sends_nothing(api, world, db, redis):
    """rc2 live check: deleting a refused -1000 gp line sent +1000 gp, undoing a
    change Foundry never made. A refusal is kept per line, and settles it."""
    page, sheet, row, character = await linked(db, world)
    await report(db, row, actor_with())
    gold_id = await _refused_withdrawal(api, world, db, redis, character)
    r = await api("dana", "DELETE", ledger_url(world, f"gold/{gold_id}"))
    assert r.status_code == 204, r.text
    assert await foundry_ledger.flush(db, redis, character.id, now=NOW) == "nothing"
    cmd = await ledger_command(db, character)
    assert cmd is None or cmd.status != "queued"
    link = await link_of(db, row, character)
    assert link.ledger.get("refused") == {}
    assert link.ledger["expected_cp"] == 230


async def test_after_a_refusal_a_corrected_line_sends_only_itself(
    api, world, db, redis
):
    """Refused -1000, then the GM removes it and enters -2 instead: only -2 goes,
    worked out from what Foundry really took (nothing)."""
    page, sheet, row, character = await linked(db, world)
    await report(db, row, actor_with())
    gold_id = await _refused_withdrawal(api, world, db, redis, character)
    await api("dana", "DELETE", ledger_url(world, f"gold/{gold_id}"))
    r = await api(
        "dana",
        "POST",
        ledger_url(world, "gold"),
        json={"amount": "-2", "currency": "gp", "character_id": str(character.id)},
    )
    assert r.status_code in (200, 201), r.text
    assert await foundry_ledger.flush(db, redis, character.id, now=NOW) == "queued"
    cmd = await ledger_command(db, character)
    assert cmd.status == "queued"
    assert cmd.payload["ledger"]["coins_cp"] == -200
    # Only the new line: the refused one is settled, not sent.
    assert set(cmd.payload["ledger"]["gold_entries"]) == {r.json()["id"]}


async def test_a_refused_line_never_holds_back_another_change(api, world, db, redis):
    page, sheet, row, character = await linked(db, world)
    await report(db, row, actor_with())
    await _refused_withdrawal(api, world, db, redis, character)
    r = await api(
        "dana",
        "POST",
        ledger_url(world, "gold"),
        json={"amount": "5", "currency": "gp", "character_id": str(character.id)},
    )
    assert r.status_code in (200, 201), r.text
    assert await foundry_ledger.flush(db, redis, character.id, now=NOW) == "queued"
    cmd = await ledger_command(db, character)
    assert cmd.payload["ledger"]["coins_cp"] == 500


async def test_a_refused_line_brought_back_is_tried_again(api, world, db, redis):
    page, sheet, row, character = await linked(db, world)
    await report(db, row, actor_with())
    gold_id = await _refused_withdrawal(api, world, db, redis, character, "-3")
    await api("dana", "DELETE", ledger_url(world, f"gold/{gold_id}"))
    await foundry_ledger.flush(db, redis, character.id, now=NOW)
    r = await api("dana", "POST", ledger_url(world, f"gold/{gold_id}/restore"))
    assert r.status_code == 200, r.text
    assert await foundry_ledger.flush(db, redis, character.id, now=NOW) == "queued"
    cmd = await ledger_command(db, character)
    assert cmd.payload["ledger"]["coins_cp"] == -300


async def test_a_late_success_after_a_refusal_clears_it(api, world, db, redis):
    """A command failed for want of an answer can still be applied late: then
    the coins did move, and the line is no longer counted as refused."""
    page, sheet, row, character = await linked(db, world)
    await report(db, row, actor_with())
    gold_id = await _refused_withdrawal(api, world, db, redis, character, "-1")
    cmd = await ledger_command(db, character)
    await foundry_ledger.on_result(db, cmd, True, {"document_id": ACTOR}, NOW)
    link = await link_of(db, row, character)
    assert gold_id not in (link.ledger.get("refused") or {})


async def test_a_failed_item_add_then_removing_the_line_sends_no_removal(
    api, world, db, redis
):
    page, sheet, row, character = await linked(db, world)
    await report(db, row, actor_with())
    r = await api(
        "dana",
        "POST",
        ledger_url(world, "loot"),
        json={
            "name": "Glittering Idol",
            "qty": 1,
            "holder": {"kind": "character", "character_id": str(character.id)},
        },
    )
    line_id = r.json()["id"]
    await foundry_ledger.flush(db, redis, character.id, now=NOW)
    cmd = await ledger_command(db, character)
    await foundry_push.apply_result(
        db,
        world.campaign.id,
        cmd.id,
        {"ok": False, "error_code": "invalid", "error": "Foundry said no."},
        NOW,
    )
    r = await api("dana", "DELETE", ledger_url(world, f"loot/{line_id}"))
    assert r.status_code == 204, r.text
    # Nothing was ever added, so there is nothing to take away.
    assert await foundry_ledger.flush(db, redis, character.id, now=NOW) == "nothing"
    line = await db.get(LootEntry, uuid.UUID(line_id), populate_existing=True)
    assert line.foundry_item_id is None


# ── Ledger items go to Foundry ───────────────────────────────────────────────


async def test_a_line_given_to_a_character_goes_and_its_item_is_remembered(
    api, world, db, redis
):
    page, sheet, row, character = await linked(db, world)
    await report(db, row, actor_with())
    r = await api(
        "dana",
        "POST",
        ledger_url(world, "loot"),
        json={
            "name": "Glittering Idol",
            "qty": 2,
            "holder": {"kind": "character", "character_id": str(character.id)},
        },
    )
    assert r.status_code in (200, 201), r.text
    line_id = r.json()["id"]
    assert await foundry_ledger.flush(db, redis, character.id, now=NOW) == "queued"
    cmd = await ledger_command(db, character)
    entries = cmd.payload["ledger"]["loot"]["entries"]
    assert [(e["entry"], e["name"], e["qty"], e["item_id"]) for e in entries] == [
        (line_id, "Glittering Idol", 2, None)
    ]
    assert cmd.payload["ledger"]["loot"]["packs"] == ["pf2e.equipment-srd"]
    await foundry_push.apply_result(
        db,
        world.campaign.id,
        cmd.id,
        {
            "ok": True,
            "result": {
                "document_id": ACTOR,
                "loot": {"items": {line_id: "IDOL1"}, "created": 1, "removed": 0},
            },
        },
        NOW,
    )
    line = await db.get(LootEntry, uuid.UUID(line_id), populate_existing=True)
    assert line.foundry_item_id == "IDOL1"
    # The sheet shows it, read from the ledger.
    items = await api("priya", "GET", ledger_url(world, f"lore/{page.id}/ledger-items"))
    assert [(i["name"], i["qty"]) for i in items.json()] == [("Glittering Idol", 2)]


async def test_the_after_commit_hook_queues_a_flush_and_a_rollback_forgets(db):
    cid = uuid.uuid4()
    foundry_ledger._mark(db, cid)
    with patch.object(foundry_autosend, "queue_autosend_task") as publish:
        foundry_ledger._after_commit(db.sync_session)
    publish.assert_called_once_with(foundry_tasks.ledger_flush, str(cid))
    foundry_ledger._mark(db, cid)
    foundry_ledger._after_rollback(db.sync_session)
    with patch.object(foundry_autosend, "queue_autosend_task") as publish:
        foundry_ledger._after_commit(db.sync_session)
    publish.assert_not_called()


# ── Suggested updates ────────────────────────────────────────────────────────


IDOL = {"_id": "IDOL9", "name": "Glittering Idol", "type": "treasure", "system": {}}


async def test_an_item_picked_up_in_foundry_is_suggested_and_the_gm_adds_it(
    api, world, db, redis
):
    page, sheet, row, character = await linked(db, world)
    await report(db, row, actor_with(extra=[IDOL]))
    pending = {s.name: s for s in await suggestions(db, character)}
    assert "Glittering Idol" in pending and pending["Glittering Idol"].kind == "gained"
    sid = pending["Glittering Idol"].id
    # A player sees none of it.
    assert (
        await api("priya", "GET", ledger_url(world, "foundry/suggestions"))
    ).status_code == 403
    listed = await api("dana", "GET", ledger_url(world, "foundry/suggestions"))
    assert any(s["name"] == "Glittering Idol" for s in listed.json())
    refused = await api(
        "priya", "POST", ledger_url(world, f"foundry/suggestions/{sid}/accept"), json={}
    )
    assert refused.status_code == 403
    r = await api(
        "dana", "POST", ledger_url(world, f"foundry/suggestions/{sid}/accept"), json={}
    )
    assert r.status_code == 200, r.text
    line = await db.get(LootEntry, uuid.UUID(r.json()["loot_entry_id"]))
    assert line.name == "Glittering Idol" and line.foundry_item_id == "IDOL9"
    assert line.holder_character_id == character.id
    # The next report agrees with the ledger: nothing more to suggest about it.
    await report(db, row, actor_with(extra=[IDOL]))
    names = {s.name for s in await suggestions(db, character)}
    assert "Glittering Idol" not in names
    # And Foundry's own item becomes the ledger's: marked, not made again.
    await foundry_ledger.flush(db, redis, character.id, now=NOW)
    cmd = await ledger_command(db, character)
    assert cmd.payload["ledger"]["loot"]["entries"][0]["item_id"] == "IDOL9"


async def test_a_build_row_read_in_from_foundry_is_never_suggested(
    api, world, db, redis
):
    """rc4 live check: an unflagged item the sheet already lists as a build row
    (read in by "Use Foundry's character" or Update from Foundry) is the
    character's gear, never treasure; a stale suggestion for it is cleared."""
    from app.models.sheet import CharacterSheet

    page, sheet, row, character = await linked(db, world)
    await report(db, row, actor_with(extra=[IDOL]))
    assert "Glittering Idol" in {s.name for s in await suggestions(db, character)}
    record = await db.scalar(
        select(CharacterSheet).where(CharacterSheet.id == uuid.UUID(str(sheet["id"])))
    )
    record.entries = [
        *(record.entries or []),
        {"field": "inventory", "kind": "item", "name": "Glittering  idol"},
    ]
    await db.flush()
    await report(db, row, actor_with(extra=[IDOL]))
    assert "Glittering Idol" not in {s.name for s in await suggestions(db, character)}


async def test_not_treasure_is_remembered(api, world, db, redis):
    page, sheet, row, character = await linked(db, world)
    await report(db, row, actor_with(extra=[IDOL]))
    sid = next(
        s.id for s in await suggestions(db, character) if s.name == "Glittering Idol"
    )
    r = await api(
        "dana", "POST", ledger_url(world, f"foundry/suggestions/{sid}/dismiss")
    )
    assert r.status_code == 200
    await report(db, row, actor_with(extra=[IDOL]))
    assert "Glittering Idol" not in {s.name for s in await suggestions(db, character)}
    again = await api(
        "dana", "POST", ledger_url(world, f"foundry/suggestions/{sid}/accept"), json={}
    )
    assert again.status_code == 409


async def test_a_ledger_item_foundry_no_longer_has_is_suggested_and_can_go_back_to_the_party(
    api, world, db, redis
):
    page, sheet, row, character = await linked(db, world)
    line = LootEntry(
        campaign_id=world.campaign.id,
        name="Ring of Feather Falling",
        qty=1,
        holder_kind="character",
        holder_character_id=character.id,
        foundry_item_id="RING1",
    )
    db.add(line)
    await db.flush()
    await report(db, row, actor_with())
    removed = [s for s in await suggestions(db, character) if s.kind == "removed"]
    assert [s.loot_entry_id for s in removed] == [line.id]
    bad = await api(
        "dana",
        "POST",
        ledger_url(world, f"foundry/suggestions/{removed[0].id}/accept"),
        json={"action": "move"},
    )
    assert bad.status_code == 422
    r = await api(
        "dana",
        "POST",
        ledger_url(world, f"foundry/suggestions/{removed[0].id}/accept"),
        json={"action": "pool"},
    )
    assert r.status_code == 200, r.text
    await db.refresh(line)
    assert line.holder_kind == "pool" and line.deleted_at is None


async def test_an_item_that_moved_to_another_character_in_foundry_is_suggested(
    api, world, db, redis
):
    page, sheet, row, character = await linked(db, world)
    wren = world.characters["Wren Halloway"]
    line = LootEntry(
        campaign_id=world.campaign.id,
        name="Rope",
        qty=1,
        holder_kind="character",
        holder_character_id=wren.id,
        foundry_item_id="ROPE0",
    )
    db.add(line)
    await db.flush()
    rope = {
        "_id": "ROPE1",
        "name": "Rope",
        "type": "equipment",
        "flags": {"quest-board": {"loot": str(line.id)}},
        "system": {"quantity": 1},
    }
    await report(db, row, actor_with(extra=[rope]))
    moved = [s for s in await suggestions(db, character) if s.kind == "moved"]
    assert len(moved) == 1 and moved[0].from_character_id == wren.id
    listed = (await api("dana", "GET", ledger_url(world, "foundry/suggestions"))).json()
    shown = next(s for s in listed if s["kind"] == "moved")
    assert shown["from_character_name"] == "Wren Halloway"
    r = await api(
        "dana",
        "POST",
        ledger_url(world, f"foundry/suggestions/{moved[0].id}/accept"),
        json={},
    )
    assert r.status_code == 200, r.text
    await db.refresh(line)
    assert line.holder_character_id == character.id and line.foundry_item_id == "ROPE1"


async def test_suggestions_never_cross_campaigns(api, world, db, redis):
    page, sheet, row, character = await linked(db, world)
    await report(db, row, actor_with(extra=[IDOL]))
    sid = next(s.id for s in await suggestions(db, character))
    other = uuid.uuid4()
    r = await api(
        "dana", "POST", f"/api/campaigns/{other}/foundry/suggestions/{sid}/dismiss"
    )
    assert r.status_code in (403, 404)


# ── A send that ends without an answer, or is answered in part (#1769) ───────


async def _gold(api, world, character, amount):
    r = await api(
        "dana",
        "POST",
        ledger_url(world, "gold"),
        json={"amount": amount, "currency": "gp", "character_id": str(character.id)},
    )
    assert r.status_code in (200, 201), r.text
    return r.json()["id"]


async def _idol(api, world, character, name="Glittering Idol", qty=1):
    r = await api(
        "dana",
        "POST",
        ledger_url(world, "loot"),
        json={
            "name": name,
            "qty": qty,
            "holder": {"kind": "character", "character_id": str(character.id)},
        },
    )
    assert r.status_code in (200, 201), r.text
    return r.json()["id"]


async def _state(db, row, character):
    return (await link_of(db, row, character)).ledger


async def _queued(api, world, db, redis):
    """Five gold and an idol for Ossian, waiting for Foundry."""
    page, sheet, row, character = await linked(db, world)
    await report(db, row, actor_with())
    gold_id = await _gold(api, world, character, "5")
    line_id = await _idol(api, world, character)
    assert await foundry_ledger.flush(db, redis, character.id, now=NOW) == "queued"
    return row, character, gold_id, line_id, await ledger_command(db, character)


async def test_a_send_foundry_never_took_goes_back_to_be_sent(api, world, db, redis):
    row, character, gold_id, line_id, cmd = await _queued(api, world, db, redis)
    old = cmd.id
    later = NOW + foundry_push.COMMAND_LIFETIME + timedelta(minutes=1)
    assert await foundry_push.expire_commands(db, later) == 1
    state = await _state(db, row, character)
    assert state["outbox_cp"] == 500
    assert state["outbox_entries"] == {gold_id: 500}
    assert not state.get("refused") and not state.get("problem")
    assert await foundry_ledger.flush(db, redis, character.id, now=later) == "queued"
    again = await ledger_command(db, character)
    assert again.id != old
    assert again.payload["ledger"]["coins_cp"] == 500
    assert [e["entry"] for e in again.payload["ledger"]["loot"]["entries"]] == [line_id]


async def test_a_send_that_waited_too_long_after_a_try_is_not_sent_again(
    api, world, db, redis
):
    row, character, gold_id, line_id, cmd = await _queued(api, world, db, redis)
    cmd.attempts = 1  # taken once, then put back in the queue unanswered
    await db.flush()
    later = NOW + foundry_push.COMMAND_LIFETIME + timedelta(minutes=1)
    assert await foundry_push.expire_commands(db, later) == 1
    state = await _state(db, row, character)
    assert state["refused"] == {gold_id: 500}
    assert not state.get("outbox_cp")
    assert await foundry_ledger.flush(db, redis, character.id, now=later) == "nothing"


async def test_a_send_that_was_never_answered_is_shown_and_not_sent_again(
    api, world, db, redis
):
    row, character, gold_id, line_id, cmd = await _queued(api, world, db, redis)
    cmd.status = "sent"
    cmd.attempts = foundry_push.MAX_ATTEMPTS
    cmd.sent_at = NOW
    await db.flush()
    later = NOW + timedelta(hours=1)
    await foundry_push.requeue_commands(
        db, world.campaign.id, later, stale_before=later
    )
    await db.refresh(cmd)
    assert (cmd.status, cmd.error_code) == ("failed", "no_answer")
    state = await _state(db, row, character)
    assert state["refused"] == {gold_id: 500}
    assert state["problem"] == foundry_push.MSG_NO_ANSWER
    assert await foundry_ledger.flush(db, redis, character.id, now=later) == "nothing"

    # Foundry answers late that it couldn't: that was counted already.
    await foundry_push.apply_result(
        db,
        world.campaign.id,
        cmd.id,
        {"ok": False, "error_code": "invalid", "error": "Not enough coins."},
        later,
    )
    assert (await _state(db, row, character))["refused"] == {gold_id: 500}


async def test_a_late_yes_after_no_answer_settles_it(api, world, db, redis):
    row, character, gold_id, line_id, cmd = await _queued(api, world, db, redis)
    cmd.status = "sent"
    cmd.attempts = foundry_push.MAX_ATTEMPTS
    cmd.sent_at = NOW
    await db.flush()
    later = NOW + timedelta(hours=1)
    await foundry_push.requeue_commands(
        db, world.campaign.id, later, stale_before=later
    )
    await foundry_push.apply_result(
        db,
        world.campaign.id,
        cmd.id,
        {
            "ok": True,
            "result": {
                "document_id": ACTOR,
                "loot": {"items": {line_id: "IDOL1"}, "created": 1, "removed": 0},
            },
        },
        later,
    )
    state = await _state(db, row, character)
    assert not state.get("refused")
    assert state["expected_cp"] == 730


async def test_a_send_the_gm_cancels_is_shown_as_not_made(api, world, db, redis):
    row, character, gold_id, line_id, cmd = await _queued(api, world, db, redis)
    await foundry_push.cancel_command(db, world.campaign.id, cmd.id, NOW)
    state = await _state(db, row, character)
    assert state["refused"] == {gold_id: 500}
    assert state["problem"] == "That change was canceled."
    assert await foundry_ledger.flush(db, redis, character.id, now=NOW) == "nothing"


async def test_a_send_foundry_may_have_made_is_not_added_to(api, world, db, redis):
    """Sent once and back in the queue: the module knows it by its id, so
    changing it now would lose what was added."""
    row, character, gold_id, line_id, cmd = await _queued(api, world, db, redis)
    cmd.attempts = 1
    await db.flush()
    await _gold(api, world, character, "1")
    assert await foundry_ledger.flush(db, redis, character.id, now=NOW) == "busy"
    await db.refresh(cmd)
    assert cmd.payload["ledger"]["coins_cp"] == 500
    # And Foundry's report meanwhile may already hold those coins.
    await report(db, row, actor_with(gp=7))
    assert await movements(db, character, "change") == []


async def test_a_waiting_send_that_grows_wakes_foundry_again(
    api, world, db, redis, monkeypatch
):
    row, character, gold_id, line_id, cmd = await _queued(api, world, db, redis)
    nudge = AsyncMock()
    monkeypatch.setattr(foundry_push, "publish_nudge", nudge)
    await _gold(api, world, character, "1")
    assert await foundry_ledger.flush(db, redis, character.id, now=NOW) == "coalesced"
    nudge.assert_awaited_once()


async def test_items_made_before_one_failed_are_not_made_again(api, world, db, redis):
    page, sheet, row, character = await linked(db, world)
    await report(db, row, actor_with())
    first = await _idol(api, world, character, "Glittering Idol")
    second = await _idol(api, world, character, "Silver Mirror")
    await foundry_ledger.flush(db, redis, character.id, now=NOW)
    cmd = await ledger_command(db, character)
    await foundry_push.apply_result(
        db,
        world.campaign.id,
        cmd.id,
        {
            "ok": True,
            "result": {
                "document_id": ACTOR,
                "loot": {
                    "items": {first: "IDOL1"},
                    "created": 1,
                    "removed": 0,
                    "error": True,
                },
            },
        },
        NOW,
    )
    line = await db.get(LootEntry, uuid.UUID(first), populate_existing=True)
    assert line.foundry_item_id == "IDOL1"
    state = await _state(db, row, character)
    assert state["loot_sent"] == {first: 1}
    assert state["problem"]
    assert await foundry_ledger.flush(db, redis, character.id, now=NOW) == "queued"
    again = await ledger_command(db, character)
    sent = {e["entry"]: e for e in again.payload["ledger"]["loot"]["entries"]}
    assert second in sent
    assert first not in sent or sent[first]["item_id"] == "IDOL1"


async def test_linking_another_actor_ends_what_was_on_its_way(api, world, db, redis):
    row, character, gold_id, line_id, cmd = await _queued(api, world, db, redis)
    cmd.status = "failed"
    cmd.error_code = "no_answer"
    await db.flush()
    await _gold(api, world, character, "1")
    await foundry_ledger.flush(db, redis, character.id, now=NOW)
    waiting = await ledger_command(db, character)
    assert waiting.id != cmd.id and waiting.status == "queued"
    await foundry_members.set_link(db, world.campaign.id, character.id, None)
    for old in (cmd, waiting):
        await db.refresh(old)
        assert (old.status, old.error_code) == ("cancelled", "stale")
    # A late answer about the old actor changes nothing.
    await foundry_push.apply_result(
        db, world.campaign.id, cmd.id, {"ok": True, "result": {}}, NOW
    )
    await db.refresh(character)
    assert character.foundry_document_id is None


# ── Smaller faults (#1776) ───────────────────────────────────────────────────


async def test_an_old_suggestion_never_takes_an_item_from_who_holds_it_now(
    api, world, db, redis
):
    page, sheet, row, character = await linked(db, world)
    wren = world.characters["Wren Halloway"]
    line = LootEntry(
        campaign_id=world.campaign.id,
        name="Ring of Feather Falling",
        qty=1,
        holder_kind="character",
        holder_character_id=character.id,
        foundry_item_id="RING1",
    )
    db.add(line)
    await db.flush()
    await report(db, row, actor_with())
    [old] = [s for s in await suggestions(db, character) if s.kind == "removed"]
    old_id = old.id
    line.holder_character_id = wren.id
    await db.flush()
    r = await api(
        "dana",
        "POST",
        ledger_url(world, f"foundry/suggestions/{old_id}/accept"),
        json={},
    )
    assert r.status_code == 409
    assert r.json() == {"detail": foundry_ledger.MSG_MOVED_ON}
    await db.refresh(line)
    assert line.deleted_at is None and line.holder_character_id == wren.id
    left = [s.kind for s in await suggestions(db, character)]
    assert "removed" not in left


async def test_items_past_the_limit_are_said(api, world, db, redis, monkeypatch):
    monkeypatch.setattr(foundry_ledger, "MAX_LOOT", 2)
    page, sheet, row, character = await linked(db, world)
    await report(db, row, actor_with())
    ids = [await _idol(api, world, character, name=f"Idol {n}") for n in range(3)]

    async def sent():
        await foundry_ledger.flush(db, redis, character.id, now=NOW)
        cmd = await ledger_command(db, character)
        assert len(cmd.payload["ledger"]["loot"]["entries"]) == 2
        await foundry_push.apply_result(
            db,
            world.campaign.id,
            cmd.id,
            {"ok": True, "result": {"document_id": ACTOR, "loot": {"items": {}}}},
            NOW,
        )
        return await foundry_ledger.problem_for(db, world.campaign.id, character.id)

    assert "1 more isn't in Foundry" in await sent()
    r = await api("dana", "DELETE", ledger_url(world, f"loot/{ids[0]}"))
    assert r.status_code in (200, 204), r.text
    assert await sent() is None


@pytest.mark.parametrize(
    "answer",
    [
        {"ok": False, "error_code": "invalid", "error": "Foundry said no."},
        {
            "ok": True,
            "result": {"document_id": ACTOR, "loot": {"items": {}, "error": True}},
        },
    ],
    ids=["command-failed", "coins-moved-items-failed"],
)
async def test_items_foundry_keeps_failing_are_tried_three_times(
    api, world, db, redis, answer
):
    """#1774: a failed item is not recorded as sent, and is not resent forever."""
    page, sheet, row, character = await linked(db, world)
    await report(db, row, actor_with())
    line_id = await _idol(api, world, character)
    for attempt in (1, 2, 3):
        assert (
            await foundry_ledger.flush(db, redis, character.id, now=NOW) == "queued"
        ), attempt
        cmd = await ledger_command(db, character)
        entries = cmd.payload["ledger"]["loot"]["entries"]
        assert [e["entry"] for e in entries] == [line_id]
        await foundry_push.apply_result(db, world.campaign.id, cmd.id, answer, NOW)
        state = await _state(db, row, character)
        assert not state.get("loot_sent")
        assert state["problem"]
    assert await foundry_ledger.flush(db, redis, character.id, now=NOW) == "nothing"


# ── A change that couldn't be noted (#1820) ──────────────────────────────────


async def test_a_change_that_cant_be_noted_is_saved_and_noted_later(
    api, world, db, redis, monkeypatch
):
    page, sheet, row, character = await linked(db, world)
    await report(db, row, actor_with())
    real = foundry_ledger._chosen
    monkeypatch.setattr(
        foundry_ledger, "_chosen", AsyncMock(side_effect=RuntimeError("locked"))
    )
    for kind, body in (("gold", {"amount": "30"}), ("loot", {"name": "Lantern"})):
        holder = (
            {"character_id": str(character.id)}
            if kind == "gold"
            else {"holder": {"kind": "character", "character_id": str(character.id)}}
        )
        r = await api("dana", "POST", ledger_url(world, kind), json=body | holder)
        assert r.status_code in (200, 201), r.text
    late = db.sync_session.info[foundry_ledger._LATE]
    assert [(kind, sign) for kind, _id, sign, _key, _at in late] == [
        ("gold", 1),
        ("loot", 0),
    ]
    monkeypatch.setattr(foundry_ledger, "_chosen", real)
    assert not (await link_of(db, row, character)).ledger.get("outbox_cp")

    with patch.object(foundry_autosend, "queue_autosend_task") as queue:
        foundry_ledger._after_commit(db.sync_session)
    notes = [c.args for c in queue.call_args_list]
    assert [n[0] for n in notes] == [foundry_tasks.ledger_note] * 2

    for _task, kind, subject, sign, key, at in [*notes, notes[0]]:  # one came twice
        await foundry_ledger.note_late(db, kind, uuid.UUID(subject), sign, key, at)
    link = await link_of(db, row, character)
    assert link.ledger["outbox_cp"] == 3000
    assert link.ledger["loot_dirty"] is True


async def test_a_late_note_the_opening_entry_counted_is_not_sent(api, world, db, redis):
    page, sheet, row, character = await linked(db, world)
    made = await api(
        "dana",
        "POST",
        ledger_url(world, "gold"),
        json={"amount": "5", "character_id": str(character.id)},
    )
    noted_at = foundry_ledger.utcnow().isoformat()
    await report(db, row, actor_with())
    await foundry_ledger.note_late(
        db, "gold", uuid.UUID(made.json()["id"]), 1, "k", noted_at
    )
    assert not (await link_of(db, row, character)).ledger.get("outbox_cp")


async def test_a_released_savepoint_sends_nothing(db):
    character_id = uuid.uuid4()
    with patch.object(foundry_autosend, "queue_autosend_task") as queue:
        async with db.begin_nested():
            foundry_ledger._mark(db, character_id)
        queue.assert_not_called()
        foundry_ledger._after_commit(db.sync_session)
        queue.assert_called_once()
