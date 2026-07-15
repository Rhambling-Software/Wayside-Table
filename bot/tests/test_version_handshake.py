"""Tests for the bot↔backend version handshake at startup (issue #93).

Exercises every branch of ``run_version_handshake`` by mocking the API
client's ``get_meta`` call:

* contract match, app match           → proceed (info)
* contract match, app differs         → proceed (warning)
* contract mismatch                   → SystemExit(1)
* backend 404 (no /meta endpoint)     → proceed (warning)
* backend unreachable (network error) → proceed (warning)
"""

from unittest.mock import AsyncMock

import httpx
import pytest

from questboard_bot.api_client import (
    BOT_CONTRACT_VERSION,
    BOT_EXPECTED_APP_VERSION,
    BotMeta,
)
from questboard_bot.main import run_version_handshake


def _api_returning(meta: BotMeta):
    api = AsyncMock()
    api.get_meta = AsyncMock(return_value=meta)
    return api


def _api_raising(exc: Exception):
    api = AsyncMock()
    api.get_meta = AsyncMock(side_effect=exc)
    return api


def _http_status_error(status_code: int) -> httpx.HTTPStatusError:
    request = httpx.Request("GET", "http://backend/api/bot/meta")
    response = httpx.Response(status_code, request=request)
    return httpx.HTTPStatusError(
        f"HTTP {status_code}", request=request, response=response
    )


# ── Contract match ────────────────────────────────────────────────────────────


async def test_handshake_contract_and_app_match_proceeds():
    api = _api_returning(
        BotMeta(
            app_version=BOT_EXPECTED_APP_VERSION,
            bot_contract_version=BOT_CONTRACT_VERSION,
        )
    )
    # Returns cleanly (no SystemExit) → bot proceeds.
    await run_version_handshake(api)
    api.get_meta.assert_awaited_once()


async def test_handshake_app_differs_but_contract_matches_proceeds(caplog):
    api = _api_returning(
        BotMeta(
            app_version="9.9.9",
            bot_contract_version=BOT_CONTRACT_VERSION,
        )
    )
    with caplog.at_level("WARNING"):
        await run_version_handshake(api)  # must NOT raise
    assert any("differs" in r.message for r in caplog.records)


# ── Contract mismatch → refuse to start ───────────────────────────────────────


async def test_handshake_contract_mismatch_exits_nonzero():
    api = _api_returning(
        BotMeta(
            app_version=BOT_EXPECTED_APP_VERSION,
            bot_contract_version=BOT_CONTRACT_VERSION + 1,
        )
    )
    with pytest.raises(SystemExit) as excinfo:
        await run_version_handshake(api)
    assert excinfo.value.code == 1


# ── Backwards compat: older backend without the endpoint ──────────────────────


async def test_handshake_404_proceeds(caplog):
    api = _api_raising(_http_status_error(404))
    with caplog.at_level("WARNING"):
        await run_version_handshake(api)  # must NOT raise
    assert any("predates" in r.message for r in caplog.records)


async def test_handshake_other_http_error_proceeds():
    api = _api_raising(_http_status_error(500))
    # Non-404 HTTP error is still non-fatal.
    await run_version_handshake(api)


# ── Backend unreachable ───────────────────────────────────────────────────────


async def test_handshake_network_error_proceeds():
    api = _api_raising(httpx.ConnectError("connection refused"))
    # A briefly unreachable backend must not make the bot un-startable.
    await run_version_handshake(api)


# ── Constant pinning (catches a one-sided bump in review) ─────────────────────


def test_bot_contract_version_is_expected_value():
    assert BOT_CONTRACT_VERSION == 1
