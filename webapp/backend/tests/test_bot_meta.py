"""Tests for the GET /api/bot/meta version-handshake endpoint.

This is the backend half of the bot↔backend version handshake (issue #93).
The bot calls this endpoint once at startup to verify contract compatibility.
"""

from httpx import AsyncClient

from app.version import APP_VERSION, BOT_CONTRACT_VERSION


async def test_bot_meta_returns_versions(bot_client: AsyncClient):
    resp = await bot_client.get("/api/bot/meta")
    assert resp.status_code == 200
    body = resp.json()
    assert body == {
        "app_version": APP_VERSION,
        "bot_contract_version": BOT_CONTRACT_VERSION,
    }


async def test_bot_meta_contract_version_matches_constant(bot_client: AsyncClient):
    resp = await bot_client.get("/api/bot/meta")
    assert resp.status_code == 200
    assert resp.json()["bot_contract_version"] == BOT_CONTRACT_VERSION


async def test_bot_contract_version_is_expected_value():
    # A one-sided bump of the contract version should fail review: this pins the
    # backend's expected value so it must be updated deliberately (and, per the
    # cross-component rule, together with the bot's own constant).
    assert BOT_CONTRACT_VERSION == 1
