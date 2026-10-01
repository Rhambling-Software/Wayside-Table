"""A milestone campaign's GM hands the next level to the player (D255, #1007;
routes #29 and #30).

In the discussions tests' Amberwake, as :mod:`tests.sheets.test_sheets_levelup`
has it: Dana and Joss are GMs; Priya plays Ossian Vale (a PF2e Rogue 6) or, on
a 5e campaign, Tam Ridley (Fighter 3) on the same page; Marcus plays someone
else.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from unittest.mock import patch

from sqlalchemy import select

from app.models.content_pack import utcnow
from app.models.lore_entry import LoreEntry, LoreType
from app.models.milestone import Milestone
from app.models.notification import Notification
from app.models.session import SessionStatus
from app.models.sheet import CharacterSheet, CharacterSheetVersion
from app.services import notification_service, sheet_levelup
from tests.sheets.test_sheets_levelup import (
    _apply,
    _award,
    _base,
    _data,
    _ossian,
    _preview,
    _read,
    _tam,
)

BELL = "/api/me/notifications"
FIXED = {"method": "fixed"}
IMPROVE = {"asi_or_feat": {"mode": "asi", "plus": {"str": 1, "dex": 1}}}


async def _milestone(api, world) -> None:
    r = await api("dana", "PATCH", _base(world), json={"advancement": "milestone"})
    assert r.status_code == 200, r.text


def _mark(world, sheet) -> str:
    return f"{_base(world)}/sheets/{sheet['id']}/level-waiting"


async def _let(api, who, world, sheet, status=200) -> dict:
    r = await api(who, "PUT", _mark(world, sheet))
    assert r.status_code == status, r.text
    return r.json()


async def _take_back(api, who, world, sheet, status=200) -> dict:
    r = await api(who, "DELETE", _mark(world, sheet))
    assert r.status_code == status, r.text
    return r.json()


async def _row(db, sheet) -> CharacterSheet:
    row = await db.get(CharacterSheet, uuid.UUID(sheet["id"]))
    await db.refresh(row)
    return row


async def _versions(db, sheet) -> list[str]:
    found = await db.scalars(
        select(CharacterSheetVersion.kind)
        .where(CharacterSheetVersion.sheet_id == uuid.UUID(sheet["id"]))
        .order_by(CharacterSheetVersion.number)
    )
    return list(found.all())


async def _told(db, sheet) -> list[Notification]:
    found = await db.scalars(
        select(Notification).where(
            Notification.kind == "level_waiting",
            Notification.subject_id == uuid.UUID(sheet["lore_entry_id"]),
        )
    )
    return list(found.all())


# ── The GM sets it, and takes it back ────────────────────────────────────────


async def test_a_gm_marks_the_next_level_as_waiting_and_takes_it_back(api, world, db):
    sheet, _ids = await _tam(api, world, db)
    await _milestone(api, world)
    gm = await _read(api, "dana", world, sheet)
    assert gm["access"]["can_offer_level"] is True
    assert gm["advancement"]["level_waiting"] is False
    versions = await _versions(db, sheet)

    out = await _let(api, "dana", world, sheet)
    assert out["advancement"]["level_waiting"] is True
    assert out["advancement"]["next_level"] == 4
    # The GM levels the character all the same, and may take the mark back.
    assert out["access"]["can_level"] is True
    assert out["access"]["can_offer_level"] is True
    row = await _row(db, sheet)
    assert row.level_waiting_to == 4
    assert row.level_waiting_by == world.id("dana")
    assert row.level_waiting_at is not None
    # Not sheet content: no version, and the autosave's version stays put.
    assert out["version"] == sheet["version"]
    assert await _versions(db, sheet) == versions

    # The other GM sees it, and may take it back too.
    assert (await _read(api, "joss", world, sheet))["advancement"]["level_waiting"]
    out = await _take_back(api, "joss", world, sheet)
    assert out["advancement"]["level_waiting"] is False
    row = await _row(db, sheet)
    assert (row.level_waiting_to, row.level_waiting_at, row.level_waiting_by) == (
        None,
        None,
        None,
    )
    assert out["version"] == sheet["version"]
    assert await _versions(db, sheet) == versions
    # Taking back what is not waiting is the same answer, not an error.
    await _take_back(api, "dana", world, sheet)


async def test_only_a_gm_says_when(api, world, db):
    sheet, _ids = await _tam(api, world, db)
    await _milestone(api, world)
    for who in ("priya", "marcus"):
        r = await _let(api, who, world, sheet, status=403)
        assert r == {"detail": sheet_levelup.GM_SAYS_WHEN}
    assert (await _row(db, sheet)).level_waiting_to is None
    await _let(api, "dana", world, sheet)
    for who in ("priya", "marcus"):
        r = await _take_back(api, who, world, sheet, status=403)
        assert r == {"detail": sheet_levelup.GM_SAYS_WHEN}
    assert (await _row(db, sheet)).level_waiting_to == 4
    # The player is not offered the GM's control.
    mine = await _read(api, "priya", world, sheet)
    assert mine["access"]["can_offer_level"] is False


async def test_an_xp_campaign_has_no_mark_to_set(api, world, db):
    """Its levels wait on the ledger: a mark there is refused, and one left
    over from when the campaign levelled by milestones means nothing."""
    sheet, _ids = await _ossian(api, world, db)
    gm = await _read(api, "dana", world, sheet)
    assert gm["access"]["can_offer_level"] is False
    r = await _let(api, "dana", world, sheet, status=409)
    assert r == {"detail": sheet_levelup.BY_XP}
    assert (await _row(db, sheet)).level_waiting_to is None

    await _milestone(api, world)
    await _let(api, "dana", world, sheet)
    r = await api("dana", "PATCH", _base(world), json={"advancement": "xp"})
    assert r.status_code == 200, r.text
    mine = await _read(api, "priya", world, sheet)
    assert mine["advancement"]["level_waiting"] is False
    assert mine["access"]["can_level"] is False
    r = await _preview(api, "priya", world, sheet, status=403)
    assert r == {"detail": sheet_levelup.NOT_YET}
    # And XP still works as it did.
    await _award(db, world, 1000)
    mine = await _read(api, "priya", world, sheet)
    assert mine["advancement"]["level_waiting"] is True
    assert mine["access"]["can_level"] is True


async def test_a_character_nobody_plays_has_nobody_to_hand_it_to(api, world, db):
    sheet, _ids = await _tam(api, world, db)
    await _milestone(api, world)
    world.characters["Ossian Vale"].lore_entry_id = None
    await db.flush()
    gm = await _read(api, "dana", world, sheet)
    assert gm["access"]["can_offer_level"] is False
    r = await _let(api, "dana", world, sheet, status=409)
    assert r == {"detail": sheet_levelup.NO_PLAYER}


async def test_the_last_level_has_no_next_to_hand_over(api, world, db):
    sheet, _ids = await _ossian(api, world, db)
    await _milestone(api, world)
    r = await api(
        "dana",
        "PATCH",
        f"{_base(world)}/sheets/{sheet['id']}",
        json={"expected_version": sheet["version"], "data": {"level": 20}},
    )
    assert r.status_code == 200, r.text
    assert r.json()["access"]["can_offer_level"] is False
    r = await _let(api, "dana", world, sheet, status=409)
    assert r == {"detail": sheet_levelup.LAST_LEVEL}


# ── The player ───────────────────────────────────────────────────────────────


async def test_a_player_is_refused_without_the_mark_and_levels_with_it(api, world, db):
    sheet, _ids = await _tam(api, world, db)
    await _milestone(api, world)
    mine = await _read(api, "priya", world, sheet)
    assert mine["advancement"]["level_waiting"] is False
    assert mine["access"]["can_level"] is False
    # Told why before it asks (#987): the calm sentence, not a refused preview.
    assert mine["advancement"]["level_why"] == sheet_levelup.BY_MILESTONE
    r = await _preview(api, "priya", world, sheet, status=403)
    assert r == {"detail": sheet_levelup.BY_MILESTONE}
    await _apply(api, "priya", world, mine, status=403, hp=FIXED, choices=IMPROVE)

    await _let(api, "dana", world, sheet)
    mine = await _read(api, "priya", world, sheet)
    # The same answer an XP campaign's player gets at the threshold.
    assert mine["advancement"]["mode"] == "milestone"
    assert mine["advancement"]["level_waiting"] is True
    assert mine["advancement"]["next_level"] == 4
    assert mine["advancement"]["level_why"] is None
    assert mine["access"]["can_level"] is True
    p = await _preview(api, "priya", world, sheet, hp=FIXED, choices=IMPROVE)
    assert (p["from_level"], p["to_level"], p["valid"]) == (3, 4, True)
    # Somebody else's player is no nearer for it.
    r = await _preview(api, "marcus", world, sheet, status=403)
    assert r["detail"] != sheet_levelup.BY_MILESTONE

    out = await _apply(api, "priya", world, mine, hp=FIXED, choices=IMPROVE)
    assert out["data"]["level"] == 4
    # Reaching the level clears the mark: level 5 is the GM's to say again.
    assert out["advancement"]["level_waiting"] is False
    assert out["access"]["can_level"] is False
    assert out["advancement"]["level_why"] == sheet_levelup.BY_MILESTONE
    assert (await _row(db, sheet)).level_waiting_to is None
    r = await _preview(api, "priya", world, sheet, status=403)
    assert r == {"detail": sheet_levelup.BY_MILESTONE}
    assert (await _versions(db, sheet))[-2:] == ["level_before", "level_up"]


async def test_the_mark_is_taken_back_and_the_player_is_refused_again(api, world, db):
    sheet, _ids = await _tam(api, world, db)
    await _milestone(api, world)
    await _let(api, "dana", world, sheet)
    mine = await _read(api, "priya", world, sheet)
    await _take_back(api, "dana", world, sheet)
    r = await _preview(api, "priya", world, sheet, status=403)
    assert r == {"detail": sheet_levelup.BY_MILESTONE}
    # A page still open on "Level 4 is waiting" can't reach it either.
    await _apply(api, "priya", world, mine, status=403, hp=FIXED, choices=IMPROVE)
    assert (await _read(api, "priya", world, sheet))["data"]["level"] == 3


async def test_a_gm_levelling_the_character_clears_the_mark(api, world, db):
    sheet, _ids = await _tam(api, world, db)
    await _milestone(api, world)
    await _let(api, "dana", world, sheet)
    gm = await _read(api, "dana", world, sheet)
    out = await _apply(api, "dana", world, gm, hp=FIXED, choices=IMPROVE)
    assert out["data"]["level"] == 4
    assert out["advancement"]["level_waiting"] is False
    assert (await _row(db, sheet)).level_waiting_to is None
    mine = await _read(api, "priya", world, sheet)
    assert mine["access"]["can_level"] is False


async def test_a_lock_on_level_still_stops_the_player(api, world, db):
    """Mark or no mark (D256): the lock is the GM's "not by you"."""
    sheet, _ids = await _tam(api, world, db)
    await _milestone(api, world)
    await _let(api, "dana", world, sheet)
    r = await api(
        "dana",
        "PATCH",
        f"{_base(world)}/sheets/{sheet['id']}",
        json={"expected_version": sheet["version"], "locks": {"level": True}},
    )
    assert r.status_code == 200, r.text
    mine = await _read(api, "priya", world, sheet)
    assert mine["advancement"]["level_waiting"] is True
    assert mine["access"]["can_level"] is False
    assert mine["advancement"]["level_why"] == "Level is locked by the GM."
    r = await _preview(api, "priya", world, sheet, status=403)
    assert r == {"detail": "Level is locked by the GM."}
    await _apply(api, "priya", world, mine, status=403, hp=FIXED, choices=IMPROVE)
    assert (await _row(db, sheet)).level_waiting_to == 4


