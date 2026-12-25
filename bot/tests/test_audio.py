"""Tests for utils/audio.py."""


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
