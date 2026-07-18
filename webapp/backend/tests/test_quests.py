"""Tests for the player-visible quest log (#115).

The GM's plot threads and the player-facing quests are the same rows; the
``player_visible`` flag gates player visibility and ``notes`` must never reach a
player. These tests focus on that security boundary plus the GM CRUD wiring for
the new status / visibility / player-summary fields.
"""

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.plot_thread import PlotThread, QuestStatus


# ── GM CRUD wiring ──────────────────────────────────────────────────────────────


async def test_gm_create_thread_sets_new_fields(
    gm_client: AsyncClient, campaign: Campaign
):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/planning/threads",
        json={
            "title": "The Missing Heir",
            "notes": "Secretly the villain's child.",
            "status": "rumored",
            "player_visible": True,
            "player_summary": "A noble heir has vanished.",
        },
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["status"] == "rumored"
    assert body["player_visible"] is True
    assert body["player_summary"] == "A noble heir has vanished."
    # GM view still includes private notes.
    assert body["notes"] == "Secretly the villain's child."
    # The dropped column is gone from the schema.
    assert "resolved" not in body


async def test_all_status_values_accepted(gm_client: AsyncClient, campaign: Campaign):
    for value in ("rumored", "active", "completed", "failed", "abandoned"):
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/planning/threads",
            json={"title": f"Quest {value}", "status": value},
        )
        assert resp.status_code == 201, resp.text
        assert resp.json()["status"] == value


async def test_status_defaults_to_active(gm_client: AsyncClient, campaign: Campaign):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/planning/threads",
        json={"title": "Undecided"},
    )
    assert resp.status_code == 201
    assert resp.json()["status"] == "active"
    assert resp.json()["player_visible"] is False


async def test_invalid_status_rejected(gm_client: AsyncClient, campaign: Campaign):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/planning/threads",
        json={"title": "Bad", "status": "sidequest"},
    )
    assert resp.status_code == 422


# ── Player quest log security ────────────────────────────────────────────────────


# NOTE: `gm_client` and `player_client` both drive the shared
# `app.dependency_overrides[get_current_user]`, so a single test can only be
# authenticated as one of them at a time (the last-instantiated wins). Following
# the test_loot.py convention, we seed the "other user's" rows directly via `db`
# and use exactly one client per test.


async def test_player_quest_log_hides_invisible_and_notes(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    db: AsyncSession,
):
    campaign = campaign_with_player

    db.add(
        PlotThread(
            campaign_id=campaign.id,
            title="Slay the Dragon",
            notes="The dragon is actually the mayor.",
            status=QuestStatus.active,
            player_visible=True,
            player_summary="A dragon menaces the town.",
        )
    )
    db.add(
        PlotThread(
            campaign_id=campaign.id,
            title="GM Secret Thread",
            notes="Do not show this to players.",
            status=QuestStatus.active,
            player_visible=False,
        )
    )
    await db.flush()

    resp = await player_client.get(f"/api/campaigns/{campaign.id}/quests")
    assert resp.status_code == 200
    quests = resp.json()

    # Only the visible quest is returned.
    assert len(quests) == 1
    assert quests[0]["title"] == "Slay the Dragon"
    assert quests[0]["player_summary"] == "A dragon menaces the town."

    # CRITICAL: no GM-only field (especially `notes`) appears on any object.
    for quest in quests:
        assert "notes" not in quest
        assert "campaign_id" not in quest
        assert "updated_at" not in quest


async def test_flipping_visibility_removes_from_quest_log(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    db: AsyncSession,
):
    campaign = campaign_with_player

    thread = PlotThread(
        campaign_id=campaign.id,
        title="On Then Off",
        player_visible=True,
    )
    db.add(thread)
    await db.flush()

    # Visible initially.
    listed = (await player_client.get(f"/api/campaigns/{campaign.id}/quests")).json()
    assert [q["title"] for q in listed] == ["On Then Off"]

    # Flip to hidden — the /quests filter must drop it.
    thread.player_visible = False
    await db.flush()

    listed = (await player_client.get(f"/api/campaigns/{campaign.id}/quests")).json()
    assert listed == []


async def test_gm_patch_updates_status_and_visibility(
    gm_client: AsyncClient, campaign: Campaign
):
    """GM PATCH wiring for the new status / visibility / summary fields."""
    created = (
        await gm_client.post(
            f"/api/campaigns/{campaign.id}/planning/threads",
            json={"title": "Evolving Plot", "player_visible": False},
        )
    ).json()

    resp = await gm_client.patch(
        f"/api/campaigns/{campaign.id}/planning/threads/{created['id']}",
        json={
            "status": "completed",
            "player_visible": True,
            "player_summary": "The heir was found.",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "completed"
    assert body["player_visible"] is True
    assert body["player_summary"] == "The heir was found."


async def test_non_member_cannot_read_quest_log(
    player_client: AsyncClient, campaign: Campaign
):
    # player_user is not a member of this `campaign` fixture (GM-only).
    resp = await player_client.get(f"/api/campaigns/{campaign.id}/quests")
    assert resp.status_code == 403


# ── Bot guild quests endpoint ────────────────────────────────────────────────────


async def test_bot_guild_quests_active_visible_only(
    gm_client: AsyncClient,
    bot_client: AsyncClient,
    campaign: Campaign,
    db,
):
    campaign.guild_id = "guild-115"
    await db.flush()

    # active + visible → returned
    await gm_client.post(
        f"/api/campaigns/{campaign.id}/planning/threads",
        json={
            "title": "Defend the Keep",
            "status": "active",
            "player_visible": True,
            "player_summary": "Raiders approach.",
            "notes": "GM only",
        },
    )
    # active + hidden → excluded
    await gm_client.post(
        f"/api/campaigns/{campaign.id}/planning/threads",
        json={"title": "Hidden Active", "status": "active", "player_visible": False},
    )
    # completed + visible → excluded (not active)
    await gm_client.post(
        f"/api/campaigns/{campaign.id}/planning/threads",
        json={"title": "Done Quest", "status": "completed", "player_visible": True},
    )

    resp = await bot_client.get("/api/bot/guilds/guild-115/quests")
    assert resp.status_code == 200
    body = resp.json()
    assert [q["title"] for q in body] == ["Defend the Keep"]
    assert body[0]["player_summary"] == "Raiders approach."
    assert "notes" not in body[0]


async def test_bot_guild_quests_unknown_guild_is_empty(bot_client: AsyncClient):
    resp = await bot_client.get("/api/bot/guilds/no-such-guild/quests")
    assert resp.status_code == 200
    assert resp.json() == []