async def test_a_lock_on_what_the_level_writes_still_stops_the_player(api, world, db):
    sheet, _ids = await _tam(api, world, db)
    await _milestone(api, world)
    await _let(api, "dana", world, sheet)
    r = await api(
        "dana",
        "PATCH",
        f"{_base(world)}/sheets/{sheet['id']}",
        json={
            "expected_version": sheet["version"],
            "locks": {"abilities.str.score": True},
        },
    )
    assert r.status_code == 200, r.text
    mine = await _read(api, "priya", world, sheet)
    r = await _apply(api, "priya", world, mine, status=403, hp=FIXED, choices=IMPROVE)
    assert r["detail"].endswith("locked by the GM.")
    assert (await _read(api, "priya", world, sheet))["data"]["level"] == 3
    # Refused, so the level is still waiting.
    assert (await _row(db, sheet)).level_waiting_to == 4


async def test_a_mark_for_a_level_the_sheet_has_passed_means_nothing(api, world, db):
    """It names the level it hands over: a level changed some other way (the
    GM typing it on the sheet) does not hand over the one after."""
    sheet, _ids = await _tam(api, world, db)
    await _milestone(api, world)
    await _let(api, "dana", world, sheet)
    r = await api(
        "dana",
        "PATCH",
        f"{_base(world)}/sheets/{sheet['id']}",
        json={"expected_version": sheet["version"], "data": {"level": 4}},
    )
    assert r.status_code == 200, r.text
    assert r.json()["advancement"]["level_waiting"] is False
    mine = await _read(api, "priya", world, sheet)
    assert mine["access"]["can_level"] is False
    r = await _preview(api, "priya", world, sheet, status=403)
    assert r == {"detail": sheet_levelup.BY_MILESTONE}
    # The GM says so again, for the level it is now.
    out = await _let(api, "dana", world, sheet)
    assert out["advancement"]["level_waiting"] is True
    assert (await _row(db, sheet)).level_waiting_to == 5


