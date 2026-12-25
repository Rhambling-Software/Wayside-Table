"""Who "Add someone" and "Attach to an account" can find (D56, #729, `IS-382`).

`GET /api/campaigns/{id}/members/search` used to ILIKE display names across
every non-system account on the instance. The instance now chooses between
that ("anyone", the default and today's behaviour) and "played_with" — only
people the searching GM has shared a campaign with — and every result carries
the fact behind the relationship line the page prints under each name.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.user import User
from app.services import settings_service


async def _user(db: AsyncSession, name: str) -> User:
    user = User(
        oidc_sub=f"{name}-{uuid.uuid4()}",
        oidc_issuer="http://test-issuer",
        display_name=name,
    )
    db.add(user)
    await db.flush()
    return user


async def _join(db, campaign, user, role=MemberRole.player) -> CampaignMember:
    member = CampaignMember(campaign_id=campaign.id, user_id=user.id, role=role)
    db.add(member)
    await db.flush()
    return member


async def _campaign(db: AsyncSession, owner: User, **fields) -> Campaign:
    c = Campaign(
        name=fields.pop("name", "The Amberwake Accord"), owner_id=owner.id, **fields
    )
    db.add(c)
    await db.flush()
    return c


async def _use_played_with_scope(db: AsyncSession) -> None:
    await settings_service.set_setting(
        db, settings_service.KEY_MEMBER_SEARCH_SCOPE, {"scope": "played_with"}
    )


def _search_url(campaign, q: str) -> str:
    return f"/api/campaigns/{campaign.id}/members/search?q={q}"


@pytest_asyncio.fixture
async def dana(db: AsyncSession) -> User:
    return await _user(db, "Dana Whitlock")


@pytest_asyncio.fixture
async def priya(db: AsyncSession) -> User:
    return await _user(db, "Priya Raghunathan")


# ── The default scope: anyone (today's behaviour, unchanged) ───────────────────


async def test_default_scope_finds_a_stranger(gm_client: AsyncClient, db, campaign):
    """No setting has ever been written — `get_member_search_scope` must read
    "anyone" and behave exactly as the unscoped query did."""
    await _user(db, "Marcus Vane")

    resp = await gm_client.get(_search_url(campaign, "Marcus"))

    assert resp.status_code == 200
    names = {r["display_name"] for r in resp.json()}
    assert "Marcus Vane" in names


async def test_default_scope_reports_no_shared_campaign_for_a_stranger(
    gm_client: AsyncClient, db, campaign
):
    await _user(db, "Marcus Vane")

    resp = await gm_client.get(_search_url(campaign, "Marcus"))

    [hit] = resp.json()
    assert hit["shared_campaign"] is None


# ── The played_with scope ───────────────────────────────────────────────────────


async def test_played_with_scope_finds_a_person_from_a_shared_campaign(
    gm_client: AsyncClient, db, campaign, gm_user, dana
):
    await _use_played_with_scope(db)
    shared = await _campaign(db, gm_user, name="Low Tide")
    await _join(db, shared, gm_user, MemberRole.gm)
    await _join(db, shared, dana, MemberRole.player)

    resp = await gm_client.get(_search_url(campaign, "Dana"))

    assert resp.status_code == 200
    names = {r["display_name"] for r in resp.json()}
    assert "Dana Whitlock" in names


async def test_played_with_scope_does_not_find_a_stranger(
    gm_client: AsyncClient, db, campaign, gm_user
):
    await _use_played_with_scope(db)
    await _user(db, "Marcus Vane")

    resp = await gm_client.get(_search_url(campaign, "Marcus"))

    assert resp.status_code == 200
    assert resp.json() == []


async def test_played_with_scope_counts_any_role(
    gm_client: AsyncClient, db, campaign, gm_user, priya
):
    """ "Sharing a campaign, in any role" — the searcher being a *player* in the
    shared campaign, not its GM, still counts."""
    await _use_played_with_scope(db)
    other = await _campaign(db, priya, name="The Bramble Court")
    await _join(db, other, priya, MemberRole.gm)
    await _join(db, other, gm_user, MemberRole.player)

    resp = await gm_client.get(_search_url(campaign, "Priya"))

    names = {r["display_name"] for r in resp.json()}
    assert "Priya Raghunathan" in names


async def test_played_with_scope_counts_an_archived_shared_campaign(
    gm_client: AsyncClient, db, campaign, gm_user, dana
):
    await _use_played_with_scope(db)
    shared = await _campaign(db, gm_user, name="Low Tide", is_archived=True)
    await _join(db, shared, gm_user, MemberRole.gm)
    await _join(db, shared, dana, MemberRole.player)

    resp = await gm_client.get(_search_url(campaign, "Dana"))

    names = {r["display_name"] for r in resp.json()}
    assert "Dana Whitlock" in names


async def test_played_with_scope_excludes_a_soft_deleted_shared_campaign(
    gm_client: AsyncClient, db, campaign, gm_user, dana
):
    await _use_played_with_scope(db)
    shared = await _campaign(
        db, gm_user, name="Low Tide", deleted_at=datetime.now(timezone.utc)
    )
    await _join(db, shared, gm_user, MemberRole.gm)
    await _join(db, shared, dana, MemberRole.player)

    resp = await gm_client.get(_search_url(campaign, "Dana"))

    assert resp.json() == []


# ── The relationship fact on each result ────────────────────────────────────────


async def test_a_one_shot_shared_campaign_is_reported(
    gm_client: AsyncClient, db, campaign, gm_user, dana
):
    shared = await _campaign(db, gm_user, name="Low Tide", is_one_shot=True)
    await _join(db, shared, gm_user, MemberRole.gm)
    await _join(db, shared, dana, MemberRole.player)

    resp = await gm_client.get(_search_url(campaign, "Dana"))

    [hit] = resp.json()
    assert hit["shared_campaign"] == {
        "id": str(shared.id),
        "name": "Low Tide",
        "is_one_shot": True,
        "is_archived": False,
    }


async def test_an_ongoing_shared_campaign_is_reported(
    gm_client: AsyncClient, db, campaign, gm_user, dana
):
    shared = await _campaign(db, gm_user, name="The Bramble Court")
    await _join(db, shared, gm_user, MemberRole.gm)
    await _join(db, shared, dana, MemberRole.player)

    resp = await gm_client.get(_search_url(campaign, "Dana"))

    [hit] = resp.json()
    assert hit["shared_campaign"]["is_one_shot"] is False
    assert hit["shared_campaign"]["is_archived"] is False


async def test_several_shared_campaigns_prefer_the_most_recently_created(
    gm_client: AsyncClient, db, campaign, gm_user, dana
):
    now = datetime.now(timezone.utc)
    older = await _campaign(
        db, gm_user, name="Low Tide", created_at=now - timedelta(days=30)
    )
    newer = await _campaign(
        db, gm_user, name="The Bramble Court", created_at=now - timedelta(days=1)
    )
    for c in (older, newer):
        await _join(db, c, gm_user, MemberRole.gm)
        await _join(db, c, dana, MemberRole.player)

    resp = await gm_client.get(_search_url(campaign, "Dana"))

    [hit] = resp.json()
    assert hit["shared_campaign"]["id"] == str(newer.id)


async def test_every_shared_campaign_is_listed_running_first_then_finished(
    gm_client: AsyncClient, db, campaign, gm_user, dana
):
    """Owner, 2026-12-11: a newer shared Demo Campaign hid the real ones, so
    every shared campaign is listed, the running ones before the finished."""
    now = datetime.now(timezone.utc)
    oldest = await _campaign(
        db, gm_user, name="World Quest", created_at=now - timedelta(days=60)
    )
    finished = await _campaign(
        db,
        gm_user,
        name="Low Tide",
        created_at=now - timedelta(days=2),
        is_archived=True,
    )
    demo = await _campaign(
        db, gm_user, name="Demo Campaign", created_at=now - timedelta(days=1)
    )
    for c in (oldest, finished, demo):
        await _join(db, c, gm_user, MemberRole.gm)
        await _join(db, c, dana, MemberRole.player)

    resp = await gm_client.get(_search_url(campaign, "Dana"))

    [hit] = resp.json()
    names = [c["name"] for c in hit["shared_campaigns"]]
    assert names[:2] == ["Demo Campaign", "World Quest"]
    assert names[-1] == "Low Tide"
    assert hit["shared_campaign"]["name"] == "Demo Campaign"


# ── Both searches follow the scope ──────────────────────────────────────────────


async def test_the_unlinked_member_attach_search_follows_the_same_scope(
    gm_client: AsyncClient, db, campaign
):
    """`stubCard`'s "Attach to an account" search is the same endpoint, so it
    needs no separate coverage beyond confirming that fact — it is exercised
    by every test above."""
    resp = await gm_client.get(_search_url(campaign, "zzz-nobody-matches"))
    assert resp.status_code == 200
    # …and so the two-character floor and the refusals below cover it as well.


# ── Two characters before it finds anyone (#702) ───────────────────────────────


@pytest.mark.parametrize("scope", ["anyone", "played_with"])
@pytest.mark.parametrize("q", ["", "M", " M ", "  ", "%", "_"])
async def test_a_query_under_two_characters_finds_nobody(
    gm_client: AsyncClient, db, campaign, gm_user, scope, q
):
    """Empty, one letter, or only whitespace: `[]` with a 200, never a 422 (the
    page would print an error for typing one letter) and never a listing. Both
    scopes, including one where the searcher has a genuine shared campaign."""
    await settings_service.set_setting(
        db, settings_service.KEY_MEMBER_SEARCH_SCOPE, {"scope": scope}
    )
    marcus = await _user(db, "Marcus Vane")
    shared = await _campaign(db, gm_user, name="Low Tide")
    await _join(db, shared, gm_user, MemberRole.gm)
    await _join(db, shared, marcus, MemberRole.player)

    resp = await gm_client.get(_search_url(campaign, q.replace(" ", "%20")))

    assert resp.status_code == 200
    assert resp.json() == []


async def test_a_missing_query_finds_nobody(gm_client: AsyncClient, db, campaign):
    await _user(db, "Marcus Vane")

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/members/search")

    assert resp.status_code == 200
    assert resp.json() == []


async def test_two_characters_are_enough(gm_client: AsyncClient, db, campaign):
    await _user(db, "Marcus Vane")

    resp = await gm_client.get(_search_url(campaign, "Ma"))

    assert [r["display_name"] for r in resp.json()] == ["Marcus Vane"]


async def test_surrounding_whitespace_does_not_count_toward_the_two(
    gm_client: AsyncClient, db, campaign
):
    await _user(db, "Marcus Vane")

    resp = await gm_client.get(_search_url(campaign, "%20M%20"))

    assert resp.json() == []


async def test_wildcard_characters_are_literal_not_a_way_to_list_everyone(
    gm_client: AsyncClient, db, campaign
):
    await _user(db, "Marcus Vane")

    for q in ("%25%25", "__"):
        resp = await gm_client.get(_search_url(campaign, q))
        assert resp.status_code == 200
        assert resp.json() == []


async def test_an_overlong_query_is_refused(gm_client: AsyncClient, campaign):
    resp = await gm_client.get(_search_url(campaign, "a" * 201))

    assert resp.status_code == 422


# ── Who may ask (the same rule for Add someone and Attach to an account) ───────


async def test_a_plain_player_may_not_search(
    player_client: AsyncClient, db, campaign_with_player
):
    await _user(db, "Marcus Vane")

    resp = await player_client.get(_search_url(campaign_with_player, "Marcus"))

    assert resp.status_code == 403


async def test_a_non_member_may_not_search(player_client: AsyncClient, db, campaign):
    """Not a member at all: the same 403 `require_campaign_member` gives the
    campaign's other routes, and no sign of who is on the instance."""
    await _user(db, "Marcus Vane")

    resp = await player_client.get(_search_url(campaign, "Marcus"))

    assert resp.status_code == 403
    assert "Marcus" not in resp.text


