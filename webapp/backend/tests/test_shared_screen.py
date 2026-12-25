"""The shared screen (#1552): docs/design/shared-screen.md is the contract."""

import uuid
from datetime import datetime, timedelta, timezone

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.session import Session, SchedulingMode, SessionStatus
from app.models.shelf_reveal import REVEAL_TARGETS, ShelfReveal
from app.models.table_screen import TableScreen
from app.models.user import User
from app.services import session_service, shelf_service
from app.services.audience_service import load_roster
from app.services import table_screen_service as svc
from tests.test_shelf_reveal import _lore_card

GM_ONLY = "The owner is an informant for the Crown."


async def _new_screen(client: AsyncClient) -> tuple[dict, dict]:
    resp = await client.post("/api/screens")
    assert resp.status_code == 201, resp.text
    body = resp.json()
    return body, {"X-Screen-Token": body["token"]}


async def _pair(client: AsyncClient, session: Session, code: str):
    return await client.post(f"/api/sessions/{session.id}/screens", json={"code": code})


async def _paired(client: AsyncClient, session: Session) -> tuple[dict, dict, dict]:
    body, headers = await _new_screen(client)
    resp = await _pair(client, session, body["code"])
    assert resp.status_code == 201, resp.text
    return body, headers, resp.json()


async def _reveal(client, session, campaign, db, gm_user, targets):
    card_id = await _lore_card(client, session, campaign, db, gm_user)
    return await client.post(
        f"/api/sessions/{session.id}/shelf/{card_id}/reveal",
        json={"targets": targets},
    )


# ── Making a screen, and its code ────────────────────────────────────────────


async def test_create_screen_answers_a_token_and_an_unambiguous_code(
    anon_client: AsyncClient, db: AsyncSession
):
    body, _ = await _new_screen(anon_client)
    assert len(body["code"]) == 6
    assert not set(body["code"]) & set("01OIL")
    assert body["token"] and body["screen_id"]
    row = await db.scalar(select(TableScreen))
    # Only the hash is stored, never the secret.
    assert row.token_hash == svc.hash_token(body["token"])
    assert row.token_hash != body["token"]


async def test_me_before_pairing_shows_the_code(anon_client: AsyncClient):
    body, headers = await _new_screen(anon_client)
    resp = await anon_client.get("/api/screens/me", headers=headers)
    assert resp.status_code == 200
    got = resp.json()
    assert got["paired"] is False
    assert got["code"] == body["code"]
    assert got["code_expires_at"]


async def test_an_expired_code_is_replaced_on_me(
    anon_client: AsyncClient, db: AsyncSession
):
    body, headers = await _new_screen(anon_client)
    row = await db.scalar(select(TableScreen))
    row.code_expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    await db.flush()
    got = (await anon_client.get("/api/screens/me", headers=headers)).json()
    assert got["paired"] is False
    assert got["code"] != body["code"] or got["code_expires_at"]
    assert datetime.fromisoformat(got["code_expires_at"]) > datetime.now(timezone.utc)


async def test_me_without_or_with_a_wrong_token_is_401(anon_client: AsyncClient):
    assert (await anon_client.get("/api/screens/me")).status_code == 401
    resp = await anon_client.get("/api/screens/me", headers={"X-Screen-Token": "nope"})
    assert resp.status_code == 401
    assert resp.json() == {"detail": "This screen is not paired any more."}


async def test_creating_screens_is_rate_limited_per_ip(anon_client: AsyncClient):
    codes = [(await anon_client.post("/api/screens")).status_code for _ in range(11)]
    assert codes[:10] == [201] * 10
    assert codes[10] == 429


async def test_a_written_forwarded_for_doesnt_buy_a_new_bucket(
    anon_client: AsyncClient,
):
    """The client's own X-Forwarded-For is ignored (#1552 security review)."""
    codes = [
        (
            await anon_client.post(
                "/api/screens",
                headers={"X-Forwarded-For": f"1.2.3.{i}, 9.9.9.9"},
            )
        ).status_code
        for i in range(11)
    ]
    assert codes[10] == 429


