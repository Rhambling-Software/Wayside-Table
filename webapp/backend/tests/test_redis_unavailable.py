"""A moment without Redis is a 503 that says to try again, never a 500 or a
401 (#1326).

The #1246 live check restarted Redis under signed-in traffic: for about a third
of a second the session read raised ``redis.exceptions.ConnectionError`` and
every request in that window was an unhandled 500. A 401 would be worse — it
would sign people out of a session Redis still holds.
"""

from __future__ import annotations

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError


@pytest.mark.parametrize("error", [RedisConnectionError, RedisTimeoutError])
async def test_a_redis_blip_on_the_session_read_is_a_503_to_try_again(
    anon_client, monkeypatch, error
):
    async def unreachable(_token):
        raise error("Error 111 connecting to redis:6379. Connection refused.")

    monkeypatch.setattr("app.auth.dependencies.get_session", unreachable)
    anon_client.cookies.set("qb_session", "a-session-redis-still-holds")

    response = await anon_client.get("/api/me")

    assert response.status_code == 503
    assert response.headers["retry-after"] == "2"
    assert response.json() == {
        "detail": "Wayside Table is briefly unavailable. Try again in a moment."
    }
    # No internals leak into the answer.
    assert "redis" not in response.text.lower()
