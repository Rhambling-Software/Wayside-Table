"""A recording whose voice connection drops goes back; one taken out of the
channel ends (#1614, D411)."""

import asyncio
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from discord.ext import voice_recv

from questboard_bot.cogs.recording import PerUserPCMSink, RecordingCog
from questboard_bot.services import voice_link
from questboard_bot.services.recording_status import build_recording_status
from questboard_bot.utils.capture_health import LiveHealth
from tests.test_capture_health import _rec
from tests.test_recording import (
    _REAL_PACKET,
    _FakeClock,
    _FakeDecoder,
    _make_sink,
    _packet,
    _speaker,
)

GUILD = 12345
BPS = PerUserPCMSink.BYTES_PER_SECOND
real_sleep = asyncio.sleep


@pytest.fixture(autouse=True)
def fake_opus():
    with patch("questboard_bot.cogs.recording.discord.opus.Decoder", _FakeDecoder):
        yield


def _client(channel=None, connected=True, close_code=None):
    vc = MagicMock(disconnect=AsyncMock(), put_out=False, channel=channel)
    vc.is_connected.return_value = connected
    vc._connection.ws.ws.close_code = close_code
    return vc


@pytest.fixture
def clock():
    return _FakeClock(0.0)


@pytest.fixture
def table(bot, tmp_path, clock):
    """A running recording with its cog, channel and first connection."""
    channel = MagicMock(id=777, connect=AsyncMock())
    bot.get_channel = MagicMock(return_value=channel)
    vc = _client(channel)
    sink = _make_sink(tmp_path, clock)
    rec = _rec(tmp_path, sink, voice_client=vc)
    rec.started_at = time.monotonic() - 100
    rec.text_channel = AsyncMock()
    rec.chime = False
    rec.feed = voice_link.listen(vc, sink)
    cog = RecordingCog(bot)
    cog.REJOIN_WAITS = (0.0,)
    cog._active[GUILD] = rec
    return SimpleNamespace(
        cog=cog, rec=rec, vc=vc, sink=sink, channel=channel, clock=clock, bot=bot
    )


async def _run(table, turns=60, until=None):
    """Let the publisher and whatever it starts run, with no real waiting; or
    until ``until()`` holds, for at most 5 s."""

    async def no_wait(_seconds):
        await real_sleep(0)

    with (
        patch("questboard_bot.cogs.recording.asyncio.sleep", no_wait),
        patch.object(table.cog, "_publish_status", new_callable=AsyncMock),
        patch.object(table.cog, "_watch_keys") as keys,
        patch.object(table.cog, "_process", new_callable=AsyncMock) as process,
        patch.object(table.cog, "_process_test", new_callable=AsyncMock) as process_test,
    ):
        table.cog._start_status_publisher(GUILD)
        for _ in range(turns):
            await real_sleep(0)
        deadline = time.monotonic() + 5
        while until is not None and not until() and time.monotonic() < deadline:
            await real_sleep(0.005)
        for _ in range(turns):
            await real_sleep(0)
        task = table.cog._publish_tasks.get(GUILD)
        if task is not None:
            task.cancel()
        await real_sleep(0)
    return SimpleNamespace(keys=keys, process=process, process_test=process_test)


def _titles(rec):
    return [c.kwargs["embed"].title for c in rec.text_channel.send.await_args_list]


# ── Going back ────────────────────────────────────────────────────────────────


async def test_a_network_drop_goes_back_and_carries_on_in_the_same_tracks(table):
    old_feed = table.rec.feed
    table.clock.t = 1.0
    old_feed.write(_speaker(111), _packet(_REAL_PACKET))
    old_feed.cleanup()  # what the library does when its connection has gone
    new = table.channel.connect.return_value = _client(table.channel)

    ran = await _run(table)

    rec = table.rec
    assert table.cog._active[GUILD] is rec and rec.voice_client is new
    assert rec.lost_at is None and not table.sink.closed
    assert table.channel.connect.await_count == 1
    assert table.channel.connect.await_args.kwargs["cls"] is voice_link.RecordingVoiceClient
    table.vc.disconnect.assert_awaited()
    ran.process.assert_not_awaited()
    ran.keys.assert_called_once_with(rec)
    assert len(_titles(rec)) == 1 and _titles(rec)[0].startswith("Recording again")

    # The time away is silence, and what follows is where it was said.
    table.clock.t = 60.0
    old_feed.write(_speaker(111), _packet(_REAL_PACKET))  # a late one: dropped
    old_feed.cleanup()
    rec.feed.write(_speaker(111), _packet(_REAL_PACKET))
    table.sink.close(pad_to=70.0)
    data = Path(table.sink.audio_files[111]).read_bytes()
    assert len(data) == 70 * BPS
    assert not any(data[2 * BPS : 59 * BPS])
    assert any(data[59 * BPS : 61 * BPS])


async def test_it_keeps_trying_until_the_channel_takes_it(table):
    table.rec.feed.cleanup()
    new = _client(table.channel)
    table.channel.connect.side_effect = [TimeoutError(), OSError("no route"), new]
    await _run(table)
    assert table.rec.voice_client is new