# ── The bell ─────────────────────────────────────────────────────────────────


async def test_the_player_is_told_in_the_bell_once(api, world, db):
    sheet, _ids = await _tam(api, world, db)
    await _milestone(api, world)
    await _let(api, "dana", world, sheet)
    # Said twice, it is said once.
    await _let(api, "joss", world, sheet)
    told = await _told(db, sheet)
    assert [n.user_id for n in told] == [world.id("priya")]
    assert told[0].subject_type == "lore_entry"
    assert told[0].in_bell is True
    assert (await _row(db, sheet)).level_waiting_by == world.id("dana")

    r = await api("priya", "GET", BELL)
    assert r.status_code == 200, r.text
    mine = [x for x in r.json()["items"] if x["kind"] == "level_waiting"]
    assert len(mine) == 1
    assert mine[0]["what"] == "Level 4 is waiting for Tam Ridley"
    page = sheet["lore_entry_id"]
    assert mine[0]["href"] == f"/campaigns/{world.campaign.id}/wiki/{page}/sheet"
    assert mine[0]["unread"] is True
    for who in ("dana", "joss", "marcus"):
        r = await api(who, "GET", BELL)
        assert [x for x in r.json()["items"] if x["kind"] == "level_waiting"] == []


async def test_a_level_no_longer_waiting_stops_badging_the_bell(api, world, db):
    sheet, _ids = await _tam(api, world, db)
    await _milestone(api, world)
    await _let(api, "dana", world, sheet)
    await _take_back(api, "dana", world, sheet)
    r = await api("priya", "GET", BELL)
    mine = [x for x in r.json()["items"] if x["kind"] == "level_waiting"]
    assert [(x["what"], x["unread"]) for x in mine] == [
        ("A level was waiting for Tam Ridley", False)
    ]
    # Said again, it is news again; and reaching the level settles it too.
    await _let(api, "dana", world, sheet)
    assert [n.read_at is None for n in await _refreshed(db, sheet)] == [True]
    fresh = await _read(api, "priya", world, sheet)
    await _apply(api, "priya", world, fresh, hp=FIXED, choices=IMPROVE)
    assert [n.read_at is not None for n in await _refreshed(db, sheet)] == [True]


