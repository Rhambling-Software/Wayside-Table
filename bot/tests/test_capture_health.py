"""Whether the captured audio decoded (#1492 follow-up)."""

import json
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from questboard_bot import faces
from questboard_bot.cogs.recording import (
    CAPTURE_HEALTH_FILE,
    PerUserPCMSink,
    RecordingCog,
    _RecordingSession,
)
from questboard_bot.services.recording_status import build_recording_status
from questboard_bot.utils import capture_health
from questboard_bot.utils.capture_health import (
    DAMAGED_RATIO,
    MIN_PACKETS,
    LiveHealth,
    assess,
    receive_health,
)

SESSION_UUID = uuid.UUID("00000000-0000-0000-0000-000000000018")


@pytest.fixture
def cog(bot):
    return RecordingCog(bot)


# ── assess ────────────────────────────────────────────────────────────────────


def test_a_clean_recording_is_not_damaged():
    health = assess({1: [10_000, 3], 2: [8_000, 0]}, {"crypto_errors": 2, "dave_failures": 5})
    assert health["damaged"] is False
    assert health["damaged_speakers"] == []
    assert health["packets"] == 18_007
    assert health["undecodable"] == 10
    assert health["speakers"]["1"] == {"packets": 10_000, "undecodable": 3}


def test_session_18s_numbers_are_damaged():
    # The real stop log of session 18: about 40% per speaker (#1492).
    health = assess({1: [38_474, 15_765], 2: [126_130, 53_986]}, None)
    assert health["damaged"] is True
    assert health["damaged_speakers"] == ["1", "2"]
    assert 0.4 < health["undecodable_ratio"] < 0.43
    assert "receive" not in health


def test_one_speakers_broken_stream_is_enough():
    health = assess({1: [50_000, 0], 2: [2_000, 400]}, None)
    assert health["undecodable_ratio"] < DAMAGED_RATIO
    assert health["damaged"] is True
    assert health["damaged_speakers"] == ["2"]


def test_too_few_packets_to_judge():
    # Thirty packets at the join, half while DAVE keys settle: says nothing.
    health = assess({1: [30, 15]}, None)
    assert health["damaged"] is False


def test_receive_layer_losses_count_against_the_whole_recording():
    # The fail-safe fork turns an undecryptable packet into silence with no
    # speaker attached, so nobody's own counts move; the recording's do.
    health = assess(
        {1: [4_000, 0], 2: [4_000, 0]},
        {"decrypt_ok": 9_000, "crypto_errors": 0, "dave_failures": 2_000, "key_resyncs": 1},
    )
    assert health["damaged"] is True
    assert health["damaged_speakers"] == []
    assert health["receive"] == {
        "decrypt_ok": 9_000, "crypto_errors": 0, "key_resyncs": 1, "dave_failures": 2_000,
    }


def test_garbage_counters_do_not_raise():
    health = assess({1: [None, "x"]}, {"crypto_errors": "lots", "dave_failures": -4})
    assert health["damaged"] is False
    assert health["packets"] == 0


# ── receive_health ────────────────────────────────────────────────────────────


def test_receive_health_reads_the_readers_counters():
    vc = MagicMock()
    vc._reader.health.return_value = {"crypto_errors": 1}
    assert receive_health(vc) == {"crypto_errors": 1}


def test_receive_health_is_none_without_a_reader_or_counters():
    class Bare:
        pass

    assert receive_health(None) is None
    assert receive_health(Bare()) is None
    vc = MagicMock()
    vc._reader.health.side_effect = RuntimeError("torn down")
    assert receive_health(vc) is None
    vc._reader.health.side_effect = None
    vc._reader.health.return_value = "not a dict"
    assert receive_health(vc) is None


# ── LiveHealth ────────────────────────────────────────────────────────────────


