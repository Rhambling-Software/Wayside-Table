"""Tests for proxy-aware rate limiting."""

import uuid
from types import SimpleNamespace

import pytest
from fastapi import Request
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.limiter import get_rate_limit_key, limiter
from app.models.campaign import Campaign


def _build_request(client_host: str, forwarded_for: str | None = None) -> Request:
    headers: list[tuple[bytes, bytes]] = []
    if forwarded_for is not None:
        headers.append((b"x-forwarded-for", forwarded_for.encode()))
    scope = {
        "type": "http",
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/",
        "raw_path": b"/",
        "query_string": b"",
        "headers": headers,
        "client": (client_host, 12345),
        "server": ("testserver", 80),
    }
    return Request(scope)


def test_rate_limit_key_trusts_forwarded_for_from_private_proxy():
    request = _build_request("172.18.0.10", "198.51.100.10, 172.18.0.10")
    assert get_rate_limit_key(request) == "198.51.100.10"


def test_a_client_cant_pick_its_own_bucket_by_writing_forwarded_for():
    """nginx appends the address it saw; whatever the client wrote sits to
    its left and is ignored (#1552)."""
    # Public addresses: Python counts the documentation ranges as private.
    request = _build_request("172.18.0.10", "1.2.3.4, 9.9.9.9")
    assert get_rate_limit_key(request) == "9.9.9.9"
    request = _build_request("172.18.0.10", "5.6.7.8, 9.9.9.9, 172.18.0.2")
    assert get_rate_limit_key(request) == "9.9.9.9"


def test_a_lan_request_uses_the_first_forwarded_address():
    request = _build_request("172.18.0.10", "10.1.1.50, 172.18.0.2")
    assert get_rate_limit_key(request) == "10.1.1.50"


def test_a_forwarded_entry_that_is_not_an_address_is_skipped():
    request = _build_request("172.18.0.10", "9.9.9.9, anything-at-all, 172.18.0.2")
    assert get_rate_limit_key(request) == "9.9.9.9"
    # Nothing left to go by: the peer itself.
    request = _build_request("172.18.0.10", "one, two")
    assert get_rate_limit_key(request) == "172.18.0.10"


def test_an_ipv6_network_is_one_source():
    """Whoever has one has 2^64 addresses to ask from."""
    keys = {
        get_rate_limit_key(_build_request(f"2a02:6b8:b010:9020::{end}", ""))
        for end in ("1", "beef")
    }
    assert keys == {"2a02:6b8:b010:9020::/64"}
    other = _build_request("2a02:6b8:b010:9021::1", "")
    assert get_rate_limit_key(other) not in keys


def test_rate_limit_key_ignores_forwarded_for_from_public_peer():
    request = _build_request("8.8.8.8", "203.0.113.99")
    assert get_rate_limit_key(request) == "8.8.8.8"


async def test_public_analytics_rate_limited(
    anon_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
):
    campaign.analytics_share_token = f"share-{uuid.uuid4()}"
    await db.flush()

    headers = {"X-Forwarded-For": "198.51.100.77"}
    for _ in range(30):
        resp = await anon_client.get(
            f"/public/analytics/{campaign.analytics_share_token}",
            headers=headers,
        )
        assert resp.status_code == 200

    resp = await anon_client.get(
        f"/public/analytics/{campaign.analytics_share_token}",
        headers=headers,
    )
    assert resp.status_code == 429


async def test_searches_are_counted_for_each_person(
    gm_client: AsyncClient, campaign: Campaign
):
    """Over every search there is, whatever address they come from (#1149)."""
    urls = [f"/api/campaigns/{campaign.id}/{path}?q=mill" for path in SEARCH_PATHS]
    for n in range(120):
        answer = await gm_client.get(
            urls[n % 2], headers={"X-Forwarded-For": f"198.51.100.{n}"}
        )
        assert answer.status_code == 200, answer.text
    answer = await gm_client.get(urls[0])
    assert answer.status_code == 429
    assert answer.json() == {"detail": "Too many tries. Try again in a minute."}
    assert 1 <= int(answer.headers["Retry-After"]) <= 60
    # The other kinds have counts of their own.
    answer = await gm_client.post(f"/api/campaigns/{campaign.id}/storyline/append")
    assert answer.status_code != 429


SEARCH_PATHS = ("search-all", "search")


async def test_another_person_has_a_count_of_their_own(
    gm_user, player_user, monkeypatch
):
    from fastapi import HTTPException

    from app.auth import limits

    count = limits._limit("test", "2/minute").dependency
    request = _build_request("203.0.113.9")
    request.scope["app"] = SimpleNamespace(state=SimpleNamespace(limiter=limiter))
    for person in (gm_user, gm_user, player_user, player_user):
        await count(request, person)
    with pytest.raises(HTTPException) as no:
        await count(request, gm_user)
    assert no.value.status_code == 429
    monkeypatch.setattr(limiter, "enabled", False)
    await count(request, gm_user)


def test_what_is_limited_for_each_person():
    """A route that sends a file, fetches one or starts AI work says so here."""
    from app.auth import limits
    from app.main import app

    kinds = {
        getattr(limits, name): name for name in ("UPLOADS", "FETCHES", "AI", "SEARCHES")
    }
    has = dict.fromkeys(kinds.values(), 0)

    def look(routes):
        for route in routes:
            if inner := getattr(route, "original_router", None):
                look(inner.routes)
            for dependency in getattr(route, "dependencies", []):
                if dependency in kinds:
                    has[kinds[dependency]] += 1

    look(app.routes)
    assert has == {"UPLOADS": 8, "FETCHES": 3, "AI": 23, "SEARCHES": 3}
