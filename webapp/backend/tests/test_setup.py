"""Tests for first-run setup's own state (#728, PUB-8, D70).

Every wizard step writes through an *existing* admin endpoint (Bot Settings,
Backups, Retention...) — this router adds only the state of the wizard
itself, so these tests cover exactly that: the three admin-only endpoints,
that re-recording a step replaces its earlier outcome (D70's list has to be
able to empty), that finish never refuses because something was skipped, and
that an unknown step id is a clean 400.
"""

from unittest.mock import AsyncMock, MagicMock, patch

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.app_setting import AppSetting
from app.services import settings_service


# ── Auth enforcement ───────────────────────────────────────────────────────────


async def test_get_setup_state_requires_auth(anon_client: AsyncClient):
    resp = await anon_client.get("/api/setup/state")
    assert resp.status_code == 401


async def test_get_setup_state_requires_admin(gm_client: AsyncClient):
    resp = await gm_client.get("/api/setup/state")
    assert resp.status_code == 403


async def test_post_setup_step_requires_auth(anon_client: AsyncClient):
    resp = await anon_client.post("/api/setup/steps/you", json={"outcome": "done"})
    assert resp.status_code == 401


async def test_post_setup_step_requires_admin(gm_client: AsyncClient):
    resp = await gm_client.post("/api/setup/steps/you", json={"outcome": "done"})
    assert resp.status_code == 403


async def test_post_setup_finish_requires_auth(anon_client: AsyncClient):
    resp = await anon_client.post("/api/setup/finish")
    assert resp.status_code == 401


async def test_post_setup_finish_requires_admin(gm_client: AsyncClient):
    resp = await gm_client.post("/api/setup/finish")
    assert resp.status_code == 403


# ── Defaults ───────────────────────────────────────────────────────────────────


async def test_setup_state_defaults_to_unfinished(admin_client: AsyncClient):
    resp = await admin_client.get("/api/setup/state")
    assert resp.status_code == 200
    data = resp.json()
    assert data["done"] == []
    assert data["skipped"] == []
    assert data["completed_at"] is None
    assert data["steps"] == list(settings_service.SETUP_STEPS)


# ── Recording steps ────────────────────────────────────────────────────────────