async def test_creating_screens_stops_at_the_hourly_backstop(
    anon_client: AsyncClient, monkeypatch
):
    from app.services import table_screen_service

    monkeypatch.setattr(table_screen_service, "MAX_UNPAIRED_PER_HOUR", 2)
    assert (await anon_client.post("/api/screens")).status_code == 201
    assert (await anon_client.post("/api/screens")).status_code == 201
    third = await anon_client.post("/api/screens")
    assert third.status_code == 429
    assert "too many screens" in third.json()["detail"]


# ── Pairing ──────────────────────────────────────────────────────────────────


async def test_pair_with_the_code_typed_in_lowercase_with_a_dash(
    gm_client: AsyncClient, confirmed_session: Session
):
    body, headers = await _new_screen(gm_client)
    typed = (body["code"][:3] + "-" + body["code"][3:]).lower()
    resp = await _pair(gm_client, confirmed_session, typed)
    assert resp.status_code == 201
    out = resp.json()
    assert out["number"] == 1 and out["paired_at"]
    assert set(out) == {"id", "number", "paired_at", "last_seen_at"}


async def test_wrong_code_is_404_with_the_contract_sentence(
    gm_client: AsyncClient, confirmed_session: Session
):
    resp = await _pair(gm_client, confirmed_session, "ZZZZZZ")
    assert resp.status_code == 404
    assert resp.json()["detail"] == svc.WRONG_CODE


async def test_an_expired_code_is_404(
    gm_client: AsyncClient, confirmed_session: Session, db: AsyncSession
):
    body, _ = await _new_screen(gm_client)
    row = await db.scalar(select(TableScreen))
    row.code_expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    await db.flush()
    assert (await _pair(gm_client, confirmed_session, body["code"])).status_code == 404


async def test_a_code_is_single_use(gm_client: AsyncClient, confirmed_session: Session):
    body, _ = await _new_screen(gm_client)
    assert (await _pair(gm_client, confirmed_session, body["code"])).status_code == 201
    assert (await _pair(gm_client, confirmed_session, body["code"])).status_code == 404


async def test_the_second_screen_is_number_two(
    gm_client: AsyncClient, confirmed_session: Session
):
    await _paired(gm_client, confirmed_session)
    _, _, second = await _paired(gm_client, confirmed_session)
    assert second["number"] == 2


async def test_an_unpaired_number_is_used_again(
    gm_client: AsyncClient, confirmed_session: Session
):
    _, _, first = await _paired(gm_client, confirmed_session)
    await _paired(gm_client, confirmed_session)
    gone = await gm_client.delete(
        f"/api/sessions/{confirmed_session.id}/screens/{first['id']}"
    )
    assert gone.status_code == 204
    _, _, third = await _paired(gm_client, confirmed_session)
    assert third["number"] == 1


