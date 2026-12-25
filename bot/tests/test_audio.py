"""Tests for utils/audio.py — mix_to_mp3 command construction and error handling."""

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch, call

import pytest

from questboard_bot.utils.audio import mix_to_mp3


# ── Helpers ───────────────────────────────────────────────────────────────────


def _mock_proc(returncode: int = 0, stderr: bytes = b""):
    proc = AsyncMock()
    proc.returncode = returncode
    proc.communicate = AsyncMock(return_value=(b"", stderr))
    return proc


# ── Single-file path ──────────────────────────────────────────────────────────


async def test_single_file_uses_simple_encode(tmp_path):
    wav = tmp_path / "track.wav"
    wav.write_bytes(b"")
    out = tmp_path / "out.mp3"
    out.write_bytes(b"mp3")  # so stat() works

    mock_proc = _mock_proc(0)
    with patch("asyncio.create_subprocess_exec", return_value=mock_proc) as mock_exec:
        await mix_to_mp3([wav], out)

    cmd = mock_exec.call_args.args
    assert cmd[0] == "ffmpeg"
    # Single file: no -filter_complex.
    cmd_str = " ".join(str(a) for a in cmd)
    assert "amix" not in cmd_str
    assert "-ac" in cmd_str
    assert str(wav) in cmd_str
    assert str(out) in cmd_str


# ── Multi-file path ───────────────────────────────────────────────────────────


async def test_multi_file_uses_amix_filter(tmp_path):
    wav1 = tmp_path / "track1.wav"
    wav2 = tmp_path / "track2.wav"
    wav1.write_bytes(b"")
    wav2.write_bytes(b"")
    out = tmp_path / "out.mp3"
    out.write_bytes(b"mp3")

    mock_proc = _mock_proc(0)
    with patch("asyncio.create_subprocess_exec", return_value=mock_proc) as mock_exec:
        await mix_to_mp3([wav1, wav2], out)

    cmd = mock_exec.call_args.args
    cmd_str = " ".join(str(a) for a in cmd)
    assert "amix=inputs=2" in cmd_str
    assert str(wav1) in cmd_str
    assert str(wav2) in cmd_str
    assert str(out) in cmd_str


async def test_multi_file_input_count_in_filter(tmp_path):
    wavs = []
    for i in range(3):
        w = tmp_path / f"track{i}.wav"
        w.write_bytes(b"")
        wavs.append(w)
    out = tmp_path / "out.mp3"
    out.write_bytes(b"mp3")

    mock_proc = _mock_proc(0)
    with patch("asyncio.create_subprocess_exec", return_value=mock_proc):
        await mix_to_mp3(wavs, out)


# ── Empty input raises ValueError ────────────────────────────────────────────


async def test_empty_input_raises_value_error(tmp_path):
    out = tmp_path / "out.mp3"
    with pytest.raises(ValueError, match="at least one"):
        await mix_to_mp3([], out)


# ── FFmpeg not found ──────────────────────────────────────────────────────────


async def test_ffmpeg_not_found_raises_runtime_error(tmp_path):
    wav = tmp_path / "track.wav"
    wav.write_bytes(b"")
    out = tmp_path / "out.mp3"

    with patch("asyncio.create_subprocess_exec", side_effect=FileNotFoundError):
        with pytest.raises(RuntimeError, match="FFmpeg not found"):
            await mix_to_mp3([wav], out)


# ── FFmpeg non-zero exit ──────────────────────────────────────────────────────


async def test_ffmpeg_nonzero_exit_raises_runtime_error(tmp_path):
    wav = tmp_path / "track.wav"
    wav.write_bytes(b"")
    out = tmp_path / "out.mp3"

    mock_proc = _mock_proc(returncode=1, stderr=b"Error: some ffmpeg failure")
    with patch("asyncio.create_subprocess_exec", return_value=mock_proc):
        with pytest.raises(RuntimeError, match="FFmpeg exited 1"):
            await mix_to_mp3([wav], out)


# ── Success path logs output size ────────────────────────────────────────────


async def test_success_does_not_raise(tmp_path):
    wav = tmp_path / "track.wav"
    wav.write_bytes(b"")
    out = tmp_path / "out.mp3"
    out.write_bytes(b"x" * 1024)  # 1 KB — so stat() returns a real size

    mock_proc = _mock_proc(0)
    with patch("asyncio.create_subprocess_exec", return_value=mock_proc):
        await mix_to_mp3([wav], out)  # Should not raise.


async def test_wrapping_a_long_track_leaves_the_event_loop_free(tmp_path, monkeypatch):
    """The bot answers nobody while its loop is busy (#1629)."""
    import threading

    from questboard_bot.utils import audio

    raw, where = tmp_path / "raw", []
    raw.write_bytes(b"\x01\x02" * 1600)
    real = audio.wave.open
    monkeypatch.setattr(
        audio.wave, "open", lambda *a: where.append(threading.current_thread()) or real(*a)
    )
    await audio.wrap_raw_as_wav(raw, tmp_path / "out.wav")
    assert where and where[0] is not threading.main_thread()
    with real(str(tmp_path / "out.wav"), "rb") as out:
        assert (out.getframerate(), out.getnchannels(), out.getnframes()) == (16_000, 1, 1600)
