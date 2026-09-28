"""Tests for quests as pages (lane 8 PR 4, #734, §3.7).

A quest used to be a ``plot_threads`` row, gated by a ``player_visible``
flag with a GM-only ``notes`` column. It is now a wiki page of kind
``quest`` (``app.services.quest_service``): the page's own audience does what
``player_visible`` did, and the GM's private truth is a ``:::gm`` block in the
body, never returned to a player. ``GET/POST .../lore/quests`` replace the
removed ``GET/POST/PATCH/DELETE .../planning/threads`` and ``GET .../quests``.
"""

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.lore_entry import LoreEntry, LoreType
from app.models.plot_thread import QuestStatus
from app.models.quest import QuestDetails


async def _quest(
    db: AsyncSession,
    campaign: Campaign,
    title: str,
    *,
    audience_kind: str = "gm",
    status: str = "active",
    notes: str | None = None,
    player_summary: str | None = None,
) -> LoreEntry:
    body = f":::gm\n{notes}\n:::" if notes else ""
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.quest,
        title=title,
        body=body,
        summary=player_summary,
        audience_kind=audience_kind,
    )
    db.add(entry)
    await db.flush()
    db.add(QuestDetails(lore_entry_id=entry.id, status=QuestStatus(status)))
    await db.flush()
    return entry


# ── GM create ────────────────────────────────────────────────────────────────


async def test_gm_create_quest_page_sets_fields(
    gm_client: AsyncClient, campaign: Campaign
):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/lore/quests",
        json={
            "title": "The Missing Heir",
            "notes": "Secretly the villain's child.",
            "status": "rumored",
            "player_summary": "A noble heir has vanished.",
            "audience_kind": "table",
        },
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["status"] == "rumored"
    assert body["audience_kind"] == "table"
    assert body["player_summary"] == "A noble heir has vanished."
    # The GM's own notes never come back on the create response either —
    # only the wiki's own read path renders a page's blocks.
    assert "notes" not in body


async def test_all_status_values_accepted(gm_client: AsyncClient, campaign: Campaign):
    for value in ("rumored", "active", "completed", "failed", "abandoned"):
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/lore/quests",
            json={"title": f"Quest {value}", "status": value},
        )
        assert resp.status_code == 201, resp.text
        assert resp.json()["status"] == value


async def test_status_and_audience_default(gm_client: AsyncClient, campaign: Campaign):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/lore/quests",
        json={"title": "Undecided"},
    )
    assert resp.status_code == 201
    assert resp.json()["status"] == "active"
    # The old Quests drawer's quick add always meant player_visible=False;
    # a hand-written quest still starts GM-only by default here too.
    assert resp.json()["audience_kind"] == "gm"


async def test_invalid_status_rejected(gm_client: AsyncClient, campaign: Campaign):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/lore/quests",
        json={"title": "Bad", "status": "sidequest"},
    )
    assert resp.status_code == 422


async def test_player_cannot_create_a_quest_page(
    player_client: AsyncClient, campaign_with_player: Campaign
):
    resp = await player_client.post(
        f"/api/campaigns/{campaign_with_player.id}/lore/quests",
        json={"title": "Not yours"},
    )
    assert resp.status_code == 403


# ── Player quest log security ────────────────────────────────────────────────


async def test_player_quest_log_hides_gm_only_and_secrets(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    db: AsyncSession,
):
    campaign = campaign_with_player

    await _quest(
        db,
        campaign,
        "Slay the Dragon",
        audience_kind="table",
        notes="The dragon is actually the mayor.",
        player_summary="A dragon menaces the town.",
    )
    await _quest(
        db,
        campaign,
        "GM Secret Quest",
        audience_kind="gm",
        notes="Do not show this to players.",
    )

    resp = await player_client.get(f"/api/campaigns/{campaign.id}/lore/quests")
    assert resp.status_code == 200, resp.text
    quests = resp.json()

    # Only the table-audience quest is returned.
    assert [q["title"] for q in quests] == ["Slay the Dragon"]
    assert quests[0]["player_summary"] == "A dragon menaces the town."

    # CRITICAL: the GM's secret never appears anywhere in the response.
    for quest in quests:
        assert "The dragon is actually the mayor." not in str(quest)
        assert "GM Secret Quest" not in str(quest)
        assert "campaign_id" not in quest


async def test_flipping_audience_removes_from_quest_log(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    db: AsyncSession,
):
    campaign = campaign_with_player

    quest = await _quest(db, campaign, "On Then Off", audience_kind="table")

    listed = (
        await player_client.get(f"/api/campaigns/{campaign.id}/lore/quests")
    ).json()
    assert [q["title"] for q in listed] == ["On Then Off"]

    quest.audience_kind = "gm"
    await db.flush()

    listed = (
        await player_client.get(f"/api/campaigns/{campaign.id}/lore/quests")
    ).json()
    assert listed == []


async def test_non_member_cannot_read_quest_log(
    player_client: AsyncClient, campaign: Campaign
):
    # player_user is not a member of this `campaign` fixture (GM-only).
    resp = await player_client.get(f"/api/campaigns/{campaign.id}/lore/quests")
    assert resp.status_code == 403


async def test_gm_sees_every_quest_including_gm_only(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    await _quest(db, campaign, "Open one", audience_kind="table")
    await _quest(db, campaign, "GM only one", audience_kind="gm")

    listed = (await gm_client.get(f"/api/campaigns/{campaign.id}/lore/quests")).json()
    assert sorted(q["title"] for q in listed) == ["GM only one", "Open one"]


# ── Bot guild quests endpoint ────────────────────────────────────────────────


async def test_bot_guild_quests_active_table_only(
    bot_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
):
    campaign.guild_id = "guild-115"
    await db.flush()

    # active + table → returned
    await _quest(
        db,
        campaign,
        "Defend the Keep",
        audience_kind="table",
        status="active",
        player_summary="Raiders approach.",
        notes="GM only",
    )
    # active + GM-only → excluded
    await _quest(db, campaign, "Hidden Active", audience_kind="gm", status="active")
    # completed + table → excluded (not active)
    await _quest(db, campaign, "Done Quest", audience_kind="table", status="completed")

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