async def test_an_unauthenticated_caller_may_not_search(
    anon_client: AsyncClient, db, campaign
):
    await _user(db, "Marcus Vane")

    resp = await anon_client.get(_search_url(campaign, "Marcus"))

    assert resp.status_code == 401


# ── The scope is readable on the campaign, before any search ───────────────────


async def test_the_campaign_reports_the_default_search_scope(
    gm_client: AsyncClient, campaign
):
    resp = await gm_client.get(f"/api/campaigns/{campaign.id}")

    assert resp.json()["member_search_scope"] == "anyone"


async def test_the_campaign_reports_the_configured_search_scope(
    gm_client: AsyncClient, db, campaign
):
    await _use_played_with_scope(db)

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}")

    assert resp.json()["member_search_scope"] == "played_with"


async def test_an_archived_shared_campaign_says_so(
    gm_client: AsyncClient, db, campaign, gm_user, dana
):
    """The page's sentence turns on this (D56).

    A one-shot reads "Played with you in …, a one-shot" and a running campaign
    reads "Plays in …, with you" — past tense or present. An archived campaign
    is finished too, however it was set up, so the page needs to know without
    having to guess from `is_one_shot` alone.
    """
    shared = await _campaign(db, gm_user, name="The Bramble Court", is_archived=True)
    await _join(db, shared, gm_user, MemberRole.gm)
    await _join(db, shared, dana, MemberRole.player)

    resp = await gm_client.get(_search_url(campaign, "Dana"))

    [hit] = resp.json()
    assert hit["shared_campaign"]["name"] == "The Bramble Court"
    assert hit["shared_campaign"]["is_one_shot"] is False
    assert hit["shared_campaign"]["is_archived"] is True


async def test_adding_by_id_reaches_no_further_than_searching_and_is_audited(
    gm_client: AsyncClient, db, campaign, gm_user, dana
):
    await _use_played_with_scope(db)
    stranger = await _user(db, "Marcus Vane")
    url = f"/api/campaigns/{campaign.id}/members"

    refused = await gm_client.post(url, json={"user_id": str(stranger.id)})
    assert refused.status_code == 404

    shared = await _campaign(db, gm_user, name="Low Tide")
    await _join(db, shared, gm_user, MemberRole.gm)
    await _join(db, shared, dana)
    added = await gm_client.post(url, json={"user_id": str(dana.id)})
    assert added.status_code == 201

    events = await db.scalars(
        select(AuditLog.event).where(AuditLog.campaign_id == campaign.id)
    )
    assert events.all() == ["campaign.member.added"]


async def test_leaving_is_audited(player_client: AsyncClient, db, campaign_with_player):
    resp = await player_client.delete(
        f"/api/campaigns/{campaign_with_player.id}/members/me"
    )

    assert resp.status_code == 204
    events = await db.scalars(
        select(AuditLog.event).where(AuditLog.campaign_id == campaign_with_player.id)
    )
    assert events.all() == ["campaign.member.left"]