async def test_pairing_needs_a_confirmed_or_in_progress_session(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    proposed = Session(
        campaign_id=campaign.id,
        title="Not yet",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.proposed,
        created_by=gm_user.id,
    )
    db.add(proposed)
    await db.flush()
    body, _ = await _new_screen(gm_client)
    resp = await _pair(gm_client, proposed, body["code"])
    assert resp.status_code == 409
    # The code was not spent.
    proposed.status = SessionStatus.in_progress
    await db.flush()
    assert (await _pair(gm_client, proposed, body["code"])).status_code == 201


async def test_pairing_is_rate_limited_per_gm(
    gm_client: AsyncClient, confirmed_session: Session
):
    statuses = [
        (await _pair(gm_client, confirmed_session, "ZZZZZZ")).status_code
        for _ in range(11)
    ]
    assert statuses[:10] == [404] * 10
    assert statuses[10] == 429


async def test_a_player_cannot_pair_or_list(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    confirmed_session: Session,
):
    body, _ = await _new_screen(player_client)
    assert (
        await _pair(player_client, confirmed_session, body["code"])
    ).status_code == 403
    resp = await player_client.get(f"/api/sessions/{confirmed_session.id}/screens")
    assert resp.status_code == 403


async def test_a_gm_of_another_campaign_cannot_pair_or_list(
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
    body, _ = await _new_screen(gm_client)
    assert (await _pair(gm_client, s, body["code"])).status_code == 403
    assert (await gm_client.get(f"/api/sessions/{s.id}/screens")).status_code == 403


# ── What the screen shows ────────────────────────────────────────────────────


async def test_me_after_pairing_shows_nothing_then_the_newest_screen_reveal(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    _, headers, _ = await _paired(gm_client, confirmed_session)
    got = (await gm_client.get("/api/screens/me", headers=headers)).json()
    assert got == {
        "paired": True,
        "campaign_name": campaign.name,
        "session_title": confirmed_session.title,
        "showing": None,
        "turns": None,
        "lines": None,
        "paused": False,
    }

    resp = await _reveal(
        gm_client, confirmed_session, campaign, db, gm_user, ["players", "screen"]
    )
    assert resp.status_code == 201, resp.text
    reveal_id = resp.json()["id"]
    assert "screen" in resp.json()["targets"]
    # A reveal to the players alone does not reach the screen.
    await _reveal(gm_client, confirmed_session, campaign, db, gm_user, ["players"])

    got = (await gm_client.get("/api/screens/me", headers=headers)).json()
    showing = got["showing"]
    assert set(showing) == {"id", "kind", "title", "player_text", "revealed_at"}
    assert showing["id"] == reveal_id
    assert showing["player_text"] == "A supply store on the harbour road."

    # Taking it back clears the screen.
    revoke = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/revealed/{reveal_id}/revoke"
    )
    assert revoke.status_code == 200
    got = (await gm_client.get("/api/screens/me", headers=headers)).json()
    assert got["showing"] is None


async def _showing(client: AsyncClient, headers: dict) -> str | None:
    got = (await client.get("/api/screens/me", headers=headers)).json()["showing"]
    return got and got["id"]


async def test_taking_back_what_is_up_clears_the_screen(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    """The one before it doesn't come up again (D410, #1703)."""
    _, headers, _ = await _paired(gm_client, confirmed_session)
    ids = []
    for minutes in (3, 2, 1):
        resp = await _reveal(
            gm_client, confirmed_session, campaign, db, gm_user, ["screen"]
        )
        ids.append(resp.json()["id"])
        # One transaction runs the whole test, so each would have its time.
        row = await db.get(ShelfReveal, uuid.UUID(ids[-1]))
        row.revealed_at = datetime.now(timezone.utc) - timedelta(minutes=minutes)
        await db.flush()
    first, _, last = ids
    revoke = f"/api/sessions/{confirmed_session.id}/revealed/{{}}/revoke"

    # Taking back something that is no longer up changes nothing.
    assert (await gm_client.post(revoke.format(first))).status_code == 200
    assert await _showing(gm_client, headers) == last

    assert (await gm_client.post(revoke.format(last))).status_code == 200
    assert await _showing(gm_client, headers) is None

    # The next thing shown comes up.
    resp = await _reveal(
        gm_client, confirmed_session, campaign, db, gm_user, ["screen"]
    )
    assert await _showing(gm_client, headers) == resp.json()["id"]


async def test_a_screen_shows_only_its_own_sessions_reveals(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    other = Campaign(name="Hollow & Ash", game_system="D&D 5e", owner_id=gm_user.id)
    db.add(other)
    await db.flush()
    db.add(CampaignMember(campaign_id=other.id, user_id=gm_user.id, role=MemberRole.gm))
    theirs = Session(
        campaign_id=other.id,
        title="Elsewhere",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=datetime.now(timezone.utc) + timedelta(days=3),
        created_by=gm_user.id,
    )
    db.add(theirs)
    await db.flush()
    _, here, _ = await _paired(gm_client, confirmed_session)
    _, there, _ = await _paired(gm_client, theirs)

    a = await _reveal(gm_client, confirmed_session, campaign, db, gm_user, ["screen"])
    assert await _showing(gm_client, here) == a.json()["id"]
    assert await _showing(gm_client, there) is None

    b = await _reveal(gm_client, theirs, other, db, gm_user, ["screen"])
    assert await _showing(gm_client, here) == a.json()["id"]
    assert await _showing(gm_client, there) == b.json()["id"]


async def test_the_screen_never_gets_gm_only_content(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    _, headers, _ = await _paired(gm_client, confirmed_session)
    await _reveal(gm_client, confirmed_session, campaign, db, gm_user, ["screen"])
    resp = await gm_client.get("/api/screens/me", headers=headers)
    assert resp.json()["showing"]["title"] == "The Whispering Lantern"
    assert "informant" not in resp.text and GM_ONLY not in resp.text
    assert gm_user.display_name not in resp.text if gm_user.display_name else True
    assert "revealed_by" not in resp.text and "shelf_card_id" not in resp.text


async def test_a_screen_only_reveal_is_not_on_the_players_list(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign_with_player: Campaign,
    db: AsyncSession,
    gm_user: User,
    player_user: User,
):
    campaign = campaign_with_player
    await _paired(gm_client, confirmed_session)
    await _reveal(gm_client, confirmed_session, campaign, db, gm_user, ["screen"])
    await _reveal(gm_client, confirmed_session, campaign, db, gm_user, ["players"])
    assert "screen" in REVEAL_TARGETS
    roster = await load_roster(db, campaign.id)
    as_gm = await shelf_service.list_reveals(
        db, confirmed_session.id, viewer=roster.viewer(gm_user.id)
    )
    as_player = await shelf_service.list_reveals(
        db, confirmed_session.id, viewer=roster.viewer(player_user.id)
    )
    assert len(as_gm) == 2
    assert [r.targets for r in as_player] == [["players"]]


async def test_a_reveal_to_the_screen_is_refused_without_a_paired_screen(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    resp = await _reveal(
        gm_client, confirmed_session, campaign, db, gm_user, ["players", "screen"]
    )
    assert resp.status_code == 409
    assert resp.json() == {"detail": "No screen is paired with this session."}
    assert await db.scalar(select(ShelfReveal)) is None


async def test_an_unpaired_screen_refuses_before_discord_is_told(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
    monkeypatch,
):
    """Every target is asked before any is told, so a 409 can't follow a
    Discord post."""
    from unittest.mock import AsyncMock

    campaign.guild_id = "123"
    campaign.notification_channel_id = "456"
    await db.flush()
    told = AsyncMock()
    monkeypatch.setitem(shelf_service._REVEAL_DISPATCH, "discord", told)
    resp = await _reveal(
        gm_client, confirmed_session, campaign, db, gm_user, ["discord", "screen"]
    )
    assert resp.status_code == 409
    told.assert_not_awaited()


# ── Unpairing, and the end of a session ─────────────────────────────────────


async def test_unpairing_turns_the_token_to_401(
    gm_client: AsyncClient, confirmed_session: Session
):
    _, headers, out = await _paired(gm_client, confirmed_session)
    listed = (
        await gm_client.get(f"/api/sessions/{confirmed_session.id}/screens")
    ).json()
    assert [s["id"] for s in listed["screens"]] == [out["id"]]
    gone = await gm_client.delete(
        f"/api/sessions/{confirmed_session.id}/screens/{out['id']}"
    )
    assert gone.status_code == 204
    assert (await gm_client.get("/api/screens/me", headers=headers)).status_code == 401
    listed = (
        await gm_client.get(f"/api/sessions/{confirmed_session.id}/screens")
    ).json()
    assert listed == {"screens": [], "lines_shown": False}


async def test_sweep_revokes_twelve_hours_after_the_session_was_played(
    gm_client: AsyncClient, confirmed_session: Session, db: AsyncSession
):
    _, headers, _ = await _paired(gm_client, confirmed_session)
    now = datetime.now(timezone.utc)
    confirmed_session.status = SessionStatus.completed
    confirmed_session.end_time = now - timedelta(hours=11)
    await db.flush()
    assert (await svc.sweep(db, now))["revoked"] == 0
    assert (await gm_client.get("/api/screens/me", headers=headers)).status_code == 200

    confirmed_session.end_time = now - timedelta(hours=13)
    await db.flush()
    assert (await svc.sweep(db, now))["revoked"] == 1
    assert (await gm_client.get("/api/screens/me", headers=headers)).status_code == 401


async def test_sweep_revokes_twelve_hours_after_a_cancel(
    gm_client: AsyncClient, confirmed_session: Session, db: AsyncSession
):
    await _paired(gm_client, confirmed_session)
    now = datetime.now(timezone.utc)
    confirmed_session.status = SessionStatus.cancelled
    confirmed_session.cancelled_at = now - timedelta(hours=13)
    await db.flush()
    assert (await svc.sweep(db, now))["revoked"] == 1


async def test_sweep_deletes_screens_never_paired_whose_code_lapsed_a_day_ago(
    anon_client: AsyncClient, db: AsyncSession
):
    await _new_screen(anon_client)
    await _new_screen(anon_client)
    old, fresh = (
        await db.scalars(select(TableScreen).order_by(TableScreen.created_at))
    ).all()
    now = datetime.now(timezone.utc)
    old.code_expires_at = now - timedelta(days=2)
    fresh.code_expires_at = now - timedelta(hours=2)
    await db.flush()
    assert (await svc.sweep(db, now))["deleted"] == 1
    assert len((await db.scalars(select(TableScreen))).all()) == 1


async def test_a_screen_of_a_trashed_campaign_is_401(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    db: AsyncSession,
):
    _, headers, _ = await _paired(gm_client, confirmed_session)
    campaign.deleted_at = datetime.now(timezone.utc)
    await db.flush()
    assert (await gm_client.get("/api/screens/me", headers=headers)).status_code == 401


# ── A break (#1555) ──────────────────────────────────────────────────────────


async def test_a_break_shows_until_the_gm_ends_it_or_shows_something(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    _, headers, _ = await _paired(gm_client, confirmed_session)
    base = f"/api/sessions/{confirmed_session.id}"
    await _reveal(gm_client, confirmed_session, campaign, db, gm_user, ["screen"])

    async def paused() -> bool:
        me = await gm_client.get("/api/screens/me", headers=headers)
        return me.json()["paused"]

    assert await paused() is False
    started = await gm_client.post(f"{base}/break")
    assert started.status_code == 200, started.text
    assert started.json()["break_started_at"]
    assert await paused() is True

    # What the GM shows during the break is shown.
    assert (await gm_client.post(f"{base}/screens/lines")).status_code == 200
    assert await paused() is False
    await gm_client.delete(f"{base}/screens/lines")
    assert await paused() is True
    # A reveal is stamped with its transaction's start, and a test is all one
    # transaction: the break is put before it.
    confirmed_session.break_started_at -= timedelta(hours=1)
    first = await db.scalar(select(ShelfReveal))
    first.revealed_at -= timedelta(hours=2)
    await db.flush()
    assert await paused() is True
    await _reveal(gm_client, confirmed_session, campaign, db, gm_user, ["screen"])
    assert await paused() is False

    await gm_client.post(f"{base}/break")
    assert await paused() is True
    assert (await gm_client.delete(f"{base}/break")).status_code == 204
    assert await paused() is False
    # Ending no break is not an error.
    assert (await gm_client.delete(f"{base}/break")).status_code == 204


async def test_recording_again_ends_the_break(
    gm_client: AsyncClient, confirmed_session: Session, db: AsyncSession
):
    await gm_client.post(f"/api/sessions/{confirmed_session.id}/break")
    await db.refresh(confirmed_session)
    assert confirmed_session.break_started_at is not None
    await session_service.start_by_recording(db, confirmed_session.id)
    await db.refresh(confirmed_session)
    assert confirmed_session.break_started_at is None


async def test_a_played_session_is_not_paused(
    gm_client: AsyncClient, confirmed_session: Session, db: AsyncSession
):
    _, headers, _ = await _paired(gm_client, confirmed_session)
    base = f"/api/sessions/{confirmed_session.id}/break"
    await gm_client.post(base)
    confirmed_session.status = SessionStatus.completed
    await db.flush()
    me = await gm_client.get("/api/screens/me", headers=headers)
    assert me.json()["paused"] is False
    refused = await gm_client.post(base)
    assert refused.status_code == 409
    assert refused.json() == {"detail": svc.NOT_ON}


async def test_only_the_gm_starts_or_ends_a_break(
    player_client: AsyncClient, confirmed_session: Session, campaign_with_player
):
    base = f"/api/sessions/{confirmed_session.id}/break"
    assert (await player_client.post(base)).status_code == 403
    assert (await player_client.delete(base)).status_code == 403