async def _bell(api, who) -> list[dict]:
    r = await api(who, "GET", BELL)
    assert r.status_code == 200, r.text
    return [x for x in r.json()["items"] if x["kind"] == "level_waiting"]


async def test_one_row_a_player_and_a_character_however_often_it_is_said(
    api, world, db
):
    """Mark, take back, mark again: the row there already is news again —
    unread, and dated now so it is at the top — not a second row beside it."""
    sheet, _ids = await _tam(api, world, db)
    await _milestone(api, world)
    await _let(api, "dana", world, sheet)
    (first,) = await _told(db, sheet)
    first_id = first.id
    # As if it were said a while ago, and read since.
    long_ago = utcnow() - timedelta(days=3)
    first.created_at = long_ago
    await db.flush()
    await _take_back(api, "dana", world, sheet)
    assert [(x["what"], x["unread"]) for x in await _bell(api, "priya")] == [
        ("A level was waiting for Tam Ridley", False)
    ]

    for _again in range(4):
        await _let(api, "dana", world, sheet)
        await _take_back(api, "joss", world, sheet)
    await _let(api, "dana", world, sheet)

    (row,) = await _refreshed(db, sheet)
    assert row.id == first_id
    assert row.read_at is None
    assert row.created_at > long_ago + timedelta(days=2)
    assert [(x["what"], x["unread"]) for x in await _bell(api, "priya")] == [
        ("Level 4 is waiting for Tam Ridley", True)
    ]


