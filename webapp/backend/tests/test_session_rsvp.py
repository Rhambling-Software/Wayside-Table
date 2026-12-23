"""Member-facing RSVP on a session (#370).

The point of these is the seam: the web control and the Discord ✅/❌ reaction
must land on the same ``session_attendance`` row, and neither may disturb
``attended``, which is the GM's separate after-the-fact record.
"""

import uuid
from datetime import datetime, timedelta, timezone

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.platform_link import PlatformLink
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_attendance import RsvpStatus, SessionAttendance
from app.models.user import User


async def _session_on(
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    *,
    status: SessionStatus = SessionStatus.confirmed,
    mode: SchedulingMode = SchedulingMode.direct,
) -> Session:
    s = Session(
        campaign_id=campaign.id,
        title="RSVP Session",
        scheduling_mode=mode,
        status=status,
        confirmed_time=datetime.now(timezone.utc) + timedelta(days=3),
        created_by=gm_user.id,
    )
    db.add(s)
    await db.flush()
    return s


async def _row(db: AsyncSession, session_id, user_id) -> SessionAttendance | None:
    return await db.scalar(
        select(SessionAttendance).where(
            SessionAttendance.session_id == session_id,
            SessionAttendance.user_id == user_id,
        )
    )


# ── Setting an RSVP ────────────────────────────────────────────────────────────


async def test_member_sets_own_rsvp(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
    db: AsyncSession,
):
    s = await _session_on(db, campaign_with_player, gm_user)

    resp = await player_client.put(f"/api/sessions/{s.id}/rsvp", json={"status": "yes"})

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "yes"
    assert body["user_id"] == str(player_user.id)
    assert body["responded_at"] is not None

    row = await _row(db, s.id, player_user.id)
    assert row is not None
    assert row.rsvp_status == RsvpStatus.yes


async def test_member_changes_their_rsvp(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
    db: AsyncSession,
):
    s = await _session_on(db, campaign_with_player, gm_user)

    await player_client.put(f"/api/sessions/{s.id}/rsvp", json={"status": "yes"})
    resp = await player_client.put(f"/api/sessions/{s.id}/rsvp", json={"status": "no"})

    assert resp.status_code == 200
    assert resp.json()["status"] == "no"

    rows = (
        (
            await db.execute(
                select(SessionAttendance).where(SessionAttendance.session_id == s.id)
            )
        )
        .scalars()
        .all()
    )
    # One row per (session, user) — a change is an update, never a second row.
    assert len(rows) == 1
    assert rows[0].rsvp_status == RsvpStatus.no


async def test_rsvp_does_not_mark_the_member_as_having_attended(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
    db: AsyncSession,
):
    """Intent is not evidence.

    ``attended`` drives the recap-email recipients and the GM's attendance
    panel, and ``bulk_insert_attendance_absent`` refuses to overwrite a row
    that already exists — so writing "yes" through to ``attended`` would both
    assert something untrue and disable the recording auto-fill (#114) for
    everyone who RSVPed.
    """
    s = await _session_on(db, campaign_with_player, gm_user)

    await player_client.put(f"/api/sessions/{s.id}/rsvp", json={"status": "yes"})

    row = await _row(db, s.id, player_user.id)
    assert row.rsvp_status == RsvpStatus.yes
    assert row.attended is False


async def test_rsvp_is_open_on_a_tentative_session(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    gm_user: User,
    db: AsyncSession,
):
    s = await _session_on(
        db,
        campaign_with_player,
        gm_user,
        status=SessionStatus.proposed,
        mode=SchedulingMode.tentative,
    )

    resp = await player_client.put(
        f"/api/sessions/{s.id}/rsvp", json={"status": "maybe"}
    )

    assert resp.status_code == 200
    assert resp.json()["status"] == "maybe"


async def test_rsvp_is_closed_on_a_vote_mode_proposed_session(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    gm_user: User,
    db: AsyncSession,
):
    """The time-slot vote already asks the question; two answers would diverge."""
    s = await _session_on(
        db,
        campaign_with_player,
        gm_user,
        status=SessionStatus.proposed,
        mode=SchedulingMode.vote,
    )

    resp = await player_client.put(f"/api/sessions/{s.id}/rsvp", json={"status": "yes"})

    assert resp.status_code == 400
    assert "confirmed or tentative" in resp.json()["detail"]


async def test_rsvp_is_closed_on_a_completed_session(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    gm_user: User,
    db: AsyncSession,
):
    s = await _session_on(
        db, campaign_with_player, gm_user, status=SessionStatus.completed
    )

    resp = await player_client.put(f"/api/sessions/{s.id}/rsvp", json={"status": "no"})

    assert resp.status_code == 400