class _Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def test_live_check_sees_audio_that_breaks_partway_through():
    clock = _Clock()
    live = LiveHealth(clock=clock)
    # Forty minutes of clean audio, sampled every two seconds.
    packets = 0
    for _ in range(1200):
        clock.now += 2
        packets += 100
        assert live.check({1: [packets, 0]}, None)["damaged"] is False
    # Then the keys change and nearly everything fails. Over the whole
    # recording that is a sliver; over the last minute it is all of it.
    errors = 0
    verdicts = []
    for _ in range(30):
        clock.now += 2
        packets += 100
        errors += 90
        verdicts.append(live.check({1: [packets, errors]}, None))
    assert verdicts[-1]["damaged"] is True
    assert verdicts[-1]["undecodable_ratio"] > 0.8
    assert errors / packets < DAMAGED_RATIO


def test_live_check_recovers_once_the_audio_does():
    clock = _Clock()
    live = LiveHealth(clock=clock)
    packets = errors = 0
    for _ in range(30):
        clock.now += 2
        packets += 100
        errors += 50
        live.check({1: [packets, errors]}, None)
    assert live.check({1: [packets, errors]}, None)["damaged"] is True
    for _ in range(40):
        clock.now += 2
        packets += 100
        result = live.check({1: [packets, errors]}, None)
    assert result["damaged"] is False


def test_live_check_needs_enough_packets():
    clock = _Clock()
    live = LiveHealth(clock=clock)
    assert live.check({1: [MIN_PACKETS - 1, MIN_PACKETS - 1]}, None)["damaged"] is False


def test_live_window_stays_bounded():
    clock = _Clock()
    live = LiveHealth(clock=clock)
    for i in range(5000):
        clock.now += 2
        live.check({1: [i * 100, 0]}, None)
    assert len(live._samples) <= capture_health.LIVE_WINDOW_SECONDS / 2 + 2


# ── The sink's counters ───────────────────────────────────────────────────────


def test_sink_packet_stats_are_copies(tmp_path):
    sink = PerUserPCMSink(tmp_path, SESSION_UUID)
    sink._stats[7] = [10, 2, True]
    stats = sink.packet_stats()
    assert stats == {7: [10, 2]}
    stats[7][0] = 999
    assert sink._stats[7][0] == 10


# ── The live payload ──────────────────────────────────────────────────────────


def _rec(tmp_path, sink, voice_client=None):
    return _RecordingSession(
        session_id=SESSION_UUID,
        session_title="Session 18",
        campaign_name="Camp",
        game_system=None,
        guild_id="12345",
        channel_id="99999",
        voice_client=voice_client or MagicMock(),
        sink=sink,
        text_channel=MagicMock(),
        audio_dir=tmp_path,
        started_at=0.0,
    )


def test_live_status_carries_audio_health(tmp_path):
    sink = PerUserPCMSink(tmp_path, SESSION_UUID)
    sink._stats[1] = [2_000, 900, True]
    payload = build_recording_status(MagicMock(), _rec(tmp_path, sink))
    assert payload["audio_health"]["damaged"] is True
    json.dumps(payload)


def test_live_status_says_nothing_when_it_cannot_tell(tmp_path):
    # A mock sink, as most of the cog's tests build: no key rather than a
    # clean bill nobody measured.
    payload = build_recording_status(MagicMock(), _rec(tmp_path, MagicMock()))
    assert "audio_health" not in payload


# ── The post ──────────────────────────────────────────────────────────────────


def test_saved_post_unchanged_when_the_audio_decoded():
    embed = faces.recording_saved("Session 18", 3, 600)
    assert embed.color.value == faces.TONES["good"]
    assert not any(f.name == "Check the audio" for f in embed.fields)


def test_saved_post_names_whose_audio_broke():
    embed = faces.recording_saved("Session 18", 3, 600, damaged=["Dana", "Priya"])
    assert embed.color.value == faces.TONES["warn"]
    field = next(f for f in embed.fields if f.name == "Check the audio")
    assert field.value.startswith("Much of Dana and Priya's audio didn't come through clearly")
    assert "Test the bot" in field.value


