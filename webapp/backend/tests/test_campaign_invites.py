"""Campaign invites with expiry, usage limits and join approval (#643).

Until #643 a campaign had one ``invite_code`` that anyone could use any number
of times, for ever. These tests cover what replaced it:

* ``redeem_invite`` — the one function every way in calls — and each of its
  guards, including the row lock that stops two people taking an invite's last
  use (tested with two real connections, because one session cannot race
  itself);
* the GM's side: issuing, listing and revoking invites, the approval toggle,
  approving and declining requests, all behind the single "GM or owner"
  helper;
* that a pending requester is **not a member** anywhere it matters;
* the migration: the head pin, raw DDL, and the seven-day backfill.
"""

import asyncio
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.campaign_invite import (
    REDEMPTION_OUTCOMES,
    CampaignInvite,
    CampaignJoinRequest,
    InviteRedemption,
)
from app.models.lore_entry import LoreEntry, LoreType
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.user import User
from app.services import campaign_service, invite_service
from app.services.invite_service import DEAD_INVITE_MESSAGE, InviteRefused


async def _invite(db, campaign, code="an-invite", **fields) -> CampaignInvite:
    invite = CampaignInvite(campaign_id=campaign.id, code=code, **fields)
    db.add(invite)
    await db.flush()
    return invite


async def _request(db, campaign, user, invite=None) -> CampaignJoinRequest:
    join_request = CampaignJoinRequest(
        campaign_id=campaign.id,
        user_id=user.id,
        invite_id=invite.id if invite else None,
    )
    db.add(join_request)
    await db.flush()
    return join_request


async def _redemptions(db, user) -> list[InviteRedemption]:
    result = await db.execute(
        select(InviteRedemption).where(InviteRedemption.user_id == user.id)
    )
    return list(result.scalars().all())


# ── redeem_invite ─────────────────────────────────────────────────────────────


async def test_redeeming_joins_as_a_player_counts_the_use_and_records_it(
    db, campaign, player_user
):
    invite = await _invite(db, campaign, max_uses=5)

    redemption = await invite_service.redeem_invite(db, "an-invite", player_user)

    assert redemption.outcome == "joined"
    assert redemption.campaign.id == campaign.id
    member = await db.get(CampaignMember, (campaign.id, player_user.id))
    assert member is not None and member.role == MemberRole.player
    assert invite.use_count == 1
    [row] = await _redemptions(db, player_user)
    assert (row.invite_id, row.campaign_id, row.outcome) == (
        invite.id,
        campaign.id,
        "joined",
    )


async def test_on_an_approval_campaign_redeeming_requests_and_does_not_join(
    db, campaign, player_user
):
    campaign.join_requires_approval = True
    invite = await _invite(db, campaign)

    redemption = await invite_service.redeem_invite(db, "an-invite", player_user)

    assert redemption.outcome == "requested"
    assert await db.get(CampaignMember, (campaign.id, player_user.id)) is None
    join_request = await db.scalar(
        select(CampaignJoinRequest).where(CampaignJoinRequest.user_id == player_user.id)
    )
    assert join_request is not None and join_request.invite_id == invite.id
    assert invite.use_count == 1
    [row] = await _redemptions(db, player_user)
    assert row.outcome == "requested"


async def test_an_existing_member_consumes_no_use(
    db, campaign_with_player, player_user
):
    invite = await _invite(db, campaign_with_player, max_uses=1)

    redemption = await invite_service.redeem_invite(db, "an-invite", player_user)

    assert redemption.outcome == "already_member"
    assert invite.use_count == 0
    assert await _redemptions(db, player_user) == []


async def test_an_existing_request_consumes_no_second_use(db, campaign, player_user):
    campaign.join_requires_approval = True
    invite = await _invite(db, campaign, max_uses=2)
    await invite_service.redeem_invite(db, "an-invite", player_user)

    again = await invite_service.redeem_invite(db, "an-invite", player_user)

    assert again.outcome == "requested"
    assert invite.use_count == 1
    assert len(await _redemptions(db, player_user)) == 1


async def test_an_invite_never_makes_anyone_a_gm(db, campaign, gm_user, player_user):
    """Only players (#643, and #644's comment): redemption is not a way to GM."""
    await _invite(db, campaign)

    await invite_service.redeem_invite(db, "an-invite", player_user)

    member = await db.get(CampaignMember, (campaign.id, player_user.id))
    assert member.role == MemberRole.player


