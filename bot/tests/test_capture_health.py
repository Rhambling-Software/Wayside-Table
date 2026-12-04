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
    sink._settled[7] = [10, 2]
    stats = sink.packet_stats()
    assert stats == {7: [10, 2]}
    stats[7][0] = 999
    assert sink._settled[7][0] == 10


def test_a_speakers_first_packets_are_not_judged(tmp_path):
    """The join's failures (54 of 529 on a healthy prod test, 2026-12-04)
    land in each speaker's first packets, which the check leaves out."""
    import discord

    sink = PerUserPCMSink(tmp_path, SESSION_UUID)
    user = MagicMock(spec=discord.Member)
    user.id = 7
    garbage = MagicMock()
    garbage.opus = b"\xff" * 40
    garbage.packet.ssrc = 1
    class _Refuses:
        """No libopus on the CI runner: a decoder that refuses everything."""

        def decode(self, data, fec=False):
            # OpusError's own __init__ asks libopus for the message.
            raise discord.opus.OpusError.__new__(discord.opus.OpusError)

        @staticmethod
        def packet_get_nb_frames(data):
            return 1

        @staticmethod
        def packet_get_samples_per_frame(data):
            return 960

    with patch("questboard_bot.cogs.recording.discord.opus.Decoder", _Refuses):
        for _ in range(capture_health.SETTLE_PACKETS):
            sink.write(user, garbage)
        assert sink._stats[7][1] > 0  # the decoder did refuse them
        assert sink.packet_stats()[7] == [0, 0]
        sink.write(user, garbage)
        assert sink.packet_stats()[7] == [1, 1]
    sink.close()


def test_the_receive_layers_join_is_subtracted():
    baseline = {"decrypt_ok": 100, "dave_failures": 900, "crypto_errors": 0}
    later = {"decrypt_ok": 5_100, "dave_failures": 950, "crypto_errors": 0}
    clean = assess({1: [5_000, 0]}, later, baseline=baseline)
    assert clean["damaged"] is False
    assert clean["receive"]["dave_failures"] == 50


def test_live_check_takes_its_baseline_once_settled():
    clock = _Clock()
    live = LiveHealth(clock=clock)
    live.check({}, {"dave_failures": 900})
    assert live.receive_baseline is None
    clock.now += capture_health.SETTLE_SECONDS
    live.check({}, {"dave_failures": 950})
    assert live.receive_baseline == {"dave_failures": 950}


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
    sink._settled[1] = [2_000, 900]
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


# ── The chimes (#1502) ────────────────────────────────────────────────────────


def test_the_tones_are_whole_frames_and_quiet():
    from questboard_bot.utils import chime

    for pcm in (chime.ready_pcm(), chime.stopped_pcm(), chime.trouble_pcm()):
        assert len(pcm) % 3_840 == 0
        import numpy as np

        samples = np.frombuffer(pcm, dtype="<i2")
        assert 0 < np.abs(samples).max() <= 32767 * chime.GAIN * 1.3 + 1
        assert samples[0] == 0 and samples[-1] == 0  # no click at either end
    assert chime.ready_pcm() != chime.stopped_pcm()


def test_keys_ready_reads_can_encrypt():
    from types import SimpleNamespace

    from questboard_bot.utils import chime

    assert chime.keys_ready(SimpleNamespace(_connection=SimpleNamespace(can_encrypt=True)))
    assert not chime.keys_ready(SimpleNamespace(_connection=SimpleNamespace(can_encrypt=False)))
    assert not chime.keys_ready(SimpleNamespace())


async def test_wait_for_keys_gives_up():
    from types import SimpleNamespace

    from questboard_bot.utils import chime

    vc = SimpleNamespace(_connection=SimpleNamespace(can_encrypt=False))
    assert await chime.wait_for_keys(vc, timeout=0.05, poll=0.01) is False
    vc._connection.can_encrypt = True
    assert await chime.wait_for_keys(vc, timeout=0.05, poll=0.01) is True