async def test_rsvp_rejects_an_unknown_status(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    gm_user: User,
    db: AsyncSession,
):
    s = await _session_on(db, campaign_with_player, gm_user)

    resp = await player_client.put(
        f"/api/sessions/{s.id}/rsvp", json={"status": "probably"}
    )

    assert resp.status_code == 422


# ── Authorisation ──────────────────────────────────────────────────────────────


async def test_non_member_cannot_rsvp(
    player_client: AsyncClient,
    campaign: Campaign,
    gm_user: User,
    db: AsyncSession,
):
    """`campaign` (not `campaign_with_player`) has no player_user member."""
    s = await _session_on(db, campaign, gm_user)

    resp = await player_client.put(f"/api/sessions/{s.id}/rsvp", json={"status": "yes"})

    assert resp.status_code == 403


async def test_non_member_cannot_read_the_roster(
    player_client: AsyncClient,
    campaign: Campaign,
    gm_user: User,
    db: AsyncSession,
):
    s = await _session_on(db, campaign, gm_user)

    resp = await player_client.get(f"/api/sessions/{s.id}/rsvps")

    assert resp.status_code == 403


async def test_rsvp_on_a_missing_session_is_404(player_client: AsyncClient):
    resp = await player_client.put(
        f"/api/sessions/{uuid.uuid4()}/rsvp", json={"status": "yes"}
    )

    assert resp.status_code == 404


# ── The roster ─────────────────────────────────────────────────────────────────


async def test_roster_lists_every_member_including_non_responders(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
    db: AsyncSession,
):
    s = await _session_on(db, campaign_with_player, gm_user)
    db.add(
        SessionAttendance(
            session_id=s.id,
            user_id=gm_user.id,
            rsvp_status=RsvpStatus.maybe,
            rsvp_at=datetime.now(timezone.utc),
        )
    )
    await db.flush()

    resp = await player_client.get(f"/api/sessions/{s.id}/rsvps")

    assert resp.status_code == 200
    entries = {e["user_id"]: e for e in resp.json()}
    assert set(entries) == {str(gm_user.id), str(player_user.id)}
    assert entries[str(gm_user.id)]["status"] == "maybe"
    assert entries[str(gm_user.id)]["display_name"] == gm_user.effective_display_name
    # The party can see who is still to answer, not only who answered.
    assert entries[str(player_user.id)]["status"] is None
    assert entries[str(player_user.id)]["responded_at"] is None


async def test_roster_says_who_each_row_is_as_the_page_prints_it(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
    db: AsyncSession,
):
    """The session page's roster prints the character for a player and the
    person for the GM (#730), so each row carries both — and a player's
    pronouns are not their character's (IS-231)."""
    from app.services import campaign_character_service

    player_user.pronouns = "she/her"
    await db.flush()
    await campaign_character_service.create_character(
        db,
        campaign_id=campaign_with_player.id,
        user_id=player_user.id,
        name="Ossian Vale",
        pronouns="he/him",
        link_lore=False,
    )
    s = await _session_on(db, campaign_with_player, gm_user)

    resp = await player_client.get(f"/api/sessions/{s.id}/rsvps")

    assert resp.status_code == 200
    rows = resp.json()
    # In the order people joined, so the GM who made the campaign leads.
    assert [r["user_id"] for r in rows] == [str(gm_user.id), str(player_user.id)]
    gm_row, player_row = rows
    assert gm_row["role"] == "gm"
    assert gm_row["character_name"] is None
    assert player_row["role"] == "player"
    assert player_row["pronouns"] == "she/her"
    assert player_row["character_name"] == "Ossian Vale"
    assert player_row["character_pronouns"] == "he/him"


async def test_roster_ignores_an_attendance_row_with_no_rsvp(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
    db: AsyncSession,
):
    """A GM marking someone present is not that person having RSVPed."""
    s = await _session_on(db, campaign_with_player, gm_user)
    db.add(SessionAttendance(session_id=s.id, user_id=player_user.id, attended=True))
    await db.flush()

    resp = await player_client.get(f"/api/sessions/{s.id}/rsvps")

    entries = {e["user_id"]: e for e in resp.json()}
    assert entries[str(player_user.id)]["status"] is None


# ── The Discord path writes the same row ───────────────────────────────────────


async def test_discord_reaction_writes_the_same_rsvp_the_web_roster_reads(
    bot_client: AsyncClient,
    campaign_with_player: Campaign,
    discord_link: PlatformLink,
    gm_user: User,
    player_user: User,
    db: AsyncSession,
):
    s = await _session_on(db, campaign_with_player, gm_user)

    resp = await bot_client.put(
        f"/api/bot/sessions/{s.id}/attendance/{discord_link.platform_user_id}",
        json={"attended": True},
    )

    assert resp.status_code == 200
    row = await _row(db, s.id, player_user.id)
    assert row is not None
    assert row.rsvp_status == RsvpStatus.yes
    # ...and nothing about who turned up at a session still to come (#1634).
    assert row.attended is False
    assert row.attended_set_at is None


