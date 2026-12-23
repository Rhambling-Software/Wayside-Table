"""Tests for bot startup/cleanup logic in main.py."""

import os
import time
from unittest.mock import AsyncMock, MagicMock

import pytest

from questboard_bot.cogs.recording import HANDOFF_MARKER, PerUserPCMSink
from questboard_bot.main import _cleanup_audio_temp


# ── _cleanup_audio_temp ───────────────────────────────────────────────────────


def _age_dir(path, minutes_ago: float) -> None:
    """Backdate a file/dir's mtime by *minutes_ago* minutes."""
    ts = time.time() - (minutes_ago * 60)
    os.utime(path, (ts, ts))


def test_cleanup_removes_old_session_dir_that_captured_nothing(tmp_path):
    """An empty dir past the age gate is a genuine orphan and goes.

    This test asserted the opposite until #399: it wrote a non-empty
    `123.wav` and required the sweep to delete it. That was the defect,
    encoded as the specification — the bot deleting a real recording it had
    already told the GM was safe. The empty case is what the sweep is
    actually for.
    """
    session_dir = tmp_path / "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    session_dir.mkdir()
    _age_dir(session_dir, minutes_ago=120)

    _cleanup_audio_temp(str(tmp_path), min_age_minutes=60)

    assert not session_dir.exists()


def test_cleanup_clears_the_sinks_empty_tracks_and_keeps_the_rest(tmp_path):
    """The sweep has to know the name the sink writes today (#1613)."""
    empty = tmp_path / f"s_11111111_1_raw{PerUserPCMSink.RAW_SUFFIX}"
    spoken = tmp_path / f"s_11111111_2_raw{PerUserPCMSink.RAW_SUFFIX}"
    empty.write_bytes(b"")
    spoken.write_bytes(b"speech")
    for f in (empty, spoken):
        _age_dir(f, minutes_ago=120)

    _cleanup_audio_temp(str(tmp_path), min_age_minutes=60)

    assert not empty.exists()
    assert spoken.exists()


def test_cleanup_removes_old_session_dir_holding_only_empty_tracks(tmp_path):
    """Zero-byte tracks are "opened but never written" — nothing to lose."""
    session_dir = tmp_path / "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    session_dir.mkdir()
    (session_dir / "123.wav").write_bytes(b"")
    (session_dir / "456.wav").write_bytes(b"")
    for f in (*session_dir.iterdir(), session_dir):
        _age_dir(f, minutes_ago=120)

    _cleanup_audio_temp(str(tmp_path), min_age_minutes=60)

    assert not session_dir.exists()


def test_cleanup_never_deletes_a_dir_holding_real_audio(tmp_path):
    """#399, the core of it: captured audio is never swept, marked or not.

    Run this against the pre-#399 sweep and it fails — that version deleted
    any unmarked directory past the age gate, which is how a failed upload,
    a crash around the ack, and #397's "already has a transcript" branch all
    ended with the recording destroyed an hour later.
    """
    session_dir = tmp_path / "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    session_dir.mkdir()
    (session_dir / "123.wav").write_bytes(b"hours of real speech")
    _age_dir(session_dir, minutes_ago=60 * 24 * 30)  # a month old, still kept

    _cleanup_audio_temp(str(tmp_path), min_age_minutes=60)

    assert session_dir.exists()
    assert (session_dir / "123.wav").read_bytes() == b"hours of real speech"


def _room_recording(tmp_path, *files: str):
    """An in-person recording as the backend stores it: {session}/room/..."""
    session_dir = tmp_path / "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    for name in files:
        f = session_dir / "room" / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"a table talking")
        _age_dir(f, minutes_ago=120)
    _age_dir(session_dir / "room", minutes_ago=120)
    _age_dir(session_dir, minutes_ago=120)
    return session_dir


