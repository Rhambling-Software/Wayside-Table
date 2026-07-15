"""Tests for bot startup/cleanup logic in main.py."""

import os
import time

from questboard_bot.cogs.recording import HANDOFF_MARKER
from questboard_bot.main import _cleanup_audio_temp


# ── _cleanup_audio_temp ───────────────────────────────────────────────────────


def _age_dir(path, minutes_ago: float) -> None:
    """Backdate a file/dir's mtime by *minutes_ago* minutes."""
    ts = time.time() - (minutes_ago * 60)
    os.utime(path, (ts, ts))


def test_cleanup_removes_old_orphaned_session_dir(tmp_path):
    session_dir = tmp_path / "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    session_dir.mkdir()
    (session_dir / "123.wav").write_bytes(b"fake wav")
    _age_dir(session_dir, minutes_ago=120)

    _cleanup_audio_temp(str(tmp_path), min_age_minutes=60)

    assert not session_dir.exists()


def test_cleanup_preserves_fresh_session_dir(tmp_path):
    """A dir younger than the age threshold survives — it may be mid-recording
    or awaiting the process_audio Celery task."""
    session_dir = tmp_path / "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    session_dir.mkdir()
    (session_dir / "123.wav").write_bytes(b"fake wav")

    _cleanup_audio_temp(str(tmp_path), min_age_minutes=60)

    assert session_dir.exists()


def test_cleanup_preserves_marked_dir_even_when_very_old(tmp_path):
    """Once the backend has acked the upload (marker present), the dir is
    backend-owned and must never be swept — no matter how old it is."""
    session_dir = tmp_path / "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    session_dir.mkdir()
    (session_dir / "123.wav").write_bytes(b"fake wav")
    (session_dir / HANDOFF_MARKER).write_text("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
    _age_dir(session_dir, minutes_ago=60 * 24 * 14)  # 14 days old

    _cleanup_audio_temp(str(tmp_path), min_age_minutes=60)

    assert session_dir.exists()
    assert (session_dir / "123.wav").exists()


def test_cleanup_removes_old_raw_wav(tmp_path):
    raw_wav = tmp_path / "session123_456_raw.wav"
    raw_wav.write_bytes(b"raw pcm")
    _age_dir(raw_wav, minutes_ago=120)

    _cleanup_audio_temp(str(tmp_path), min_age_minutes=60)

    assert not raw_wav.exists()


def test_cleanup_preserves_fresh_raw_wav(tmp_path):
    raw_wav = tmp_path / "session123_456_raw.wav"
    raw_wav.write_bytes(b"raw pcm")

    _cleanup_audio_temp(str(tmp_path), min_age_minutes=60)

    assert raw_wav.exists()


def test_cleanup_missing_dir_is_noop(tmp_path):
    missing = tmp_path / "does-not-exist"
    # Should not raise.
    _cleanup_audio_temp(str(missing))


def test_second_call_simulating_reconnect_does_not_remove_fresh_dir(tmp_path):
    """A second cleanup pass (simulating a gateway reconnect re-triggering
    on_ready) must not sweep away a dir that was fresh on the first pass."""
    session_dir = tmp_path / "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    session_dir.mkdir()
    (session_dir / "123.wav").write_bytes(b"fake wav")

    _cleanup_audio_temp(str(tmp_path), min_age_minutes=60)
    assert session_dir.exists()

    # Simulated reconnect — cleanup called again shortly after.
    _cleanup_audio_temp(str(tmp_path), min_age_minutes=60)
    assert session_dir.exists()
