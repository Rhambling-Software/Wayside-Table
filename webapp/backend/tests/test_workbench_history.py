"""Tests for the GM Workbench generation history (#138).

Covers the campaign-scoped, GM-only history endpoints (list / filter by tool_id
and pinned / pin / unpin / delete), the ``pending → ready / failed`` lifecycle
via the service helpers as seen through the history endpoint, and the retention
sweep (``delete_expired``), which must remove old UNPINNED rows while never
touching pinned rows.

A stub ``tool_id`` of "test" is used throughout — #136 wires the real tools.
Following the test_quests.py / test_loot.py convention, "other user" rows are
seeded directly via ``db`` and each test drives exactly one HTTP client (both
client fixtures share ``app.dependency_overrides[get_current_user]``).
"""

import uuid
from datetime import datetime, timedelta, timezone

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.services import generation_result_service as svc

TOOL = "test"

_RESPONSE_KEYS = {
    "id",
    "tool_id",
    "params",
    "output",
    "status",
    "error",
    "pinned",
    "session_id",
    "created_at",
    "token_usage",
}


async def _seed(db: AsyncSession, campaign_id, *, tool_id=TOOL, params=None, **kwargs):
    return await svc.create_result(
        db,
        campaign_id=campaign_id,
        tool_id=tool_id,
        params={"prompt": "hi"} if params is None else params,
        **kwargs,
    )


# ── Service lifecycle ─────────────────────────────────────────────────────────


async def test_create_defaults_to_pending(db: AsyncSession, campaign: Campaign):
    r = await svc.create_result(
        db, campaign_id=campaign.id, tool_id=TOOL, params={"a": 1}
    )
    assert r.status == "pending"
    assert r.output is None
    assert r.error is None
    assert r.pinned is False
    assert r.params == {"a": 1}


async def test_mark_ready_transition(db: AsyncSession, campaign: Campaign):
    r = await _seed(db, campaign.id)
    updated = await svc.mark_ready(
        db, r.id, output={"text": "done"}, token_usage={"total_tokens": 42}
    )
    assert updated is not None
    assert updated.status == "ready"
    assert updated.output == {"text": "done"}
    assert updated.token_usage == {"total_tokens": 42}
    assert updated.error is None


async def test_mark_failed_transition(db: AsyncSession, campaign: Campaign):
    r = await _seed(db, campaign.id)
    updated = await svc.mark_failed(db, r.id, error="LLM timeout")
    assert updated is not None
    assert updated.status == "failed"
    assert updated.error == "LLM timeout"


async def test_mark_helpers_return_none_for_missing_row(
    db: AsyncSession, campaign: Campaign
):
    assert await svc.mark_ready(db, uuid.uuid4(), output={}) is None
    assert await svc.mark_failed(db, uuid.uuid4(), error="x") is None
    assert await svc.set_pinned(db, uuid.uuid4(), True) is None
    assert await svc.delete_result(db, uuid.uuid4()) is False


# ── List / filter endpoint ────────────────────────────────────────────────────