@pytest.mark.parametrize(
    "files",
    [("take1/00000.webm", "take1/00001.webm"), ("room.wav",), ("00000.m4a",)],
    ids=["parts so far", "finished", "another format"],
)
def test_cleanup_never_deletes_an_in_person_recording(tmp_path, files):
    """The backend's own recording has no marker and no top-level WAV (#1580)."""
    session_dir = _room_recording(tmp_path, *files)

    _cleanup_audio_temp(str(tmp_path), min_age_minutes=60)

    for name in files:
        assert (session_dir / "room" / name).read_bytes() == b"a table talking"


def test_cleanup_leaves_a_room_folder_that_was_just_touched(tmp_path):
    """A part being opened is empty, and doesn't change the session dir's time."""
    session_dir = tmp_path / "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    (session_dir / "room").mkdir(parents=True)
    (session_dir / "room" / "00000.part").write_bytes(b"")
    _age_dir(session_dir, minutes_ago=120)

    _cleanup_audio_temp(str(tmp_path), min_age_minutes=60)

    assert (session_dir / "room" / "00000.part").exists()


def test_cleanup_keeps_what_it_cannot_read(tmp_path, monkeypatch):
    """Unreadable is not empty."""
    session_dir = tmp_path / "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    (session_dir / "room").mkdir(parents=True)
    _age_dir(session_dir / "room", minutes_ago=120)
    _age_dir(session_dir, minutes_ago=120)
    real = os.scandir

    def refuse(path):
        if str(path).endswith("room"):
            raise PermissionError(path)
        return real(path)

    monkeypatch.setattr(os, "scandir", refuse)
    _cleanup_audio_temp(str(tmp_path), min_age_minutes=60)
    monkeypatch.undo()

    assert session_dir.exists()


def test_cleanup_removes_a_dir_of_notes_about_no_audio(tmp_path):
    """speakers.json and the manifest describe tracks; alone they are nothing."""
    d = _pending_recording(tmp_path)
    (d / "123.wav").write_bytes(b"")
    for f in d.iterdir():
        _age_dir(f, minutes_ago=120)
    _age_dir(d, minutes_ago=120)

    _cleanup_audio_temp(str(tmp_path), min_age_minutes=60)

    assert not d.exists()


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


def test_cleanup_removes_old_empty_raw_capture(tmp_path):
    """A raw track opened and never written to is an orphan.

    Also inverted by #399. This previously wrote `b"raw pcm"` and demanded
    deletion — but the sink writes these incrementally in binary mode, so a
    bot that died mid-session leaves hours of captured speech in exactly this
    file. The old rule called that "an incomplete conversion" and destroyed it.
    """
    raw_wav = tmp_path / "session123_456_raw.wav"
    raw_wav.write_bytes(b"")
    _age_dir(raw_wav, minutes_ago=120)

    _cleanup_audio_temp(str(tmp_path), min_age_minutes=60)

    assert not raw_wav.exists()


def test_cleanup_keeps_raw_capture_that_holds_audio(tmp_path):
    """Mid-recording crash: the only copy of what was captured. Never deleted."""
    for name in ("session123_456_raw.s16le", "session123_789_raw.wav"):
        raw = tmp_path / name
        raw.write_bytes(b"\x01\x02" * 4096)
        _age_dir(raw, minutes_ago=60 * 24 * 7)

    _cleanup_audio_temp(str(tmp_path), min_age_minutes=60)

    assert (tmp_path / "session123_456_raw.s16le").exists()
    assert (tmp_path / "session123_789_raw.wav").exists()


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


# ── #399: a failed handoff is retried, and never swept in the meantime ────────


