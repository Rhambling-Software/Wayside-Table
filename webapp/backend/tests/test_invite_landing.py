"""The shareable invite link: `GET /api/invites/{code}` and the join behind it (#387).

Three things have to hold for a `/join/<code>` URL to be safe to paste into a
group chat:

  * it resolves without a session, or a player who has never signed in cannot
    be told what they are being invited to;
  * it says nothing a stranger with a wrong code could mine — a wrong code is
    404, and so is a deleted campaign's old code;
  * the join it leads to is the existing authenticated one, with the existing
    archived guard and the existing already-a-member answer.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.user import User
from app.routers.auth import _safe_next


async def _with_code(db: AsyncSession, campaign: Campaign, code: str) -> Campaign:
    campaign.invite_code = code
    await db.flush()
    return campaign


# ── Resolving a code ──────────────────────────────────────────────────────────


async def test_a_known_code_resolves_without_a_session(
    anon_client, db, campaign, gm_user
):
    await _with_code(db, campaign, "known-code")

    resp = await anon_client.get("/api/invites/known-code")

    assert resp.status_code == 200
    body = resp.json()
    assert body["campaign_id"] == str(campaign.id)
    assert body["campaign_name"] == campaign.name
    assert body["gm_display_name"] == gm_user.effective_display_name
    assert body["member_count"] == 1
    assert body["archived"] is False


async def test_the_preview_says_nothing_beyond_the_landing_page(
    anon_client, db, campaign
):
    """The code is the secret, so the payload is the whole exposure."""
    campaign.guild_id = "123456789012345678"
    campaign.description = "Spoilers for act three"
    await _with_code(db, campaign, "narrow-code")

    body = (await anon_client.get("/api/invites/narrow-code")).json()

    assert set(body) == {
        "campaign_id",
        "campaign_name",
        "gm_display_name",
        "member_count",
        "archived",
    }


async def test_member_count_follows_the_membership(
    anon_client, db, campaign_with_player
):
    await _with_code(db, campaign_with_player, "two-members")

    body = (await anon_client.get("/api/invites/two-members")).json()

    assert body["member_count"] == 2


async def test_an_unknown_code_is_404(anon_client):
    resp = await anon_client.get("/api/invites/no-such-code")
    assert resp.status_code == 404
    assert resp.json() == {"detail": "Invite not found"}


async def test_a_deleted_campaigns_code_is_indistinguishable_from_an_unknown_one(
    anon_client, db, campaign
):
    """#405: an old link must not confirm that a campaign ever existed."""
    from datetime import datetime, timezone

    await _with_code(db, campaign, "binned-code")
    campaign.deleted_at = datetime.now(timezone.utc)
    await db.flush()

    resp = await anon_client.get("/api/invites/binned-code")

    assert resp.status_code == 404
    assert resp.json() == {"detail": "Invite not found"}


async def test_an_archived_campaign_resolves_and_says_so(anon_client, db, campaign):
    """Not 404 — the link is real, and the player deserves the real reason."""
    await _with_code(db, campaign, "archived-code")
    campaign.is_archived = True
    await db.flush()

    body = (await anon_client.get("/api/invites/archived-code")).json()

    assert body["archived"] is True
    assert body["campaign_name"] == campaign.name


async def test_the_founding_gm_is_named_not_a_later_co_gm(
    anon_client, db, campaign, gm_user
):
    later = User(
        oidc_sub=f"co-gm-{uuid.uuid4()}",
        oidc_issuer="http://test-issuer",
        display_name="Later Co-GM",
    )
    db.add(later)
    await db.flush()
    # Both memberships would otherwise share the transaction's now(), and a
    # tie on joined_at is decided by user_id, which is random — the whole
    # point of the test is that a *later* GM loses, so say when they joined.
    db.add(
        CampaignMember(
            campaign_id=campaign.id,
            user_id=later.id,
            role=MemberRole.gm,
            joined_at=datetime.now(timezone.utc) + timedelta(days=1),
        )
    )
    await _with_code(db, campaign, "two-gms")

    body = (await anon_client.get("/api/invites/two-gms")).json()

    assert body["gm_display_name"] == gm_user.effective_display_name


async def test_a_display_name_override_is_what_the_invite_shows(
    anon_client, db, campaign, gm_user
):
    gm_user.display_name_override = "The Dungeon Master"
    await _with_code(db, campaign, "override-code")

    body = (await anon_client.get("/api/invites/override-code")).json()

    assert body["gm_display_name"] == "The Dungeon Master"


# ── Joining from the landing page ─────────────────────────────────────────────


async def test_a_signed_in_visitor_joins_through_the_existing_path(
    player_client, db, campaign, player_user
):
    await _with_code(db, campaign, "joinable-code")

    resp = await player_client.post(
        "/api/campaigns/join", json={"invite_code": "joinable-code"}
    )

    assert resp.status_code == 200
    assert resp.json()["id"] == str(campaign.id)
    member = await db.get(CampaignMember, (campaign.id, player_user.id))
    assert member is not None
    assert member.role == MemberRole.player


async def test_joining_twice_is_refused_rather_than_duplicated(
    player_client, db, campaign
):
    """The landing page turns this into "you're already in this campaign"."""
    await _with_code(db, campaign, "twice-code")
    first = await player_client.post(
        "/api/campaigns/join", json={"invite_code": "twice-code"}
    )
    assert first.status_code == 200

    second = await player_client.post(
        "/api/campaigns/join", json={"invite_code": "twice-code"}
    )

    assert second.status_code == 400
    assert "already a member" in second.json()["detail"]


async def test_an_archived_campaign_refuses_the_join(player_client, db, campaign):
    await _with_code(db, campaign, "archived-join")
    campaign.is_archived = True
    await db.flush()

    resp = await player_client.post(
        "/api/campaigns/join", json={"invite_code": "archived-join"}
    )

    assert resp.status_code == 400
    assert "archived" in resp.json()["detail"]


async def test_joining_requires_a_session(anon_client, db, campaign):
    await _with_code(db, campaign, "anon-join")

    resp = await anon_client.post(
        "/api/campaigns/join", json={"invite_code": "anon-join"}
    )

    assert resp.status_code == 401


# ── The post-login return path ────────────────────────────────────────────────


def test_the_login_return_path_accepts_an_invite_link():
    assert _safe_next("/join/AbC-123_xyz") == "/join/AbC-123_xyz"


def test_the_login_return_path_still_accepts_the_discord_link_round_trip():
    assert _safe_next("/auth/link?token=abc") == "/auth/link?token=abc"


@pytest.mark.parametrize(
    "hostile",
    [
        "//evil.example/join/x",
        "https://evil.example/join/x",
        "/join/x?redirect=https://evil.example",
        "/join/../../admin",
        "/dashboard",
        "",
        None,
    ],
)
def test_the_login_return_path_refuses_everything_else(hostile):
    assert _safe_next(hostile) == ""