async def test_the_sentence_names_the_level_that_is_waiting_now(api, world, db):
    """The sentence is read off the sheet's mark as it stands. With one row a
    page there is no older, settled row for a later mark to wake up: the one
    row says the level waiting now, or that one was."""
    sheet, _ids = await _tam(api, world, db)
    await _milestone(api, world)
    await _let(api, "dana", world, sheet)
    assert [x["what"] for x in await _bell(api, "priya")] == [
        "Level 4 is waiting for Tam Ridley"
    ]
    # The GM levels him instead: level 4 is reached, and the row is settled.
    gm = await _read(api, "dana", world, sheet)
    await _apply(api, "dana", world, gm, hp=FIXED, choices=IMPROVE)
    assert [(x["what"], x["unread"]) for x in await _bell(api, "priya")] == [
        ("A level was waiting for Tam Ridley", False)
    ]
    # Level 5, later: the same row, about the level waiting now.
    await _let(api, "dana", world, sheet)
    assert [(x["what"], x["unread"]) for x in await _bell(api, "priya")] == [
        ("Level 5 is waiting for Tam Ridley", True)
    ]
    assert len(await _told(db, sheet)) == 1


async def test_rows_piled_up_by_an_older_build_fold_into_one(api, world, db):
    sheet, _ids = await _tam(api, world, db)
    await _milestone(api, world)
    page = uuid.UUID(sheet["lore_entry_id"])
    for days in (5, 4, 3):
        db.add(
            Notification(
                user_id=world.id("priya"),
                campaign_id=world.campaign.id,
                kind="level_waiting",
                subject_type="lore_entry",
                subject_id=page,
                created_at=utcnow() - timedelta(days=days),
                read_at=utcnow() - timedelta(days=days),
            )
        )
    await db.flush()
    assert len(await _bell(api, "priya")) == 3
    await _let(api, "dana", world, sheet)
    assert [(x["what"], x["unread"]) for x in await _bell(api, "priya")] == [
        ("Level 4 is waiting for Tam Ridley", True)
    ]


async def test_two_characters_are_two_rows(api, world, db):
    """One row a player *and a character*: another character's level is its
    own news, to its own player, with its own level."""
    sheet, _ids = await _tam(api, world, db)
    await _milestone(api, world)
    page = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=LoreType.player_character,
        title="Wren Halloway",
        body="",
    )
    db.add(page)
    await db.flush()
    world.characters["Wren Halloway"].lore_entry_id = page.id
    await db.flush()
    data = {**_data("dnd5e/fixtures/tam-ridley-level-3.json"), "name": "Wren Halloway"}
    r = await api(
        "marcus", "POST", f"{_base(world)}/lore/{page.id}/sheet", json={"data": data}
    )
    assert r.status_code == 201, r.text
    wren = r.json()
    r = await api(
        "dana",
        "PATCH",
        f"{_base(world)}/sheets/{wren['id']}",
        json={"expected_version": wren["version"], "data": {"level": 5}},
    )
    assert r.status_code == 200, r.text

    await _let(api, "dana", world, sheet)
    await _let(api, "dana", world, wren)
    await _take_back(api, "dana", world, wren)
    await _let(api, "dana", world, wren)

    assert [(n.user_id, n.read_at) for n in await _told(db, sheet)] == [
        (world.id("priya"), None)
    ]
    assert [(n.user_id, n.read_at) for n in await _refreshed(db, wren)] == [
        (world.id("marcus"), None)
    ]
    assert [x["what"] for x in await _bell(api, "priya")] == [
        "Level 4 is waiting for Tam Ridley"
    ]
    assert [x["what"] for x in await _bell(api, "marcus")] == [
        "Level 6 is waiting for Wren Halloway"
    ]
    # Taking one back settles that one alone.
    await _take_back(api, "dana", world, sheet)
    assert [x["unread"] for x in await _bell(api, "priya")] == [False]
    assert [x["unread"] for x in await _bell(api, "marcus")] == [True]


