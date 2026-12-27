"""The browser keeps its session cookie for as long as the session is used (#1729)."""

import pytest
from starlette.requests import HTTPConnection
from starlette.responses import Response

from app.auth.cookies import SESSION_COOKIE
from app.auth.session import create_session
from app.config import settings
from app.middleware.session_cookie import SessionCookieMiddleware, keep_signed_in
from tests.test_auth_logout import _FakeRedis


@pytest.fixture
def redis(monkeypatch):
    fake = _FakeRedis()
    monkeypatch.setattr("app.auth.session._redis", lambda: fake)
    monkeypatch.setattr(settings, "app_url", "https://app.test")
    return fake


async def test_a_signed_in_request_renews_the_cookie(anon_client, redis, gm_user):
    sid, _ = await create_session(str(gm_user.id))
    anon_client.cookies.set(SESSION_COOKIE, sid)

    response = await anon_client.get("/api/me")

    assert response.status_code == 200
    cookie = response.headers["set-cookie"]
    assert cookie.startswith(f"{SESSION_COOKIE}={sid};")
    assert f"Max-Age={settings.session_ttl_seconds}" in cookie
    assert "Path=/" in cookie
    assert "HttpOnly" in cookie
    assert "Secure" in cookie
    assert "samesite=lax" in cookie.lower()


async def test_an_error_for_a_signed_in_person_renews_it_too(
    anon_client, redis, gm_user
):
    sid, _ = await create_session(str(gm_user.id))
    anon_client.cookies.set(SESSION_COOKIE, sid)

    response = await anon_client.get(
        "/api/campaigns/00000000-0000-0000-0000-000000000000"
    )

    assert response.status_code in (403, 404)
    assert response.headers["set-cookie"].startswith(f"{SESSION_COOKIE}={sid};")


@pytest.mark.parametrize("cookie", [None, "no-such-session"])
async def test_a_request_without_a_live_session_sets_nothing(
    anon_client, redis, cookie
):
    if cookie:
        anon_client.cookies.set(SESSION_COOKIE, cookie)

    response = await anon_client.get("/api/me")

    assert response.status_code == 401
    assert "set-cookie" not in response.headers


async def _cookies_set(response: Response) -> list[str]:
    """The cookies on ``response``, sent for a request whose session was accepted."""

    async def app(scope, receive, send):
        keep_signed_in(HTTPConnection(scope), "sid-1")
        await response(scope, receive, send)

    sent = []

    async def send(message):
        sent.append(message)

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    scope = {"type": "http", "method": "GET", "path": "/", "headers": []}
    await SessionCookieMiddleware(app)(scope, receive, send)
    return [v.decode() for k, v in sent[0]["headers"] if k == b"set-cookie"]


async def test_a_response_that_ends_the_session_is_left_alone():
    response = Response()
    response.delete_cookie(SESSION_COOKIE)

    (cookie,) = await _cookies_set(response)

    assert "Max-Age=0" in cookie


async def test_a_response_a_shared_cache_may_keep_carries_no_cookie():
    response = Response(headers={"Cache-Control": "public, max-age=60"})

    assert await _cookies_set(response) == []


async def test_other_cookies_do_not_stop_the_renewal():
    response = Response()
    response.set_cookie("theme", "dark")

    assert len(await _cookies_set(response)) == 2
