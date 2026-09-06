"""The active recording, remembered outside the process (#393).

``RecordingCog._active`` is a dict, so a restart used to erase every fact
needed to explain what had happened: the channel kept showing "🔴 Recording
started", no stop message ever arrived, and `/record stop` said no recording
was active. These cover the persisted copy that makes the explanation
possible, through a fake Redis rather than a mock, because "it round-trips"
is a claim about stored state.
"""

import json
from unittest.mock import AsyncMock

import pytest

from questboard_bot.services import recording_state
from questboard_bot.services.recording_state import (
    RECORDING_STATE_TTL_SECONDS,
    clear_active_recording,
    load_active_recording,
    load_all_active_recordings,
    recording_state_key,
    save_active_recording,
)

REDIS_URL = "redis://fake:6379/0"


class FakeRedis:
    """Just the five commands recording_state uses, with real semantics."""

    def __init__(self) -> None:
        self.values: dict[str, str] = {}
        self.ttls: dict[str, int] = {}
        self.closed = False

    async def set(self, key, value, ex=None):
        self.values[key] = value
        if ex is not None:
            self.ttls[key] = ex

    async def get(self, key):
        return self.values.get(key)

    async def delete(self, key):
        self.values.pop(key, None)

    async def scan_iter(self, match=None):
        prefix = (match or "*").rstrip("*")
        for key in list(self.values):
            if key.startswith(prefix):
                yield key

    async def aclose(self):
        self.closed = True


@pytest.fixture
def redis(monkeypatch):
    fake = FakeRedis()

    async def _client(_url):
        return fake

    monkeypatch.setattr(recording_state, "_client", _client)
    return fake


# ── Round trip ────────────────────────────────────────────────────────────────


async def test_a_saved_recording_can_be_read_back(redis):
    assert await save_active_recording(
        REDIS_URL,
        "guild-1",
        session_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        session_title="The Sunken Tower",
        channel_id="chan-9",
        started_at=1_700_000_000.0,
    )

    state = await load_active_recording(REDIS_URL, "guild-1")

    assert state["session_id"] == "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    assert state["session_title"] == "The Sunken Tower"
    assert state["channel_id"] == "chan-9"
    assert state["guild_id"] == "guild-1"
    assert state["started_at"] == 1_700_000_000.0


async def test_the_state_expires_eventually(redis):
    """A bot that never comes back must not leave a key behind for ever."""
    await save_active_recording(
        REDIS_URL, "guild-1", session_id="s", session_title="t", channel_id="c"
    )
    assert redis.ttls[recording_state_key("guild-1")] == RECORDING_STATE_TTL_SECONDS


async def test_started_at_defaults_to_wall_clock_not_monotonic(redis):
    """The next process reads this; monotonic time means nothing there."""
    await save_active_recording(
        REDIS_URL, "guild-1", session_id="s", session_title="t", channel_id="c"
    )
    state = await load_active_recording(REDIS_URL, "guild-1")
    assert state["started_at"] > 1_600_000_000  # a real epoch, not an uptime


async def test_clearing_forgets_it(redis):
    await save_active_recording(
        REDIS_URL, "guild-1", session_id="s", session_title="t", channel_id="c"
    )

    await clear_active_recording(REDIS_URL, "guild-1")

    assert await load_active_recording(REDIS_URL, "guild-1") is None


async def test_load_all_returns_every_guild(redis):
    for guild in ("guild-1", "guild-2"):
        await save_active_recording(
            REDIS_URL, guild, session_id="s", session_title="t", channel_id="c"
        )
    redis.values["qb:something:else"] = json.dumps({"session_id": "nope"})

    states = await load_all_active_recordings(REDIS_URL)

    assert sorted(s["guild_id"] for s in states) == ["guild-1", "guild-2"]


async def test_an_unreadable_entry_is_ignored_not_raised(redis):
    redis.values[recording_state_key("guild-1")] = "{not json"

    assert await load_active_recording(REDIS_URL, "guild-1") is None
    assert await load_all_active_recordings(REDIS_URL) == []


# ── Never at the cost of the recording ────────────────────────────────────────


async def test_no_redis_configured_is_a_silent_no_op(monkeypatch):
    called = AsyncMock()
    monkeypatch.setattr(recording_state, "_client", called)

    assert await save_active_recording(
        "", "guild-1", session_id="s", session_title="t", channel_id="c"
    ) is False
    assert await load_active_recording("", "guild-1") is None
    assert await load_all_active_recordings("") == []
    await clear_active_recording("", "guild-1")

    called.assert_not_called()


async def test_a_redis_failure_never_reaches_the_caller(monkeypatch):
    """A recording must not fail to start because Redis is down."""

    async def _boom(_url):
        raise ConnectionError("redis is down")

    monkeypatch.setattr(recording_state, "_client", _boom)

    assert await save_active_recording(
        REDIS_URL, "guild-1", session_id="s", session_title="t", channel_id="c"
    ) is False
    assert await load_active_recording(REDIS_URL, "guild-1") is None
    assert await load_all_active_recordings(REDIS_URL) == []
    await clear_active_recording(REDIS_URL, "guild-1")  # must not raise