def _pending_recording(tmp_path, session_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"):
    """A recording whose upload failed: real audio, manifest says not handed off."""
    import json

    from questboard_bot.cogs.recording import RECORDING_MANIFEST

    d = tmp_path / session_id
    d.mkdir()
    (d / "123.wav").write_bytes(b"a whole session")
    (d / "speakers.json").write_text('{"123": "Alice"}')
    (d / RECORDING_MANIFEST).write_text(
        json.dumps(
            {
                "session_id": session_id,
                "guild_id": "g1",
                "channel_id": "c1",
                "duration_seconds": 4639,
                "uncaptured_member_ids": ["999"],
                "handed_off": False,
                "attempts": 1,
                "last_error": "backend unreachable",
                "retry": True,
            }
        )
    )
    return d


def test_a_failed_handoff_survives_a_restart_past_the_age_threshold(tmp_path):
    """The exact scenario in #399.

    A four-hour session, the upload fails during a backend maintenance window,
    the GM is told it is safe, the bot is redeployed two hours later. Before
    this fix the sweep deleted it and nobody found out until someone tried to
    retry from the console.
    """
    d = _pending_recording(tmp_path)
    _age_dir(d, minutes_ago=120)

    _cleanup_audio_temp(str(tmp_path), min_age_minutes=60)

    assert d.exists()
    assert (d / "123.wav").read_bytes() == b"a whole session"


async def test_startup_retries_a_pending_handoff_and_marks_it(tmp_path):
    """And it does not merely survive — it is submitted on the next start."""
    import uuid as _uuid

    from questboard_bot.cogs.recording import (
        HANDOFF_MARKER as MARKER,
        read_recording_manifest,
    )
    from questboard_bot.main import _retry_pending_handoffs

    d = _pending_recording(tmp_path)
    calls = []

    class _Api:
        async def post_audio_tracks(self, **kwargs):
            calls.append(kwargs)
            return {"detail": "queued"}

    recovered = await _retry_pending_handoffs(str(tmp_path), _Api())

    assert recovered == 1
    assert len(calls) == 1
    # The stored payload is replayed verbatim — a reconstructed duration of 0
    # would silently disable the backend's coverage guards (#421).
    assert calls[0]["duration_seconds"] == 4639
    assert calls[0]["uncaptured_member_ids"] == ["999"]
    assert calls[0]["guild_id"] == "g1"
    assert calls[0]["session_id"] == _uuid.UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")

    assert (d / MARKER).exists()
    assert read_recording_manifest(d)["handed_off"] is True


async def test_the_handoff_retry_sends_the_t0_it_kept(tmp_path):
    """A failed post is retried with the same wall-clock t0 (#1382); an older
    manifest without one sends None, which the client leaves out."""
    from questboard_bot.cogs.recording import update_recording_manifest
    from questboard_bot.main import _retry_pending_handoffs

    d = _pending_recording(tmp_path)
    update_recording_manifest(d, t0_utc=1_760_000_000.5)
    calls = []

    class _Api:
        async def post_audio_tracks(self, **kwargs):
            calls.append(kwargs)
            return {"detail": "queued"}

    await _retry_pending_handoffs(str(tmp_path), _Api())

    assert calls[0]["t0_utc"] == 1_760_000_000.5


async def test_a_retry_that_fails_again_keeps_the_audio_and_records_why(tmp_path):
    from questboard_bot.cogs.recording import read_recording_manifest
    from questboard_bot.main import _cleanup_audio_temp as sweep
    from questboard_bot.main import _retry_pending_handoffs

    d = _pending_recording(tmp_path)

    class _Api:
        async def post_audio_tracks(self, **kwargs):
            raise RuntimeError("still unreachable")

    recovered = await _retry_pending_handoffs(str(tmp_path), _Api())
    assert recovered == 0

    manifest = read_recording_manifest(d)
    assert manifest["handed_off"] is False
    assert manifest["attempts"] == 2
    assert "still unreachable" in manifest["last_error"]
    assert manifest["retry"] is True

    # And the sweep still will not touch it, however many attempts have failed.
    _age_dir(d, minutes_ago=60 * 24)
    sweep(str(tmp_path), min_age_minutes=60)
    assert (d / "123.wav").exists()


async def test_a_terminal_refusal_is_not_retried_forever(tmp_path):
    """#397's branch: the backend declining to overwrite is a final answer.

    The take is still kept — that is the whole point of #397 — but re-posting
    it every startup would just collect the same refusal.
    """
    from questboard_bot.cogs.recording import read_recording_manifest
    from questboard_bot.main import _retry_pending_handoffs

    d = _pending_recording(tmp_path)

    class AudioAlreadySubmittedError(Exception):
        pass

    class _Api:
        async def post_audio_tracks(self, **kwargs):
            raise AudioAlreadySubmittedError("already has a transcript")

    await _retry_pending_handoffs(str(tmp_path), _Api())
    assert read_recording_manifest(d)["retry"] is False

    # A second start does not ask again...
    asked = []

    class _Api2:
        async def post_audio_tracks(self, **kwargs):
            asked.append(kwargs)
            return {}

    await _retry_pending_handoffs(str(tmp_path), _Api2())
    assert asked == []
    # ...and the audio is still there.
    assert (d / "123.wav").exists()


# ── Recovery is wired to on_ready, once per process (#399) ────────────────────


async def test_recovery_runs_once_however_often_the_gateway_reconnects(monkeypatch):
    """on_ready fires again on every reconnect; recovery must not.

    A resumed gateway session re-fires on_ready, and re-encoding hours of audio
    on every network blip would be pointless at best. Worse, two concurrent
    runs over the same raw tracks race each other on the unlink.
    """
    import questboard_bot.main as main

    calls = []

    async def _fake_recovery(bot, audio_temp_dir):
        calls.append(audio_temp_dir)
        return {"sessions": 0, "recovered": 0, "failed": 0}

    monkeypatch.setattr(main, "recover_interrupted_recordings", _fake_recovery)

    class _Bot:
        """Just the on_ready path — no gateway, no cogs."""

        settings = type("S", (), {"audio_temp_dir": "/tmp/qb-audio", "redis_url": ""})()
        user = type("U", (), {"id": 1})()
        _redis_listener_task = None
        _recovery_started = False
        _recovery_task = None
        _apply_remote_settings = main.QuestBoardBot._apply_remote_settings
        api = type("A", (), {"get_bot_settings": staticmethod(lambda: None)})()

    bot = _Bot()

    async def _noop(self=None):
        return None

    bot._apply_remote_settings = _noop

    async def _fake_listener(_bot, _url):
        return None

    monkeypatch.setattr(main, "listen_for_bot_notifications", _fake_listener)

    await main.QuestBoardBot.on_ready(bot)
    await main.QuestBoardBot.on_ready(bot)
    await main.QuestBoardBot.on_ready(bot)

    assert bot._recovery_task is not None
    await bot._recovery_task
    assert calls == ["/tmp/qb-audio"]


# ── Gateway intents (#394) ────────────────────────────────────────────────────


def test_the_bot_does_not_request_the_message_content_intent(settings):
    """MESSAGE_CONTENT was privileged, unused, and a startup failure waiting.

    Nothing in the bot reads message text — every command is a slash command
    and there is no on_message handler — so requesting it only created a
    Developer Portal toggle a self-hoster could miss, and a crash loop if
    they did.
    """
    import questboard_bot.main as main

    bot = main.QuestBoardBot(settings)

    assert bot.intents.message_content is False
    # MEMBERS stays: voice-recv resolves an SSRC to a user through the member
    # cache, so per-speaker attribution depends on it.
    assert bot.intents.members is True
    # ...and the prefix has to stay when_mentioned. discord.py logs "Privileged
    # message content intent is missing, commands may not work as expected" on
    # every startup for any other prefix, which is noise on a bot with no
    # prefix commands — and noise is how a warning that matters gets missed.
    from discord.ext import commands as discord_commands

    assert bot.command_prefix is discord_commands.when_mentioned


# ── Startup failures that are configuration, not faults (#394) ────────────────


class _FakeGatewayBot:
    """Enough of commands.Bot for _run_discord_bot: an async context manager
    whose start() either returns or raises."""

    def __init__(self, exc: BaseException | None = None) -> None:
        self._exc = exc
        self.started_with: str | None = None
        self.exited = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc_info):
        self.exited = True
        return False

    async def start(self, token: str) -> None:
        self.started_with = token
        if self._exc is not None:
            raise self._exc