@pytest.mark.parametrize(
    "dead", ["unknown", "revoked", "expired", "used_up", "archived", "trashed"]
)
async def test_every_dead_invite_is_refused_the_same_way(
    db, campaign, player_user, dead
):
    now = datetime.now(timezone.utc)
    fields = {
        "revoked": {"revoked_at": now},
        "expired": {"expires_at": now - timedelta(seconds=1)},
        "used_up": {"max_uses": 3, "use_count": 3},
    }.get(dead, {})
    invite = await _invite(db, campaign, **fields)
    if dead == "archived":
        campaign.is_archived = True
    if dead == "trashed":
        campaign.deleted_at = now
    await db.flush()
    code = "never-issued" if dead == "unknown" else "an-invite"
    uses_before = invite.use_count

    with pytest.raises(InviteRefused) as refused:
        await invite_service.redeem_invite(db, code, player_user)

    assert str(refused.value) == DEAD_INVITE_MESSAGE
    assert invite.use_count == uses_before
    assert await db.get(CampaignMember, (campaign.id, player_user.id)) is None
    assert await _redemptions(db, player_user) == []


async def test_the_last_use_is_usable_and_then_the_invite_is_spent(
    db, campaign, player_user, admin_user
):
    """``use_count >= max_uses`` refuses; ``use_count == max_uses - 1`` does not."""
    invite = await _invite(db, campaign, max_uses=2, use_count=1)

    await invite_service.redeem_invite(db, "an-invite", player_user)
    with pytest.raises(InviteRefused):
        await invite_service.redeem_invite(db, "an-invite", admin_user)

    assert invite.use_count == 2


async def test_an_invite_with_time_left_still_works(db, campaign, player_user):
    await _invite(
        db, campaign, expires_at=datetime.now(timezone.utc) + timedelta(minutes=5)
    )

    redemption = await invite_service.redeem_invite(db, "an-invite", player_user)

    assert redemption.outcome == "joined"


async def test_two_concurrent_redemptions_of_a_single_use_invite_admit_exactly_one(
    engine,
):
    """The row lock (#643). Two separate connections, really committing.

    The first redemption holds its lock uncommitted while the second starts, so
    the second must wait and then see the spent invite. Without ``FOR UPDATE``
    the second reads ``use_count = 0`` under READ COMMITTED and both get in.
    The per-test ``db`` fixture never commits, so this test builds and removes
    its own rows.
    """
    suffix = uuid.uuid4().hex[:10]
    code = f"race-{suffix}"
    async with AsyncSession(engine, expire_on_commit=False) as setup:
        gm, first_user, second_user = (
            User(oidc_sub=f"race-{who}-{suffix}", oidc_issuer="race", display_name=who)
            for who in ("gm", "first", "second")
        )
        setup.add_all([gm, first_user, second_user])
        await setup.flush()
        campaign = Campaign(name=f"Race {suffix}", owner_id=gm.id)
        setup.add(campaign)
        await setup.flush()
        setup.add(
            CampaignMember(campaign_id=campaign.id, user_id=gm.id, role=MemberRole.gm)
        )
        setup.add(CampaignInvite(campaign_id=campaign.id, code=code, max_uses=1))
        await setup.commit()
        campaign_id = campaign.id
        user_ids = [gm.id, first_user.id, second_user.id]

    try:
        first = AsyncSession(engine, expire_on_commit=False)
        second = AsyncSession(engine, expire_on_commit=False)
        try:
            a = await first.get(User, user_ids[1])
            b = await second.get(User, user_ids[2])

            won = await invite_service.redeem_invite(first, code, a)

            async def contender() -> str:
                try:
                    result = await invite_service.redeem_invite(second, code, b)
                    await second.commit()
                    return result.outcome
                except InviteRefused:
                    await second.rollback()
                    return "refused"

            task = asyncio.create_task(contender())
            # Long enough for the contender to reach the lock; the lock, not
            # this sleep, is what the assertion depends on.
            await asyncio.sleep(0.5)
            await first.commit()
            lost = await asyncio.wait_for(task, timeout=15)
        finally:
            await first.close()
            await second.close()

        async with AsyncSession(engine) as check:
            use_count = await check.scalar(
                select(CampaignInvite.use_count).where(CampaignInvite.code == code)
            )
            players = await check.scalar(
                select(func.count())
                .select_from(CampaignMember)
                .where(
                    CampaignMember.campaign_id == campaign_id,
                    CampaignMember.role == MemberRole.player,
                )
            )
        assert sorted([won.outcome, lost]) == ["joined", "refused"]
        assert use_count == 1
        assert players == 1
    finally:
        async with AsyncSession(engine) as cleanup:
            await cleanup.execute(delete(Campaign).where(Campaign.id == campaign_id))
            await cleanup.execute(delete(User).where(User.id.in_(user_ids)))
            await cleanup.commit()