# ── The level's milestone (D210) ─────────────────────────────────────────────


async def test_a_level_the_mark_allowed_adds_its_milestone_like_any_other(
    api, world, db
):
    """The milestone "Tam Ridley reached level 4", on the last session
    played, by the player who reached it: what Reach level n does for a GM's
    level-up and for an XP campaign's."""
    sheet, _ids = await _tam(api, world, db)
    await _milestone(api, world)
    await _let(api, "dana", world, sheet)
    mine = await _read(api, "priya", world, sheet)
    out = await _apply(api, "priya", world, mine, hp=FIXED, choices=IMPROVE)
    assert out["milestone"]["title"] == "Tam Ridley reached level 4"
    assert out["milestone"]["session_id"] == str(world.played.id)
    assert out["milestone"]["session_title"] == world.played.title
    rows = (
        await db.scalars(
            select(Milestone).where(
                Milestone.campaign_id == world.campaign.id,
                Milestone.title == "Tam Ridley reached level 4",
            )
        )
    ).all()
    assert [(m.id, m.session_id, m.created_by) for m in rows] == [
        (uuid.UUID(out["milestone"]["id"]), world.played.id, world.id("priya"))
    ]


async def test_a_level_the_mark_allowed_with_no_session_played_yet(api, world, db):
    """The milestone is written all the same, on no session — so the page
    that says the level is reached has no session to name."""
    sheet, _ids = await _tam(api, world, db)
    await _milestone(api, world)
    world.played.status = SessionStatus.cancelled
    await db.flush()
    await _let(api, "dana", world, sheet)
    mine = await _read(api, "priya", world, sheet)
    out = await _apply(api, "priya", world, mine, hp=FIXED, choices=IMPROVE)
    assert out["milestone"]["title"] == "Tam Ridley reached level 4"
    assert out["milestone"]["session_id"] is None
    assert out["milestone"]["session_title"] is None
    row = await db.get(Milestone, uuid.UUID(out["milestone"]["id"]))
    assert (row.session_id, row.created_by) == (None, world.id("priya"))


async def _refreshed(db, sheet) -> list[Notification]:
    rows = await _told(db, sheet)
    for row in rows:
        await db.refresh(row)
    return rows


async def test_it_never_leaves_the_instance(api, world, db, same_task_session):
    """The bell is the whole of it: no email and no Discord DM, whatever the
    reader's grid says."""
    from app.services import notification_settings_service
    from app.tasks.notifications import KINDS_IN_APP_ONLY, _deliver

    assert "level_waiting" in KINDS_IN_APP_ONLY
    sheet, _ids = await _tam(api, world, db)
    await _milestone(api, world)
    await _let(api, "dana", world, sheet)
    (row,) = await _told(db, sheet)
    await notification_settings_service.set_channel(
        db, world.users["priya"], "wiki", "email", True
    )
    await db.commit()
    with (
        patch("app.notifications.email.email_backend.send_notification") as email,
        patch("app.services.bot_pubsub.publish_bot_event_async") as dm,
        patch.object(notification_service, "render") as render,
    ):
        assert await _deliver(str(row.id)) is True
    email.assert_not_called()
    dm.assert_not_called()
    render.assert_not_called()


# ── It does not travel ───────────────────────────────────────────────────────


async def test_the_sheets_export_carries_no_mark(api, world, db):
    """Table state, not sheet content: an exported sheet comes back unmarked."""
    sheet, _ids = await _tam(api, world, db)
    await _milestone(api, world)
    await _let(api, "dana", world, sheet)
    r = await api(
        "dana", "GET", f"{_base(world)}/sheets/{sheet['id']}/export?format=questboard"
    )
    assert r.status_code == 200, r.text
    assert "level_waiting" not in r.text
