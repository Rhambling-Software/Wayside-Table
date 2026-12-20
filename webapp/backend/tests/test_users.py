"""Tests for /me profile endpoints and platform link management."""

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.platform_link import PlatformLink, PlatformType
from app.models.user import User


# ── GET /me ────────────────────────────────────────────────────────────────────


async def test_get_me(gm_client: AsyncClient, gm_user: User):
    resp = await gm_client.get("/api/me")
    assert resp.status_code == 200
    data = resp.json()
    assert data["id"] == str(gm_user.id)
    assert data["display_name"] == gm_user.display_name


async def test_get_me_requires_auth(anon_client: AsyncClient):
    resp = await anon_client.get("/api/me")
    assert resp.status_code == 401


# ── PATCH /me ─────────────────────────────────────────────────────────────────


async def test_update_display_name(gm_client: AsyncClient, gm_user: User):
    resp = await gm_client.patch(
        "/api/me",
        json={"display_name_override": "Renamed GM"},
    )
    assert resp.status_code == 200
    assert resp.json()["display_name_override"] == "Renamed GM"


async def test_update_timezone(gm_client: AsyncClient, gm_user: User):
    resp = await gm_client.patch("/api/me", json={"timezone": "America/New_York"})
    assert resp.status_code == 200
    assert resp.json()["timezone"] == "America/New_York"


async def test_update_me_requires_auth(anon_client: AsyncClient):
    resp = await anon_client.patch("/api/me", json={"display_name_override": "Nope"})
    assert resp.status_code == 401


# ── Platform links ─────────────────────────────────────────────────────────────


async def test_add_platform_link(gm_client: AsyncClient, gm_user: User):
    resp = await gm_client.post(
        "/api/me/platform-links",
        json={"platform": "matrix", "platform_user_id": "@gm:test.example"},
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["platform"] == "matrix"
    assert data["platform_user_id"] == "@gm:test.example"


async def test_add_platform_link_upsert(
    gm_client: AsyncClient, gm_user: User, discord_link: PlatformLink
):
    # discord_link belongs to player_user; add a different matrix link for gm_user
    resp = await gm_client.post(
        "/api/me/platform-links",
        json={"platform": "matrix", "platform_user_id": "@gm:test.example"},
    )
    assert resp.status_code == 201
    assert resp.json()["platform_user_id"] == "@gm:test.example"

    # Updating again returns the same link with new uid
    resp2 = await gm_client.post(
        "/api/me/platform-links",
        json={"platform": "matrix", "platform_user_id": "@gm-v2:test.example"},
    )
    assert resp2.status_code == 201
    assert resp2.json()["platform_user_id"] == "@gm-v2:test.example"


async def test_add_platform_link_rejects_manual_discord(gm_client: AsyncClient):
    resp = await gm_client.post(
        "/api/me/platform-links",
        json={"platform": "discord", "platform_user_id": "discord-999"},
    )
    assert resp.status_code == 403
    assert (
        "Link your Discord account with the bot's /link command"
        in resp.json()["detail"]
    )


async def test_add_platform_link_rejects_duplicate_platform_identity(
    gm_client: AsyncClient,
    player_user: User,
    db: AsyncSession,
):
    db.add(
        PlatformLink(
            user_id=player_user.id,
            platform=PlatformType.matrix,
            platform_user_id="@shared:test.example",
        )
    )
    await db.flush()

    resp = await gm_client.post(
        "/api/me/platform-links",
        json={"platform": "matrix", "platform_user_id": "@shared:test.example"},
    )
    assert resp.status_code == 409
    assert "already linked to another user" in resp.json()["detail"]


async def test_list_platform_links(
    gm_client: AsyncClient, gm_user: User, db: AsyncSession
):
    db.add(
        PlatformLink(
            user_id=gm_user.id,
            platform=PlatformType.discord,
            platform_user_id="gm-disc-id",
        )
    )
    await db.flush()

    resp = await gm_client.get("/api/me/platform-links")
    assert resp.status_code == 200
    links = resp.json()
    assert any(link["platform_user_id"] == "gm-disc-id" for link in links)


async def test_remove_platform_link(
    gm_client: AsyncClient, gm_user: User, db: AsyncSession
):
    db.add(
        PlatformLink(
            user_id=gm_user.id,
            platform=PlatformType.discord,
            platform_user_id="to-remove",
        )
    )
    await db.flush()

    resp = await gm_client.delete("/api/me/platform-links/discord")
    assert resp.status_code == 204


async def test_remove_platform_link_not_found(gm_client: AsyncClient):
    resp = await gm_client.delete("/api/me/platform-links/discord")
    assert resp.status_code == 404


async def test_remove_platform_link_unknown_platform(gm_client: AsyncClient):
    resp = await gm_client.delete("/api/me/platform-links/telegram")
    assert resp.status_code == 400


async def test_platform_links_requires_auth(anon_client: AsyncClient):
    resp = await anon_client.get("/api/me/platform-links")
    assert resp.status_code == 401


# ── Health check (sanity) ──────────────────────────────────────────────────────


async def test_health_check(anon_client: AsyncClient):
    resp = await anon_client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}
