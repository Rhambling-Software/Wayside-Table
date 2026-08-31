"""Recovering a recording the bot died in the middle of (#399).

A crash mid-session leaves per-speaker raw capture tracks in the audio_temp
root and nothing else — no session directory, no manifest, no handoff marker,
because all three are written at stop. #399's first pass stopped the startup
sweep from deleting them; these cover finishing the job the crash interrupted.

Every test here starts from bytes on disk, not from a mocked conversion result,
because the claim being tested is about what survives a crash.
"""

import json
import uuid
from pathlib import Path

import pytest

from questboard_bot.cogs.recording import (
    HANDOFF_MARKER,
    PerUserPCMSink,
    RecordingCog,
    group_raw_tracks,
    raw_duration_seconds,
    read_recording_manifest,
    recover_interrupted_recordings,
)

SESSION_ID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"


# ── Fixtures / doubles ────────────────────────────────────────────────────────


def _raw(tmp_path: Path, user_id: str, seconds: float, session_id=SESSION_ID) -> Path:
    """Write a raw capture track holding *seconds* of audio."""
    f = tmp_path / f"{session_id}_{user_id}_raw{PerUserPCMSink.RAW_SUFFIX}"
    f.write_bytes(b"\x01\x02" * int(seconds * PerUserPCMSink.BYTES_PER_SECOND / 2))
    return f


class _Summary:
    def __init__(self, guild_id="900001", channel_id="900002"):
        self.guild_id = guild_id
        self.notification_channel_id = channel_id


class _Api:
    def __init__(self, summary=None, on_post=None):
        self._summary = summary if summary is not None else _Summary()
        self._on_post = on_post
        self.posts: list[dict] = []

    async def get_session_summary(self, session_id):
        if isinstance(self._summary, Exception):
            raise self._summary
        return self._summary

    async def post_audio_tracks(self, **kwargs):
        self.posts.append(kwargs)
        if self._on_post is not None:
            self._on_post(kwargs)
        return {"detail": "processing queued"}


class _Member:
    def __init__(self, display_name):
        self.display_name = display_name


class _Guild:
    def __init__(self, members: dict[int, _Member]):
        self._members = members

    def get_member(self, uid):
        return self._members.get(uid)


class _Bot:
    """Enough of a discord.py client for the name lookup and the API calls."""

    def __init__(self, api, guilds=None, global_users=None):
        self.api = api
        self._guilds = guilds or {}
        self._global = global_users or {}

    def get_guild(self, gid):
        return self._guilds.get(gid)

    def get_user(self, uid):
        return self._global.get(uid)


@pytest.fixture(autouse=True)
def _fake_ffmpeg(monkeypatch):
    """Stand in for FFmpeg, writing a real (small) output file.

    The conversion itself is covered in test_audio.py; what matters here is
    that a WAV lands where the backend will look for it, and — critically —
    that the raw track is not unlinked until after the handoff is acked.
    """
    converted: list[tuple[Path, Path]] = []

    async def _convert(input_path, output_path, *, raw_s16le=False):
        assert raw_s16le is True, "raw capture tracks are headerless s16le"
        assert input_path.exists(), "converting a raw track that is already gone"
        output_path.write_bytes(b"RIFF" + input_path.read_bytes()[:64])
        converted.append((input_path, output_path))

    monkeypatch.setattr(
        "questboard_bot.cogs.recording.convert_to_whisper_wav", _convert
    )
    return converted


# ── group_raw_tracks / raw_duration_seconds ───────────────────────────────────


def test_raw_tracks_are_grouped_by_session(tmp_path):
    _raw(tmp_path, "111", 1)
    _raw(tmp_path, "222", 1)
    other = "bbbbbbbb-cccc-dddd-eeee-ffffffffffff"
    _raw(tmp_path, "333", 1, session_id=other)

    grouped = group_raw_tracks(tmp_path)

    assert set(grouped) == {SESSION_ID, other}
    assert sorted(u for u, _ in grouped[SESSION_ID]) == ["111", "222"]


def test_duration_comes_from_the_longest_track(tmp_path):
    """Placement is absolute, so the longest track *is* the session length.

    A speaker who first spoke an hour in has an hour of leading silence in
    their file, so this is a measurement rather than an estimate — and it is
    what stops the backend's coverage guards being fed a zero (#421).
    """
    tracks = [("111", _raw(tmp_path, "111", 30)), ("222", _raw(tmp_path, "222", 90))]

    assert raw_duration_seconds(tracks) == 90