# ── The dashboard Join box endpoint ───────────────────────────────────────────


async def test_the_join_endpoint_reports_a_request_without_campaign_details(
    player_client: AsyncClient, db, campaign
):
    """A requester is not a member: no webhook URL, share token or Discord IDs."""
    campaign.join_requires_approval = True
    campaign.discord_webhook_url = "https://discord.com/api/webhooks/1/secret"
    await _invite(db, campaign)

    resp = await player_client.post(
        "/api/campaigns/join", json={"invite_code": "an-invite"}
    )

    assert resp.status_code == 200
    assert resp.json() == {
        "outcome": "requested",
        "campaign_id": str(campaign.id),
        "campaign_name": campaign.name,
    }


async def test_the_join_endpoint_accepts_surrounding_whitespace(
    player_client: AsyncClient, db, campaign
):
    await _invite(db, campaign)

    resp = await player_client.post(
        "/api/campaigns/join", json={"invite_code": "  an-invite \n"}
    )

    assert resp.json()["outcome"] == "joined"


# ── A pending requester is not a member ───────────────────────────────────────


async def test_a_pending_requester_is_refused_every_campaign_read(
    player_client: AsyncClient, db, campaign, gm_user, player_user
):
    session = Session(
        campaign_id=campaign.id,
        title="Secret Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        transcript="The villain is the innkeeper.",
        summary="The villain is the innkeeper.",
    )
    db.add(session)
    db.add(
        LoreEntry(
            campaign_id=campaign.id,
            entry_type=LoreType.npc,
            title="The Innkeeper",
            body="Secretly the villain.",
            created_by=gm_user.id,
        )
    )
    await _request(db, campaign, player_user)

    reads = [
        f"/api/campaigns/{campaign.id}",
        f"/api/campaigns/{campaign.id}/members",
        f"/api/campaigns/{campaign.id}/sessions",
        f"/api/sessions/{session.id}",
        f"/api/campaigns/{campaign.id}/search?q=villain&include_transcripts=true",
        f"/api/campaigns/{campaign.id}/lore",
    ]
    for path in reads:
        resp = await player_client.get(path)
        assert resp.status_code == 403, (path, resp.status_code)
        assert "innkeeper" not in resp.text.lower(), path

    listed = await player_client.get("/api/campaigns")
    assert all(c["id"] != str(campaign.id) for c in listed.json())


# ── "GM or owner" ─────────────────────────────────────────────────────────────


async def test_the_gm_may_manage_membership(db, campaign, gm_user):
    assert await invite_service.can_manage_membership(db, campaign, gm_user) is True


async def test_a_player_may_not_manage_membership(
    db, campaign_with_player, player_user
):
    assert (
        await invite_service.can_manage_membership(
            db, campaign_with_player, player_user
        )
        is False
    )


async def test_a_stranger_may_not_manage_membership(db, campaign, admin_user):
    """Not even a site admin: who joins a table is the table's decision."""
    assert await invite_service.can_manage_membership(db, campaign, admin_user) is False


@pytest.mark.parametrize(
    ("method", "suffix", "body"),
    [
        ("get", "invites", None),
        ("post", "invites", {}),
        ("delete", "invites/{invite_id}", None),
        ("put", "join-approval", {"join_requires_approval": True}),
        ("get", "join-requests", None),
        ("post", "join-requests/{request_id}/approve", None),
        ("post", "join-requests/{request_id}/decline", None),
    ],
)
async def test_every_membership_route_refuses_a_player(
    player_client: AsyncClient,
    db,
    campaign_with_player,
    admin_user,
    method,
    suffix,
    body,
):
    invite = await _invite(db, campaign_with_player)
    join_request = await _request(db, campaign_with_player, admin_user)
    path = f"/api/campaigns/{campaign_with_player.id}/" + suffix.format(
        invite_id=invite.id, request_id=join_request.id
    )

    kwargs = {"json": body} if body is not None else {}
    resp = await getattr(player_client, method)(path, **kwargs)

    assert resp.status_code == 403
    assert invite.revoked_at is None
    assert campaign_with_player.join_requires_approval is False
    assert await db.get(CampaignJoinRequest, join_request.id) is not None
    assert (
        await db.get(CampaignMember, (campaign_with_player.id, admin_user.id)) is None
    )


