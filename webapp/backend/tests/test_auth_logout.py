"""Ending a session is a POST (#1163).

``GET /auth/logout`` used to end the session, so any link to it (wiki text, a
discussion, an email, an image) logged the reader out. Now only a POST does; the
GET sends an old link or bookmark home and ends nothing.

The CSRF protection is the one the app's other cookie-authenticated writes
have: the session cookie is SameSite=Lax, so a cross-site POST reaches the
server without it. A browser cannot be simulated here, so that case is a POST
with no cookie, which is exactly what the server sees.
"""

import pytest

from app.auth.session import create_session, get_session
from app.routers import auth


class _FakeRedis:
    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def setex(self, key, ttl, value):
        self.store[key] = value

    async def get(self, key):
        return self.store.get(key)

    async def expire(self, key, ttl):
        return True

    async def delete(self, *keys):
        return sum(1 for k in keys if self.store.pop(k, None) is not None)


@pytest.fixture
def fake_redis(monkeypatch):
    fake = _FakeRedis()
    monkeypatch.setattr("app.auth.session._redis", lambda: fake)
    monkeypatch.setattr(auth.settings, "app_url", "http://app.test")
    return fake


async def test_get_leaves_the_session_valid_and_goes_home(anon_client, fake_redis):
    sid, _ = await create_session("user-1")
    anon_client.cookies.set("qb_session", sid)

    response = await anon_client.get("/auth/logout", follow_redirects=False)

    assert response.status_code == 302
    assert response.headers["location"] == "http://app.test/"
    assert "set-cookie" not in response.headers
    assert (await get_session(sid)).user_id == "user-1"


async def test_post_ends_the_session_and_clears_the_cookie(anon_client, fake_redis):
    sid, _ = await create_session("user-1")
    anon_client.cookies.set("qb_session", sid)

    response = await anon_client.post("/auth/logout")

    assert response.status_code == 200
    assert response.json() == {"redirect": "http://app.test/login"}
    assert await get_session(sid) is None
    cleared = response.headers["set-cookie"]
    assert cleared.startswith("qb_session=")
    assert "Max-Age=0" in cleared


async def test_post_without_the_cookie_ends_nobody_else(anon_client, fake_redis):
    """What a cross-site POST looks like to the server: SameSite=Lax withholds
    the cookie, so there is no session to end."""
    sid, _ = await create_session("user-1")

    response = await anon_client.post("/auth/logout")

    assert response.status_code == 200
    assert (await get_session(sid)).user_id == "user-1"
