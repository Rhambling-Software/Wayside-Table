"""ffmpeg and ffprobe never guess what a user's bytes are (#1541)."""

import shutil
from unittest.mock import patch

import pytest

from app.services import room_recording as rr

PLAYLIST = (
    b"#EXTM3U\n#EXT-X-VERSION:3\n#EXTINF:1,\nhttp://169.254.169.254/latest/meta-data/\n"
)


class _Done:
    def __init__(self, stdout="", returncode=0):
        self.stdout = stdout
        self.stderr = ""
        self.returncode = returncode


def test_every_ffmpeg_and_ffprobe_call_pins_the_demuxer_and_the_protocol(tmp_path):
    part = tmp_path / "part-001.webm"
    part.write_bytes(b"x")
    wav = tmp_path / "room.wav"
    wav.write_bytes(b"x")
    out = tmp_path / "out.wav"
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        if cmd[0] == "ffprobe":
            return _Done(
                '{"format": {"format_name": "matroska,webm"}, '
                '"streams": [{"codec_type": "audio"}]}'
            )
        if "pipe:1" in cmd:
            return _Done(b"MP3")
        out.write_bytes(b"x" * 200)
        return _Done()

    with patch.object(rr.subprocess, "run", fake_run):
        rr.join_parts([part], out)
        rr.cut_clip(wav, 1.0, 3.0)

    assert [c[0] for c in calls] == ["ffprobe", "ffmpeg", "ffmpeg"]
    for cmd in calls:
        assert cmd[cmd.index("-protocol_whitelist") + 1] == "file"
        assert "-f" in cmd
        assert any(arg.startswith("file:/") for arg in cmd)
        assert "-i" not in cmd or cmd[cmd.index("-i") + 1].startswith("file:/")
    assert calls[0][calls[0].index("-f") + 1] == "webm"
    assert calls[1][calls[1].index("-f") + 1] == "webm"
    assert calls[2][calls[2].index("-f") + 1] == "wav"


@pytest.mark.skipif(shutil.which("ffprobe") is None, reason="needs ffprobe")
def test_a_playlist_in_a_part_is_refused_and_ffmpeg_never_runs_on_it(tmp_path):
    part = tmp_path / "part-001.webm"
    part.write_bytes(PLAYLIST)
    seen = []
    real = rr.subprocess.run

    def spy(cmd, **kwargs):
        seen.append(cmd[0])
        return real(cmd, **kwargs)

    with patch.object(rr.subprocess, "run", spy):
        with pytest.raises(RuntimeError, match="couldn't read the recording"):
            rr.join_parts([part], tmp_path / "out.wav")
    assert seen == ["ffprobe"]


def test_a_part_with_no_audio_stream_is_refused(tmp_path):
    part = tmp_path / "part-001.mp4"
    part.write_bytes(b"x")
    fake = lambda cmd, **k: _Done(  # noqa: E731
        '{"format": {"format_name": "mov,mp4,m4a"}, "streams": [{"codec_type": "video"}]}'
    )
    with patch.object(rr.subprocess, "run", fake):
        with pytest.raises(RuntimeError):
            rr.probe_part(part)


def test_a_container_outside_the_allowed_set_is_refused(tmp_path):
    part = tmp_path / "part-001.webm"
    part.write_bytes(b"x")
    fake = lambda cmd, **k: _Done(  # noqa: E731
        '{"format": {"format_name": "hls,applehttp"}, "streams": [{"codec_type": "audio"}]}'
    )
    with patch.object(rr.subprocess, "run", fake):
        with pytest.raises(RuntimeError):
            rr.probe_part(part)


def test_an_unknown_extension_is_never_handed_to_ffmpeg(tmp_path):
    odd = tmp_path / "part-001.m3u8"
    odd.write_bytes(PLAYLIST)
    with patch.object(rr.subprocess, "run") as run:
        with pytest.raises(RuntimeError):
            rr.join_parts([odd], tmp_path / "out.wav")
    run.assert_not_called()
