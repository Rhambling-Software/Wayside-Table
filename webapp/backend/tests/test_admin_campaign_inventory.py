"""The instance-wide campaign inventory, `GET /api/admin/campaigns` (#437).

Two properties carry this endpoint, and each has a test that fails loudly if it
is lost:

1. It ignores membership. Every other campaign read is scoped to the caller's
   memberships, which is precisely why an operator could not answer "what is on
   this box" — and why a restore that left the operator's login with no
   memberships made the instance look empty. So the admin here is deliberately
   a member of *nothing*.
2. It returns metadata only. `test_response_carries_no_campaign_content` pins
   the key set exactly, so widening the response into notes, summaries or even
   the description is a failing test rather than a quiet review miss.
"""

import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.campaign_invite import CampaignInvite
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.user import User

# Every key the endpoint is allowed to return. Metadata only: existence,
# ownership, routing and retention. If a field is added here, it must be one an
# operator needs to diagnose an instance — not campaign content (#437).
EXPECTED_KEYS = {
    "id",
    "name",
    "game_system",
    "owner",
    "gms",
    "gm_count",
    "member_count",
    "session_count",
    "has_guild",
    "has_notification_channel",
    "discord_delivery_failing",
    # Lane 9 A (IS-397). Each is a fact about the instance's plumbing or an
    # account, never something written at the table:
    # - when the bot's posts to the campaign's channel started failing — the
    #   delivery status blob's own timestamp, routing health like the flag
    #   above it;
    "delivery_failing_since",
    # - the owner's last sign-in (``users.last_login_at``) — an account fact,
    #   what an operator needs before handing a campaign on;
    "owner_last_seen_at",
    # - whether the campaign has its own LLM/ASR endpoint — a yes/no about who
    #   it bills; the endpoint URLs and keys themselves are not returned.
    "uses_own_ai",
    "retention_overrides",
    "is_archived",
    "created_at",
    "deleted_at",
    # When a campaign in the bin goes for good (#872): a date, not content.
    "purge_at",
}


async def _user(db: AsyncSession, name: str) -> User:
    user = User(
        oidc_sub=f"{name}-{uuid.uuid4()}",
        oidc_issuer="http://test-issuer",
        display_name=name,
        email=f"{name}@test.example",
        is_admin=False,
    )
    db.add(user)
    await db.flush()
    return user


async def _campaign(
    db: AsyncSession, name: str, owner: User | None = None, **kwargs
) -> Campaign:
    # Every campaign has an owner (#644). Tests that are not about ownership get
    # one of their own, who joins nothing and so changes none of the counts.
    if owner is None:
        owner = await _user(db, f"Owner of {name}")
    c = Campaign(name=name, owner_id=owner.id, **kwargs)
    db.add(c)
    await db.flush()
    return c


async def _join(
    db: AsyncSession,
    campaign: Campaign,
    user: User,
    role: MemberRole,
    joined_at: datetime | None = None,
) -> CampaignMember:
    member = CampaignMember(campaign_id=campaign.id, user_id=user.id, role=role)
    if joined_at is not None:
        # Every row in a test flushes inside one transaction, so the server
        # default `now()` is identical for all of them and "join order" would be
        # decided by the id tiebreak. Set it explicitly where order is the thing
        # under test.
        member.joined_at = joined_at
    db.add(member)
    await db.flush()
    return member


async def _session(db: AsyncSession, campaign: Campaign, creator: User) -> Session:
    s = Session(
        campaign_id=campaign.id,
        title="A session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        created_by=creator.id,
    )
    db.add(s)
    await db.flush()
    return s


def _by_name(body: list[dict]) -> dict[str, dict]:
    return {row["name"]: row for row in body}


