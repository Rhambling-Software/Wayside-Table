"""The block, the reveal, and the table (lane 11 PR 12, #737; contract §3.8
routes #15–19; D206, D207, IS-419 to IS-422, IS-414 on the card).

In the discussions tests' Amberwake (see :mod:`tests.discussions.world`):
Dana and Joss are the GMs; Priya (Ossian Vale), Marcus and Tomás are the
party; Ade is a member outside it. Odile Marsh is an NPC with a built-in
Pathfinder 2e creature block, the GMs' until Dana shows it.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from unittest.mock import AsyncMock, patch

from sqlalchemy import select

from app.models.lore_entry import LoreEntry, LoreType
from app.models.notification import Notification
from app.models.session import SessionStatus
from app.models.sheet import CharacterSheet, CharacterSheetVersion
from app.models.shelf_card import ShelfCard
from app.models.shelf_reveal import ShelfReveal
from app.services import game_system_service, sheet_definitions_service
from app.services.audience_service import Viewer
from app.services.sheet_projection import (
    for_viewer,
    lines_for,
    lines_text,
    table_lines,
)

ODILE = {
    "name": "Odile Marsh",
    "level": 4,
    "rarity": "unique",
    "size": "Medium",
    "traits": ["Human", "Humanoid"],
    "perception": 11,
    "senses": ["low-light vision"],
    "languages": ["Common", "Littoral cant"],
    "ac": 21,
    "saves.fortitude.value": 11,
    "saves.reflex.value": 14,
    "saves.will.value": 8,
    "hp.max": 58,
    "strikes": [
        {
            "name": "Survey rod",
            "kind": "melee",
            "attack": 13,
            "traits": ["agile"],
            "damage": "1d6+4 bludgeoning",
        },
        {
            "name": "Hand crossbow",
            "kind": "ranged",
            "attack": 12,
            "damage": "1d6 piercing",
        },
    ],
    "gm_notes": "Owes the Survey Office a favour.",
}
SHOWN = ["identity", "perception", "languages", "strikes_names"]
BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent


def _base(world) -> str:
    return f"/api/campaigns/{world.campaign.id}"


async def _pf2e(db, world) -> None:
    await sheet_definitions_service.ensure_builtin(db)
    world.campaign.game_system_id = game_system_service.BUILTIN_SYSTEMS["pf2e"]["id"]
    await db.flush()


async def _odile(api, db, world, **page) -> dict:
    await _pf2e(db, world)
    npc = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=LoreType.npc,
        title="Odile Marsh",
        body="Tidewatch surveyor, third grade.",
        **page,
    )
    db.add(npc)
    await db.flush()
    r = await api(
        "dana", "POST", f"{_base(world)}/lore/{npc.id}/sheet", json={"data": ODILE}
    )
    assert r.status_code == 201, r.text
    return r.json()


async def _reveal(api, who, sheet, **body):
    return await api(
        who, "POST", f"{_base(api.world)}/sheets/{sheet['id']}/reveal", json=body
    )


async def _take_back(api, who, sheet, **body):
    return await api(
        who,
        "POST",
        f"{_base(api.world)}/sheets/{sheet['id']}/reveal/take-back",
        json=body,
    )


async def _stats(api, who, sheet):
    r = await api(who, "GET", f"{_base(api.world)}/lore/{sheet['lore_entry_id']}")
    return r


async def _playing(db, world):
    world.upcoming.status = SessionStatus.in_progress
    await db.flush()
    return world.upcoming


# ── #15 The dialog ───────────────────────────────────────────────────────────


async def test_the_dialog_lists_the_groups_and_the_targets(api, world, db):
    sheet = await _odile(api, db, world)
    r = await api("dana", "GET", f"{_base(world)}/sheets/{sheet['id']}/reveal")
    assert r.status_code == 200, r.text
    body = r.json()
    ids = [g["id"] for g in body["groups"]]
    assert ids[:4] == ["identity", "perception", "languages", "skills"]
    assert "strikes_names" in ids and "strikes_numbers" in ids
    # A creature's block is the GMs' until shown (D77).
    assert not any(g["shown"] for g in body["groups"])
    # GM notes: the GMs' by definition, in no group — never shown.
    never = [g for g in body["groups"] if g["gm_only"]]
    assert [g["id"] for g in never] == ["never:gm_notes"]
    assert never[0]["label"] == "GM notes"
    assert body["targets"][0] == {"id": "players", "can": True}
    assert body["targets"][1]["id"] == "discord"
    assert body["targets"][1]["can"] is False
    assert body["targets"][1]["why"] == "This campaign has no Discord channel."
    assert body["playing_session_id"] is None
    assert body["live_reveal_ids"] == []


async def test_the_dialog_and_its_actions_are_the_gms(api, world, db):
    sheet = await _odile(api, db, world, audience_kind="table")
    for who in ("priya", "ade"):
        r = await api(who, "GET", f"{_base(world)}/sheets/{sheet['id']}/reveal")
        assert r.status_code == 403
        assert r.json() == {"detail": "Only a GM can show the table."}
        assert (await _reveal(api, who, sheet, groups=["identity"])).status_code == 403
        assert (await _take_back(api, who, sheet)).status_code == 403
    r = await api("joss", "GET", f"{_base(world)}/sheets/{sheet['id']}/reveal")
    assert r.status_code == 200


# ── #16 Show the table, for good (D206) ──────────────────────────────────────


async def test_show_the_table_is_for_good(api, world, db):
    sheet = await _odile(api, db, world)
    r = await _reveal(api, "dana", sheet, groups=SHOWN)
    assert r.status_code == 200, r.text
    assert set(r.json()["shown_groups"]) == set(SHOWN)
    assert r.json()["reveal_id"] is None  # no session being played

    # Stored: the groups are the party's, in the sheet itself (D206).
    row = await db.get(CharacterSheet, uuid.UUID(sheet["id"]))
    await db.refresh(row)
    for gid in SHOWN:
        assert row.field_visibility[gid] == {"kind": "party"}
    version = await db.scalar(
        select(CharacterSheetVersion)
        .where(CharacterSheetVersion.sheet_id == row.id)
        .order_by(CharacterSheetVersion.number.desc())
        .limit(1)
    )
    assert version.summary.startswith("Shown to the table: Name, level and traits")

    # Priya, in the party, reads what was ticked — strikes by name only.
    stats = (await _stats(api, "priya", sheet)).json()["entry"]["stats"]
    types = [line["type"] for line in stats["block"]]
    assert types == ["heading", "traits", "property", "property", "rule", "table"]
    strikes = stats["block"][-1]
    assert strikes["items"] == ["Survey rod", "Hand crossbow"]
    assert strikes["fields"] == ["strikes[*].name"]
    text = str(stats)
    assert "21" not in [str(v) for v in stats["values"].values()]
    assert "1d6+4" not in text and "Survey Office" not in text
    assert "hot" not in stats and "rows" not in text
    body = (
        await api("priya", "GET", f"{_base(world)}/lore/{sheet['lore_entry_id']}/sheet")
    ).json()
    assert body["data"]["name"] == "Odile Marsh"
    assert "ac" not in body["data"] and "gm_notes" not in body["data"]
    assert [r["name"] for r in body["data"]["strikes"]] == [
        "Survey rod",
        "Hand crossbow",
    ]
    assert all(set(r) == {"name"} for r in body["data"]["strikes"])

    # Ade is outside the party (Q10): nothing.
    assert (await _stats(api, "ade", sheet)).json()["entry"]["stats"] is None

    # The dialog now says so.
    r = await api("dana", "GET", f"{_base(world)}/sheets/{sheet['id']}/reveal")
    shown = {g["id"] for g in r.json()["groups"] if g["shown"]}
    assert shown == set(SHOWN)


async def test_a_hand_set_audience_inside_a_group_gives_way(api, world, db):
    sheet = await _odile(api, db, world)
    r = await api(
        "dana",
        "PATCH",
        f"{_base(world)}/sheets/{sheet['id']}",
        json={
            "expected_version": sheet["version"],
            "visibility": {"hp": {"kind": "gm"}, "ac": {"kind": "gm"}},
        },
    )
    assert r.status_code == 200, r.text
    r = await _reveal(api, "dana", sheet, groups=["defenses"])
    assert r.status_code == 200, r.text
    assert "defenses" in r.json()["shown_groups"]
    row = await db.get(CharacterSheet, uuid.UUID(sheet["id"]))
    await db.refresh(row)
    assert "ac" not in row.field_visibility and "hp" not in row.field_visibility
    stats = (await _stats(api, "priya", sheet)).json()["entry"]["stats"]
    assert stats["values"]["ac"] == 21
    assert stats["values"]["hp.max"] == 58
    # The current hit points are the GMs' still: not in any group.
    assert "hp.current" not in stats["values"]


async def test_show_the_table_refuses_what_cant_be_shown(api, world, db):
    sheet = await _odile(api, db, world)
    r = await _reveal(api, "dana", sheet, groups=[])
    assert r.status_code == 422
    assert r.json() == {"detail": "Choose what to show."}
    r = await _reveal(
        api, "dana", sheet, groups=["identity", "hit_dice", "never:gm_notes"]
    )
    assert r.status_code == 422
    assert r.json()["errors"] == [
        {"path": "groups[1]", "message": "is not on this sheet"},
        {"path": "groups[2]", "message": "GM notes is never shown"},
    ]
    r = await _reveal(api, "dana", sheet, groups=["identity"], targets=["foundry"])
    assert r.status_code == 422
    row = await db.get(CharacterSheet, uuid.UUID(sheet["id"]))
    await db.refresh(row)
    assert "identity" not in row.field_visibility


# ── A live showing, while a session is played ────────────────────────────────


async def test_during_play_it_is_shown_at_the_table_too(api, world, db):
    sheet = await _odile(api, db, world)
    session = await _playing(db, world)
    r = await api("dana", "GET", f"{_base(world)}/sheets/{sheet['id']}/reveal")
    assert r.json()["playing_session_id"] == str(session.id)

    r = await _reveal(api, "dana", sheet, groups=SHOWN, targets=["players"])
    assert r.status_code == 200, r.text
    reveal = await db.get(ShelfReveal, uuid.UUID(r.json()["reveal_id"]))
    assert reveal.piece_label == "Stat block"
    assert reveal.session_id == session.id
    assert reveal.lore_entry_id == uuid.UUID(sheet["lore_entry_id"])
    assert reveal.audience_kind == "party"
    assert reveal.title == "Odile Marsh"
    assert reveal.player_text.split("\n") == [
        "Unique · Medium · Human · Humanoid · Creature 4",
        "Perception +11; low-light vision",
        "Languages Common, Littoral cant",
        "Strikes Survey rod, Hand crossbow",
    ]
    assert reveal.targets == ["players"]

    # On the players' table: the party's, not Ade's.
    shown = await api("priya", "GET", f"/api/sessions/{session.id}/revealed")
    assert [x["player_text"] for x in shown.json()] == [reveal.player_text]
    shown = await api("ade", "GET", f"/api/sessions/{session.id}/revealed")
    assert shown.json() == []
    # The bell, as a handout's: the party, never the GMs.
    told = (
        await db.scalars(
            select(Notification.user_id).where(
                Notification.kind == "handout_shown",
                Notification.subject_id == reveal.lore_entry_id,
            )
        )
    ).all()
    assert set(told) == {world.id("priya"), world.id("marcus"), world.id("tomas")}


async def test_showing_a_block_again_updates_the_showing_it_has(api, world, db):
    """One showing per block, audience and session: a second Show the table
    brings it up to date instead of stacking a twin beside it."""
    sheet = await _odile(api, db, world)
    session = await _playing(db, world)
    first = await _reveal(api, "dana", sheet, groups=["identity"], targets=["players"])
    second = await _reveal(
        api, "dana", sheet, groups=["identity", "perception"], targets=["players"]
    )
    assert first.status_code == second.status_code == 200
    assert first.json()["reveal_id"] == second.json()["reveal_id"]
    live = (
        await db.scalars(
            select(ShelfReveal).where(
                ShelfReveal.session_id == session.id,
                ShelfReveal.revoked_at.is_(None),
            )
        )
    ).all()
    assert len(live) == 1
    await db.refresh(live[0])
    assert "Perception +11" in live[0].player_text
    shown = await api("priya", "GET", f"/api/sessions/{session.id}/revealed")
    assert len(shown.json()) == 1
    # The party is told once, not once per press.
    told = (
        await db.scalars(
            select(Notification).where(Notification.kind == "handout_shown")
        )
    ).all()
    assert len(told) == 3


async def test_a_card_of_a_page_shown_from_the_page_reads_as_shown(api, world, db):
    """The shelf says what the Shown panel says, wherever the showing was made."""
    sheet = await _odile(api, db, world)
    session = await _playing(db, world)
    card = ShelfCard(
        session_id=session.id,
        card_kind="lore",
        lore_entry_id=uuid.UUID(sheet["lore_entry_id"]),
        snapshot={},
        position={},
    )
    db.add(card)
    await db.flush()

    def mine(r):
        return next(c for c in r.json() if c["id"] == str(card.id))

    before = await api("dana", "GET", f"/api/sessions/{session.id}/shelf")
    assert mine(before)["revealed"] is False
    assert (await _reveal(api, "dana", sheet, groups=["identity"])).status_code == 200
    after = await api("dana", "GET", f"/api/sessions/{session.id}/shelf")
    assert mine(after)["revealed"] is True
    shown = await api("dana", "GET", f"/api/sessions/{session.id}/revealed")
    assert shown.json()[0]["kind"] == "stat_block"
    assert shown.json()[0]["lore_entry_id"] == sheet["lore_entry_id"]
    assert (await _take_back(api, "dana", sheet)).status_code == 200
    gone = await api("dana", "GET", f"/api/sessions/{session.id}/shelf")
    assert mine(gone)["revealed"] is False


async def test_the_page_says_whether_it_has_a_draft_so_the_gm_need_not_ask(
    api, world, db
):
    """GET /draft is a 404 for "none"; the article's own read carries the answer
    for a GM, and nothing for anyone else."""
    sheet = await _odile(api, db, world)
    gm = await _stats(api, "dana", sheet)
    assert gm.status_code == 200
    assert gm.json()["has_draft"] is False
    assert (await _reveal(api, "dana", sheet, groups=["identity"])).status_code == 200
    assert (await _stats(api, "priya", sheet)).json()["has_draft"] is None


async def test_a_live_showing_opens_nothing_else_on_the_page(api, world, db):
    """A GM-only NPC shown by its block: the party reads the lines at the
    table, but the page, its files and the "shown to me" list stay shut."""
    sheet = await _odile(api, db, world, audience_kind="gm")
    await _playing(db, world)
    r = await _reveal(api, "dana", sheet, groups=["identity"])
    assert r.status_code == 200, r.text
    assert r.json()["reveal_id"] is not None
    assert (await _stats(api, "priya", sheet)).status_code == 403
    mine = await api("priya", "GET", f"{_base(world)}/handouts")
    assert mine.status_code == 200
    assert mine.json() == []
    # Nobody told of a page they can't open.
    assert (
        await db.scalars(
            select(Notification).where(Notification.kind == "handout_shown")
        )
    ).all() == []


async def test_discord_hears_of_it_when_asked(api, world, db):
    sheet = await _odile(api, db, world)
    await _playing(db, world)
    r = await _reveal(
        api, "dana", sheet, groups=["identity"], targets=["players", "discord"]
    )
    assert r.status_code == 422
    assert "no Discord channel" in r.json()["detail"]
    row = await db.get(CharacterSheet, uuid.UUID(sheet["id"]))
    await db.refresh(row)
    assert "identity" not in row.field_visibility  # nothing changed

    world.campaign.guild_id = "123"
    world.campaign.notification_channel_id = "456"
    await db.flush()
    with patch(
        "app.services.bot_pubsub.publish_bot_event_async", new_callable=AsyncMock
    ) as publish:
        r = await _reveal(
            api, "dana", sheet, groups=["identity"], targets=["players", "discord"]
        )
    assert r.status_code == 200, r.text
    publish.assert_awaited_once()
    event = publish.await_args.args[0]
    assert event["event_type"] == "shelf_reveal"
    assert event["channel_id"] == "456"
    assert event["extra"]["title"] == "Odile Marsh"
    assert (
        event["extra"]["player_text"]
        == "Unique · Medium · Human · Humanoid · Creature 4"
    )
    assert event["extra"]["reveal_id"] == r.json()["reveal_id"]


# ── #17 Take it back ─────────────────────────────────────────────────────────


async def test_take_it_back_hides_the_block_and_takes_the_showing_down(api, world, db):
    sheet = await _odile(api, db, world)
    session = await _playing(db, world)
    r = await _reveal(api, "dana", sheet, groups=SHOWN)
    reveal_id = r.json()["reveal_id"]
    reveal = await db.get(ShelfReveal, uuid.UUID(reveal_id))
    reveal.discord_channel_id = "456"
    reveal.discord_message_id = "999"
    world.campaign.guild_id = "123"
    await db.flush()

    with patch(
        "app.services.bot_pubsub.publish_bot_event_async", new_callable=AsyncMock
    ) as publish:
        r = await _take_back(api, "dana", sheet)
    assert r.status_code == 200, r.text
    assert r.json() == {"shown_groups": [], "revoked": [reveal_id]}
    await db.refresh(reveal)
    assert reveal.revoked_at is not None
    publish.assert_awaited_once()
    assert publish.await_args.args[0]["event_type"] == "reveal_taken_back"
    assert publish.await_args.args[0]["extra"]["message_id"] == "999"
    # D238: the other GM is told; the one who did it is not.
    told = (
        await db.scalars(
            select(Notification.user_id).where(Notification.kind == "reveal_taken_back")
        )
    ).all()
    assert told == [world.id("joss")]

    assert (await _stats(api, "priya", sheet)).json()["entry"]["stats"] is None
    shown = await api("priya", "GET", f"/api/sessions/{session.id}/revealed")
    assert shown.json() == []
    row = await db.get(CharacterSheet, uuid.UUID(sheet["id"]))
    await db.refresh(row)
    assert all(row.field_visibility[g] == {"kind": "gm"} for g in SHOWN)


async def test_take_back_one_group_keeps_the_rest(api, world, db):
    sheet = await _odile(api, db, world)
    await _reveal(api, "dana", sheet, groups=["identity", "perception"])
    r = await _take_back(api, "dana", sheet, groups=["perception"])
    assert r.status_code == 200, r.text
    assert r.json()["shown_groups"] == ["identity"]
    assert r.json()["revoked"] == []
    stats = (await _stats(api, "priya", sheet)).json()["entry"]["stats"]
    assert [line["type"] for line in stats["block"]] == ["heading", "traits"]
    r = await _take_back(api, "dana", sheet, groups=["never:gm_notes"])
    assert r.status_code == 422


# ── #18 Make a block (IS-421) ────────────────────────────────────────────────

OSSIAN = {
    "name": "Ossian Vale",
    "level": 6,
    "ancestry.hp": 8,
    "class.hp": 8,
    "abilities.con.mod": 2,
    "abilities.dex.mod": 4,
    "languages": ["Common", "Elven"],
}


async def _ossian(api, db, world) -> dict:
    await _pf2e(db, world)
    page = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=LoreType.player_character,
        title="Ossian Vale",
        body="",
    )
    db.add(page)
    await db.flush()
    world.characters["Ossian Vale"].lore_entry_id = page.id
    await db.flush()
    r = await api(
        "priya", "POST", f"{_base(world)}/lore/{page.id}/sheet", json={"data": OSSIAN}
    )
    assert r.status_code == 201, r.text
    return r.json()


async def test_make_a_block_is_a_copy_on_a_gm_page(api, world, db):
    character = await _ossian(api, db, world)
    r = await api(
        "dana", "POST", f"{_base(world)}/sheets/{character['id']}/project", json={}
    )
    assert r.status_code == 201, r.text
    out = r.json()
    page = await db.get(LoreEntry, uuid.UUID(out["lore_entry_id"]))
    assert page.entry_type == LoreType.npc
    assert page.audience_kind == "gm"
    assert page.title == "Ossian Vale"
    block = await db.get(CharacterSheet, uuid.UUID(out["sheet_id"]))
    assert block.entity_kind == "creature"
    assert block.lore_entry_id == page.id
    assert block.data["name"] == "Ossian Vale"
    assert block.data["level"] == 6
    assert block.data["hp.max"] == 68  # 8 + (8 + 2) × 6
    assert block.data["abilities.dex.mod"] == 4
    assert block.data["languages"] == ["Common", "Elven"]
    assert block.source_ref["projected_from"]["sheet_id"] == character["id"]

    # A copy: the character moves on, the block does not.
    r = await api(
        "priya",
        "PATCH",
        f"{_base(world)}/sheets/{character['id']}",
        json={"expected_version": character["version"], "data": {"level": 7}},
    )
    assert r.status_code == 200, r.text
    await db.refresh(block)
    assert block.data["level"] == 6
    # The GMs' page: Priya can't read it.
    r = await api("priya", "GET", f"{_base(world)}/lore/{page.id}")
    assert r.status_code == 403


async def test_make_a_block_names_the_page_and_is_the_gms(api, world, db):
    character = await _ossian(api, db, world)
    r = await api(
        "joss",
        "POST",
        f"{_base(world)}/sheets/{character['id']}/project",
        json={"title": "Ossian, the turncoat"},
    )
    assert r.status_code == 201, r.text
    page = await db.get(LoreEntry, uuid.UUID(r.json()["lore_entry_id"]))
    assert page.title == "Ossian, the turncoat"
    r = await api(
        "priya", "POST", f"{_base(world)}/sheets/{character['id']}/project", json={}
    )
    assert r.status_code == 403
    assert r.json() == {"detail": "Only a GM can make a block from a sheet."}
    odile = await _odile(api, db, world)
    r = await api(
        "dana", "POST", f"{_base(world)}/sheets/{odile['id']}/project", json={}
    )
    assert r.status_code == 422
    assert r.json() == {"detail": "A block is made from a character's sheet."}


# ── The card: hit points and conditions (IS-414, IS-422) ──────────────────────


async def test_the_projection_carries_the_cards_hot_half_for_the_gms(api, world, db):
    sheet = await _odile(api, db, world, audience_kind="table")
    r = await api(
        "dana",
        "POST",
        f"{_base(world)}/sheets/{sheet['id']}/resources",
        json={
            "ops": [
                {"path": "hp", "op": "add", "value": -14},
                {"path": "conditions.frightened", "op": "set", "value": {"value": 1}},
            ]
        },
    )
    assert r.status_code == 200, r.text
    gm = (await _stats(api, "dana", sheet)).json()["entry"]["stats"]
    assert gm["hot"]["hp"] == {
        "path": "hp",
        "label": "HP",
        "current": 44,
        "max": 58,
        "temp": 0,
    }
    assert gm["hot"]["conditions"] == [
        {"slug": "frightened", "name": "Frightened", "value": 1}
    ]
    assert gm["definition_id"] == sheet["definition"]["id"]
    await _reveal(api, "dana", sheet, groups=["defenses"])
    player = (await _stats(api, "priya", sheet)).json()["entry"]["stats"]
    assert "hot" not in player


async def test_a_figure_a_condition_moved_says_so_on_its_line(api, world, db):
    """Frightened 2 makes AC and Perception read 2 lower than the sheet's own
    number; the line says which condition did it, for the GM and the party."""
    sheet = await _odile(api, db, world, audience_kind="table")
    r = await api(
        "dana",
        "POST",
        f"{_base(world)}/sheets/{sheet['id']}/resources",
        json={
            "ops": [
                {"path": "conditions.frightened", "op": "set", "value": {"value": 2}}
            ]
        },
    )
    assert r.status_code == 200, r.text
    await _reveal(api, "dana", sheet, groups=["identity", "perception", "defenses"])
    for who in ("dana", "priya"):
        block = (await _stats(api, who, sheet)).json()["entry"]["stats"]["block"]
        moved = {
            a["field"]: (a["by"], a["because"])
            for line in block
            for a in line.get("adjusted") or []
        }
        assert moved.get("ac") == (-2, "frightened"), (who, moved)
        assert moved.get("perception") == (-2, "frightened"), (who, moved)
    # Nothing moved it, nothing is said.
    await api(
        "dana",
        "POST",
        f"{_base(world)}/sheets/{sheet['id']}/resources",
        json={"ops": [{"path": "conditions.frightened", "op": "set", "value": None}]},
    )
    block = (await _stats(api, "dana", sheet)).json()["entry"]["stats"]["block"]
    assert not [line for line in block if line.get("adjusted")]


async def _rule_card(db, world, **snapshot) -> ShelfCard:
    card = ShelfCard(
        session_id=world.upcoming.id,
        card_kind="rule",
        snapshot={
            "kind": "rule",
            "title": "Blackfen adder",
            "entry_kind": "creature",
            **snapshot,
        },
        position={},
    )
    db.add(card)
    await db.flush()
    return card


async def test_a_rules_card_keeps_its_own_hit_points(api, world, db):
    """D207: route #19."""
    card = await _rule_card(db, world, stats={"values": {"hit_points": 30}})
    url = f"/api/sessions/{world.upcoming.id}/shelf/{card.id}/resources"
    r = await api(
        "dana", "POST", url, json={"ops": [{"path": "hp", "op": "add", "value": -5}]}
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"resources": {"hp": {"current": 25}}, "hp_max": 30}
    r = await api(
        "dana",
        "POST",
        url,
        json={
            "ops": [
                {"path": "conditions.frightened", "op": "set", "value": {"value": 1}},
                {"path": "conditions.frightened", "op": "add", "value": 1},
                {"path": "conditions.prone", "op": "set", "value": {"value": None}},
                {"path": "hp", "op": "add", "value": 100},
            ]
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["resources"] == {
        "hp": {"current": 30},
        "conditions": {"frightened": {"value": 2}, "prone": {"value": None}},
    }
    r = await api(
        "dana",
        "POST",
        url,
        json={"ops": [{"path": "conditions.frightened", "op": "add", "value": -2}]},
    )
    assert r.json()["resources"]["conditions"] == {"prone": {"value": None}}
    # On the card as the shelf reads it.
    shelf = await api("dana", "GET", f"/api/sessions/{world.upcoming.id}/shelf")
    [mine] = [c for c in shelf.json() if c["id"] == str(card.id)]
    assert mine["resources"]["hp"] == {"current": 30}
    # Nothing but the GMs'.
    r = await api(
        "priya", "POST", url, json={"ops": [{"path": "hp", "op": "add", "value": -1}]}
    )
    assert r.status_code == 403


async def test_a_rules_card_refuses_what_it_cant_keep(api, world, db):
    card = await _rule_card(db, world)
    url = f"/api/sessions/{world.upcoming.id}/shelf/{card.id}/resources"
    r = await api(
        "dana", "POST", url, json={"ops": [{"path": "hp", "op": "add", "value": -5}]}
    )
    assert r.status_code == 422
    assert r.json()["errors"] == [
        {"path": "ops[0].path", "message": "This card has no hit points."}
    ]
    r = await api(
        "dana", "POST", url, json={"ops": [{"path": "ac", "op": "set", "value": 3}]}
    )
    assert r.status_code == 422
    lore = ShelfCard(
        session_id=world.upcoming.id,
        card_kind="lore",
        lore_entry_id=world.article.id,
        snapshot={"kind": "lore"},
        position={},
    )
    db.add(lore)
    await db.flush()
    r = await api(
        "dana",
        "POST",
        f"/api/sessions/{world.upcoming.id}/shelf/{lore.id}/resources",
        json={"ops": [{"path": "hp", "op": "add", "value": -1}]},
    )
    assert r.status_code == 422
    r = await api(
        "dana",
        "POST",
        f"/api/sessions/{world.upcoming.id}/shelf/{uuid.uuid4()}/resources",
        json={"ops": [{"path": "hp", "op": "add", "value": -1}]},
    )
    assert r.status_code == 404


# ── The filter and the text, on their own ────────────────────────────────────


def _stats_with_strikes():
    return {
        "kind": "sheet",
        "entity_kind": "creature",
        "block": [
            {
                "type": "heading",
                "fields": ["name", "level"],
                "text": "Odile",
                "level": "Creature 4",
            },
            {
                "type": "table",
                "label": "Strikes",
                "fields": ["strikes"],
                "items": ["Melee Survey rod +13 (agile) 1d6+4"],
                "rows": [
                    {
                        "kind": "melee",
                        "name": "Survey rod",
                        "attack": "+13",
                        "traits": "(agile)",
                        "damage": "1d6+4",
                    }
                ],
                "columns": ["name", "kind", "attack", "traits", "damage"],
            },
        ],
        "values": {"level": 4},
        "visibility": {
            "name": {"kind": "party"},
            "level": {"kind": "party"},
            "strikes": {"kind": "gm"},
            "strikes[*].name": {"kind": "party"},
            "strikes[*].kind": {"kind": "gm"},
            "strikes[*].attack": {"kind": "gm"},
            "strikes[*].traits": {"kind": "gm"},
            "strikes[*].damage": {"kind": "gm"},
        },
    }


def test_a_line_of_rows_shows_the_columns_a_reader_may_read():
    stats = _stats_with_strikes()
    player = Viewer(user_id=uuid.uuid4(), is_member=True, in_party=True)
    out = for_viewer(stats, player)
    strikes = out["block"][1]
    assert strikes["items"] == ["Survey rod"]
    assert "rows" not in strikes and "columns" not in strikes
    assert [line["items"] for line in table_lines(stats)[1:]] == [["Survey rod"]]
    # Every column hidden: no line.
    stats["visibility"]["strikes[*].name"] = {"kind": "gm"}
    assert [
        line["type"] for line in lines_for(stats, lambda k: k in ("name", "level"))
    ] == ["heading"]


def test_the_player_text_reads_like_the_drawing():
    lines = [
        {"type": "heading", "text": "Odile Marsh", "level": "Creature 4"},
        {"type": "traits", "items": ["Unique", "Medium", "Human"]},
        {"type": "property", "label": "Perception", "text": "+11; low-light vision"},
        {"type": "rule"},
        {"type": "table", "label": "Strikes", "items": ["Survey rod", "Hand crossbow"]},
        {"type": "property", "label": "Speed", "text": ""},
    ]
    assert lines_text(lines) == (
        "Unique · Medium · Human · Creature 4\n"
        "Perception +11; low-light vision\n"
        "Strikes Survey rod, Hand crossbow"
    )


async def test_find_says_which_pages_have_a_block(api, world, db):
    """IS-422: "NPC · has a block", for the GMs."""
    await _odile(api, db, world, audience_kind="table")
    r = await api("dana", "GET", f"{_base(world)}/search-all?q=odile&kinds=wiki")
    assert r.status_code == 200, r.text
    [hit] = [i for i in r.json()["items"] if i["title"] == "Odile Marsh"]
    assert hit["line"].startswith("npc · has a block")
    r = await api("priya", "GET", f"{_base(world)}/search-all?q=odile&kinds=wiki")
    [hit] = [i for i in r.json()["items"] if i["title"] == "Odile Marsh"]
    assert "has a block" not in hit["line"]


# ── What a reveal is: ``shelf_reveals.kind`` (11d4e5f6a7b8) ──────────────────


async def test_a_handout_piece_called_stat_block_still_opens_its_page(api, world, db):
    """Only ``kind`` says a reveal is a stat block's: a GM may call a real
    handout's piece anything, "Stat block" included."""
    page = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=LoreType.document,
        title="The surveyor's notebook",
        body="Odile's figures, in her hand.",
        audience_kind="gm",
    )
    db.add(page)
    await db.flush()
    assert (
        await api("priya", "GET", f"{_base(world)}/lore/{page.id}")
    ).status_code == 403
    r = await api(
        "dana",
        "POST",
        f"{_base(world)}/lore/{page.id}/reveals",
        json={"audience": {"kind": "party"}, "piece_label": "Stat block"},
    )
    assert r.status_code == 201, r.text
    reveal = await db.get(ShelfReveal, uuid.UUID(r.json()["id"]))
    assert reveal.kind == "handout"
    assert (
        await api("priya", "GET", f"{_base(world)}/lore/{page.id}")
    ).status_code == 200
    mine = (await api("priya", "GET", f"{_base(world)}/handouts")).json()
    assert [h["lore_entry_id"] for g in mine for h in g["handouts"]] == [str(page.id)]


async def test_a_stat_blocks_showing_is_marked_as_one(api, world, db):
    sheet = await _odile(api, db, world)
    await _playing(db, world)
    r = await _reveal(api, "dana", sheet, groups=["identity"])
    reveal = await db.get(ShelfReveal, uuid.UUID(r.json()["reveal_id"]))
    assert reveal.kind == "stat_block"
    assert reveal.piece_label == "Stat block"  # the words, only


def test_this_migration_follows_the_one_before_it():
    """The chain pin, moved here from ``test_stat_block_conversion``
    with ``11d4e5f6a7b8`` (lane 11 PR 12, ``shelf_reveals.kind``). The "one
    head" pin moved on to ``test_audio_received_at_migration`` (#798)."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)
    assert len(scripts.get_heads()) == 1
    assert scripts.get_revision("11d4e5f6a7b8").down_revision == "11c3d4e5f6a7"


def test_the_kind_migration_follows_the_house_style():
    import re

    source = (
        BACKEND_ROOT / "alembic" / "versions" / "11d4e5f6a7b8_shelf_reveal_kind.py"
    ).read_text(encoding="utf-8")
    assert not re.search(r"^\s*(from|import) app\b", source, re.M)  # frozen
    assert "op.add_column(" not in source
    assert "CHECK (kind IN ('handout', 'stat_block'))" in source
    assert "DROP COLUMN kind" in source


def test_an_action_cost_is_drawn_as_the_glyph_the_sheet_uses():
    """ "one" and 1 are the same one action; the block prints it as ◆, the
    way the sheet page and its legend do, never as a bare word or number."""
    from app.services.sheet_projection import cells_text, row_cells

    cols = {
        "name": {"type": "str"},
        "cost": {"type": "action_cost"},
        "text": {"type": "text"},
    }
    drawn = {
        "one": "◆",
        "two": "◆◆",
        "three": "◆◆◆",
        "free": "◇",
        "reaction": "↺",
        1: "◆",
        2: "◆◆",
        3: "◆◆◆",
        0: "◇",
    }
    for raw, glyph in drawn.items():
        cells = row_cells(
            {"name": "Whisper", "cost": raw, "text": "Odile turns."}, cols
        )
        assert cells["cost"] == glyph
        assert cells_text(cells) == f"Whisper {glyph} Odile turns."
    # A cost the glyphs do not cover is left as it is.
    assert row_cells({"name": "A", "cost": "varies"}, cols)["cost"] == "varies"


def test_a_group_id_shared_by_two_editions_covers_both_editions_fields():
    """The same ``view:<page>:<n>`` id can name a different group in each
    rules edition. A GM's audience on it must reach every edition's fields,
    not only the first one seen (#1513)."""
    from app.services.sheet_projection import group_specs

    definition = {
        "views": {
            "sheet": [
                {
                    "id": "stats",
                    "groups": [
                        {
                            "audience_group": True,
                            "blocks": [{"field": "a"}, {"field": "b"}],
                        }
                    ],
                }
            ],
            "sheet_editions": {
                "2014": [
                    {
                        "id": "stats",
                        "groups": [
                            {
                                "audience_group": True,
                                "blocks": [{"field": "b"}, {"field": "c"}],
                            }
                        ],
                    }
                ]
            },
        }
    }
    specs = dict(group_specs(definition))
    assert specs["view:stats:0"] == ["a", "b", "c"]


async def test_a_stat_block_shown_on_the_screen_is_the_players_too(api, world, db):
    """Showing a block makes its parts the party's on the page wherever else it
    goes, so "the screen only" is the players and the screen (#1552)."""
    from datetime import datetime, timezone

    from app.models.table_screen import TableScreen

    sheet = await _odile(api, db, world)
    session = await _playing(db, world)
    db.add(
        TableScreen(
            token_hash="screen-only-test",
            session_id=session.id,
            paired_at=datetime.now(timezone.utc),
            number=1,
        )
    )
    await db.flush()
    r = await _reveal(api, "dana", sheet, groups=SHOWN, targets=["screen"])
    assert r.status_code == 200, r.text
    reveal = await db.get(ShelfReveal, uuid.UUID(r.json()["reveal_id"]))
    assert reveal.targets == ["players", "screen"]