async def test_it_waits_for_discord_itself_to_be_back(table):
    await table.cog.on_disconnect()
    table.vc.put_out = True  # a lost main connection can look like this
    table.rec.feed.cleanup()
    await _run(table)
    table.channel.connect.assert_not_awaited()
    assert table.cog._active[GUILD] is table.rec
    assert build_recording_status(MagicMock(), table.rec)["reconnecting"] is True

    new = table.channel.connect.return_value = _client(table.channel)
    await table.cog.on_resumed()
    await _run(table)
    assert table.rec.voice_client is new
    assert "reconnecting" not in build_recording_status(MagicMock(), table.rec)


@pytest.mark.parametrize("dead", [{"connected": False}, {"close_code": 1006}])
async def test_a_link_the_library_has_not_fixed_in_time_is_replaced(table, dead):
    """A dead link never closes its sink, so nothing else would notice."""
    old = table.rec.voice_client = _client(table.channel, **dead)
    table.channel.connect.return_value = _client(table.channel)
    await _run(table)
    assert table.rec.voice_client is old and table.rec.down_since is not None

    table.rec.down_since -= voice_link.OWN_RECONNECT_SECONDS
    await _run(table)
    assert table.rec.voice_client is table.channel.connect.return_value


async def test_a_link_the_library_fixes_itself_is_left_alone(table):
    table.vc.is_connected.return_value = False
    await _run(table)
    table.vc.is_connected.return_value = True
    await _run(table)
    assert table.rec.down_since is None and table.rec.lost_at is None
    table.channel.connect.assert_not_awaited()


async def test_a_link_that_keeps_dropping_does_not_fill_the_channel(table):
    for _ in range(3):
        table.rec.feed.cleanup()
        table.channel.connect.return_value = _client(table.channel)
        await _run(table)
    assert table.channel.connect.await_count == 3
    assert table.rec.voice_client is table.channel.connect.return_value
    assert len(_titles(table.rec)) == 1
    table.rec.rejoin_said_at -= table.cog.TROUBLE_EVERY_SECONDS
    table.rec.feed.cleanup()
    await _run(table)
    assert len(_titles(table.rec)) == 2


# ── Ending ────────────────────────────────────────────────────────────────────


async def test_taking_the_bot_out_of_the_channel_ends_the_recording(table):
    table.vc.put_out = True
    table.rec.feed.cleanup()
    ran = await _run(table)
    assert GUILD not in table.cog._active
    assert ran.process.await_count == 1
    table.channel.connect.assert_not_awaited()
    assert _titles(table.rec)[0].startswith("Recording ended early")


async def test_a_test_just_ends(table):
    table.rec.test_id = "a-test"
    table.rec.feed.cleanup()
    ran = await _run(table)
    assert ran.process_test.await_count == 1
    table.channel.connect.assert_not_awaited()


async def test_it_gives_up_in_the_end_and_reports_what_it_captured(table):
    table.clock.t = 1.0
    table.rec.feed.write(_speaker(111), _packet(_REAL_PACKET))
    table.rec.started_at = time.monotonic() - 5000
    table.rec.feed.cleanup()
    table.rec.feed.ended_at = table.rec.started_at + 4000
    table.channel.connect.side_effect = OSError("no route")
    with patch.object(RecordingCog, "REJOIN_FOR_SECONDS", 0.05):
        ran = await _run(table, until=lambda: GUILD not in table.cog._active)
    assert table.channel.connect.await_count > 1
    assert GUILD not in table.cog._active
    assert ran.process.await_count == 1
    assert table.sink.recorded_seconds(5000) == 4000


async def test_stopping_during_a_rejoin_lets_the_new_connection_go(table):
    new = _client(table.channel)

    async def connect(**_kw):
        await table.cog._stop_recording(GUILD, table.rec.text_channel)
        return new

    table.channel.connect.side_effect = connect
    table.rec.feed.cleanup()
    ran = await _run(table)
    assert ran.process.await_count == 1
    new.disconnect.assert_awaited()
    new.listen.assert_not_called()
    assert _titles(table.rec) == []


# ── The pieces ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("channel_id", "asked", "code", "put_out"),
    [
        (None, False, None, True),
        (None, False, 4014, True),
        (None, False, 1006, False),  # the link had already failed
        (None, True, None, False),  # the library reconnecting, or our own stop
        ("777", False, None, False),  # moved to another channel
    ],
)
async def test_who_ended_the_connection(channel_id, asked, code, put_out):
    vc = voice_link.RecordingVoiceClient.__new__(voice_link.RecordingVoiceClient)
    vc._connection = MagicMock(_expecting_disconnect=asked)
    vc._connection.ws.ws.close_code = code
    with patch.object(
        voice_recv.VoiceRecvClient, "on_voice_state_update", new_callable=AsyncMock
    ) as passed_on:
        await vc.on_voice_state_update({"channel_id": channel_id})
    assert vc.put_out is put_out
    passed_on.assert_awaited_once()


async def test_dropping_a_connection_stops_its_retries_and_never_raises():
    vc = _client()
    vc.disconnect.side_effect = RuntimeError("already gone")
    runner = vc._connection._runner = asyncio.create_task(real_sleep(3600))
    await voice_link.drop(vc)
    await real_sleep(0)
    assert runner.cancelled()


def test_the_live_check_starts_over_after_a_rejoin():
    now = _FakeClock(0.0)
    health = LiveHealth(clock=now)
    bad = {1: [2000, 1500]}
    assert health.check(bad, None)["damaged"] is True
    health.restart(bad)
    now.t = 2.0
    assert health.check(bad, None)["damaged"] is False
