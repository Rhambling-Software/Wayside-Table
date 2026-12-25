"""The Discord linking page (#1621) and its two dead ends (#392).

Opening the link only asks; the link is made when the person confirms, because
the URL can reach someone other than the person who ran `/link`.

`GET /auth/link` is opened by a **browser**, from a link the bot DMs, and two
of its outcomes answered that browser with raw JSON — including the one a
player cannot reason their way out of, where the Discord account is already
bound to a different Wayside Table user. Running `/link` again produces the same
refusal for ever, and nothing said so.

Also covers the `state` field the bot's poller reads, which is what stopped it
DMing "your link expired" at somebody whose link had been *refused*.
"""

import uuid
from unittest.mock import AsyncMock

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import session as auth_session
from app.auth.link_pages import link_conflict_page, link_expired_page
from app.auth.session import read_discord_link_token, store_discord_link_token
from app.models.platform_link import PlatformLink, PlatformType
from app.models.user import User
from app.routers import auth
from tests.test_auth_callback import _FakeRedis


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


COOKIE = {"Cookie": "qb_session=sid"}


@pytest.fixture
def fake_redis(monkeypatch):
    fake = _FakeRedis()
    monkeypatch.setattr(auth_session, "_redis", lambda: fake)
    return fake


@pytest.fixture
def logged_in(monkeypatch, fake_redis, player_user: User):
    """Resolve the session cookie to player_user."""
    monkeypatch.setattr(
        auth, "get_session", AsyncMock(return_value=str(player_user.id))
    )
    return player_user


async def _discord_of(db: AsyncSession, user: User) -> str | None:
    return await db.scalar(
        select(PlatformLink.platform_user_id).where(PlatformLink.user_id == user.id)
    )


async def _link(db: AsyncSession, user: User, discord_id: str) -> None:
    db.add(
        PlatformLink(
            user_id=user.id,
            platform=PlatformType.discord,
            platform_user_id=discord_id,
        )
    )
    await db.flush()


async def test_opening_the_link_asks_and_changes_nothing(
    anon_client: AsyncClient, db: AsyncSession, logged_in
):
    await store_discord_link_token("t", "discord-new", "sam<b>")

    resp = await anon_client.get("/auth/link?token=t", headers=COOKIE)

    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/html")
    assert "@sam&lt;b&gt;" in resp.text
    assert logged_in.effective_display_name in resp.text
    assert "It replaces" not in resp.text
    assert "form-action 'self'" in resp.headers["content-security-policy"]
    assert await _discord_of(db, logged_in) is None
    assert await read_discord_link_token("t") is not None


async def test_the_page_says_when_it_replaces_another_discord_account(
    anon_client: AsyncClient, db: AsyncSession, logged_in
):
    await _link(db, logged_in, "discord-old")
    await store_discord_link_token("t", "discord-new", "sam")

    resp = await anon_client.get("/auth/link?token=t", headers=COOKIE)

    assert "It replaces the Discord account you have linked now" in resp.text
    assert await _discord_of(db, logged_in) == "discord-old"


@pytest.mark.parametrize("stored", ["discord-new", '{"user_id": "discord-new"}'])
async def test_a_token_with_no_name_still_asks(
    anon_client: AsyncClient, fake_redis, logged_in, stored
):
    """An older bot sends no name, and an older backend stored a bare id."""
    fake_redis.store["discord_link:t"] = stored

    resp = await anon_client.get("/auth/link?token=t", headers=COOKIE)

    assert resp.status_code == 200
    assert "The Discord account that ran" in resp.text


async def test_confirming_links_the_account_once(
    anon_client: AsyncClient, db: AsyncSession, logged_in
):
    await _link(db, logged_in, "discord-old")
    await store_discord_link_token("t", "discord-new", "sam")

    resp = await anon_client.post("/auth/link", data={"token": "t"}, headers=COOKIE)

    assert resp.status_code == 303
    assert resp.headers["location"].endswith("/profile?linked=discord")
    assert await _discord_of(db, logged_in) == "discord-new"
    assert await auth_session.consume_discord_link_done("t") == str(logged_in.id)

    again = await anon_client.post("/auth/link", data={"token": "t"}, headers=COOKIE)
    assert again.status_code == 400
    assert "That link has run out" in again.text


@pytest.mark.parametrize("method", ["GET", "POST"])
async def test_signed_out_goes_to_sign_in_and_back_to_the_question(
    anon_client: AsyncClient, fake_redis, method
):
    await store_discord_link_token("t", "discord-new", "sam")

    resp = await anon_client.request(
        method,
        "/auth/link",
        **{"params" if method == "GET" else "data": {"token": "t"}},
    )

    assert resp.status_code == 303
    assert resp.headers["location"] == "/auth/login?next=/auth/link%3Ftoken%3Dt"
    assert await read_discord_link_token("t") is not None


@pytest.mark.parametrize("method", ["GET", "POST"])
async def test_an_expired_token_renders_a_page_not_json(
    anon_client: AsyncClient, logged_in, method
):
    resp = await anon_client.request(
        method,
        "/auth/link",
        headers=COOKIE,
        **{"params" if method == "GET" else "data": {"token": "dead"}},
    )

    assert resp.status_code == 400
    assert resp.headers["content-type"].startswith("text/html")
    assert "That link has run out" in resp.text
    # The bot is told too, so its poller stops waiting out the window.
    assert await auth_session.consume_discord_link_failure("dead") == "expired"
    # Relaxed for inline style and this form only: scripts, images and
    # connections stay denied.
    csp = resp.headers["content-security-policy"]
    assert "style-src 'unsafe-inline'" in csp
    assert "default-src 'none'" in csp
    assert "script-src" not in csp


@pytest.mark.parametrize("method", ["GET", "POST"])
async def test_a_discord_account_on_another_user_renders_the_conflict_page(
    anon_client: AsyncClient, db: AsyncSession, logged_in, gm_user: User, method
):
    await _link(db, gm_user, "discord-taken")
    await store_discord_link_token("t", "discord-taken", "sam")

    resp = await anon_client.request(
        method,
        "/auth/link",
        headers=COOKIE,
        **{"params" if method == "GET" else "data": {"token": "t"}},
    )

    assert resp.status_code == 409
    assert resp.headers["content-type"].startswith("text/html")
    assert "/unlink" in resp.text
    assert await auth_session.consume_discord_link_failure("t") == "conflict"
    assert await read_discord_link_token("t") is None
    assert await _discord_of(db, logged_in) is None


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