async def test_every_membership_route_goes_through_the_one_helper(
    gm_client: AsyncClient, db, campaign, monkeypatch
):
    """Deny in `can_manage_membership` and a GM is refused everywhere.

    This is what lets #644 add the owner by changing one function: no route
    here may make its own GM check on the side.
    """

    async def nobody(_db, _campaign, _user):
        return False

    monkeypatch.setattr(invite_service, "can_manage_membership", nobody)
    base = f"/api/campaigns/{campaign.id}"
    for method, path, kwargs in [
        ("get", f"{base}/invites", {}),
        ("post", f"{base}/invites", {"json": {}}),
        ("put", f"{base}/join-approval", {"json": {"join_requires_approval": True}}),
        ("get", f"{base}/join-requests", {}),
    ]:
        resp = await getattr(gm_client, method)(path, **kwargs)
        assert resp.status_code == 403, path


# ── The GM's invite list ──────────────────────────────────────────────────────


async def test_a_new_invite_defaults_to_seven_days_and_unlimited_uses(
    gm_client: AsyncClient, db, campaign, gm_user
):
    before = datetime.now(timezone.utc)

    resp = await gm_client.post(f"/api/campaigns/{campaign.id}/invites", json={})

    assert resp.status_code == 201
    body = resp.json()
    assert body["max_uses"] is None
    assert body["use_count"] == 0
    assert body["is_live"] is True
    expires = datetime.fromisoformat(body["expires_at"])
    assert (
        timedelta(days=7) - timedelta(minutes=1)
        < expires - before
        < timedelta(days=7, minutes=1)
    )
    stored = await db.get(CampaignInvite, uuid.UUID(body["id"]))
    assert stored.created_by == gm_user.id
    # The shape the /join/<code> login allowlist accepts.
    from app.routers.auth import _SAFE_NEXT_INVITE

    assert _SAFE_NEXT_INVITE.match(f"/join/{body['code']}")


async def test_a_new_invite_takes_the_offered_expiry_uses_and_label(
    gm_client: AsyncClient, campaign
):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/invites",
        json={"expires_in_days": 1, "max_uses": 5, "label": "  for Sam  "},
    )

    body = resp.json()
    assert body["max_uses"] == 5
    assert body["label"] == "for Sam"
    expires = datetime.fromisoformat(body["expires_at"])
    assert expires - datetime.now(timezone.utc) < timedelta(days=1, minutes=1)


async def test_a_never_expiring_invite_can_be_created_joined_and_stays_listed_live(
    gm_client: AsyncClient, db, campaign, player_user
):
    """D92 — an invite can be set never to expire.

    ``expires_in_days: null`` leaves ``expires_at`` null, which
    ``invite_is_live`` (and every other expiry check) already treats as live
    forever.
    """
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/invites",
        json={"expires_in_days": None},
    )

    assert resp.status_code == 201
    body = resp.json()
    assert body["expires_at"] is None
    assert body["is_live"] is True

    redemption = await invite_service.redeem_invite(db, body["code"], player_user)
    assert redemption.outcome == "joined"

    listed = await gm_client.get(f"/api/campaigns/{campaign.id}/invites")
    [row] = [r for r in listed.json() if r["code"] == body["code"]]
    assert row["expires_at"] is None
    assert row["is_live"] is True


@pytest.mark.parametrize(
    "body",
    [
        {"expires_in_days": 0},
        {"expires_in_days": 31},
        {"max_uses": 0},
        {"max_uses": 101},
    ],
)
async def test_an_invite_out_of_bounds_is_refused(
    gm_client: AsyncClient, campaign, body
):
    resp = await gm_client.post(f"/api/campaigns/{campaign.id}/invites", json=body)
    assert resp.status_code == 422


