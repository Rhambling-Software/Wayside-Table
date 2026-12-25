"""Recovering a recording the bot died in the middle of (#399).

A crash mid-session leaves per-speaker raw capture tracks in the audio_temp
root and nothing else — no session directory, no manifest, no handoff marker,
because all three are written at stop. #399's first pass stopped the startup
sweep from deleting them; these cover finishing the job the crash interrupted.

Every test here starts from bytes on disk, not from a mocked conversion result,
because the claim being tested is about what survives a crash.
"""

import json
import wave
import uuid
from pathlib import Path

import pytest

from questboard_bot.cogs.recording import (
    HANDOFF_MARKER,
    RECORDING_MANIFEST,
    PerUserPCMSink,
    RecordingCog,
    group_raw_tracks,
    holds_speech,
    raw_duration_seconds,
    read_recording_manifest,
    recover_interrupted_recordings,
    update_recording_manifest,
)

SESSION_ID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"


# ── Fixtures / doubles ────────────────────────────────────────────────────────


def _raw(tmp_path: Path, user_id: str, seconds: float, session_id=SESSION_ID) -> Path:
    """Write a raw capture track holding *seconds* of audio."""
    f = tmp_path / f"{session_id}_{user_id}_raw{PerUserPCMSink.RAW_SUFFIX}"
    f.write_bytes(b"\x01\x02" * int(seconds * PerUserPCMSink.BYTES_PER_SECOND / 2))
    return f


def _wav(path: Path, seconds: float, fill: bytes = b"\x03\x04") -> bytes:
    """Write a 16 kHz mono WAV of *seconds*; returns the file's bytes."""
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16_000)
        w.writeframes(fill * int(seconds * 16_000))
    return path.read_bytes()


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
def _no_ffmpeg(monkeypatch):
    """Fail loudly if anything in these tests shells out to FFmpeg.

    Since #176 the sink writes 16 kHz mono directly, so finalising a
    current-format track only wraps it in a WAV header — `wrap_raw_as_wav`,
    pure Python, which these tests run for real rather than mock.

    This used to be a *stand-in* for FFmpeg, and leaving it that way after the
    change would have been worse than useless: an autouse fixture patching a
    function nothing calls any more, with assertions inside it that could never
    fire, quietly asserting nothing on every test in the file. Inverting it
    keeps it meaningful — it now catches the regression where a track gets
    re-encoded into the format it is already in.
    """

    async def _unexpected(*args, **kwargs):
        raise AssertionError(
            "convert_to_whisper_wav was called for a current-format track; it "
            "is already 16 kHz mono and only needs a header (#176)"
        )

    monkeypatch.setattr(
        "questboard_bot.cogs.recording.convert_to_whisper_wav", _unexpected
    )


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


async def test_a_track_that_is_only_padding_is_reported_as_silent(tmp_path):
    """A dead microphone's file is as long as everyone's: its size is no sign
    that anybody was heard (#1629)."""
    _raw(tmp_path, "111", 60)
    silent = tmp_path / f"{SESSION_ID}_222_raw{PerUserPCMSink.RAW_SUFFIX}"
    padding = b"\x00" * (60 * PerUserPCMSink.BYTES_PER_SECOND)
    silent.write_bytes(padding + b"\x01\x02" * 320)
    api = _Api()

    await recover_interrupted_recordings(_Bot(api), str(tmp_path))

    speakers = json.loads((tmp_path / SESSION_ID / "speakers.json").read_text())
    assert list(speakers) == ["111"]
    assert api.posts[0]["uncaptured_member_ids"] == ["222"]