# ── The recovery itself ───────────────────────────────────────────────────────


async def test_an_interrupted_recording_is_converted_and_handed_off(tmp_path):
    a = _raw(tmp_path, "111", 60)
    b = _raw(tmp_path, "222", 30)
    api = _Api()
    bot = _Bot(api, guilds={900001: _Guild({111: _Member("Thorin"), 222: _Member("Bilbo")})})

    counts = await recover_interrupted_recordings(bot, str(tmp_path))

    assert counts == {"sessions": 1, "recovered": 1, "failed": 0}

    session_dir = tmp_path / SESSION_ID
    assert (session_dir / "111.wav").exists()
    assert (session_dir / "222.wav").exists()
    assert (session_dir / HANDOFF_MARKER).exists()
    assert read_recording_manifest(session_dir)["handed_off"] is True

    assert len(api.posts) == 1
    post = api.posts[0]
    assert post["session_id"] == uuid.UUID(SESSION_ID)
    assert post["guild_id"] == "900001"
    assert post["channel_id"] == "900002"
    assert post["duration_seconds"] == 60

    # And the raws are only released once the backend has them.
    assert not a.exists()
    assert not b.exists()


async def test_speaker_names_prefer_the_guild_nickname(tmp_path):
    """A player whose nickname is their character name keeps it (#344).

    The global Discord name is the fallback, not the answer — attributing a
    recovered transcript to "ryan_b" when the table knows them as Thorin makes
    the recovered session harder to read than the ones that worked.
    """
    _raw(tmp_path, "111", 10)
    _raw(tmp_path, "222", 10)
    api = _Api()
    bot = _Bot(
        api,
        guilds={900001: _Guild({111: _Member("Thorin Oakenshield")})},
        global_users={111: _Member("ryan_b"), 222: _Member("dana")},
    )

    await recover_interrupted_recordings(bot, str(tmp_path))

    speakers = json.loads((tmp_path / SESSION_ID / "speakers.json").read_text())
    assert speakers["111"] == "Thorin Oakenshield"
    # 222 is not a guild member in the cache — global name is the fallback.
    assert speakers["222"] == "dana"


async def test_an_unresolvable_speaker_gets_a_placeholder_not_a_failure(tmp_path):
    _raw(tmp_path, "111", 10)
    api = _Api()
    bot = _Bot(api, guilds={}, global_users={})

    counts = await recover_interrupted_recordings(bot, str(tmp_path))

    assert counts["recovered"] == 1
    speakers = json.loads((tmp_path / SESSION_ID / "speakers.json").read_text())
    assert speakers["111"]  # a readable label, not an empty string
    assert len(api.posts) == 1


async def test_silent_tracks_are_reported_as_present_not_as_speakers(tmp_path):
    """Same policy as the normal stop path — #425, still reachable per #432."""
    _raw(tmp_path, "111", 60)
    silent = tmp_path / f"{SESSION_ID}_222_raw{PerUserPCMSink.RAW_SUFFIX}"
    silent.write_bytes(b"\x00" * (RecordingCog.MIN_SPEECH_BYTES - 1))
    api = _Api()
    bot = _Bot(api)

    await recover_interrupted_recordings(bot, str(tmp_path))

    speakers = json.loads((tmp_path / SESSION_ID / "speakers.json").read_text())
    assert list(speakers) == ["111"]
    assert api.posts[0]["uncaptured_member_ids"] == ["222"]


# ── The things that must not happen ───────────────────────────────────────────


async def test_a_failed_handoff_leaves_every_raw_track_on_disk(tmp_path):
    """The whole point. A recovery that cannot finish must lose nothing."""
    a = _raw(tmp_path, "111", 60)

    class _Failing(_Api):
        async def post_audio_tracks(self, **kwargs):
            raise RuntimeError("backend unreachable")

    bot = _Bot(_Failing())

    counts = await recover_interrupted_recordings(bot, str(tmp_path))

    assert counts == {"sessions": 1, "recovered": 0, "failed": 1}
    assert a.exists()
    assert a.stat().st_size == 60 * PerUserPCMSink.BYTES_PER_SECOND
    assert not (tmp_path / SESSION_ID / HANDOFF_MARKER).exists()