def test_saved_post_when_the_whole_recording_broke():
    embed = faces.recording_saved("Session 18", 3, 600, damaged=[])
    field = next(f for f in embed.fields if f.name == "Check the audio")
    assert field.value.startswith("Much of this recording didn't come through clearly")


def test_damaged_names_are_plain():
    sentence = faces.damaged_audio_sentence(["<@123> **Dana**"])
    assert "<@" not in sentence and "**" not in sentence
    assert "Dana" in sentence


# ── The stop ──────────────────────────────────────────────────────────────────


async def test_process_warns_and_keeps_the_verdict_beside_the_audio(cog, bot, channel, tmp_path):
    raw = tmp_path / f"{SESSION_UUID}_123456_raw.16k-mono.s16le"
    raw.write_bytes(b"\x00\x00" * 16_000)
    sink = MagicMock()
    sink.audio_files = {123456: raw}
    sink.speech_bytes_written = MagicMock(return_value={123456: 1_920_000})
    sink.packet_stats = MagicMock(return_value={123456: [38_474, 15_765]})
    rec = _rec(tmp_path, sink)

    async def fake_finalise(raw_track, out_wav):
        out_wav.write_bytes(b"RIFF")

    with patch("questboard_bot.cogs.recording.finalise_raw_track", side_effect=fake_finalise):
        await cog._process(rec, channel, 120)

    health = json.loads((tmp_path / str(SESSION_UUID) / CAPTURE_HEALTH_FILE).read_text())
    assert health["damaged"] is True
    assert health["damaged_speakers"] == ["123456"]
    embed = channel.send.call_args.kwargs["embed"]
    assert embed.title.startswith("Recording saved")
    assert any(f.name == "Check the audio" for f in embed.fields)


async def test_stop_reads_the_receive_counters_before_tearing_down(cog, tmp_path):
    vc = MagicMock()
    vc.disconnect = AsyncMock()
    order = []
    vc._reader.health.side_effect = lambda: order.append("health") or {"dave_failures": 3}
    vc.stop_listening.side_effect = lambda: order.append("stop")
    rec = _rec(tmp_path, MagicMock(), voice_client=vc)
    cog._active[12345] = rec
    with patch.object(cog, "_process", new_callable=AsyncMock):
        await cog._stop_recording(12345, MagicMock())
    assert order.index("health") < order.index("stop")
    assert rec.receive_at_stop == {"dave_failures": 3}


async def test_test_handoff_carries_the_verdict(cog, bot, channel, tmp_path):
    test_id = uuid.uuid4()
    test_dir = tmp_path / "tests" / str(test_id)
    test_dir.mkdir(parents=True)
    raw = test_dir / f"{test_id}_7_raw.16k-mono.s16le"
    raw.write_bytes(b"\x00\x00" * 16_000)
    sink = MagicMock()
    sink.audio_files = {7: raw}
    sink.speech_bytes_written = MagicMock(return_value={7: 320_000})
    sink.packet_stats = MagicMock(return_value={7: [1_500, 600]})
    rec = _rec(test_dir, sink)
    rec.session_id = None
    rec.test_id = test_id
    rec.test_seconds = 30
    bot.api.post_recording_test_audio = AsyncMock(return_value={})

    async def fake_finalise(raw_track, out_wav):
        out_wav.write_bytes(b"RIFF")

    with patch("questboard_bot.cogs.recording.finalise_raw_track", side_effect=fake_finalise):
        await cog._process_test(rec, channel, 30)

    capture = bot.api.post_recording_test_audio.call_args.kwargs["capture"]
    assert capture["damaged"] is True
    assert capture["damaged_speakers"] == ["7"]


def test_capture_health_file_is_hidden_from_speaker_globs():
    assert Path(CAPTURE_HEALTH_FILE).name.startswith(".")
