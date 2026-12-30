"""The shareable invite link: `GET /api/invites/{code}` and the join behind it (#387, #643).

Three things have to hold for a `/join/<code>` URL to be safe to paste into a
group chat:

  * it resolves without a session, or a player who has never signed in cannot
    be told what they are being invited to;
  * it says nothing a stranger holding a dead link could mine — unknown,
    revoked, expired and used-up invites, and invites into a trashed or
    archived campaign, are all the same 404 with the same sentence (#643);
  * the join it leads to is `invite_service.redeem_invite`, the one path every
    way in shares.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.campaign_invite import CampaignInvite
from app.models.user import User
from app.routers.auth import _safe_next
from app.services import settings_service
from app.services.invite_service import DEAD_INVITE_MESSAGE


async def _with_code(
    db: AsyncSession, campaign: Campaign, code: str, **fields
) -> CampaignInvite:
    invite = CampaignInvite(campaign_id=campaign.id, code=code, **fields)
    db.add(invite)
    await db.flush()
    return invite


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


async def test_the_preview_says_nothing_beyond_the_landing_page(
    anon_client, db, campaign
):
    """The code is the secret, so the payload is the whole exposure."""
    campaign.guild_id = "123456789012345678"
    campaign.description = "Spoilers for act three"
    await _with_code(db, campaign, "narrow-code", label="for Sam", max_uses=5)

    body = (await anon_client.get("/api/invites/narrow-code")).json()

    assert set(body) == {
        "campaign_id",
        "campaign_name",
        "gm_display_name",
        "member_count",
        "game_system",
        "records_sessions",
    }


async def test_member_count_follows_the_membership(
    anon_client, db, campaign_with_player
):
    await _with_code(db, campaign_with_player, "two-members")

    body = (await anon_client.get("/api/invites/two-members")).json()

    assert body["member_count"] == 2


async def test_game_system_passes_through(anon_client, db, campaign):
    campaign.game_system = "Pathfinder 2e"
    await _with_code(db, campaign, "system-code")

    body = (await anon_client.get("/api/invites/system-code")).json()

    assert body["game_system"] == "Pathfinder 2e"


async def test_game_system_is_null_when_unset(anon_client, db, campaign):
    campaign.game_system = None
    await _with_code(db, campaign, "no-system-code")

    body = (await anon_client.get("/api/invites/no-system-code")).json()

    assert body["game_system"] is None


async def test_records_sessions_false_with_neither_guild_nor_bot(
    anon_client, db, campaign
):
    await _with_code(db, campaign, "neither-code")

    body = (await anon_client.get("/api/invites/neither-code")).json()

    assert body["records_sessions"] is False


async def test_records_sessions_false_with_a_guild_but_no_bot_url(
    anon_client, db, campaign
):
    """A connected Discord server alone is not enough: this instance also
    needs a bot configured to talk to, or recording cannot actually happen."""
    campaign.guild_id = "123456789012345678"
    await _with_code(db, campaign, "guild-only-code")

    body = (await anon_client.get("/api/invites/guild-only-code")).json()

    assert body["records_sessions"] is False


async def test_records_sessions_false_with_a_bot_url_but_no_guild(
    anon_client, db, campaign
):
    """A configured bot means nothing for a campaign with no Discord server
    connected."""
    await settings_service.set_setting(
        db, settings_service.KEY_BOT_URL, {"url": "http://bot:8080"}
    )
    await _with_code(db, campaign, "url-only-code")

    body = (await anon_client.get("/api/invites/url-only-code")).json()

    assert body["records_sessions"] is False


async def test_records_sessions_true_with_both_a_guild_and_a_bot_url(
    anon_client, db, campaign
):
    """D139/A2: the instance-wide token is gone. A bot URL is what stands in
    for "a bot exists" now, since the token never proved the bot could reach
    Discord at all (headline 2)."""
    campaign.guild_id = "123456789012345678"
    await settings_service.set_setting(
        db, settings_service.KEY_BOT_URL, {"url": "http://bot:8080"}
    )
    await _with_code(db, campaign, "both-code")

    body = (await anon_client.get("/api/invites/both-code")).json()

    assert body["records_sessions"] is True


async def test_records_sessions_true_without_discord_when_it_can_transcribe(
    anon_client, db, campaign
):
    """A GM can record the room or upload a recording with no Discord (#1151)."""
    await settings_service.set_setting(
        db,
        settings_service.KEY_WHISPER,
        {"endpoint_url": "https://asr.example.com/v1", "provider": "openai"},
    )
    await _with_code(db, campaign, "room-code")

    body = (await anon_client.get("/api/invites/room-code")).json()

    assert body["records_sessions"] is True


async def test_an_unknown_code_is_404(anon_client):
    resp = await anon_client.get("/api/invites/no-such-code")
    assert resp.status_code == 404
    assert resp.json() == {"detail": DEAD_INVITE_MESSAGE}


@pytest.mark.parametrize(
    "dead",
    ["revoked", "expired", "used_up", "archived", "trashed"],
)
async def test_a_dead_invite_is_indistinguishable_from_an_unknown_one(
    anon_client, db, campaign, dead
):
    """#643: the preview names a campaign only for an invite you could use now.

    "This invite expired" would confirm the link once worked; "archived" would
    name a campaign to whoever holds an old link (#405 made the trashed case
    behave this way first).
    """
    now = datetime.now(timezone.utc)
    fields = {
        "revoked": {"revoked_at": now},
        "expired": {"expires_at": now - timedelta(minutes=1)},
        "used_up": {"max_uses": 2, "use_count": 2},
    }.get(dead, {})
    await _with_code(db, campaign, f"dead-{dead}", **fields)
    if dead == "archived":
        campaign.is_archived = True
    if dead == "trashed":
        campaign.deleted_at = now
    await db.flush()

    resp = await anon_client.get(f"/api/invites/dead-{dead}")
    unknown = await anon_client.get("/api/invites/never-issued")

    assert resp.status_code == 404
    assert resp.json() == unknown.json() == {"detail": DEAD_INVITE_MESSAGE}
    assert campaign.name not in resp.text


async def test_an_invite_with_uses_and_time_left_still_resolves(
    anon_client, db, campaign
):
    """The guards are thresholds, not "was ever used" or "has an expiry"."""
    await _with_code(
        db,
        campaign,
        "still-good",
        max_uses=2,
        use_count=1,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
    )

    resp = await anon_client.get("/api/invites/still-good")

    assert resp.status_code == 200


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
    assert resp.json()["outcome"] == "joined"
    assert resp.json()["campaign_id"] == str(campaign.id)
    member = await db.get(CampaignMember, (campaign.id, player_user.id))
    assert member is not None
    assert member.role == MemberRole.player


async def test_joining_twice_is_answered_rather_than_duplicated(
    player_client, db, campaign
):
    """The landing page turns this into "you're already in this campaign"."""
    invite = await _with_code(db, campaign, "twice-code")
    first = await player_client.post(
        "/api/campaigns/join", json={"invite_code": "twice-code"}
    )
    assert first.json()["outcome"] == "joined"

    second = await player_client.post(
        "/api/campaigns/join", json={"invite_code": "twice-code"}
    )

    assert second.status_code == 200
    assert second.json()["outcome"] == "already_member"
    assert invite.use_count == 1


async def test_an_archived_campaign_refuses_the_join(player_client, db, campaign):
    await _with_code(db, campaign, "archived-join")
    campaign.is_archived = True
    await db.flush()

    resp = await player_client.post(
        "/api/campaigns/join", json={"invite_code": "archived-join"}
    )

    assert resp.status_code == 400
    assert resp.json() == {"detail": DEAD_INVITE_MESSAGE}


async def test_joining_requires_a_session(anon_client, db, campaign):
    await _with_code(db, campaign, "anon-join")

    resp = await anon_client.post(
        "/api/campaigns/join", json={"invite_code": "anon-join"}
    )

    assert resp.status_code == 401


# ── The post-login return path ────────────────────────────────────────────────


def test_the_login_return_path_accepts_an_invite_link():
    """The two allowlisted shapes keep their exact existing behaviour."""
    assert _safe_next("/join/AbC-123_xyz") == "/join/AbC-123_xyz"


def test_the_login_return_path_still_accepts_the_discord_link_round_trip():
    assert _safe_next("/auth/link?token=abc") == "/auth/link?token=abc"


def test_the_login_return_path_accepts_an_ordinary_same_origin_page():
    """The whole point (#728): "you will come back to where you were" (PUB-1,
    SH-032) has to be true for any page, not only the two special-cased
    shapes above. `/dashboard` used to be refused outright."""
    assert (
        _safe_next("/campaigns/3fa85f64-5717-4562-b3fc-2c963f66afa6/wiki/entry-1")
        == "/campaigns/3fa85f64-5717-4562-b3fc-2c963f66afa6/wiki/entry-1"
    )
    assert _safe_next("/dashboard") == "/dashboard"


@pytest.mark.parametrize(
    "hostile,rule",
    [
        ("dashboard", "must begin with a leading /"),
        ("", "empty string is not a path"),
        (None, "None is not a path"),
        ("#section", "a bare fragment is not a path"),
        ("//evil.example/join/x", "// is protocol-relative"),
        ("/\\evil.example", "/\\ is protocol-relative in a browser"),
        ("https://evil.example/join/x", "carries a scheme and an authority"),
        ("/join/x\nSet-Cookie: evil=1", "carries a newline (header injection)"),
        ("/join/x\ty", "carries a tab"),
        ("/join/x\x00y", "carries a control character"),
        ("/join\\x", "carries a backslash anywhere, not only after the leading /"),
        (
            "/join/../../admin",
            "a .. segment lies about its destination, even though it cannot "
            "actually leave this origin",
        ),
    ],
)
def test_the_login_return_path_refuses_everything_unsafe(hostile, rule):
    assert _safe_next(hostile) == "", rule


def test_the_login_return_path_accepts_a_same_origin_query_string_verbatim():
    """The query string is opaque to `_safe_next` on purpose (#728): the
    embedded "https://" is data on our own origin, not a scheme or authority
    of the redirect target itself — `urlsplit` agrees the value's own scheme
    and netloc are both empty. What a page does with its own query
    parameters is that page's concern, not this function's. Flagged to the
    coordinator rather than decided quietly — see the PR report."""
    value = "/join/x?redirect=https://evil.example"
    assert _safe_next(value) == value


def test_the_login_return_path_does_not_catch_a_filename_that_merely_contains_dots():
    """The .. rule compares whole path segments, so `..foo` and `x..y` are not
    caught by accident — only an exact `..` segment is refused."""
    assert _safe_next("/join/x..y") == "/join/x..y"
    assert _safe_next("/join/..foo") == "/join/..foo"