async def test_recording_a_step_done_adds_it_to_done(admin_client: AsyncClient):
    resp = await admin_client.post("/api/setup/steps/backups", json={"outcome": "done"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["done"] == ["backups"]
    assert data["skipped"] == []


async def test_recording_a_step_skipped_adds_it_to_skipped(admin_client: AsyncClient):
    resp = await admin_client.post("/api/setup/steps/key", json={"outcome": "skipped"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["skipped"] == ["key"]
    assert data["done"] == []


async def test_recording_replaces_an_earlier_skip_with_done(admin_client: AsyncClient):
    """D70: the skipped list has to be able to empty, or it becomes a nag
    nobody can satisfy. An admin who comes back and does a skipped step must
    see it leave the skipped list."""
    skip_resp = await admin_client.post(
        "/api/setup/steps/retention", json={"outcome": "skipped"}
    )
    assert skip_resp.json()["skipped"] == ["retention"]

    done_resp = await admin_client.post(
        "/api/setup/steps/retention", json={"outcome": "done"}
    )
    assert done_resp.status_code == 200
    data = done_resp.json()
    assert data["skipped"] == []
    assert data["done"] == ["retention"]


async def test_recording_replaces_an_earlier_done_with_skipped(
    admin_client: AsyncClient,
):
    """The reverse must also hold — re-recording always replaces, in either
    direction."""
    await admin_client.post("/api/setup/steps/ai", json={"outcome": "done"})
    resp = await admin_client.post("/api/setup/steps/ai", json={"outcome": "skipped"})

    assert resp.status_code == 200
    data = resp.json()
    assert data["done"] == []
    assert data["skipped"] == ["ai"]


async def test_setup_state_persists_across_requests(admin_client: AsyncClient):
    await admin_client.post("/api/setup/steps/you", json={"outcome": "done"})
    await admin_client.post("/api/setup/steps/discord", json={"outcome": "skipped"})

    resp = await admin_client.get("/api/setup/state")
    data = resp.json()
    assert data["done"] == ["you"]
    assert data["skipped"] == ["discord"]


async def test_an_unknown_step_id_is_a_400(admin_client: AsyncClient):
    resp = await admin_client.post(
        "/api/setup/steps/not-a-real-step", json={"outcome": "done"}
    )
    assert resp.status_code == 400
    body = resp.json()
    assert set(body.keys()) == {"detail"}
    assert "not-a-real-step" in body["detail"]


async def test_an_unknown_outcome_is_a_400(admin_client: AsyncClient):
    resp = await admin_client.post("/api/setup/steps/you", json={"outcome": "maybe"})
    assert resp.status_code == 400
    assert "detail" in resp.json()


# ── Finish (D70: never blocks) ─────────────────────────────────────────────────


async def test_finish_never_refuses_because_something_was_skipped(
    admin_client: AsyncClient,
):
    await admin_client.post("/api/setup/steps/backups", json={"outcome": "skipped"})
    await admin_client.post("/api/setup/steps/key", json={"outcome": "skipped"})
    await admin_client.post("/api/setup/steps/ai", json={"outcome": "skipped"})

    resp = await admin_client.post("/api/setup/finish")

    assert resp.status_code == 200
    data = resp.json()
    assert data["completed_at"] is not None
    # D70: reminding is the skipped list itself, still intact — finishing does
    # not clear or hide what was skipped.
    assert set(data["skipped"]) == {"backups", "key", "ai"}


async def test_finish_sets_completed_at_which_then_persists(admin_client: AsyncClient):
    before = await admin_client.get("/api/setup/state")
    assert before.json()["completed_at"] is None

    await admin_client.post("/api/setup/finish")

    after = await admin_client.get("/api/setup/state")
    assert after.json()["completed_at"] is not None


# ── Setup closes once it is set up (R1-8, D108) ─────────────────────────────────
#
# The owner: "probably shouldn't be accessible once a server has been set up."
# The page redirects; this is the half that matters, because a page is only a
# page. Once `completed_at` is set the wizard's writes refuse — and what the
# wizard left skipped is finished in Admin, whose own saves take it off the
# list (D70: that list has to be able to empty).


async def _finished_with(admin_client: AsyncClient, *skipped: str) -> None:
    for step in skipped:
        await admin_client.post(f"/api/setup/steps/{step}", json={"outcome": "skipped"})
    resp = await admin_client.post("/api/setup/finish")
    assert resp.status_code == 200


async def test_a_step_cannot_be_recorded_once_set_up(admin_client: AsyncClient):
    await _finished_with(admin_client, "backups")

    for outcome in ("done", "skipped"):
        resp = await admin_client.post(
            "/api/setup/steps/key", json={"outcome": outcome}
        )
        assert resp.status_code == 409
        assert "already set up" in resp.json()["detail"]

    state = (await admin_client.get("/api/setup/state")).json()
    assert "key" not in state["done"] and "key" not in state["skipped"]


async def test_finishing_again_is_refused_and_keeps_the_first_date(
    admin_client: AsyncClient,
):
    await _finished_with(admin_client)
    first = (await admin_client.get("/api/setup/state")).json()["completed_at"]

    resp = await admin_client.post("/api/setup/finish")
    assert resp.status_code == 409
    assert set(resp.json()) == {"detail"}
    assert (await admin_client.get("/api/setup/state")).json()["completed_at"] == first


async def test_the_state_is_still_readable_once_set_up(admin_client: AsyncClient):
    """Admin reads it for its list of what was skipped."""
    await _finished_with(admin_client, "backups")
    resp = await admin_client.get("/api/setup/state")
    assert resp.status_code == 200
    assert resp.json()["skipped"] == ["backups"]


async def test_setting_backups_up_in_admin_takes_them_off_the_list(
    admin_client: AsyncClient,
):
    await _finished_with(admin_client, "backups", "retention")

    resp = await admin_client.put(
        "/api/admin/backup/config",
        json={"enabled": True, "destination_path": ".", "retention_count": 3},
    )
    assert resp.status_code == 200

    state = (await admin_client.get("/api/setup/state")).json()
    assert state["skipped"] == ["retention"]
    assert "backups" in state["done"]


async def test_saying_what_is_kept_in_admin_takes_it_off_the_list(
    admin_client: AsyncClient,
):
    await _finished_with(admin_client, "retention")

    resp = await admin_client.put(
        "/api/admin/settings/retention",
        json={
            "audio_mode": "trash_after_processing",
            "audio_days": 7,
            "transcript_mode": "retain_indefinitely",
            "transcript_months": 12,
            "max_audio_mode": "retain_indefinitely",
            "max_audio_days": None,
            "max_transcript_mode": "retain_indefinitely",
            "max_transcript_months": None,
        },
    )
    assert resp.status_code == 200
    assert (await admin_client.get("/api/setup/state")).json()["skipped"] == []


async def test_the_models_step_leaves_the_list_from_bot_settings(
    admin_client: AsyncClient,
):
    """A URL for the bot is neither a transcriber nor Discord connected, so
    it leaves neither step's slot on the list (D139/A2: there is no token any
    more — "Discord" settles on a successful identity check instead, below)."""
    await _finished_with(admin_client, "ai", "discord")

    await admin_client.put(
        "/api/admin/settings/bot", json={"bot_url": "http://bot:8080"}
    )
    assert set((await admin_client.get("/api/setup/state")).json()["skipped"]) == {
        "ai",
        "discord",
    }

    await admin_client.put(
        "/api/admin/settings/bot",
        json={"whisper_endpoint_url": "http://whisper:9000"},
    )
    assert (await admin_client.get("/api/setup/state")).json()["skipped"] == ["discord"]


async def test_the_discord_step_leaves_the_list_on_a_ready_identity_check(
    admin_client: AsyncClient, db: AsyncSession
):
    """D139/A2: the "Discord" step settles when the bot proves it is actually
    signed in, not when a token was typed — there is no token any more."""
    await _finished_with(admin_client, "discord")
    db.add(
        AppSetting(key=settings_service.KEY_BOT_URL, value={"url": "http://bot:8080"})
    )
    await db.flush()

    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "discord": "ready",
        "user": "QuestBoard#0420",
        "guild_count": 1,
    }
    mock_instance = MagicMock()
    mock_instance.__aenter__ = AsyncMock(return_value=mock_instance)
    mock_instance.__aexit__ = AsyncMock(return_value=None)
    mock_instance.get = AsyncMock(return_value=mock_response)

    with patch("httpx.AsyncClient", return_value=mock_instance):
        resp = await admin_client.get("/api/admin/settings/bot/identity")
    assert resp.status_code == 200

    assert (await admin_client.get("/api/setup/state")).json()["skipped"] == []


async def test_the_discord_step_stays_on_the_list_when_discord_is_not_ready(
    admin_client: AsyncClient, db: AsyncSession
):
    await _finished_with(admin_client, "discord")
    db.add(
        AppSetting(key=settings_service.KEY_BOT_URL, value={"url": "http://bot:8080"})
    )
    await db.flush()

    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {"discord": "disabled", "reason": "no token"}
    mock_instance = MagicMock()
    mock_instance.__aenter__ = AsyncMock(return_value=mock_instance)
    mock_instance.__aexit__ = AsyncMock(return_value=None)
    mock_instance.get = AsyncMock(return_value=mock_response)

    with patch("httpx.AsyncClient", return_value=mock_instance):
        resp = await admin_client.get("/api/admin/settings/bot/identity")
    assert resp.status_code == 200

    assert (await admin_client.get("/api/setup/state")).json()["skipped"] == ["discord"]


async def test_a_save_in_admin_does_not_make_a_pristine_server_look_set_up(
    admin_client: AsyncClient,
):
    """Only a *skipped* step is settled: an untouched state stays untouched, so
    the first-run offer still reads it as a server nobody has set up."""
    await admin_client.put(
        "/api/admin/backup/config",
        json={"enabled": True, "destination_path": ".", "retention_count": 3},
    )
    state = (await admin_client.get("/api/setup/state")).json()
    assert state == {**state, "done": [], "skipped": [], "completed_at": None}
