"""Turns (#1553) and lines and veils on the shared screen (#1555).

``docs/design/turns-and-lines.md`` is the contract.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.campaign_character import CampaignCharacter
from app.models.foundry import FoundryWorld
from app.models.safety import SafetyEntry
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_fight import SessionFight
from app.models.user import User
from app.services import foundry_link, session_service, turns_service


async def _party(db: AsyncSession, campaign: Campaign, player: User) -> None:
    db.add(
        CampaignCharacter(
            campaign_id=campaign.id,
            user_id=player.id,
            name="Wren Halloway",
            is_active=True,
        )
    )
    # A character who is not the active one is not in the party's fight.
    db.add(
        CampaignCharacter(
            campaign_id=campaign.id,
            user_id=player.id,
            name="Old Wren",
            is_active=False,
            position=1,
        )
    )
    await db.flush()


def _url(session: Session, tail: str = "") -> str:
    return f"/api/sessions/{session.id}/turns{tail}"


async def _fight(db: AsyncSession, session: Session) -> SessionFight | None:
    return await db.scalar(
        select(SessionFight)
        .where(SessionFight.session_id == session.id)
        .execution_options(populate_existing=True)
    )


def I(c):  # noqa: E743 - a fixed UUID per letter: a client-made id
    return str(uuid.UUID(int=ord(c)))


def _e(name, initiative=None, hidden=False, id=None, kind="creature"):
    out = {"name": name, "initiative": initiative, "hidden": hidden, "kind": kind}
    if id:
        out["id"] = I(id)
    return out


# ── Starting, editing, advancing, ending ─────────────────────────────────────


async def test_start_begins_with_the_partys_active_characters(
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    confirmed_session: Session,
    player_user: User,
    db: AsyncSession,
):
    await _party(db, campaign_with_player, player_user)
    assert (await gm_client.get(_url(confirmed_session))).json() == {"active": False}
    resp = await gm_client.post(_url(confirmed_session), json={})
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["active"] is True and body["source"] == "quest_board"
    assert body["round"] == 1 and body["current"] is None
    assert [e["name"] for e in body["entries"]] == ["Wren Halloway"]
    assert body["entries"][0]["kind"] == "character"
    assert body["entries"][0]["initiative"] is None
    assert body["entries"][0]["character_id"]


async def test_a_second_start_is_refused(
    gm_client: AsyncClient, confirmed_session: Session
):
    assert (await gm_client.post(_url(confirmed_session), json={})).status_code == 201
    again = await gm_client.post(_url(confirmed_session), json={})
    assert again.status_code == 409
    assert again.json() == {"detail": turns_service.ALREADY}


async def test_put_adds_renames_sorts_and_hides(
    gm_client: AsyncClient, confirmed_session: Session
):
    await gm_client.post(_url(confirmed_session), json={})
    resp = await gm_client.put(
        _url(confirmed_session),
        json={
            "round": 2,
            "current": None,
            "entries": [
                _e("Goblin", 8, id="g"),
                _e("Ossian Vale", 18, id="o", kind="character"),
                _e("Boss", 14, hidden=True, id="b"),
                _e("  Tied  ", 8, id="t"),
                _e("No roll yet", None, id="n"),
            ],
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["round"] == 2
    # Highest first; ties keep their order; no initiative goes last.
    assert [e["id"] for e in body["entries"]] == [
        I("o"),
        I("b"),
        I("g"),
        I("t"),
        I("n"),
    ]
    assert body["entries"][3]["name"] == "Tied"
    assert body["entries"][1]["hidden"] is True


async def test_put_refuses_a_nameless_entry_and_a_current_not_in_the_list(
    gm_client: AsyncClient, confirmed_session: Session
):
    await gm_client.post(_url(confirmed_session), json={})
    nameless = await gm_client.put(
        _url(confirmed_session),
        json={"round": 1, "current": None, "entries": [_e("  ")]},
    )
    assert nameless.status_code == 422
    stray = await gm_client.put(
        _url(confirmed_session),
        json={"round": 1, "current": "nobody", "entries": [_e("A", 1, id="a")]},
    )
    assert stray.status_code == 422


async def test_put_with_no_fight_is_404(
    gm_client: AsyncClient, confirmed_session: Session
):
    resp = await gm_client.put(
        _url(confirmed_session), json={"round": 1, "current": None, "entries": []}
    )
    assert resp.status_code == 404


async def test_next_goes_down_the_order_and_wraps_into_the_next_round(
    gm_client: AsyncClient, confirmed_session: Session
):
    await gm_client.post(_url(confirmed_session), json={})
    await gm_client.put(
        _url(confirmed_session),
        json={
            "round": 1,
            "current": None,
            "entries": [_e("A", 3, id="a"), _e("B", 2, id="b"), _e("C", 1, id="c")],
        },
    )
    seen = []
    for _ in range(4):
        body = (await gm_client.post(_url(confirmed_session, "/next"))).json()
        seen.append((body["current"], body["round"]))
    assert seen == [(I("a"), 1), (I("b"), 1), (I("c"), 1), (I("a"), 2)]


async def test_next_with_nobody_in_the_fight_is_refused(
    gm_client: AsyncClient, confirmed_session: Session
):
    await gm_client.post(_url(confirmed_session), json={})
    resp = await gm_client.post(_url(confirmed_session, "/next"))
    assert resp.status_code == 409
    assert resp.json() == {"detail": turns_service.NEEDS_ENTRIES}


async def test_end_deletes_the_fight(
    gm_client: AsyncClient, confirmed_session: Session, db: AsyncSession
):
    await gm_client.post(_url(confirmed_session), json={})
    assert (await gm_client.delete(_url(confirmed_session))).status_code == 204
    assert await _fight(db, confirmed_session) is None
    assert (await gm_client.get(_url(confirmed_session))).json() == {"active": False}


async def test_a_new_fight_can_be_edited_after_next_turn(
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    confirmed_session: Session,
    player_user: User,
    db: AsyncSession,
):
    """The ids given at the start are the ids kept (#1640)."""
    await _party(db, campaign_with_player, player_user)
    started = (await gm_client.post(_url(confirmed_session), json={})).json()
    fight = (await gm_client.post(_url(confirmed_session, "/next"))).json()
    assert fight["current"] == started["entries"][0]["id"]
    fight["entries"][0]["initiative"] = 17
    resp = await gm_client.put(
        _url(confirmed_session),
        json={k: fight[k] for k in ("entries", "round", "current")},
    )
    assert resp.status_code == 200, resp.text
    got = resp.json()
    assert got["current"] == fight["current"]
    assert [e["id"] for e in got["entries"]] == [e["id"] for e in started["entries"]]
    assert got["entries"][0]["initiative"] == 17


async def test_a_fight_started_with_undashed_ids_recovers(
    gm_client: AsyncClient, confirmed_session: Session, db: AsyncSession
):
    old = uuid.uuid4().hex
    row = {"id": old, "name": "Wren", "initiative": None, "hidden": False}
    await _seed(db, confirmed_session, old, [row | {"kind": "name"}])
    resp = await gm_client.put(
        _url(confirmed_session),
        json={"entries": [row], "round": 1, "current": old},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["current"] == resp.json()["entries"][0]["id"]


async def test_an_edit_from_an_older_fight_is_refused(
    gm_client: AsyncClient, confirmed_session: Session, db: AsyncSession
):
    fight = (await gm_client.post(_url(confirmed_session), json={})).json()
    body = {"entries": [_e("Adder", 11, id="a")], "round": 1, "current": None}
    seen = datetime.fromisoformat(fight["updated_at"])
    stale = await gm_client.put(
        _url(confirmed_session),
        json=body | {"expected_updated_at": (seen - timedelta(seconds=1)).isoformat()},
    )
    assert stale.status_code == 409
    assert stale.json() == {"detail": turns_service.CHANGED}
    assert (await _fight(db, confirmed_session)).entries == []
    fresh = await gm_client.put(
        _url(confirmed_session),
        json=body | {"expected_updated_at": fight["updated_at"]},
    )
    assert fresh.status_code == 200, fresh.text


async def test_two_starts_at_once_give_the_second_a_409(
    confirmed_session: Session, db: AsyncSession, monkeypatch
):
    await turns_service.start(db, confirmed_session)

    async def none_yet(*args, **kwargs):
        return None

    monkeypatch.setattr(turns_service, "get_fight", none_yet)
    with pytest.raises(turns_service.TurnsError) as exc:
        await turns_service.start(db, confirmed_session)
    assert (exc.value.status_code, exc.value.detail) == (409, turns_service.ALREADY)


@pytest.mark.parametrize("how", ["complete_session", "cancel_session"])
async def test_a_session_that_is_over_ends_its_fight(
    confirmed_session: Session, db: AsyncSession, how
):
    await turns_service.start(db, confirmed_session)
    await getattr(session_service, how)(db, confirmed_session)
    assert await _fight(db, confirmed_session) is None


# ── What a player sees (D399) ────────────────────────────────────────────────
# One client per test: both auth overrides sit on the same app, so the fight is
# seeded in the database and read as a player.


async def _seed(db, session, current, entries, round_=3):
    db.add(
        SessionFight(
            session_id=session.id,
            source="quest_board",
            round=round_,
            current=current,
            entries=entries,
        )
    )
    await db.flush()


def _row(name, initiative, id, hidden=False):
    return {
        "id": id,
        "name": name,
        "initiative": initiative,
        "hidden": hidden,
        "kind": "creature",
    }


async def test_a_players_view_leaves_out_hidden_entries_and_a_hidden_current(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    confirmed_session: Session,
    db: AsyncSession,
):
    await _seed(
        db,
        confirmed_session,
        "b",
        [
            _row("Ossian Vale", 18, "o"),
            _row("Ambusher", 14, "b", True),
            _row("Goblin", 9, "g"),
        ],
    )
    got = (await player_client.get(_url(confirmed_session))).json()
    assert got["active"] is True and got["round"] == 3
    assert [e["id"] for e in got["entries"]] == ["o", "g"]
    assert got["current"] is None
    assert "Ambusher" not in str(got)


async def test_the_gms_view_keeps_hidden_entries_and_current(
    gm_client: AsyncClient, confirmed_session: Session, db: AsyncSession
):
    await _seed(
        db,
        confirmed_session,
        "b",
        [_row("Ossian Vale", 18, "o"), _row("Ambusher", 14, "b", True)],
    )
    mine = (await gm_client.get(_url(confirmed_session))).json()
    assert [e["id"] for e in mine["entries"]] == ["o", "b"]
    assert mine["current"] == "b"


async def test_a_players_view_keeps_a_shown_current(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    confirmed_session: Session,
    db: AsyncSession,
):
    await _seed(db, confirmed_session, "o", [_row("Ossian", 5, "o")], 1)
    got = (await player_client.get(_url(confirmed_session))).json()
    assert got["current"] == "o"


async def test_a_non_member_cannot_read(
    player_client: AsyncClient, confirmed_session: Session
):
    # player_client is no member of this campaign (no campaign_with_player).
    assert (await player_client.get(_url(confirmed_session))).status_code == 403


# ── Who may write, and when ──────────────────────────────────────────────────


async def test_a_player_cannot_change_the_fight(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    confirmed_session: Session,
):
    assert (
        await player_client.post(_url(confirmed_session), json={})
    ).status_code == 403
    body = {"round": 1, "current": None, "entries": []}
    assert (
        await player_client.put(_url(confirmed_session), json=body)
    ).status_code == 403
    assert (
        await player_client.post(_url(confirmed_session, "/next"))
    ).status_code == 403
    assert (await player_client.delete(_url(confirmed_session))).status_code == 403


async def test_a_gm_of_another_campaign_is_refused(
    gm_client: AsyncClient, player_user: User, db: AsyncSession
):
    other = Campaign(name="Other", game_system="D&D 5e", owner_id=player_user.id)
    db.add(other)
    await db.flush()
    db.add(
        CampaignMember(campaign_id=other.id, user_id=player_user.id, role=MemberRole.gm)
    )
    s = Session(
        campaign_id=other.id,
        title="Theirs",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=datetime.now(timezone.utc) + timedelta(days=1),
        created_by=player_user.id,
    )
    db.add(s)
    await db.flush()
    assert (await gm_client.post(_url(s), json={})).status_code == 403
    assert (await gm_client.get(_url(s))).status_code == 403
    assert (await gm_client.delete(_url(s))).status_code == 403


async def test_a_fight_needs_a_confirmed_or_in_progress_session(
    gm_client: AsyncClient, confirmed_session: Session, db: AsyncSession
):
    confirmed_session.status = SessionStatus.completed
    await db.flush()
    resp = await gm_client.post(_url(confirmed_session), json={})
    assert resp.status_code == 409
    assert resp.json() == {"detail": turns_service.WRONG_STATUS}
    confirmed_session.status = SessionStatus.in_progress
    await db.flush()
    assert (await gm_client.post(_url(confirmed_session), json={})).status_code == 201
    confirmed_session.status = SessionStatus.cancelled
    await db.flush()
    assert (await gm_client.post(_url(confirmed_session, "/next"))).status_code == 409
    # A fight left behind can always be cleared (#1640).
    assert (await gm_client.delete(_url(confirmed_session))).status_code == 204
    assert await _fight(db, confirmed_session) is None


async def test_foundry_running_the_fight_refuses_every_write(
    gm_client: AsyncClient, confirmed_session: Session, db: AsyncSession
):
    db.add(
        FoundryWorld(
            campaign_id=confirmed_session.campaign_id,
            world_id="ember-coast",
            world_title="The Ember Coast",
            system_id="dnd5e",
            system_version="4.3.0",
            core_version="13.351",
            module_version="0.1.0",
        )
    )
    db.add(
        SessionFight(
            session_id=confirmed_session.id,
            source="foundry",
            foundry_combat_id="cmb1",
            round=2,
            entries=[
                {
                    "id": "c1",
                    "name": "A",
                    "initiative": 1,
                    "hidden": False,
                    "kind": "creature",
                }
            ],
        )
    )
    await db.flush()
    sentence = {"detail": "Foundry is running this fight. Change it in Foundry."}
    body = {"round": 1, "current": None, "entries": []}
    for resp in (
        await gm_client.post(_url(confirmed_session), json={}),
        await gm_client.put(_url(confirmed_session), json=body),
        await gm_client.post(_url(confirmed_session, "/next")),
        await gm_client.delete(_url(confirmed_session)),
    ):
        assert resp.status_code == 409
        assert resp.json() == sentence
    got = (await gm_client.get(_url(confirmed_session))).json()
    assert got["source"] == "foundry" and got["round"] == 2


async def test_a_foundry_fight_can_be_ended_once_no_world_is_connected(
    gm_client: AsyncClient, confirmed_session: Session, db: AsyncSession
):
    def fight():
        return SessionFight(
            session_id=confirmed_session.id,
            source="foundry",
            foundry_combat_id="cmb1",
            entries=[],
        )

    db.add(fight())
    await db.flush()
    assert (await gm_client.delete(_url(confirmed_session))).status_code == 204
    # Disconnecting the world ends it without being asked.
    db.add(fight())
    await db.flush()
    await foundry_link.unpair_world(db, confirmed_session.campaign_id)
    assert await _fight(db, confirmed_session) is None


# ── Foundry's combat, applied ────────────────────────────────────────────────


def _report(**kw):
    data = {
        "combat_id": "cmb1",
        "round": 2,
        "turn": 0,
        "combatants": [
            {"id": "c1", "name": "Ossian", "initiative": 18, "hidden": False},
            {"id": "c2", "name": "Ambusher", "initiative": 14, "hidden": True},
            {"id": "c3", "name": "Dead", "initiative": 12, "defeated": True},
            {"id": "c4", "name": "Wren", "initiative": 9},
        ],
    }
    data.update(kw)
    return turns_service.validate_combat(data)


async def test_a_foundry_report_replaces_a_quest_board_fight_and_ends_with_it(
    gm_client: AsyncClient, confirmed_session: Session, db: AsyncSession
):
    await gm_client.post(_url(confirmed_session), json={})
    assert (await _fight(db, confirmed_session)).source == "quest_board"
    assert (
        await turns_service.apply_foundry(db, confirmed_session, _report()) == "applied"
    )
    fight = await _fight(db, confirmed_session)
    assert fight.source == "foundry" and fight.foundry_combat_id == "cmb1"
    assert fight.round == 2 and fight.current == "c1"
    assert [e["id"] for e in fight.entries] == ["c1", "c2", "c4"]  # defeated left out
    assert fight.entries[1]["hidden"] is True
    # A later report of the same combat updates it in place.
    await turns_service.apply_foundry(db, confirmed_session, _report(round=3, turn=1))
    fight = await _fight(db, confirmed_session)
    assert fight.round == 3 and fight.current == "c2"
    # A turn on a defeated combatant goes to the next one standing.
    await turns_service.apply_foundry(db, confirmed_session, _report(turn=2))
    assert (await _fight(db, confirmed_session)).current == "c4"
    # No combat ends it.
    ended = turns_service.validate_combat({"combat_id": None, "combatants": []})
    assert await turns_service.apply_foundry(db, confirmed_session, ended) == "ended"
    assert await _fight(db, confirmed_session) is None


async def test_a_report_of_no_combat_leaves_a_quest_board_fight_alone(
    gm_client: AsyncClient, confirmed_session: Session, db: AsyncSession
):
    await gm_client.post(_url(confirmed_session), json={})
    ended = turns_service.validate_combat({"combat_id": None, "combatants": []})
    await turns_service.apply_foundry(db, confirmed_session, ended)
    assert (await _fight(db, confirmed_session)).source == "quest_board"


async def test_a_name_kept_from_the_players_in_foundry_is_the_gms_only(
    db: AsyncSession, confirmed_session: Session
):
    report = _report(
        combatants=[
            {"id": "c1", "name": "Ossian", "initiative": 18, "name_hidden": False},
            {"id": "c2", "name": "The Duke", "initiative": 14, "name_hidden": True},
            {"id": "c3", "name": "Wren", "initiative": 9},
        ],
        turn=1,
    )
    await turns_service.apply_foundry(db, confirmed_session, report)
    fight = await _fight(db, confirmed_session)

    gm = turns_service.fight_out(fight, gm=True)
    assert [e["name"] for e in gm["entries"]] == ["Ossian", "The Duke", "Wren"]
    assert [e["name_hidden"] for e in gm["entries"]] == [False, True, False]

    player = turns_service.fight_out(fight, gm=False)
    assert [e["name"] for e in player["entries"]] == ["Ossian", "A creature", "Wren"]
    assert player["current"] == "c2"
    assert all("name_hidden" not in e for e in player["entries"])

    screen = turns_service.screen_view(fight)
    assert screen["current"] == "A creature"
    assert screen["next"] == ["Wren", "Ossian"]
    fight.current = "c1"
    assert turns_service.screen_view(fight)["next"] == ["A creature", "Wren"]


def test_validate_combat_refuses_other_shapes():
    v = turns_service.validate_combat
    assert v("x") is None and v([]) is None
    assert v({"combat_id": 5, "combatants": []}) is None
    assert v({"combat_id": "c", "combatants": "no"}) is None
    assert v({"combat_id": "c", "combatants": [{"name": "x"}]}) is None
    assert v({"combat_id": "c", "combatants": [{"id": "1"}] * 101}) is None
    ok = v(
        {
            "combat_id": "c",
            "round": True,
            "combatants": [{"id": "1", "name": "<b>A</b>"}],
        }
    )
    assert ok["round"] == 1 and ok["combatants"][0]["name"] == "A"


# ── The shared screen (#1553, #1555) ─────────────────────────────────────────


async def _paired(client: AsyncClient, session: Session) -> dict:
    created = (await client.post("/api/screens")).json()
    resp = await client.post(
        f"/api/sessions/{session.id}/screens", json={"code": created["code"]}
    )
    assert resp.status_code == 201, resp.text
    return {"X-Screen-Token": created["token"]}


async def test_the_screen_gets_turns_with_names_only_and_hidden_left_out(
    gm_client: AsyncClient, confirmed_session: Session
):
    headers = await _paired(gm_client, confirmed_session)
    assert (await gm_client.get("/api/screens/me", headers=headers)).json()[
        "turns"
    ] is None
    await gm_client.post(_url(confirmed_session), json={})
    await gm_client.put(
        _url(confirmed_session),
        json={
            "round": 3,
            "current": I("o"),
            "entries": [
                _e("Ossian Vale", 18, id="o"),
                _e("Ambusher", 14, hidden=True, id="b"),
                _e("Wren Halloway", 9, id="w"),
            ],
        },
    )
    got = (await gm_client.get("/api/screens/me", headers=headers)).json()
    assert got["turns"] == {
        "round": 3,
        "current": "Ossian Vale",
        "next": ["Wren Halloway"],
    }
    assert "Ambusher" not in str(got)
    # Current on a hidden creature: no name for it, the next visible follows.
    await gm_client.put(
        _url(confirmed_session),
        json={
            "round": 3,
            "current": I("b"),
            "entries": [
                _e("Ossian Vale", 18, id="o"),
                _e("Ambusher", 14, hidden=True, id="b"),
                _e("Wren Halloway", 9, id="w"),
            ],
        },
    )
    got = (await gm_client.get("/api/screens/me", headers=headers)).json()
    assert got["turns"] == {
        "round": 3,
        "current": None,
        "next": ["Wren Halloway", "Ossian Vale"],
    }
    assert "Ambusher" not in str(got)


async def test_a_fight_ending_takes_the_turns_off_the_screen(
    gm_client: AsyncClient, confirmed_session: Session
):
    headers = await _paired(gm_client, confirmed_session)
    await gm_client.post(_url(confirmed_session), json={})
    await gm_client.delete(_url(confirmed_session))
    assert (await gm_client.get("/api/screens/me", headers=headers)).json()[
        "turns"
    ] is None


async def _entries(db, campaign, gm_user):
    for kind, text, sort in (
        ("line", "No harm to children", 0),
        ("line", "Spiders", 1),
        ("veil", "Torture, off-screen", 0),
    ):
        db.add(
            SafetyEntry(
                campaign_id=campaign.id,
                kind=kind,
                text=text,
                sort=sort,
                created_by=gm_user.id,
            )
        )
    db.add(
        SafetyEntry(
            campaign_id=campaign.id,
            kind="line",
            text="Taken back",
            removed_at=datetime.now(timezone.utc),
            created_by=gm_user.id,
        )
    )
    await db.flush()


async def test_lines_reach_the_screen_only_while_shown(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    gm_user: User,
    db: AsyncSession,
):
    await _entries(db, campaign, gm_user)
    headers = await _paired(gm_client, confirmed_session)
    me = lambda: gm_client.get("/api/screens/me", headers=headers)  # noqa: E731
    assert (await me()).json()["lines"] is None
    base = f"/api/sessions/{confirmed_session.id}/screens"
    assert (await gm_client.get(base)).json()["lines_shown"] is False

    shown = await gm_client.post(f"{base}/lines")
    assert shown.status_code == 200, shown.text
    got = (await me()).json()["lines"]
    assert got == {
        "lines": ["No harm to children", "Spiders"],
        "veils": ["Torture, off-screen"],
    }
    assert (await gm_client.get(base)).json()["lines_shown"] is True

    assert (await gm_client.delete(f"{base}/lines")).status_code == 204
    assert (await me()).json()["lines"] is None
    # Taking them down again is not an error.
    assert (await gm_client.delete(f"{base}/lines")).status_code == 204


async def test_lines_need_a_paired_screen(
    gm_client: AsyncClient, confirmed_session: Session
):
    base = f"/api/sessions/{confirmed_session.id}/screens/lines"
    resp = await gm_client.post(base)
    assert resp.status_code == 409
    assert resp.json() == {"detail": "No screen is paired with this session."}


async def test_unpairing_the_last_screen_takes_the_lines_down(
    gm_client: AsyncClient, confirmed_session: Session, db: AsyncSession
):
    headers = await _paired(gm_client, confirmed_session)
    base = f"/api/sessions/{confirmed_session.id}/screens"
    await gm_client.post(f"{base}/lines")
    screens = (await gm_client.get(base)).json()["screens"]
    assert (await gm_client.delete(f"{base}/{screens[0]['id']}")).status_code == 204
    await db.refresh(confirmed_session)
    assert confirmed_session.screen_lines_shown_at is None
    assert headers  # the screen itself is revoked; a new one starts without them
    again = await _paired(gm_client, confirmed_session)
    got = (await gm_client.get("/api/screens/me", headers=again)).json()
    assert got["lines"] is None


async def test_only_the_gm_shows_lines(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    confirmed_session: Session,
):
    base = f"/api/sessions/{confirmed_session.id}/screens/lines"
    assert (await player_client.post(base)).status_code == 403
    assert (await player_client.delete(base)).status_code == 403
