"""A disk error or a lost voice connection must not spoil a recording (#1614)."""

import asyncio
import logging
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from questboard_bot.cogs.recording import PerUserPCMSink, RecordingCog, _recorded_seconds
from questboard_bot.services.recording_status import build_recording_status
from tests.test_capture_health import _rec
from tests.test_recording import (
    _REAL_PACKET,
    _FakeClock,
    _FakeDecoder,
    _make_sink,
    _packet,
    _speak,
    _speaker,
)

BPS = PerUserPCMSink.BYTES_PER_SECOND


class _FlakyFile:
    """A track file whose writes fail while ``failing``, after *partial* bytes."""

    def __init__(self, raw, partial=0):
        self._raw, self._partial, self.failing = raw, partial, True

    def write(self, data):
        if self.failing:
            if self._partial:
                self._raw.write(data[: self._partial])
                self._partial = 0
            raise OSError(28, "No space left on device")
        return self._raw.write(data)

    def __getattr__(self, name):
        return getattr(self._raw, name)


@pytest.fixture(autouse=True)
def fake_opus():
    with patch("questboard_bot.cogs.recording.discord.opus.Decoder", _FakeDecoder):
        yield


@pytest.fixture
def cog(bot):
    return RecordingCog(bot)


@pytest.fixture
def clock():
    return _FakeClock(0.0)


@pytest.fixture
def sink(tmp_path, clock):
    return _make_sink(tmp_path, clock)


def _break_disk(sink, uid, partial=0):
    flaky = _FlakyFile(sink._writers[uid], partial)
    sink._writers[uid] = flaky
    return flaky


async def _settle():
    for _ in range(20):
        await asyncio.sleep(0)


# ── The disk ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("partial", [0, 7, 8])
def test_recording_goes_on_after_a_disk_error_and_stays_aligned(sink, clock, partial):
    _speak(sink, 111, clock, 0.0, 5)
    disk = _break_disk(sink, 111, partial)
    _speak(sink, 111, clock, 5.0, 5)
    assert sink.not_saving()
    disk.failing = False
    _speak(sink, 111, clock, 60.0, 5)
    clock.t = 120.0
    sink.close(pad_to=120.0)

    data = Path(sink.audio_files[111]).read_bytes()
    assert len(data) == 120 * BPS
    # The speech after the error is where it was said, on whole samples.
    assert any(data[60 * BPS : int(60.1 * BPS)])
    assert not any(data[10 * BPS : 59 * BPS])
    assert sink.recorded_seconds(120) == 120


def test_a_track_that_cannot_be_opened_is_tried_again(sink, clock):
    with patch.object(PerUserPCMSink, "_open_writer", side_effect=OSError(28, "full")):
        sink.write(_speaker(111), _packet(_REAL_PACKET))
    assert sink.not_saving()
    _speak(sink, 111, clock, 1.0, 5)
    assert sink.bytes_written()[111] > 0


def test_a_disk_error_is_logged_once_per_spell(sink, clock, caplog):
    _speak(sink, 111, clock, 0.0, 1)
    _break_disk(sink, 111)
    with caplog.at_level(logging.ERROR):
        _speak(sink, 111, clock, 1.0, 50)
    assert len([r for r in caplog.records if "Could not save audio" in r.message]) == 1


def test_not_saving_clears_once_the_disk_takes_audio_again(sink, clock):
    _speak(sink, 111, clock, 0.0, 1)
    disk = _break_disk(sink, 111)
    _speak(sink, 111, clock, 1.0, 1)
    disk.failing = False
    _speak(sink, 111, clock, 1.1 + PerUserPCMSink.NOT_SAVING_SECONDS, 1)
    assert not sink.not_saving()


def test_a_disk_still_full_at_the_stop_reports_what_was_saved(sink, clock):
    _speak(sink, 111, clock, 0.0, 5)
    clock.t = 600.0
    _speak(sink, 111, clock, 600.0, 5)
    _break_disk(sink, 111)
    _speak(sink, 111, clock, 700.0, 5)
    clock.t = 7200.0
    sink.close(pad_to=7200.0)
    assert sink.recorded_seconds(7200) == 600


# ── The voice connection ──────────────────────────────────────────────────────


def test_a_dropped_recording_reports_what_it_captured(sink, clock):
    _speak(sink, 111, clock, 0.0, 5)
    clock.t = 1000.0
    sink.cleanup()  # what the receive library does when the connection is gone
    clock.t = 7200.0
    sink.write(_speaker(111), _packet(_REAL_PACKET))
    sink.close(pad_to=7200.0)
    assert sink.recorded_seconds(7200) == 1000
    assert Path(sink.audio_files[111]).stat().st_size == 1000 * BPS


def test_a_short_track_with_no_known_reason_is_still_reported_in_full(sink, clock):
    """The backend's timeline check must keep seeing it."""
    _speak(sink, 111, clock, 0.0, 5)
    clock.t = 7200.0
    sink.close(pad_to=7200.0)
    Path(sink.audio_files[111]).write_bytes(b"\0" * BPS)
    assert sink.recorded_seconds(7200) == 7200