async def test_a_failed_session_lookup_does_not_convert_or_delete(tmp_path):
    """Without the guild, POST /audio cannot match the session at all.

    Proceeding with a blank guild would spend the only copy of the recording
    on a request that is guaranteed to be rejected.
    """
    a = _raw(tmp_path, "111", 60)
    api = _Api(summary=RuntimeError("503"))
    bot = _Bot(api)

    counts = await recover_interrupted_recordings(bot, str(tmp_path))

    assert counts["failed"] == 1
    assert a.exists()
    assert api.posts == []


async def test_a_campaign_with_no_guild_is_left_alone(tmp_path):
    a = _raw(tmp_path, "111", 60)
    api = _Api(summary=_Summary(guild_id=None))
    bot = _Bot(api)

    counts = await recover_interrupted_recordings(bot, str(tmp_path))

    assert counts["recovered"] == 0
    assert a.exists()
    assert api.posts == []


async def test_an_already_handed_off_session_is_not_submitted_twice(tmp_path):
    """_retry_pending_handoffs runs first and may have just succeeded.

    A crash between the conversion and the ack leaves the raws behind on a
    directory the backend already owns. Re-posting would queue process_audio a
    second time — and the 409 guard would not catch it, because the first run
    has not written a transcript yet.
    """
    a = _raw(tmp_path, "111", 60)
    session_dir = tmp_path / SESSION_ID
    session_dir.mkdir()
    (session_dir / HANDOFF_MARKER).write_text(SESSION_ID)
    api = _Api()
    bot = _Bot(api)

    counts = await recover_interrupted_recordings(bot, str(tmp_path))

    assert counts["recovered"] == 0
    assert api.posts == []
    assert not a.exists()  # the leftovers are released, the session is not re-sent


async def test_a_second_run_finds_nothing_left_to_do(tmp_path):
    _raw(tmp_path, "111", 60)
    api = _Api()
    bot = _Bot(api)

    first = await recover_interrupted_recordings(bot, str(tmp_path))
    second = await recover_interrupted_recordings(bot, str(tmp_path))

    assert first["recovered"] == 1
    assert second == {"sessions": 0, "recovered": 0, "failed": 0}
    assert len(api.posts) == 1


async def test_a_session_the_backend_already_transcribed_is_kept_but_not_retried(
    tmp_path,
):
    """#397's refusal is a final answer, and the take is still preserved."""
    from questboard_bot.api_client import AudioAlreadySubmittedError

    _raw(tmp_path, "111", 60)

    class _Refusing(_Api):
        async def post_audio_tracks(self, **kwargs):
            self.posts.append(kwargs)
            raise AudioAlreadySubmittedError("already has a transcript")

    bot = _Bot(_Refusing())

    counts = await recover_interrupted_recordings(bot, str(tmp_path))

    assert counts["recovered"] == 0
    session_dir = tmp_path / SESSION_ID
    assert (session_dir / "111.wav").exists()  # the take survives
    assert not (session_dir / HANDOFF_MARKER).exists()
    assert read_recording_manifest(session_dir)["retry"] is False


async def test_one_broken_session_does_not_stop_the_others(tmp_path):
    other = "bbbbbbbb-cccc-dddd-eeee-ffffffffffff"
    _raw(tmp_path, "111", 60)
    _raw(tmp_path, "222", 60, session_id=other)

    class _Picky(_Api):
        async def get_session_summary(self, session_id):
            if str(session_id) == SESSION_ID:
                raise RuntimeError("404")
            return _Summary()

    api = _Picky()
    bot = _Bot(api)

    counts = await recover_interrupted_recordings(bot, str(tmp_path))

    assert counts == {"sessions": 2, "recovered": 1, "failed": 1}
    assert len(api.posts) == 1
    assert api.posts[0]["session_id"] == uuid.UUID(other)


async def test_a_missing_audio_dir_is_not_an_error(tmp_path):
    bot = _Bot(_Api())
    assert await recover_interrupted_recordings(bot, str(tmp_path / "nope")) == {
        "sessions": 0,
        "recovered": 0,
        "failed": 0,
    }


def test_a_track_whose_session_id_is_not_a_uuid_is_skipped(tmp_path):
    """The session id becomes a directory name — it is checked, not trusted."""
    _raw(tmp_path, "111", 1, session_id="not-a-uuid")
    _raw(tmp_path, "222", 1)

    grouped = group_raw_tracks(tmp_path)

    assert set(grouped) == {SESSION_ID}
