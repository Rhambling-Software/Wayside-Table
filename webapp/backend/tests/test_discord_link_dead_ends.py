"""The two dead ends of the Discord linking flow (#392).

`GET /auth/link` is opened by a **browser**, from a link the bot DMs, and two
of its outcomes answered that browser with raw JSON — including the one a
player cannot reason their way out of, where the Discord account is already
bound to a different Quest Board user. Running `/link` again produces the same
refusal for ever, and nothing said so.

Also covers the `state` field the bot's poller reads, which is what stopped it
DMing "your link expired" at somebody whose link had been *refused*.
"""

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import session as auth_session
from app.auth.link_pages import link_conflict_page, link_expired_page
from app.models.platform_link import PlatformLink, PlatformType
from app.models.user import User


# ── The pages themselves ──────────────────────────────────────────────────────


def test_the_expired_page_is_html_and_says_what_to_do():
    resp = link_expired_page()

    assert resp.status_code == 400
    assert resp.headers["content-type"].startswith("text/html")
    body = resp.body.decode()
    assert "That link has run out" in body
    assert "/link" in body


def test_the_conflict_page_is_html_and_names_unlink():
    """The whole point: without `/unlink` the reader has no way out."""
    resp = link_conflict_page()

    assert resp.status_code == 409
    assert resp.headers["content-type"].startswith("text/html")
    body = resp.body.decode()
    assert "That Discord account is already linked" in body
    assert "/unlink" in body


def test_the_two_pages_are_distinguishable():
    assert link_expired_page().body != link_conflict_page().body


# ── Through the route a browser actually hits ─────────────────────────────────


@pytest.fixture
def logged_in(monkeypatch, player_user: User):
    """Resolve the session cookie to player_user without a real Redis."""

    async def _get_session(_session_id):
        return str(player_user.id)

    monkeypatch.setattr(auth_session, "get_session", _get_session)
    return player_user


async def test_an_expired_token_renders_a_page_not_json(
    anon_client: AsyncClient, monkeypatch, logged_in
):
    async def _consume(_token):
        return None

    recorded = {}

    async def _fail(token, reason):
        recorded[token] = reason

    monkeypatch.setattr(auth_session, "consume_discord_link_token", _consume)
    monkeypatch.setattr(auth_session, "store_discord_link_failure", _fail)

    resp = await anon_client.get(
        "/auth/link?token=dead-token", headers={"Cookie": "qb_session=sid"}
    )

    assert resp.status_code == 400
    assert resp.headers["content-type"].startswith("text/html")
    assert "That link has run out" in resp.text
    # The bot is told too, so its poller stops waiting out the window.
    assert recorded["dead-token"] == "expired"


async def test_a_discord_account_on_another_user_renders_the_conflict_page(
    anon_client: AsyncClient,
    db: AsyncSession,
    monkeypatch,
    logged_in,
    gm_user: User,
):
    db.add(
        PlatformLink(
            user_id=gm_user.id,
            platform=PlatformType.discord,
            platform_user_id="discord-taken",
        )
    )
    await db.flush()

    async def _consume(_token):
        return "discord-taken"

    recorded = {}

    async def _fail(token, reason):
        recorded[token] = reason

    monkeypatch.setattr(auth_session, "consume_discord_link_token", _consume)
    monkeypatch.setattr(auth_session, "store_discord_link_failure", _fail)

    resp = await anon_client.get(
        "/auth/link?token=t", headers={"Cookie": "qb_session=sid"}
    )

    assert resp.status_code == 409
    assert resp.headers["content-type"].startswith("text/html")
    assert "/unlink" in resp.text
    assert recorded["t"] == "conflict"


async def test_the_page_is_allowed_to_carry_its_own_styling(
    anon_client: AsyncClient, monkeypatch, logged_in
):
    """The API-wide `default-src 'none'` would render these pages unstyled.

    Relaxed for HTML responses only, and only for inline style — scripts,
    images and connections stay denied.
    """

    async def _consume(_token):
        return None

    async def _fail(_token, _reason):
        return None

    monkeypatch.setattr(auth_session, "consume_discord_link_token", _consume)
    monkeypatch.setattr(auth_session, "store_discord_link_failure", _fail)

    resp = await anon_client.get(
        "/auth/link?token=dead", headers={"Cookie": "qb_session=sid"}
    )

    csp = resp.headers["content-security-policy"]
    assert "style-src 'unsafe-inline'" in csp
    assert "default-src 'none'" in csp
    assert "script-src" not in csp  # falls back to default-src 'none'


async def test_json_endpoints_keep_the_strict_policy(bot_client: AsyncClient):
    resp = await bot_client.get("/api/bot/guilds/anything/campaigns")

    assert (
        resp.headers["content-security-policy"]
        == "default-src 'none'; frame-ancestors 'none'"
    )


# ── The state the bot polls ───────────────────────────────────────────────────


def _patch_link_state(monkeypatch, *, done=None, failure=None, pending=False) -> None:
    async def _done(_token):
        return done

    async def _failure(_token):
        return failure

    async def _pending(_token):
        return pending

    monkeypatch.setattr(auth_session, "consume_discord_link_done", _done)
    monkeypatch.setattr(auth_session, "consume_discord_link_failure", _failure)
    monkeypatch.setattr(auth_session, "discord_link_token_pending", _pending)


async def test_link_status_reports_linked(bot_client: AsyncClient, monkeypatch):
    user_id = uuid.uuid4()
    _patch_link_state(monkeypatch, done=str(user_id))

    body = (await bot_client.get("/api/bot/link-status/tok")).json()

    assert body["linked"] is True
    assert body["state"] == "linked"
    assert body["user_id"] == str(user_id)


async def test_link_status_reports_a_conflict(bot_client: AsyncClient, monkeypatch):
    """The state that used to be indistinguishable from "not clicked yet"."""
    _patch_link_state(monkeypatch, failure="conflict")

    body = (await bot_client.get("/api/bot/link-status/tok")).json()

    assert body["linked"] is False
    assert body["state"] == "conflict"


async def test_link_status_reports_pending_while_the_token_lives(
    bot_client: AsyncClient, monkeypatch
):
    _patch_link_state(monkeypatch, pending=True)

    body = (await bot_client.get("/api/bot/link-status/tok")).json()

    assert body["state"] == "pending"


async def test_link_status_reports_expired_when_the_token_is_gone(
    bot_client: AsyncClient, monkeypatch
):
    """No outcome recorded and no token left: it ran out of its ten minutes."""
    _patch_link_state(monkeypatch, pending=False)

    body = (await bot_client.get("/api/bot/link-status/tok")).json()

    assert body["state"] == "expired"


async def test_a_successful_link_wins_over_a_stale_failure(
    bot_client: AsyncClient, monkeypatch
):
    """A second click on a used link records "expired"; the first one linked."""
    user_id = uuid.uuid4()
    _patch_link_state(monkeypatch, done=str(user_id), failure="expired")

    body = (await bot_client.get("/api/bot/link-status/tok")).json()

    assert body["state"] == "linked"