async def test_removing_a_reaction_takes_back_only_its_own_answer(
    bot_client: AsyncClient,
    campaign_with_player: Campaign,
    discord_link: PlatformLink,
    gm_user: User,
    player_user: User,
    db: AsyncSession,
):
    """#1615: changing ❌ to ✅ reaches us as "✅ added", then "❌ removed"."""
    s = await _session_on(db, campaign_with_player, gm_user)
    url = f"/api/bot/sessions/{s.id}/attendance/{discord_link.platform_user_id}"
    await bot_client.put(url, json={"attended": False})
    await bot_client.put(url, json={"attended": True})

    resp = await bot_client.delete(url, params={"answer": "no"})
    assert resp.status_code == 200
    assert resp.json() == {"withdrawn": False}
    row = await _row(db, s.id, player_user.id)
    assert row.rsvp_status == RsvpStatus.yes

    resp = await bot_client.delete(url, params={"answer": "yes"})
    assert resp.json() == {"withdrawn": True}
    await db.refresh(row)
    assert row.rsvp_status is None
    assert row.rsvp_at is None


async def test_taking_back_an_rsvp_needs_a_linked_account(
    bot_client: AsyncClient,
    campaign_with_player: Campaign,
    gm_user: User,
    db: AsyncSession,
):
    s = await _session_on(db, campaign_with_player, gm_user)
    resp = await bot_client.delete(
        f"/api/bot/sessions/{s.id}/attendance/123", params={"answer": "yes"}
    )
    assert resp.status_code == 404


async def test_discord_negative_reaction_records_an_rsvp_of_no(
    bot_client: AsyncClient,
    campaign_with_player: Campaign,
    discord_link: PlatformLink,
    gm_user: User,
    player_user: User,
    db: AsyncSession,
):
    s = await _session_on(db, campaign_with_player, gm_user)

    await bot_client.put(
        f"/api/bot/sessions/{s.id}/attendance/{discord_link.platform_user_id}",
        json={"attended": False},
    )

    row = await _row(db, s.id, player_user.id)
    assert row.rsvp_status == RsvpStatus.no
    assert row.attended is False


async def test_a_web_rsvp_and_a_reaction_share_one_row(
    bot_client: AsyncClient,
    campaign_with_player: Campaign,
    discord_link: PlatformLink,
    gm_user: User,
    player_user: User,
    db: AsyncSession,
):
    """Seeded through the service the web endpoint uses, then reacted to — one
    row, last writer wins, no divergent second record."""
    from app.services import attendance_service

    s = await _session_on(db, campaign_with_player, gm_user)
    await attendance_service.upsert_rsvp(db, s.id, player_user.id, RsvpStatus.no)

    await bot_client.put(
        f"/api/bot/sessions/{s.id}/attendance/{discord_link.platform_user_id}",
        json={"attended": True},
    )

    rows = (
        (
            await db.execute(
                select(SessionAttendance).where(SessionAttendance.session_id == s.id)
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == 1
    assert rows[0].rsvp_status == RsvpStatus.yes


# ── GM tools are unchanged ─────────────────────────────────────────────────────


async def test_gm_attendance_endpoint_leaves_the_rsvp_alone(
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
    db: AsyncSession,
):
    from app.services import attendance_service

    s = await _session_on(
        db, campaign_with_player, gm_user, status=SessionStatus.completed
    )
    await attendance_service.upsert_rsvp(db, s.id, player_user.id, RsvpStatus.maybe)

    resp = await gm_client.put(
        f"/api/sessions/{s.id}/attendance/{player_user.id}",
        json={"attended": True},
    )

    assert resp.status_code == 200
    row = await _row(db, s.id, player_user.id)
    assert row.attended is True
    assert row.rsvp_status == RsvpStatus.maybe


async def test_a_second_member_rsvp_does_not_touch_the_first(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
    db: AsyncSession,
):
    other = User(
        oidc_sub=f"other-{uuid.uuid4()}",
        oidc_issuer="http://test-issuer",
        display_name="Other Player",
        email="other@test.example",
    )
    db.add(other)
    await db.flush()
    db.add(
        CampaignMember(
            campaign_id=campaign_with_player.id,
            user_id=other.id,
            role=MemberRole.player,
        )
    )
    s = await _session_on(db, campaign_with_player, gm_user)
    from app.services import attendance_service

    await attendance_service.upsert_rsvp(db, s.id, other.id, RsvpStatus.yes)

    await player_client.put(f"/api/sessions/{s.id}/rsvp", json={"status": "no"})

    assert (await _row(db, s.id, other.id)).rsvp_status == RsvpStatus.yes
    assert (await _row(db, s.id, player_user.id)).rsvp_status == RsvpStatus.no