async def test_play_never_raises_and_skips_when_busy():
    from questboard_bot.utils import chime

    vc = MagicMock()
    vc.is_connected.return_value = True
    vc.is_playing.return_value = True
    assert await chime.play(vc, chime.ready_pcm()) is False
    vc.is_playing.return_value = False
    vc.play.side_effect = RuntimeError("no Speak permission")
    assert await chime.play(vc, chime.ready_pcm()) is False


async def test_play_waits_for_the_tone_to_finish():
    from questboard_bot.utils import chime

    vc = MagicMock()
    vc.is_connected.return_value = True
    vc.is_playing.return_value = False
    vc.play.side_effect = lambda source, after: after(None)
    assert await chime.play(vc, chime.ready_pcm()) is True


def _keyed_rec(tmp_path, can_encrypt: bool):
    from types import SimpleNamespace

    vc = MagicMock()
    vc._connection = SimpleNamespace(can_encrypt=can_encrypt)
    rec = _rec(tmp_path, MagicMock(), voice_client=vc)
    rec.text_channel = AsyncMock()
    return rec


async def test_ready_chime_plays_once_the_keys_come(cog, tmp_path):
    rec = _keyed_rec(tmp_path, True)
    cog._active[12345] = rec
    with patch("questboard_bot.cogs.recording.chime.play", new_callable=AsyncMock) as played:
        await cog._when_keys_arrive(rec)
    assert rec.keys_ok is True
    played.assert_awaited_once()
    rec.text_channel.send.assert_not_awaited()


async def test_no_chime_when_the_campaign_turned_it_off(cog, tmp_path):
    rec = _keyed_rec(tmp_path, True)
    rec.chime = False
    cog._active[12345] = rec
    with patch("questboard_bot.cogs.recording.chime.play", new_callable=AsyncMock) as played:
        await cog._when_keys_arrive(rec)
    assert rec.keys_ok is True
    played.assert_not_awaited()


async def test_late_keys_are_said_in_text_and_the_chime_still_comes(cog, tmp_path):
    rec = _keyed_rec(tmp_path, False)
    cog._active[12345] = rec

    async def keys_arrive(seconds):
        rec.voice_client._connection.can_encrypt = True

    with patch("questboard_bot.cogs.recording.chime.wait_for_keys", AsyncMock(return_value=False)), \
            patch("questboard_bot.cogs.recording.asyncio.sleep", side_effect=keys_arrive), \
            patch("questboard_bot.cogs.recording.chime.play", new_callable=AsyncMock) as played:
        await cog._when_keys_arrive(rec)

    embed = rec.text_channel.send.await_args.kwargs["embed"]
    assert embed.title.startswith("Not hearing the voice channel yet")
    assert rec.keys_ok is True
    played.assert_awaited_once()


async def test_trouble_is_said_at_most_every_five_minutes(cog, tmp_path):
    import asyncio

    rec = _keyed_rec(tmp_path, True)
    with patch("questboard_bot.cogs.recording.chime.play", new_callable=AsyncMock) as played:
        cog._sound_trouble(rec)
        cog._sound_trouble(rec)
        for _ in range(5):
            await asyncio.sleep(0)
    assert rec.text_channel.send.await_count == 1
    assert played.await_count == 1
    embed = rec.text_channel.send.await_args.kwargs["embed"]
    assert embed.title.startswith("The audio isn't coming through clearly")


async def test_stop_plays_the_falling_chime_only_with_keys(cog, tmp_path):
    rec = _keyed_rec(tmp_path, True)
    rec.voice_client.disconnect = AsyncMock()
    rec.keys_ok = True
    cog._active[12345] = rec
    with patch("questboard_bot.cogs.recording.chime.play", new_callable=AsyncMock) as played, \
            patch.object(cog, "_process", new_callable=AsyncMock):
        await cog._stop_recording(12345, MagicMock())
    played.assert_awaited_once()
