"""Tests for QuestBoardApiError and user_message_for (#373).

Every API call used to end in ``raise_for_status()`` and every cog caught a
bare ``Exception``, so the backend's own actionable sentence — "LLM endpoint
not configured. Set it in Admin → Bot Settings." — was replaced with "Could not
reach Quest Board right now" before anyone saw it.
"""

from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from questboard_bot.api_client import (
    API_UNREACHABLE,
    QuestBoardApiError,
    QuestBoardClient,
    VotingClosedError,
    user_message_for,
)


def _resp(status_code: int, json_data=None):
    resp = MagicMock()
    resp.status_code = status_code
    resp.json = MagicMock(return_value=json_data if json_data is not None else {})
    resp.request = MagicMock()
    return resp


@pytest.fixture
def http():
    return AsyncMock()


@pytest.fixture
def client(http):
    c = QuestBoardClient("https://questboard.example.com", "test-key")
    c._http = http
    return c


# ── The exception carries what the backend said ───────────────────────────────


async def test_error_response_raises_with_the_backend_detail(client, http):
    http.post.return_value = _resp(
        503, {"detail": "No LLM endpoint is set. An admin sets one in Admin → Bot Settings."}
    )

    with pytest.raises(QuestBoardApiError) as excinfo:
        await client.ask_question("123", "what happened?")

    assert excinfo.value.status_code == 503
    assert "Admin → Bot Settings" in excinfo.value.detail


async def test_a_body_without_a_detail_still_raises(client, http):
    http.post.return_value = _resp(500, {})

    with pytest.raises(QuestBoardApiError) as excinfo:
        await client.ask_question("123", "what happened?")

    assert excinfo.value.detail == ""


async def test_a_non_json_body_still_raises(client, http):
    resp = _resp(502)
    resp.json.side_effect = ValueError("not json")
    http.post.return_value = resp

    with pytest.raises(QuestBoardApiError):
        await client.ask_question("123", "what happened?")


async def test_it_is_still_an_httpx_status_error(client, http):
    """The startup handshake catches httpx.HTTPStatusError; it must keep working."""
    http.get.return_value = _resp(404, {"detail": "nope"})

    with pytest.raises(httpx.HTTPStatusError) as excinfo:
        await client.get_meta()

    assert excinfo.value.response.status_code == 404


async def test_success_does_not_raise(client, http):
    http.get.return_value = _resp(200, [])
    assert await client.get_guild_campaigns("123") == []


# ── A raise of the wrong shape (#522) ─────────────────────────────────────────


def test_the_response_argument_must_be_a_response():
    """Passing the detail where the response goes has to fail here.

    It used to produce status_code 0 and an empty detail, which
    user_message_for renders as the generic "could not reach Quest Board" —
    the bot announcing an outage because the bot got its own arguments wrong.
    """
    with pytest.raises(TypeError):
        QuestBoardApiError("Voting on this session is closed.")


def test_the_guard_names_the_type_that_was_raised():
    """A subclass must not report its parent's name in the message."""
    with pytest.raises(TypeError, match="VotingClosedError"):
        VotingClosedError("Voting on this session is closed.")


# ── What the user is shown ────────────────────────────────────────────────────


def test_a_4xx_detail_is_shown_verbatim():
    exc = QuestBoardApiError(_resp(404), "Quest Board can't find that session. Check the link and try again.")
    assert user_message_for(exc) == "Quest Board can't find that session. Check the link and try again."


def test_the_llm_not_configured_503_is_shown_verbatim():
    detail = "No LLM endpoint is set. An admin sets one in Admin → Bot Settings."
    exc = QuestBoardApiError(_resp(503), detail)
    assert user_message_for(exc) == detail


def test_a_500_falls_back_to_the_generic_message():
    exc = QuestBoardApiError(_resp(500), "Internal Server Error")
    assert user_message_for(exc) == API_UNREACHABLE


def test_a_network_error_falls_back_to_the_generic_message():
    assert user_message_for(httpx.ConnectError("no route")) == API_UNREACHABLE


def test_a_4xx_without_a_detail_falls_back():
    exc = QuestBoardApiError(_resp(400), "")
    assert user_message_for(exc) == API_UNREACHABLE


def test_the_caller_can_supply_its_own_fallback():
    assert (
        user_message_for(httpx.ConnectError("no route"), "Try later.") == "Try later."
    )