async def test_a_missing_privileged_intent_is_a_clean_exit_not_a_crash_loop(caplog):
    """Compose restarts the container whatever the exit code, so letting this
    escape would bury the one actionable line under identical tracebacks."""
    import logging

    import discord

    import questboard_bot.main as main

    bot = _FakeGatewayBot(discord.PrivilegedIntentsRequired(None))
    with caplog.at_level(logging.ERROR, logger="questboard_bot.main"):
        ok = await main._run_discord_bot(bot, "token")

    assert ok is False
    assert bot.exited is True
    # Actionable: names the exact toggle and where it lives.
    assert "Developer Portal" in caplog.text
    assert "SERVER MEMBERS INTENT" in caplog.text
    assert "does not need MESSAGE CONTENT INTENT" in caplog.text


async def test_an_invalid_token_is_still_a_clean_exit(caplog):
    """The pre-existing LoginFailure path keeps its behaviour."""
    import logging

    import discord

    import questboard_bot.main as main

    bot = _FakeGatewayBot(discord.LoginFailure("bad token"))
    with caplog.at_level(logging.ERROR, logger="questboard_bot.main"):
        ok = await main._run_discord_bot(bot, "token")

    assert ok is False
    assert "DISCORD_BOT_TOKEN is invalid" in caplog.text


