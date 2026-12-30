"""One session recorded more than once, with a crash in between (#1613).

Raw tracks were named by session and speaker only, and recovery judged them by
session. So a second take could truncate the first one's surviving tracks, be
converted over its WAVs, or be deleted because the backend already had the
first. Every test here is about which bytes are still on disk afterwards.
"""

import json
import os
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from questboard_bot.cogs.recording import (
    HANDOFF_MARKER,
    RECORDING_MANIFEST,
    PerUserPCMSink,
    announce_interrupted_recordings,
    fresh_take_dir,
    group_raw_tracks,
    read_recording_manifest,
    recover_interrupted_recordings,
)
from tests.test_recording import _FakeClock, _FakeDecoder, _make_sink, _speak
from tests.test_recording_recovery import SESSION_ID, _Api, _Bot, _raw, _wav
from tests.test_recording_restart import _said, _state

TAKE_1 = "11111111"
TAKE_2 = "22222222"


def _take_raw(tmp_path: Path, take: str, user_id: str, seconds: float) -> Path:
    f = tmp_path / f"{SESSION_ID}_{take}_{user_id}_raw{PerUserPCMSink.RAW_SUFFIX}"
    f.write_bytes(b"\x01\x02" * int(seconds * PerUserPCMSink.BYTES_PER_SECOND / 2))
    return f


def _take_dir(tmp_path: Path, name: str = SESSION_ID, **manifest) -> Path:
    d = tmp_path / name
    d.mkdir()
    (d / RECORDING_MANIFEST).write_text(
        json.dumps({"session_id": SESSION_ID, "handed_off": False, **manifest})
    )
    return d


def _hand_off(d: Path) -> None:
    (d / HANDOFF_MARKER).write_text(SESSION_ID)


async def _recover(tmp_path, api=None):
    api = api or _Api()
    counts = await recover_interrupted_recordings(_Bot(api), str(tmp_path))
    return api, counts


# ── Capture ──────────────────────────────────────────────────────────────────


async def test_recording_a_session_again_keeps_the_interrupted_tracks(tmp_path):
    """The new sink used to open, and empty, the crashed one's files."""
    before = {}
    with patch("questboard_bot.cogs.recording.SpeechDecoder", _FakeDecoder):
        for _ in range(2):
            clock = _FakeClock(0.0)
            sink = _make_sink(tmp_path, clock)
            _speak(sink, 111, clock, 0.0, 5)
            sink.close(pad_to=1.0)
            for path, data in before.items():
                assert path.read_bytes() == data
            before = {p: p.read_bytes() for p in tmp_path.glob("*_raw*")}

    assert len(before) == 2
    assert len(group_raw_tracks(tmp_path)) == 2, "two clocks must never be merged"


# ── Recovery ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("old_names", [True, False])
async def test_a_second_take_is_sent_when_the_backend_has_the_first(
    tmp_path, old_names
):
    first = _take_dir(tmp_path, **({} if old_names else {"take_id": TAKE_1}))
    kept = _wav(first / "111.wav", 60)
    _hand_off(first)
    raw = (
        _raw(tmp_path, "111", 120)
        if old_names
        else _take_raw(tmp_path, TAKE_2, "111", 120)
    )

    api, counts = await _recover(tmp_path)

    assert counts["recovered"] == 1
    [post] = api.posts
    assert post["session_dir"] == str(tmp_path / f"{SESSION_ID}-take2")
    assert post["duration_seconds"] == 120
    assert (first / "111.wav").read_bytes() == kept
    assert not raw.exists(), "released once the backend has it"


@pytest.mark.parametrize("old_names", [True, False])
async def test_a_second_take_does_not_replace_an_unsent_first(tmp_path, old_names):
    first = _take_dir(
        tmp_path, retry=True, **({} if old_names else {"take_id": TAKE_1})
    )
    kept = _wav(first / "111.wav", 60)
    if old_names:
        _raw(tmp_path, "111", 120)
    else:
        _take_raw(tmp_path, TAKE_2, "111", 120)

    api, _ = await _recover(tmp_path)

    assert (first / "111.wav").read_bytes() == kept
    assert api.posts[0]["session_dir"].endswith("-take2")


async def test_old_tracks_never_replace_a_longer_wav_in_a_half_converted_take(
    tmp_path,
):
    first = _take_dir(
        tmp_path, retry=False, last_error="conversion did not finish; kept"
    )
    kept = _wav(first / "111.wav", 120)
    _raw(tmp_path, "111", 60)

    await _recover(tmp_path)

    assert (first / "111.wav").read_bytes() == kept