@pytest.mark.parametrize("started_at", [0.0, 1234.567, 987654.321])
def test_a_normal_stop_reports_the_whole_duration(tmp_path, started_at):
    clk = _FakeClock(started_at)
    sink = PerUserPCMSink(tmp_path, "s", started_at=started_at, clock=clk)
    _speak(sink, 111, clk, started_at, 5)
    clk.t = started_at + 61.9
    sink.close(pad_to=61.0)
    assert sink.recorded_seconds(61) == 61


async def test_the_handoff_uses_the_covered_duration(cog, bot, channel, tmp_path, sink, clock):
    _speak(sink, 111, clock, 0.0, 50)
    clock.t = 100.0
    sink.cleanup()
    rec = _rec(tmp_path, sink)
    bot.api.post_audio_tracks = AsyncMock(return_value={})
    await cog._process(rec, channel, 7200)
    call = bot.api.post_audio_tracks.await_args
    assert 100 in [*call.args, *call.kwargs.values()]
    assert 7200 not in [*call.args, *call.kwargs.values()]


def test_a_stand_in_sink_changes_nothing(tmp_path):
    assert _recorded_seconds(_rec(tmp_path, MagicMock()), 90) == 90


# ── What the table is told ────────────────────────────────────────────────────


def test_the_live_status_says_when_nothing_is_saved(tmp_path, sink, clock):
    rec = _rec(tmp_path, sink)
    _speak(sink, 111, clock, 0.0, 1)
    assert "not_saving" not in build_recording_status(MagicMock(), rec)
    _break_disk(sink, 111)
    _speak(sink, 111, clock, 1.0, 1)
    assert build_recording_status(MagicMock(), rec)["not_saving"] is True


async def test_not_saving_is_posted_at_most_every_five_minutes(cog, tmp_path):
    rec = _rec(tmp_path, MagicMock())
    rec.text_channel = AsyncMock()
    cog._say_not_saving(rec)
    cog._say_not_saving(rec)
    await _settle()
    assert rec.text_channel.send.await_count == 1
    title = rec.text_channel.send.await_args.kwargs["embed"].title
    assert title.startswith("The recording isn't being saved")


@pytest.mark.parametrize("test_id", [None, "a-test"])
async def test_a_cut_off_recording_is_ended_and_handed_over(cog, tmp_path, sink, test_id):
    vc = MagicMock(disconnect=AsyncMock())
    rec = _rec(tmp_path, sink, voice_client=vc)
    rec.text_channel = AsyncMock()
    rec.test_id = test_id
    cog._active[12345] = rec
    sink.cleanup()
    with (
        patch.object(cog, "_publish_status", new_callable=AsyncMock),
        patch.object(cog, "_process", new_callable=AsyncMock) as process,
        patch.object(cog, "_process_test", new_callable=AsyncMock) as process_test,
    ):
        cog._start_status_publisher(12345)
        await _settle()
    assert 12345 not in cog._active
    assert (process_test if test_id else process).await_count == 1
    titles = [c.kwargs["embed"].title for c in rec.text_channel.send.await_args_list]
    if test_id:
        assert titles == []
    else:
        assert len(titles) == 1 and titles[0].startswith("Recording ended early")


async def test_a_normal_stop_is_not_called_cut_off(cog, tmp_path, sink):
    vc = MagicMock(disconnect=AsyncMock())
    vc.stop_listening.side_effect = sink.cleanup
    rec = _rec(tmp_path, sink, voice_client=vc)
    rec.text_channel = AsyncMock()
    cog._active[12345] = rec
    with (
        patch.object(cog, "_publish_status", new_callable=AsyncMock),
        patch.object(cog, "_process", new_callable=AsyncMock) as process,
    ):
        cog._start_status_publisher(12345)
        await _settle()
        await cog._stop_recording(12345, rec.text_channel)
        await _settle()
    assert process.await_count == 1
    rec.text_channel.send.assert_not_awaited()


async def test_a_bad_tick_does_not_stop_the_watch(cog, tmp_path, sink):
    rec = _rec(tmp_path, sink, voice_client=MagicMock(disconnect=AsyncMock()))
    rec.text_channel = AsyncMock()
    cog._active[12345] = rec
    real_sleep = asyncio.sleep

    async def no_wait(_seconds):
        sink.cleanup()  # the drop comes after the failed tick
        await real_sleep(0)

    with (
        patch("questboard_bot.cogs.recording.build_recording_status", side_effect=ValueError),
        patch("questboard_bot.cogs.recording.asyncio.sleep", no_wait),
        patch.object(cog, "_publish_status", new_callable=AsyncMock),
        patch.object(cog, "_process", new_callable=AsyncMock) as process,
    ):
        cog._start_status_publisher(12345)
        for _ in range(20):
            await real_sleep(0)
    assert process.await_count == 1