async def test_a_bot_that_starts_normally_reports_success():
    import questboard_bot.main as main

    bot = _FakeGatewayBot()
    assert await main._run_discord_bot(bot, "a-real-token") is True
    assert bot.started_with == "a-real-token"


# ── The bot says what it is (#373) ────────────────────────────────────────────


def test_the_presence_points_at_help(settings):
    """The member list was the one place the bot could introduce itself unasked.

    Set in the constructor rather than from on_ready so it rides the IDENTIFY
    payload and survives every reconnect without a handler reapplying it.
    """
    from questboard_bot.main import PRESENCE_TEXT, QuestBoardBot

    bot = QuestBoardBot(settings)

    assert bot.activity is not None
    assert bot.activity.name == PRESENCE_TEXT
    assert "/help" in PRESENCE_TEXT


def test_the_help_cog_is_loaded():
    from questboard_bot.main import _COGS

    assert "questboard_bot.cogs.help" in _COGS


# ── Startup survives a full disk and rescues before it sweeps (#1619, #1620) ──


async def test_a_full_disk_does_not_stop_the_bot_from_starting(tmp_path, monkeypatch):
    """The upload landed; only the note about it could not be written."""
    from pathlib import Path

    from questboard_bot.main import _retry_pending_handoffs

    first = _pending_recording(tmp_path)
    second = _pending_recording(tmp_path, "bbbbbbbb-bbbb-cccc-dddd-eeeeeeeeeeee")
    api = MagicMock()
    api.post_audio_tracks = AsyncMock()

    def full(self, *_args, **_kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(Path, "write_text", full)

    assert await _retry_pending_handoffs(str(tmp_path), api) == 2

    assert api.post_audio_tracks.await_count == 2
    assert (first / "123.wav").exists()
    assert (second / "123.wav").exists()


async def test_startup_retries_uploads_before_it_sweeps(settings, monkeypatch):
    from questboard_bot import main

    order = []

    def step(name):
        async def run(*_args, **_kwargs):
            order.append(name)

        return run

    bot = MagicMock()
    bot.settings = settings
    bot.load_extension = AsyncMock()
    bot.tree.sync = AsyncMock()
    monkeypatch.setattr(main, "run_version_handshake", step("handshake"))
    monkeypatch.setattr(main, "_retry_pending_handoffs", step("retry"))
    monkeypatch.setattr(main, "_cleanup_audio_temp", lambda *_a: order.append("sweep"))

    await main.QuestBoardBot.setup_hook(bot)

    assert order == ["handshake", "retry", "sweep"]