@contextmanager
def _selects_issued():
    """Collect every SELECT that reaches the database inside the block."""
    seen: list[str] = []

    def _record(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            seen.append(statement)

    event.listen(Engine, "before_cursor_execute", _record)
    try:
        yield seen
    finally:
        event.remove(Engine, "before_cursor_execute", _record)


@pytest_asyncio.fixture
async def other_gm(db: AsyncSession) -> User:
    """A second GM, unrelated to `gm_user`, for the co-GM (#411) fixture."""
    return await _user(db, "Second GM")


# ── Visibility ─────────────────────────────────────────────────────────────────


async def test_admin_sees_campaigns_they_are_not_a_member_of(
    admin_client: AsyncClient, db: AsyncSession, gm_user: User, admin_user: User
):
    """The whole point: membership does not gate this list.

    The admin joins nothing here, which is the state a restored database left
    the operator's own login in.
    """
    for name in ("Zephyr Company", "aztec Nights", "Middle Table"):
        campaign = await _campaign(db, name)
        await _join(db, campaign, gm_user, MemberRole.gm)

    resp = await admin_client.get("/api/admin/campaigns")

    assert resp.status_code == 200
    body = resp.json()
    # Sorted by name, case-insensitively — the C collation would file "aztec"
    # after "Zephyr", which reads as a bug to whoever is scanning the list.
    assert [row["name"] for row in body] == [
        "aztec Nights",
        "Middle Table",
        "Zephyr Company",
    ]
    assert all(row["gms"][0]["id"] == str(gm_user.id) for row in body)


async def test_the_first_few_only(
    admin_client: AsyncClient, db: AsyncSession, gm_user: User
):
    """`limit` cuts the sorted list (#1670), so its first names are the list's."""
    for name in ("Zephyr Company", "aztec Nights", "Middle Table"):
        await _join(db, await _campaign(db, name), gm_user, MemberRole.gm)

    resp = await admin_client.get("/api/admin/campaigns", params={"limit": 2})

    assert [row["name"] for row in resp.json()] == ["aztec Nights", "Middle Table"]
    none = await admin_client.get("/api/admin/campaigns", params={"limit": 0})
    assert none.status_code == 422


async def test_people_first_few_and_only_administrators(
    admin_client: AsyncClient, admin_user: User, gm_user: User, player_user: User
):
    everyone = (await admin_client.get("/api/admin/users")).json()
    assert len(everyone) >= 3
    two = await admin_client.get("/api/admin/users", params={"limit": 2})
    assert [u["id"] for u in two.json()] == [u["id"] for u in everyone[:2]]
    admins = await admin_client.get("/api/admin/users", params={"admins_only": True})
    assert [u["id"] for u in admins.json()] == [
        u["id"] for u in everyone if u["is_admin"]
    ]


async def test_non_admin_is_forbidden(gm_client: AsyncClient, db: AsyncSession):
    """A GM gains no new visibility from this endpoint existing."""
    await _campaign(db, "Someone Else's Table")

    resp = await gm_client.get("/api/admin/campaigns")

    assert resp.status_code == 403


async def test_anonymous_is_unauthorised(anon_client: AsyncClient):
    resp = await anon_client.get("/api/admin/campaigns")
    assert resp.status_code == 401


# ── Counts ─────────────────────────────────────────────────────────────────────


async def test_counts_are_right_with_two_gms(
    admin_client: AsyncClient, db: AsyncSession, gm_user: User, other_gm: User
):
    """Members, sessions and GMs on a campaign with the two-GM shape (#411).

    Two GMs is a latent 500 on the journal, so an operator triaging that report
    needs to find the campaigns that have it without opening each one.
    """
    now = datetime.now(timezone.utc)
    campaign = await _campaign(db, "Two Masters")
    await _join(db, campaign, gm_user, MemberRole.gm, joined_at=now - timedelta(days=2))
    await _join(
        db, campaign, other_gm, MemberRole.gm, joined_at=now - timedelta(days=1)
    )
    for n in range(3):
        await _join(db, campaign, await _user(db, f"player{n}"), MemberRole.player)
    for _ in range(4):
        await _session(db, campaign, gm_user)

    # A second campaign so a stray cross-join in the count subqueries shows up
    # as a wrong number rather than a coincidentally right one.
    quiet = await _campaign(db, "Quiet Table")
    await _join(db, quiet, gm_user, MemberRole.gm)

    resp = await admin_client.get("/api/admin/campaigns")

    assert resp.status_code == 200
    rows = _by_name(resp.json())
    busy = rows["Two Masters"]
    assert busy["gm_count"] == 2
    assert busy["member_count"] == 5
    assert busy["session_count"] == 4
    # Join order, oldest membership first.
    assert [gm["id"] for gm in busy["gms"]] == [str(gm_user.id), str(other_gm.id)]
    assert [gm["display_name"] for gm in busy["gms"]] == ["Test GM", "Second GM"]

    assert rows["Quiet Table"]["gm_count"] == 1
    assert rows["Quiet Table"]["member_count"] == 1
    assert rows["Quiet Table"]["session_count"] == 0


async def test_cost_does_not_grow_with_the_number_of_campaigns(
    admin_client: AsyncClient, db: AsyncSession, gm_user: User
):
    """Two SELECTs, whatever the instance holds.

    The obvious implementation — load the campaigns, then read
    `campaign.members` and `campaign.sessions` per row — is an N+1 that walks
    the entire sessions table once per campaign. The counts are correlated
    subqueries and the GMs are one keyed fetch precisely to avoid that, and
    nothing about the response shape makes the regression visible, so it is
    pinned here.
    """
    for n in range(5):
        campaign = await _campaign(db, f"Campaign {n}")
        await _join(db, campaign, gm_user, MemberRole.gm)
        await _session(db, campaign, gm_user)

    with _selects_issued() as statements:
        resp = await admin_client.get("/api/admin/campaigns")

    assert resp.status_code == 200
    assert len(resp.json()) == 5
    assert len(statements) == 2, "\n\n".join(statements)


async def test_display_name_override_wins(
    admin_client: AsyncClient, db: AsyncSession, gm_user: User
):
    """The operator should see the GM by the name the GM chose."""
    gm_user.display_name_override = "Wandering Ref"
    campaign = await _campaign(db, "Named")
    await _join(db, campaign, gm_user, MemberRole.gm)

    resp = await admin_client.get("/api/admin/campaigns")

    assert resp.json()[0]["gms"][0]["display_name"] == "Wandering Ref"


# ── Retention overrides, routing, delivery ─────────────────────────────────────


async def test_retention_overrides_only_appear_when_set(
    admin_client: AsyncClient, db: AsyncSession, gm_user: User
):
    """`{}` means "inherits the instance default", which is the common case.

    Serialising four nulls for every campaign would make the column that
    matters — which campaigns carry an override (#119, #427) — the hard one to
    read.
    """
    overridden = await _campaign(
        db,
        "Keeps Everything",
        audio_retention_mode="retain_days",
        audio_retention_days=90,
    )
    await _join(db, overridden, gm_user, MemberRole.gm)
    inheriting = await _campaign(db, "Default Policy")
    await _join(db, inheriting, gm_user, MemberRole.gm)

    resp = await admin_client.get("/api/admin/campaigns")

    rows = _by_name(resp.json())
    assert rows["Keeps Everything"]["retention_overrides"] == {
        "audio_retention_mode": "retain_days",
        "audio_retention_days": 90,
    }
    assert rows["Default Policy"]["retention_overrides"] == {}


async def test_discord_routing_flags(
    admin_client: AsyncClient, db: AsyncSession, gm_user: User
):
    """Booleans, not ids: this answers "is it wired up", not "to what".

    A NULL delivery status is not a failure — nothing has been tried — and must
    not read as one (#369).
    """
    wired = await _campaign(
        db,
        "Wired Up",
        guild_id="123456789",
        notification_channel_id="987654321",
        discord_delivery_status={
            "state": "failing",
            "reason": "forbidden",
            "channel_id": "987654321",
            "message": "The bot cannot see that channel.",
        },
    )
    await _join(db, wired, gm_user, MemberRole.gm)
    untried = await _campaign(db, "Never Tried", guild_id="123456789")
    await _join(db, untried, gm_user, MemberRole.gm)
    healthy = await _campaign(
        db, "Healthy", discord_delivery_status={"state": "ok", "reason": None}
    )
    await _join(db, healthy, gm_user, MemberRole.gm)

    resp = await admin_client.get("/api/admin/campaigns")

    rows = _by_name(resp.json())
    assert rows["Wired Up"]["has_guild"] is True
    assert rows["Wired Up"]["has_notification_channel"] is True
    assert rows["Wired Up"]["discord_delivery_failing"] is True

    assert rows["Never Tried"]["has_guild"] is True
    assert rows["Never Tried"]["has_notification_channel"] is False
    assert rows["Never Tried"]["discord_delivery_failing"] is False

    assert rows["Healthy"]["has_guild"] is False
    assert rows["Healthy"]["discord_delivery_failing"] is False


# ── Lifecycle: archived vs soft-deleted ────────────────────────────────────────


async def test_archived_campaigns_are_listed(
    admin_client: AsyncClient, db: AsyncSession, gm_user: User
):
    """Archiving is a lifecycle state, not a deletion — it still exists here."""
    archived = await _campaign(
        db,
        "Retired Saga",
        is_archived=True,
        archived_at=datetime.now(timezone.utc),
    )
    await _join(db, archived, gm_user, MemberRole.gm)
    live = await _campaign(db, "Active Saga")
    await _join(db, live, gm_user, MemberRole.gm)

    resp = await admin_client.get("/api/admin/campaigns")

    rows = _by_name(resp.json())
    assert rows["Retired Saga"]["is_archived"] is True
    assert rows["Retired Saga"]["deleted_at"] is None
    assert rows["Active Saga"]["is_archived"] is False


async def test_soft_deleted_excluded_by_default_and_included_with_the_flag(
    admin_client: AsyncClient, db: AsyncSession, gm_user: User
):
    """A trashed campaign (#405) is invisible until the operator asks for it.

    But it is still on disk during the grace period, which is exactly when an
    operator is asked whether it can be brought back — so `include_deleted`
    surfaces it with its `deleted_at` rather than pretending it never existed.
    """
    trashed_at = datetime.now(timezone.utc) - timedelta(days=1)
    trashed = await _campaign(db, "In The Bin", deleted_at=trashed_at)
    await _join(db, trashed, gm_user, MemberRole.gm)
    live = await _campaign(db, "Still Here")
    await _join(db, live, gm_user, MemberRole.gm)

    default = await admin_client.get("/api/admin/campaigns")
    assert [row["name"] for row in default.json()] == ["Still Here"]

    with_deleted = await admin_client.get(
        "/api/admin/campaigns", params={"include_deleted": "true"}
    )
    rows = _by_name(with_deleted.json())
    assert set(rows) == {"In The Bin", "Still Here"}
    assert rows["In The Bin"]["deleted_at"] is not None
    assert rows["Still Here"]["deleted_at"] is None
    assert rows["Still Here"]["purge_at"] is None

    # The date it goes for good is the purge's own arithmetic (#872).
    from app.retention import trash_purge_at
    from app.services.settings_service import get_trash_retention_days

    expected = trash_purge_at(trashed_at, await get_trash_retention_days(db))
    assert datetime.fromisoformat(rows["In The Bin"]["purge_at"]) == expected


# ── The metadata-only boundary ─────────────────────────────────────────────────


async def test_response_carries_no_campaign_content(
    admin_client: AsyncClient, db: AsyncSession, gm_user: User
):
    """Pins the key set exactly.

    Admins see that a campaign exists and who runs it; they do not open it. The
    description is content too — it is a GM's own words about their table — so
    it is absent along with notes, summaries, wiki and transcripts. Widening
    this is a separate decision that comes with an audit entry.
    """
    campaign = await _campaign(
        db,
        "Private Matters",
        description="Spoilers for the players, in the GM's own words.",
        discord_webhook_url="https://discord.com/api/webhooks/secret",
        analytics_share_token="share-me",
    )
    await _join(db, campaign, gm_user, MemberRole.gm)
    # Invite codes moved to their own table in #643; still not the admin's.
    db.add(CampaignInvite(campaign_id=campaign.id, code="join-me"))
    await db.flush()

    resp = await admin_client.get("/api/admin/campaigns")

    body = resp.json()
    assert len(body) == 1
    assert set(body[0]) == EXPECTED_KEYS
    assert set(body[0]["gms"][0]) == {"id", "display_name"}
    serialised = resp.text
    for secret in (
        "Spoilers for the players",
        "webhooks/secret",
        "join-me",
        "share-me",
    ):
        assert secret not in serialised


async def test_the_owner_is_listed_even_when_they_are_not_a_gm(
    admin_client: AsyncClient, db: AsyncSession, gm_user: User, player_user: User
):
    """Who is accountable, not only who runs it (#644).

    A player can own a campaign, so reading the owner off ``gms`` would name
    the wrong person for a support request, and a campaign with no GM would
    appear to belong to nobody.
    """
    owned = await _campaign(db, "Player Owned", owner=player_user)
    await _join(db, owned, gm_user, MemberRole.gm)
    await _join(db, owned, player_user, MemberRole.player)
    no_gm = await _campaign(db, "Nobody Runs It", owner=player_user)
    await _join(db, no_gm, player_user, MemberRole.player)

    resp = await admin_client.get("/api/admin/campaigns")

    rows = _by_name(resp.json())
    assert rows["Player Owned"]["owner"] == {
        "id": str(player_user.id),
        "display_name": "Test Player",
    }
    assert rows["Player Owned"]["gms"][0]["id"] == str(gm_user.id)
    assert rows["Nobody Runs It"]["gm_count"] == 0
    assert rows["Nobody Runs It"]["gms"] == []
    assert rows["Nobody Runs It"]["owner"]["id"] == str(player_user.id)


async def test_empty_instance_returns_an_empty_list(admin_client: AsyncClient):
    """No campaigns is an answer, not a 404."""
    resp = await admin_client.get("/api/admin/campaigns")
    assert resp.status_code == 200
    assert resp.json() == []