async def test_each_invite_gets_its_own_code(gm_client: AsyncClient, campaign):
    first = await gm_client.post(f"/api/campaigns/{campaign.id}/invites", json={})
    second = await gm_client.post(f"/api/campaigns/{campaign.id}/invites", json={})
    assert first.json()["code"] != second.json()["code"]


async def test_the_list_marks_dead_invites_and_hides_revoked_ones(
    gm_client: AsyncClient, db, campaign
):
    now = datetime.now(timezone.utc)
    await _invite(db, campaign, "live", created_at=now - timedelta(minutes=4))
    await _invite(
        db,
        campaign,
        "expired",
        expires_at=now - timedelta(minutes=1),
        created_at=now - timedelta(minutes=3),
    )
    await _invite(
        db,
        campaign,
        "spent",
        max_uses=1,
        use_count=1,
        created_at=now - timedelta(minutes=2),
    )
    await _invite(
        db, campaign, "revoked", revoked_at=now, created_at=now - timedelta(minutes=1)
    )

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/invites")

    listed = {row["code"]: row["is_live"] for row in resp.json()}
    assert listed == {"live": True, "expired": False, "spent": False}
    assert [row["code"] for row in resp.json()] == ["spent", "expired", "live"]


async def test_revoking_kills_the_link_at_once(
    gm_client: AsyncClient, db, campaign, player_user
):
    invite = await _invite(db, campaign)

    resp = await gm_client.delete(f"/api/campaigns/{campaign.id}/invites/{invite.id}")

    assert resp.status_code == 204
    assert invite.revoked_at is not None
    with pytest.raises(InviteRefused):
        await invite_service.redeem_invite(db, "an-invite", player_user)


async def test_another_campaigns_invite_cannot_be_revoked_from_here(
    gm_client: AsyncClient, db, campaign
):
    elsewhere = Campaign(name="Someone Else's", owner_id=campaign.owner_id)
    db.add(elsewhere)
    await db.flush()
    invite = await _invite(db, elsewhere, "not-yours")

    resp = await gm_client.delete(f"/api/campaigns/{campaign.id}/invites/{invite.id}")

    assert resp.status_code == 404
    assert invite.revoked_at is None


# ── Approval ──────────────────────────────────────────────────────────────────


async def test_the_gm_turns_approval_on_and_off(gm_client: AsyncClient, db, campaign):
    on = await gm_client.put(
        f"/api/campaigns/{campaign.id}/join-approval",
        json={"join_requires_approval": True},
    )
    assert on.status_code == 200
    assert on.json()["join_requires_approval"] is True
    assert campaign.join_requires_approval is True

    off = await gm_client.put(
        f"/api/campaigns/{campaign.id}/join-approval",
        json={"join_requires_approval": False},
    )
    assert off.json()["join_requires_approval"] is False


async def test_the_campaign_response_carries_the_setting_and_no_invite_code(
    gm_client: AsyncClient, campaign
):
    body = (await gm_client.get(f"/api/campaigns/{campaign.id}")).json()
    assert body["join_requires_approval"] is False
    assert "invite_code" not in body


async def test_the_gm_sees_who_is_waiting_and_through_which_link(
    gm_client: AsyncClient, db, campaign, player_user
):
    invite = await _invite(db, campaign, label="for Sam")
    join_request = await _request(db, campaign, player_user, invite)

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/join-requests")

    assert resp.status_code == 200
    [row] = resp.json()
    assert row["id"] == str(join_request.id)
    assert row["user_id"] == str(player_user.id)
    assert row["display_name"] == player_user.effective_display_name
    assert row["invite_label"] == "for Sam"


async def test_approving_makes_a_player_and_clears_the_request(
    gm_client: AsyncClient, db, campaign, player_user
):
    join_request = await _request(db, campaign, player_user)

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/join-requests/{join_request.id}/approve"
    )

    assert resp.status_code == 204
    member = await db.get(CampaignMember, (campaign.id, player_user.id))
    assert member is not None and member.role == MemberRole.player
    assert await db.get(CampaignJoinRequest, join_request.id) is None


async def test_declining_clears_the_request_and_admits_nobody(
    gm_client: AsyncClient, db, campaign, player_user
):
    join_request = await _request(db, campaign, player_user)

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/join-requests/{join_request.id}/decline"
    )

    assert resp.status_code == 204
    assert await db.get(CampaignMember, (campaign.id, player_user.id)) is None
    assert await db.get(CampaignJoinRequest, join_request.id) is None


