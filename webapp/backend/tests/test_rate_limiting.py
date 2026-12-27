"""Tests for proxy-aware rate limiting."""

import uuid

from fastapi import Request
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.limiter import get_rate_limit_key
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