async def test_a_half_converted_second_take_is_finished_in_its_own_directory(
    tmp_path,
):
    first = _take_dir(tmp_path, take_id=TAKE_1)
    _wav(first / "111.wav", 60)
    _hand_off(first)
    second = _take_dir(
        tmp_path,
        f"{SESSION_ID}-take2",
        take_id=TAKE_2,
        retry=False,
        last_error="conversion did not finish; kept",
        duration_seconds=300,
    )
    _wav(second / "111.wav", 300)
    _take_raw(tmp_path, TAKE_2, "222", 30)

    api, _ = await _recover(tmp_path)

    [post] = api.posts
    assert post["session_dir"] == str(second)
    assert post["duration_seconds"] == 300
    assert {p.name for p in second.glob("*.wav")} == {"111.wav", "222.wav"}
    # Nobody wrote 111's name down before the crash, so recovery has to.
    assert set(json.loads((second / "speakers.json").read_text())) == {"111", "222"}
    assert not (tmp_path / f"{SESSION_ID}-take3").exists()


async def test_two_interrupted_takes_are_sent_separately_oldest_first(tmp_path):
    # Names sort the other way round, so only the times can give this order.
    older = _take_raw(tmp_path, TAKE_2, "111", 60)
    newer = _take_raw(tmp_path, TAKE_1, "111", 90)
    os.utime(older, (1_000, 1_000))
    os.utime(newer, (2_000, 2_000))

    api, counts = await _recover(tmp_path)

    assert counts == {"sessions": 2, "recovered": 2, "failed": 0}
    assert [p["duration_seconds"] for p in api.posts] == [60, 90]
    assert len({p["session_dir"] for p in api.posts}) == 2


async def test_a_sent_take_keeps_a_track_it_has_no_copy_of(tmp_path):
    sent = _take_dir(tmp_path, take_id=TAKE_1)
    _wav(sent / "111.wav", 60)
    _hand_off(sent)
    copied = _take_raw(tmp_path, TAKE_1, "111", 60)
    missing = _take_raw(tmp_path, TAKE_1, "222", 60)
    silent = _take_raw(tmp_path, TAKE_1, "333", 0.1)

    api, _ = await _recover(tmp_path)

    assert api.posts == []
    assert (copied.exists(), missing.exists(), silent.exists()) == (False, True, False)


async def test_a_wav_cut_off_by_a_crash_is_not_a_copy(tmp_path):
    """Its header can promise more than was ever written."""
    sent = _take_dir(tmp_path, take_id=TAKE_1)
    whole = _wav(sent / "111.wav", 20)
    (sent / "111.wav").write_bytes(whole[: len(whole) // 2])
    _hand_off(sent)
    raw = _take_raw(tmp_path, TAKE_1, "111", 20)

    await _recover(tmp_path)

    assert raw.exists()


def test_a_fresh_take_never_lands_in_a_directory_in_use(tmp_path):
    assert fresh_take_dir(tmp_path, SESSION_ID).name == SESSION_ID
    d = _take_dir(tmp_path)
    assert fresh_take_dir(tmp_path, SESSION_ID).name == f"{SESSION_ID}-take2"
    (tmp_path / f"{SESSION_ID}-take2").mkdir()
    assert fresh_take_dir(tmp_path, SESSION_ID).name == f"{SESSION_ID}-take3"
    assert read_recording_manifest(d) is not None


# ── What the channel is told ─────────────────────────────────────────────────


async def _announce(bot, channel, tmp_path):
    bot.settings.redis_url = "redis://fake:6379/0"
    bot.settings.audio_temp_dir = str(tmp_path)
    bot.get_channel = MagicMock(return_value=channel)
    with patch(
        "questboard_bot.cogs.recording.load_all_active_recordings",
        AsyncMock(return_value=[_state(take_id=TAKE_2)]),
    ), patch("questboard_bot.cogs.recording.clear_active_recording", AsyncMock()):
        await announce_interrupted_recordings(bot, str(tmp_path))
    return _said(channel.send.call_args)


async def test_an_earlier_take_going_through_does_not_answer_for_this_one(
    bot, channel, tmp_path
):
    first = _take_dir(tmp_path, take_id=TAKE_1)
    _hand_off(first)

    assert (await _announce(bot, channel, tmp_path)).startswith("Nothing to recover")


async def test_an_unsent_take_is_reported_as_unsent(bot, channel, tmp_path):
    first = _take_dir(tmp_path, take_id=TAKE_1)
    _hand_off(first)
    _take_raw(tmp_path, TAKE_2, "111", 60)

    said = await _announce(bot, channel, tmp_path)

    assert said.startswith("Recovered, not yet sent")


async def test_a_take_the_backend_has_is_reported_as_recovered(bot, channel, tmp_path):
    second = _take_dir(tmp_path, f"{SESSION_ID}-take2", take_id=TAKE_2)
    _hand_off(second)

    said = await _announce(bot, channel, tmp_path)

    assert said.startswith("Recovered ·")


async def test_a_refused_take_is_not_promised_another_try(bot, channel, tmp_path):
    """The session has a transcript already; replacing it is a GM's decision."""
    second = _take_dir(
        tmp_path,
        f"{SESSION_ID}-take2",
        take_id=TAKE_2,
        retry=False,
        last_error="session already has a transcript; not retried",
    )
    _wav(second / "111.wav", 60)

    said = await _announce(bot, channel, tmp_path)

    assert "keep trying" not in said
    assert not said.startswith("Nothing to recover")