def test_speech_is_counted_wherever_in_the_track_it_is(tmp_path):
    second = PerUserPCMSink.BYTES_PER_SECOND
    track = tmp_path / f"{SESSION_ID}_222_raw{PerUserPCMSink.RAW_SUFFIX}"
    # 20 ms with one sample above zero is 20 ms somebody was heard in.
    frame = b"\x00" * (second // 50 - 2) + b"\x05\x00"
    for frames, heard in ((25, True), (24, False)):
        track.write_bytes(b"\x00" * (200 * second) + frame * frames + b"\x00" * second)
        assert holds_speech(track) is heard


async def test_recovery_sends_when_the_recording_began_if_it_is_known(tmp_path):
    session_dir = _half_finished(tmp_path)
    _raw(tmp_path, "222", 60)
    update_recording_manifest(session_dir, t0_utc=1_760_000_000.5)
    api = _Api()
    await recover_interrupted_recordings(_Bot(api), str(tmp_path))
    assert api.posts[0]["t0_utc"] == 1_760_000_000.5
    assert read_recording_manifest(session_dir)["t0_utc"] == 1_760_000_000.5


# ── Finishing what a failed stop started (#520) ───────────────────────────────
#
# A conversion that fails partway leaves the session in two halves: the
# speakers already converted, in the session directory, and the raw tracks of
# the ones that were not, in the audio_temp root. Recovery is the pass that
# puts them back together — so it has to add to that directory rather than
# replace what is in it.


def _half_finished(tmp_path, *, converted="111", duration=3600):
    """The on-disk state a stop that failed midway through conversion leaves."""
    session_dir = tmp_path / SESSION_ID
    session_dir.mkdir()
    with wave.open(str(session_dir / f"{converted}.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16_000)
        w.writeframes(b"" * 16_000)
    (session_dir / "speakers.json").write_text(json.dumps({converted: "Thorin"}))
    (session_dir / RECORDING_MANIFEST).write_text(json.dumps({
        "session_id": SESSION_ID,
        "guild_id": "900001",
        "channel_id": "900002",
        "handed_off": False,
        "retry": False,
        "duration_seconds": duration,
        "last_error": "conversion did not finish",
    }))
    return session_dir


async def test_recovery_finishes_a_half_converted_session(tmp_path):
    """The speakers already converted must survive the pass that finishes it."""
    survivor = _raw(tmp_path, "222", 30)
    api = _Api()
    bot = _Bot(api, guilds={900001: _Guild({222: _Member("Bilbo")})})
    session_dir = _half_finished(tmp_path)

    counts = await recover_interrupted_recordings(bot, str(tmp_path))

    assert counts == {"sessions": 1, "recovered": 1, "failed": 0}
    assert (session_dir / "111.wav").exists(), "the earlier run's WAV is the only copy"
    assert (session_dir / "222.wav").exists()
    assert not survivor.exists(), "released only once the backend has it"

    speakers = json.loads((session_dir / "speakers.json").read_text())
    assert speakers == {"111": "Thorin", "222": "Bilbo"}, (
        "a speaker converted by the interrupted run has no raw track left to "
        "be named from, so their name must be carried, not overwritten"
    )


async def test_recovery_keeps_the_length_the_interrupted_run_measured(tmp_path):
    """The surviving raws understate the session when the longest one converted.

    duration_seconds drives the backend's transcript coverage guards; taking
    the 30 s of what happens to be left would silently disable them (#421).
    """
    _raw(tmp_path, "222", 30)
    api = _Api()
    bot = _Bot(api, guilds={900001: _Guild({222: _Member("Bilbo")})})
    _half_finished(tmp_path, duration=3600)

    await recover_interrupted_recordings(bot, str(tmp_path))

    assert api.posts[0]["duration_seconds"] == 3600


async def test_a_recovery_that_dies_partway_does_not_leave_a_postable_fragment(
    tmp_path, monkeypatch
):
    """The directory is only a candidate for the handoff retry once it is whole.

    _retry_pending_handoffs runs before this pass on the next start. If it
    posted a fragment, the handoff marker it wrote would make this pass drop
    the very raw tracks that would have completed it (#520).
    """
    a = _raw(tmp_path, "111", 60)
    b = _raw(tmp_path, "222", 30)

    async def _boom(raw_track, out_wav):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("questboard_bot.cogs.recording.finalise_raw_track", _boom)
    bot = _Bot(_Api(), guilds={900001: _Guild({111: _Member("Thorin")})})

    counts = await recover_interrupted_recordings(bot, str(tmp_path))

    assert counts == {"sessions": 1, "recovered": 0, "failed": 1}
    assert a.exists() and b.exists()

    manifest = json.loads((tmp_path / SESSION_ID / RECORDING_MANIFEST).read_text())
    assert manifest["retry"] is False
    assert manifest["duration_seconds"] == 60, (
        "the length this pass measured, so the next one does not have to "
        "re-derive it from whatever is left"
    )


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
    _wav(session_dir / "111.wav", 60)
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


# ── Raw tracks are self-describing (#176) ─────────────────────────────────────
#
# The capture format changed from 48 kHz stereo to 16 kHz mono. These files are
# headerless, so nothing in a track says which it is — and #399 recovers them
# automatically at startup, so a bot upgraded between a crash and a restart
# reads the old bytes with the new constants unless the name carries the format.

from questboard_bot.cogs.recording import (  # noqa: E402
    RAW_TRACK_FORMATS,
    finalise_raw_track,
    min_speech_bytes,
    raw_bytes_per_second,
    raw_track_format,
)

LEGACY_SUFFIX = ".s16le"
LEGACY_BPS = 48_000 * 2 * 2


def _legacy_raw(tmp_path: Path, user_id: str, seconds: float, session_id=SESSION_ID):
    """A track in the pre-#176 capture format: 48 kHz stereo."""
    f = tmp_path / f"{session_id}_{user_id}_raw{LEGACY_SUFFIX}"
    f.write_bytes(b"\x01\x02" * int(seconds * LEGACY_BPS / 2))
    return f


def test_both_capture_formats_are_recognised(tmp_path):
    assert raw_track_format(_raw(tmp_path, "111", 1)) == (16_000, 1)
    assert raw_track_format(_legacy_raw(tmp_path, "222", 1)) == (48_000, 2)


def test_an_unrecognised_format_is_reported_rather_than_assumed(tmp_path):
    stray = tmp_path / "something_raw.flac"
    stray.write_bytes(b"x" * 100)
    assert raw_track_format(stray) is None
    assert raw_bytes_per_second(stray) is None


def test_a_legacy_track_is_measured_at_its_own_rate_not_todays(tmp_path):
    """The hazard the format marker exists for.

    A 60-second 48 kHz stereo track is 11.5 MB. Divided by today's 32 kB/s that
    is six minutes — and the backend's duration invariant (#324) would reject a
    recording that is perfectly fine, or accept a wildly wrong length.
    """
    track = _legacy_raw(tmp_path, "111", 60)

    assert raw_duration_seconds([("111", track)]) == 60
    assert track.stat().st_size // PerUserPCMSink.BYTES_PER_SECOND == 360


def test_a_mixed_format_session_measures_each_track_correctly(tmp_path):
    """Possible for real: an upgrade lands between two speakers' tracks."""
    new = _raw(tmp_path, "111", 30)
    old = _legacy_raw(tmp_path, "222", 90)

    assert raw_duration_seconds([("111", new), ("222", old)]) == 90


def test_a_track_of_unknown_format_contributes_nothing_to_duration(tmp_path):
    good = _raw(tmp_path, "111", 30)
    stray = tmp_path / f"{SESSION_ID}_222_raw.flac"
    stray.write_bytes(b"x" * 10_000_000)

    assert raw_duration_seconds([("111", good), ("222", stray)]) == 30


def test_grouping_finds_tracks_in_either_format(tmp_path):
    _raw(tmp_path, "111", 1)
    _legacy_raw(tmp_path, "222", 1)

    grouped = group_raw_tracks(tmp_path)

    assert set(grouped) == {SESSION_ID}
    assert sorted(u for u, _ in grouped[SESSION_ID]) == ["111", "222"]


def test_a_current_format_track_is_not_collected_twice(tmp_path):
    """Both suffixes end in '.s16le', so the legacy glob also matches it."""
    _raw(tmp_path, "111", 1)

    tracks = group_raw_tracks(tmp_path)[SESSION_ID]

    assert len(tracks) == 1
    assert raw_track_format(tracks[0][1]) == (16_000, 1)


def test_the_speech_threshold_is_half_a_second_in_each_format(tmp_path):
    """A fixed byte count stopped meaning a fixed duration."""
    assert min_speech_bytes(_raw(tmp_path, "111", 1)) == 16_000
    assert min_speech_bytes(_legacy_raw(tmp_path, "222", 1)) == 96_000


async def test_a_current_format_track_is_wrapped_not_re_encoded(tmp_path, monkeypatch):
    """It is already 16 kHz mono; running FFmpeg over it is pure waste."""
    called = []
    monkeypatch.setattr(
        "questboard_bot.cogs.recording.convert_to_whisper_wav",
        lambda *a, **k: called.append(k) or _noop(),
    )
    track = _raw(tmp_path, "111", 1)
    out = tmp_path / "111.wav"

    await finalise_raw_track(track, out)

    assert called == [], "FFmpeg was invoked to convert audio into its own format"
    assert out.exists()
    with wave.open(str(out)) as w:
        assert w.getframerate() == 16_000
        assert w.getnchannels() == 1


async def test_a_legacy_track_is_resampled_at_48k_stereo(tmp_path, monkeypatch):
    """Declaring today's rate on old bytes yields the wrong length and pitch."""
    seen = {}

    async def _fake(inp, outp, **kwargs):
        seen.update(kwargs)
        outp.write_bytes(b"RIFF")

    monkeypatch.setattr(
        "questboard_bot.cogs.recording.convert_to_whisper_wav", _fake
    )

    await finalise_raw_track(_legacy_raw(tmp_path, "111", 1), tmp_path / "o.wav")

    assert seen["raw_s16le"] is True
    assert seen["input_rate"] == 48_000
    assert seen["input_channels"] == 2


async def test_an_unknown_format_refuses_rather_than_guessing(tmp_path):
    stray = tmp_path / "x_raw.flac"
    stray.write_bytes(b"x" * 100)

    with pytest.raises(RuntimeError, match="Unknown raw capture format"):
        await finalise_raw_track(stray, tmp_path / "o.wav")


def test_the_format_table_never_redefines_a_suffix():
    """A changed meaning for an existing suffix silently reinterprets old audio."""
    assert RAW_TRACK_FORMATS[".s16le"] == (48_000, 2)
    assert RAW_TRACK_FORMATS[".16k-mono.s16le"] == (16_000, 1)
    # Newest first, so the shared '.s16le' tail cannot shadow a newer format.
    assert list(RAW_TRACK_FORMATS)[0] == ".16k-mono.s16le"


async def _noop():
    return None