async def test_another_campaigns_request_cannot_be_approved_from_here(
    gm_client: AsyncClient, db, campaign, player_user
):
    elsewhere = Campaign(name="Someone Else's", owner_id=campaign.owner_id)
    db.add(elsewhere)
    await db.flush()
    join_request = await _request(db, elsewhere, player_user)

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/join-requests/{join_request.id}/approve"
    )

    assert resp.status_code == 404
    assert await db.get(CampaignMember, (elsewhere.id, player_user.id)) is None


async def test_adding_a_requester_by_hand_clears_their_request(
    db, campaign, player_user
):
    join_request = await _request(db, campaign, player_user)

    await campaign_service.add_member(db, campaign.id, player_user.id)

    assert await db.get(CampaignJoinRequest, join_request.id) is None


# ── Migration d3e4f5a6b7c8 ────────────────────────────────────────────────────

_MIGRATION = (
    Path(__file__).resolve().parent.parent
    / "alembic"
    / "versions"
    / "d3e4f5a6b7c8_campaign_invites.py"
)


def _alembic_scripts():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    backend_root = Path(__file__).resolve().parent.parent
    config = Config(str(backend_root / "alembic.ini"))
    config.set_main_option("script_location", str(backend_root / "alembic"))
    return ScriptDirectory.from_config(config)


def test_the_campaign_invites_migration_is_on_the_one_chain():
    """It was the head; #644 chained ``e4f5a6b7c8da`` onto it.

    What stays true as migrations land: exactly one head, and this migration is
    still on the way to it. The current tip is pinned by
    ``tests/test_campaign_ownership.py``.
    """
    scripts = _alembic_scripts()
    heads = list(scripts.get_heads())
    assert len(heads) == 1, heads
    chain = {rev.revision for rev in scripts.iterate_revisions(heads[0], "base")}
    assert "d3e4f5a6b7c8" in chain
    assert scripts.get_revision("d3e4f5a6b7c8").down_revision == "c2d3e4f5a6b7"


def test_the_campaign_invites_migration_is_raw_ddl_and_backfills_seven_days():
    """Raw SQL per CLAUDE.md; the backfill is the behaviour change #642 decided.

    Every existing code becomes an invite that stops working seven days after
    the upgrade, with no use limit — and only then is the column dropped.
    """
    source = _MIGRATION.read_text(encoding="utf-8")

    assert "CREATE TABLE campaign_invites" in source
    assert "CREATE TABLE invite_redemptions" in source
    assert "CREATE TABLE campaign_join_requests" in source
    assert "ADD COLUMN join_requires_approval BOOLEAN NOT NULL DEFAULT false" in source
    assert "now() + interval '7 days', NULL, 0" in source
    assert "'Original invite link'" in source
    assert "WHERE invite_code IS NOT NULL" in source
    assert source.index("INSERT INTO campaign_invites") < source.index(
        "DROP COLUMN invite_code"
    )
    assert "op.create_table(" not in source
    assert "op.add_column(" not in source
    assert "sa.Enum(" not in source
    assert "outcome      TEXT NOT NULL" in source


def test_the_outcome_check_matches_the_model():
    from importlib import util

    spec = util.spec_from_file_location("d3e4f5a6b7c8", _MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)

    assert module.OUTCOMES_SQL == ", ".join(f"'{o}'" for o in REDEMPTION_OUTCOMES)


@pytest.mark.parametrize("ai", [True, False])
async def test_someone_added_without_an_invitation_is_told(
    gm_client, db, campaign, gm_user, player_user, ai
):
    """They never saw the page that says sessions can be recorded (#1151)."""
    from sqlalchemy import select

    from app.models.notification import Notification
    from app.services import campaign_service, notification_service

    campaign.ai_enabled = ai
    await db.flush()
    await campaign_service.add_member(
        db, campaign.id, player_user.id, actor_id=gm_user.id
    )
    (told,) = (
        await db.scalars(
            select(Notification).where(Notification.user_id == player_user.id)
        )
    ).all()
    assert told.kind == "added_to_campaign"
    said = await notification_service.render(db, told, player_user)
    recorded = ". Sessions can be recorded" if ai else ""
    who = gm_user.effective_display_name
    assert said.what == f"{who} added you to {campaign.name}{recorded}"
