"""Tests for first-run setup's own state (#728, PUB-8, D70).

Every wizard step writes through an *existing* admin endpoint (Bot Settings,
Backups, Retention...) — this router adds only the state of the wizard
itself, so these tests cover exactly that: the three admin-only endpoints,
that re-recording a step replaces its earlier outcome (D70's list has to be
able to empty), that finish never refuses because something was skipped, and
that an unknown step id is a clean 400.
"""

from httpx import AsyncClient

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