async def test_gm_list_history_shape_and_order(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    await _seed(db, campaign.id, tool_id="test")
    await _seed(db, campaign.id, tool_id="other")

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/workbench/history")
    assert resp.status_code == 200
    body = resp.json()
    assert len(body) == 2
    assert _RESPONSE_KEYS.issubset(body[0].keys())


async def test_filter_by_tool_id(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    await _seed(db, campaign.id, tool_id="test")
    await _seed(db, campaign.id, tool_id="other")

    resp = await gm_client.get(
        f"/api/campaigns/{campaign.id}/workbench/history",
        params={"tool_id": "other"},
    )
    assert resp.status_code == 200
    assert [r["tool_id"] for r in resp.json()] == ["other"]


async def test_filter_by_pinned(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    pinned = await _seed(db, campaign.id)
    await _seed(db, campaign.id)
    await svc.set_pinned(db, pinned.id, True)

    resp = await gm_client.get(
        f"/api/campaigns/{campaign.id}/workbench/history",
        params={"pinned": "true"},
    )
    assert resp.status_code == 200
    assert [r["id"] for r in resp.json()] == [str(pinned.id)]

    resp = await gm_client.get(
        f"/api/campaigns/{campaign.id}/workbench/history",
        params={"pinned": "false"},
    )
    ids = {r["id"] for r in resp.json()}
    assert str(pinned.id) not in ids
    assert len(ids) == 1


async def test_lifecycle_visible_through_endpoint(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    r = await _seed(db, campaign.id)

    listed = (
        await gm_client.get(f"/api/campaigns/{campaign.id}/workbench/history")
    ).json()
    assert listed[0]["status"] == "pending"
    assert listed[0]["output"] is None

    await svc.mark_ready(db, r.id, output={"ok": True})
    listed = (
        await gm_client.get(f"/api/campaigns/{campaign.id}/workbench/history")
    ).json()
    assert listed[0]["status"] == "ready"
    assert listed[0]["output"] == {"ok": True}

    r2 = await _seed(db, campaign.id)
    await svc.mark_failed(db, r2.id, error="boom")
    listed = (
        await gm_client.get(f"/api/campaigns/{campaign.id}/workbench/history")
    ).json()
    by_id = {row["id"]: row for row in listed}
    assert by_id[str(r2.id)]["status"] == "failed"
    assert by_id[str(r2.id)]["error"] == "boom"


# ── Pin / unpin / delete endpoints ─────────────────────────────────────────────


async def test_pin_and_unpin(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    r = await _seed(db, campaign.id)

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/history/{r.id}/pin"
    )
    assert resp.status_code == 200
    assert resp.json()["pinned"] is True

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/history/{r.id}/unpin"
    )
    assert resp.status_code == 200
    assert resp.json()["pinned"] is False


async def test_delete_removes_row(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    r = await _seed(db, campaign.id)

    resp = await gm_client.delete(
        f"/api/campaigns/{campaign.id}/workbench/history/{r.id}"
    )
    assert resp.status_code == 204

    remaining = (
        await gm_client.get(f"/api/campaigns/{campaign.id}/workbench/history")
    ).json()
    assert remaining == []


async def test_unknown_result_is_404(gm_client: AsyncClient, campaign: Campaign):
    missing = uuid.uuid4()
    assert (
        await gm_client.post(
            f"/api/campaigns/{campaign.id}/workbench/history/{missing}/pin"
        )
    ).status_code == 404
    assert (
        await gm_client.delete(
            f"/api/campaigns/{campaign.id}/workbench/history/{missing}"
        )
    ).status_code == 404


async def test_result_from_other_campaign_is_404(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    """A result belonging to a different campaign must not be reachable via this
    campaign's path — it 404s rather than leaking across campaigns."""
    other = Campaign(
        name="Other Campaign", game_system="D&D 5e", owner_id=campaign.owner_id
    )
    db.add(other)
    await db.flush()
    foreign = await _seed(db, other.id)

    assert (
        await gm_client.post(
            f"/api/campaigns/{campaign.id}/workbench/history/{foreign.id}/pin"
        )
    ).status_code == 404
    assert (
        await gm_client.delete(
            f"/api/campaigns/{campaign.id}/workbench/history/{foreign.id}"
        )
    ).status_code == 404


# ── GM-only access boundary ────────────────────────────────────────────────────


async def test_non_member_cannot_access(
    player_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    # player_user is NOT a member of this `campaign` fixture (GM-only).
    await _seed(db, campaign.id)
    resp = await player_client.get(f"/api/campaigns/{campaign.id}/workbench/history")
    assert resp.status_code == 403


async def test_player_member_cannot_access(
    player_client: AsyncClient, campaign_with_player: Campaign, db: AsyncSession
):
    campaign = campaign_with_player
    r = await _seed(db, campaign.id)

    assert (
        await player_client.get(f"/api/campaigns/{campaign.id}/workbench/history")
    ).status_code == 403
    assert (
        await player_client.post(
            f"/api/campaigns/{campaign.id}/workbench/history/{r.id}/pin"
        )
    ).status_code == 403
    assert (
        await player_client.delete(
            f"/api/campaigns/{campaign.id}/workbench/history/{r.id}"
        )
    ).status_code == 403


# ── Retention sweep ────────────────────────────────────────────────────────────


async def test_delete_expired_removes_old_unpinned_keeps_pinned_and_recent(
    db: AsyncSession, campaign: Campaign
):
    now = datetime.now(timezone.utc)
    old_unpinned = await _seed(db, campaign.id)
    old_pinned = await _seed(db, campaign.id)
    recent = await _seed(db, campaign.id)

    await svc.set_pinned(db, old_pinned.id, True)

    # Backdate the two "old" rows past the 30-day cutoff.
    old_unpinned.created_at = now - timedelta(days=40)
    old_pinned.created_at = now - timedelta(days=40)
    await db.flush()

    deleted = await svc.delete_expired(db, older_than_days=30)
    assert deleted == 1

    remaining_ids = {r.id for r in await svc.list_results(db, campaign.id)}
    assert old_unpinned.id not in remaining_ids  # old + unpinned → swept
    assert old_pinned.id in remaining_ids  # old but pinned → kept
    assert recent.id in remaining_ids  # recent → kept
