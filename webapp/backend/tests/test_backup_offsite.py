"""Off-host backup shipping and audio snapshots (#414).

The failure this covers is the one that ends an instance: the host is lost, and
the database, the recordings and every backup of the database go with it,
because they were all on the same disk. So most of these tests are about what
happens when something goes wrong — a backup feature that only works on the
happy path is decoration.
"""

import subprocess
import tarfile
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import delete, select

from app.database import AsyncSessionLocal
from app.models.app_setting import AppSetting
from app.models.backup_log import BackupLog, BackupStatus
from app.services.backup_offsite_service import (
    OffsiteBackupError,
    redact_remote,
    restore_remote,
    ship_to_remote,
    snapshot_directory,
    validate_remote,
)
from app.services.backup_path_service import get_backup_root
from app.services.settings_service import (
    KEY_BACKUP_CONFIG,
    get_backup_config,
    set_setting,
)
from app.tasks.reminder_tasks import _run_backup_async


@pytest.fixture(autouse=True)
async def _schema(engine):
    """Pull in the session-scoped schema explicitly, and leave no committed
    backup config or backup logs behind.

    The task tests below go through ``AsyncSessionLocal`` rather than the ``db``
    fixture, because they exercise the Celery task's own session handling. That
    means they request no fixture that builds the schema, so without this they
    pass or fail depending on whether something earlier in the run happened to
    create the tables first.

    ``_configure`` and friends write ``KEY_BACKUP_CONFIG`` through a real,
    committed session — the per-test rollback the ``db`` fixture gives every
    other test never applies here — so without resetting it afterwards,
    whichever of these tests happens to run last in a session leaves its own
    ``destination_path`` (or ``include_media``) behind for every unrelated
    test in every other file that reads the default, however far later it
    runs. The task tests also commit BackupLog rows that must be cleaned up
    after each test. The settings row is deleted, not emptied: a test that adds
    its own would otherwise find one there. Both are done unconditionally,
    whether or not this test wrote them.
    """
    yield
    async with AsyncSessionLocal() as db:
        await db.execute(delete(AppSetting).where(AppSetting.key == KEY_BACKUP_CONFIG))
        await db.execute(delete(BackupLog))
        await db.commit()


# ── Redaction ─────────────────────────────────────────────────────────────────


def test_a_named_remote_is_not_secret_and_is_kept_readable():
    """Operators need to see where their backups went."""
    assert redact_remote("s3-backups:my-bucket/questboard") == (
        "s3-backups:my-bucket/questboard"
    )


def test_an_inline_connection_string_has_its_credentials_removed():
    """rclone accepts credentials inline, and this field is easy to paste into.

    Without this the access key lands verbatim in backup_logs.destination and
    the admin audit log, readable by anyone who can see the backup history.
    """
    raw = ":s3,access_key_id=AKIAEXAMPLE,secret_access_key=s3cr3t:bucket/path"

    out = redact_remote(raw)

    assert "AKIAEXAMPLE" not in out
    assert "s3cr3t" not in out
    # Still says enough to identify the destination.
    assert out.startswith(":s3,")
    assert "bucket/path" in out


def test_redaction_drops_the_whole_parameter_block_not_known_key_names():
    """A redactor that only knows today's secret names leaks tomorrow's."""
    raw = ":s3,some_future_token=abc123,region=eu-west-1:bucket"

    out = redact_remote(raw)

    assert "abc123" not in out


def test_redacting_an_empty_remote_is_not_an_error():
    assert redact_remote("") == ""


def test_a_named_remote_with_parameters_has_them_removed():
    """rclone applies connection-string parameters to a configured remote too,
    and ``validate_remote`` accepts the shape — so this is as secret as the
    inline form, and was passed through verbatim before #753."""
    raw = "s3-backups,secret_access_key=s3cr3t:bucket/path"

    out = redact_remote(raw)

    assert "s3cr3t" not in out
    assert out == "s3-backups,<redacted>:bucket/path"


def test_a_quoted_parameter_containing_a_colon_does_not_leak_what_follows():
    """rclone needs a value with a colon quoted; splitting at the first colon
    would pass everything after ``https`` through as "the path"."""
    raw = ':s3,endpoint="https://s3.example.test",secret_access_key=s3cr3t:bucket'

    out = redact_remote(raw)

    assert "s3cr3t" not in out
    assert out == ":s3,<redacted>:bucket"


def test_rclone_output_is_scrubbed_of_a_named_remote_with_parameters():
    from app.services.backup_offsite_service import _redact_text

    raw = "s3-backups,secret_access_key=s3cr3t:bucket"
    scrubbed = _redact_text(f"Failed to copy: {raw}: denied", raw)

    assert "s3cr3t" not in scrubbed


# ── #795 (2): redaction by known values, not just the remote's shape ──────────
#
# The shape match above only catches rclone echoing the remote back exactly
# as configured. These cover the ways it does not: a parameter quoted on its
# own, the parameters re-ordered or re-quoted, and a value that turns up
# twice in the same message.


def test_a_secret_quoted_on_its_own_is_still_scrubbed():
    """rclone can print just the offending parameter, not the whole remote."""
    from app.services.backup_offsite_service import _redact_text

    raw = ":s3,access_key_id=AKIAEXAMPLE,secret_access_key=s3cr3tvalue:bucket"
    scrubbed = _redact_text('auth error: secret_access_key="s3cr3tvalue" rejected', raw)

    assert "s3cr3tvalue" not in scrubbed


def test_reordered_and_requoted_parameters_are_still_scrubbed():
    """rclone need not echo the parameters in the order they were configured."""
    from app.services.backup_offsite_service import _redact_text

    raw = ":s3,access_key_id=AKIAEXAMPLE,secret_access_key=s3cr3tvalue:bucket"
    # Re-ordered, and single-quoted rather than the configured bare form.
    scrubbed = _redact_text(
        "failed with secret_access_key='s3cr3tvalue' access_key_id='AKIAEXAMPLE'",
        raw,
    )

    assert "s3cr3tvalue" not in scrubbed
    assert "AKIAEXAMPLE" not in scrubbed


def test_a_value_appearing_twice_is_scrubbed_both_times():
    from app.services.backup_offsite_service import _redact_text

    raw = ":s3,secret_access_key=s3cr3tvalue:bucket"
    scrubbed = _redact_text(
        "s3cr3tvalue rejected: retrying with s3cr3tvalue failed too", raw
    )

    assert "s3cr3tvalue" not in scrubbed


def test_short_common_values_are_not_scrubbed():
    """Scrubbing every 2-3 character value would wall routine output in
    ``<redacted>`` for no privacy gained — see the docstring on
    ``_remote_secret_values``."""
    from app.services.backup_offsite_service import _redact_text

    raw = ":s3,env_auth=true,provider=AWS:bucket"
    scrubbed = _redact_text("provider=AWS env_auth=true copied fine", raw)

    # Neither "true" nor "AWS" is treated as a secret: both are under 4 chars
    # or common enough that redacting them on sight would be noise, not safety.
    assert scrubbed == "provider=AWS env_auth=true copied fine"


def test_a_value_with_no_parameters_scrubs_nothing_extra():
    """A named remote with no parameter block has nothing to scrub by value."""
    from app.services.backup_offsite_service import _redact_text

    raw = "s3-backups:my-bucket/questboard"
    text = "copied to s3-backups:my-bucket/questboard successfully"

    assert _redact_text(text, raw) == text


# ── #795 (3): the audio archive's path, derived for a row that predates it ────


def test_deriving_the_archive_path_from_a_dump_named_on_the_scheme():
    from app.services.backup_offsite_service import derive_audio_archive_path

    dump = Path("/app/backups/questboard_20260101T030000Z.dump")

    assert derive_audio_archive_path(dump) == Path(
        "/app/backups/questboard_audio_20260101T030000Z.tar.gz"
    )


def test_deriving_the_archive_path_from_a_manual_dump_finds_nothing():
    """A manual backup (``make backup-now``) is not named on this scheme, and
    guessing a path for it would be exactly the wrong answer a backup check
    must not give."""
    from app.services.backup_offsite_service import derive_audio_archive_path

    dump = Path("/app/backups/questboard_manual_20260101T030000Z.dump")

    assert derive_audio_archive_path(dump) is None


# ── Validation ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("value", ["", "   ", None])
def test_a_blank_remote_means_local_only(value):
    assert validate_remote(value) == ""


def test_a_valid_remote_is_accepted():
    assert validate_remote(" s3-backups:bucket/path ") == "s3-backups:bucket/path"


@pytest.mark.parametrize("value", ["not-a-remote", "/local/path", "s3-backups"])
def test_a_malformed_remote_is_rejected_at_save_time(value):
    """Fail when it is typed, not at 3am during the incident it was for."""
    with pytest.raises(ValueError):
        validate_remote(value)


@pytest.mark.parametrize(
    "value",
    ["--dry-run:", "--config:x", "--dump:headers", "-P:x", "-,x"],
)
def test_a_remote_that_looks_like_a_flag_is_rejected(value):
    """Argument injection: the remote becomes argv for a subprocess.

    None of these reach anything dangerous on today's rclone — its parser wants
    "=" or a separate argv element for a flag value, so a string carrying the
    "," or ":" this field requires comes back as "unknown flag" (verified
    against the binary in the backend image). But that is a property of
    rclone's current flag grammar, not of our input handling, and re-deriving
    it on every rclone upgrade is not a plan.
    """
    with pytest.raises(ValueError):
        validate_remote(value)


def test_the_leading_dash_rejection_is_what_rejects_a_flag_shaped_remote():
    """Pin the specific guard, not just that *something* rejected it.

    Two checks independently refuse a flag-shaped remote — the explicit
    leading-dash test and the tightened name pattern — so removing either one
    alone leaves the other catching every case. That redundancy is deliberate
    for a guard on subprocess argv, but it means a test asserting only
    "ValueError" cannot tell which layer is doing the work, and would stay
    green while one was quietly removed. The message distinguishes them.
    """
    with pytest.raises(ValueError, match="must not begin with"):
        validate_remote("--config:x")


def test_the_inline_connection_string_form_still_validates():
    """The tightened rule must not break the legitimate ':backend,…:path' form."""
    assert validate_remote(":s3,env_auth=true:bucket/path") == (
        ":s3,env_auth=true:bucket/path"
    )


def test_flag_parsing_is_terminated_before_the_operands(tmp_path):
    """The layer that does not depend on rclone's flag grammar.

    Verified against the image's rclone: after "--", a destination spelled
    "--dry-run:" is treated as a remote ("didn't find section in config file")
    rather than parsed as a flag.
    """
    f = tmp_path / "questboard_x.dump"
    f.write_bytes(b"dump")
    run, calls = _fake_rclone()

    with patch("shutil.which", return_value="/usr/bin/rclone"):
        with patch("subprocess.run", side_effect=run):
            ship_to_remote([f], "s3-backups:bucket", config_path="/etc/rclone.conf")

    cmd = calls[0]
    assert "--" in cmd, "flag parsing is never terminated"
    sep = cmd.index("--")
    # Everything the operator controls sits after the separator...
    assert cmd[sep + 1 :] == [str(f), "s3-backups:bucket"]
    # ...and everything we control sits before it.
    assert cmd[:sep] == ["rclone", "copy", "--config", "/etc/rclone.conf"]


# ── Audio snapshot ────────────────────────────────────────────────────────────


def test_the_audio_volume_is_captured_because_the_dump_cannot_contain_it(tmp_path):
    audio = tmp_path / "audio"
    (audio / "session-1").mkdir(parents=True)
    (audio / "session-1" / "111.wav").write_bytes(b"RIFFwav-bytes")
    dest = tmp_path / "out" / "audio.tar.gz"

    size = snapshot_directory(audio, dest)

    assert size > 0
    with tarfile.open(dest) as tar:
        assert "./session-1/111.wav" in tar.getnames()


def test_uploads_waiting_to_be_imported_are_not_in_the_media_snapshot(tmp_path):
    """#1054: a pending import is someone's whole campaign in transit, on the
    media volume because the worker reads it there. It is not media."""
    media = tmp_path / "media"
    pending = media / "private" / ".imports"
    pending.mkdir(parents=True)
    (pending / "7f3c1d1e-0000-4000-8000-000000000001.zip").write_bytes(b"PK-an-export")
    kept = media / "private" / "campaigns" / "c1" / "files"
    kept.mkdir(parents=True)
    (kept / "handout.txt").write_bytes(b"a handout")
    # A campaign's own file of a similar name is still a campaign's file.
    (kept / ".imports").write_bytes(b"not the pending directory")
    # And the exclusion is of that one directory, exactly: a sibling whose
    # name only starts the same way, a file of the same name one level up,
    # and a directory of the same name elsewhere are all kept.
    sibling = media / "private" / ".importsX"
    sibling.mkdir()
    (sibling / "kept.zip").write_bytes(b"PK-kept")
    (media / ".imports").write_bytes(b"a file, at the top")
    elsewhere = media / "campaigns" / "private" / ".imports"
    elsewhere.mkdir(parents=True)
    (elsewhere / "kept.txt").write_bytes(b"kept")
    dest = tmp_path / "out" / "media.tar.gz"

    assert snapshot_directory(media, dest, leave_out=("private/.imports",)) > 0

    with tarfile.open(dest) as tar:
        names = set(tar.getnames())
    assert "./private/campaigns/c1/files/handout.txt" in names
    assert "./private/campaigns/c1/files/.imports" in names
    assert {"./private/.importsX", "./private/.importsX/kept.zip"} <= names
    assert "./.imports" in names
    assert "./campaigns/private/.imports/kept.txt" in names
    assert "./private" in names
    left_out = {name for name in names if name.startswith("./private/.imports")}
    assert left_out == {"./private/.importsX", "./private/.importsX/kept.zip"}


def test_a_file_named_like_the_pending_directory_is_not_left_out(tmp_path):
    """Where ``private/.imports`` is a file and not the directory, it is
    still exactly that name that is left out, and nothing beside it."""
    media = tmp_path / "media"
    (media / "private").mkdir(parents=True)
    (media / "private" / ".imports.bak").write_bytes(b"kept")
    (media / "private" / "x.imports").write_bytes(b"kept")
    dest = tmp_path / "out" / "media.tar.gz"
    snapshot_directory(media, dest, leave_out=("private/.imports",))
    with tarfile.open(dest) as tar:
        names = set(tar.getnames())
    assert {"./private/.imports.bak", "./private/x.imports"} <= names


def test_a_missing_audio_volume_is_reported_as_nothing_not_as_a_failure(tmp_path):
    """A fresh install has no audio yet; that must not fail the DB backup."""
    assert snapshot_directory(tmp_path / "nope", tmp_path / "a.tar.gz") == 0


# ── Shipping ──────────────────────────────────────────────────────────────────


def _operand(cmd):
    """The source path rclone was given — the first argument after ``--``.

    Indexed off the separator rather than a fixed position so these tests do
    not silently stop asserting anything if the flag layout changes.
    """
    return cmd[cmd.index("--") + 1]


def _fake_rclone(returncode=0, stderr=b""):
    calls = []

    def run(cmd, capture_output=False, timeout=None, check=False):
        calls.append(list(cmd))

        class R:
            pass

        R.returncode = returncode
        R.stderr = stderr
        R.stdout = b""
        return R()

    return run, calls


def test_shipping_uses_copy_and_never_sync(tmp_path):
    """The single most important assertion in this file.

    `rclone sync` makes the destination mirror the source, so a run whose local
    backup directory was empty — a fresh volume, a bad mount, the disk failure
    this feature exists for — would delete the entire off-host backup set at
    exactly the moment it became the only copy.
    """
    f = tmp_path / "questboard_x.dump"
    f.write_bytes(b"dump")
    run, calls = _fake_rclone()

    with patch("shutil.which", return_value="/usr/bin/rclone"):
        with patch("subprocess.run", side_effect=run):
            ship_to_remote([f], "s3-backups:bucket/path")

    assert calls, "rclone was never invoked"
    for cmd in calls:
        assert cmd[0] == "rclone"
        assert "sync" not in cmd
        assert "copy" in cmd


def test_every_artefact_is_shipped_not_just_the_dump(tmp_path):
    dump = tmp_path / "questboard_x.dump"
    dump.write_bytes(b"dump")
    audio = tmp_path / "questboard_audio_x.tar.gz"
    audio.write_bytes(b"tar")
    run, calls = _fake_rclone()

    with patch("shutil.which", return_value="/usr/bin/rclone"):
        with patch("subprocess.run", side_effect=run):
            ship_to_remote([dump, audio], "s3-backups:bucket")

    shipped = {Path(_operand(cmd)).name for cmd in calls}
    assert shipped == {"questboard_x.dump", "questboard_audio_x.tar.gz"}


def test_a_configured_remote_without_rclone_installed_is_an_error(tmp_path):
    """Silently skipping would record a success for a backup that never left."""
    f = tmp_path / "d.dump"
    f.write_bytes(b"x")

    with patch("shutil.which", return_value=None):
        with pytest.raises(OffsiteBackupError, match="rclone is not installed"):
            ship_to_remote([f], "s3-backups:bucket")


def test_rclone_failure_output_cannot_leak_the_connection_string(tmp_path):
    """rclone echoes the destination on failure, straight into backup_logs."""
    f = tmp_path / "d.dump"
    f.write_bytes(b"x")
    secret = ":s3,secret_access_key=LEAKYVALUE:bucket"
    run, _ = _fake_rclone(returncode=1, stderr=f"failed to copy to {secret}".encode())

    with patch("shutil.which", return_value="/usr/bin/rclone"):
        with patch("subprocess.run", side_effect=run):
            with pytest.raises(OffsiteBackupError) as exc:
                ship_to_remote([f], secret)

    assert "LEAKYVALUE" not in str(exc.value)


def test_a_timeout_is_a_failure_not_a_hang(tmp_path):
    f = tmp_path / "d.dump"
    f.write_bytes(b"x")

    def run(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, 1)

    with patch("shutil.which", return_value="/usr/bin/rclone"):
        with patch("subprocess.run", side_effect=run):
            with pytest.raises(OffsiteBackupError, match="timed out"):
                ship_to_remote([f], "s3-backups:bucket")


# ── The task end to end ───────────────────────────────────────────────────────


async def _configure(**overrides):
    config = {
        "enabled": True,
        "destination_path": "offsite-tests",
        "retention_count": 2,
    }
    config.update(overrides)
    (get_backup_root() / "offsite-tests").mkdir(parents=True, exist_ok=True)
    async with AsyncSessionLocal() as db:
        await set_setting(db, KEY_BACKUP_CONFIG, config)


def _fake_pg_dump(extra=None):
    def run(command, capture_output=False, env=None, timeout=None, check=False):
        class R:
            returncode = 0
            stderr = b""
            stdout = b""

        if command[:2] == ["pg_dump", "--version"]:
            R.stdout = b"pg_dump (PostgreSQL) 16.15"
            return R()
        if command[0] == "pg_dump":
            dest = next(a for a in command if a.startswith("--file="))
            Path(dest.split("=", 1)[1]).write_bytes(b"dump-bytes")
            return R()
        if extra is not None:
            return extra(command)
        return R()

    return run


async def _latest_log():
    async with AsyncSessionLocal() as db:
        return await db.scalar(
            select(BackupLog).order_by(BackupLog.started_at.desc()).limit(1)
        )


async def test_a_backup_that_cannot_leave_the_host_is_recorded_as_failed():
    """The whole point of #414.

    pg_dump succeeded, so the old code would have logged success — for a dump
    sitting on the disk it was meant to protect. That is the state this issue
    exists to stop reporting as a working backup.
    """
    await _configure(remote="s3-backups:bucket/path")

    def rclone_fails(command):
        class R:
            returncode = 1
            stderr = b"connection refused"
            stdout = b""

        return R()

    with patch("shutil.which", return_value="/usr/bin/rclone"):
        with patch("subprocess.run", side_effect=_fake_pg_dump(rclone_fails)):
            await _run_backup_async(force=True)

    row = await _latest_log()
    assert row.status == BackupStatus.failed
    assert "rclone" in (row.error_message or "")


async def test_a_failed_shipment_keeps_the_local_dump():
    """Losing the local copy too would make a bad night catastrophic."""
    await _configure(remote="s3-backups:bucket/path")

    def rclone_fails(command):
        class R:
            returncode = 1
            stderr = b"nope"
            stdout = b""

        return R()

    with patch("shutil.which", return_value="/usr/bin/rclone"):
        with patch("subprocess.run", side_effect=_fake_pg_dump(rclone_fails)):
            await _run_backup_async(force=True)

    dumps = list((get_backup_root() / "offsite-tests").glob("questboard_*.dump"))
    assert dumps, "the local dump was destroyed by a shipping failure"


async def test_local_only_backups_still_work_and_never_invoke_rclone():
    """An install that predates this feature must be unaffected."""
    await _configure()
    seen = []

    def watch(command):
        seen.append(command[0])

        class R:
            returncode = 0
            stderr = b""
            stdout = b""

        return R()

    with patch("subprocess.run", side_effect=_fake_pg_dump(watch)):
        await _run_backup_async(force=True)

    row = await _latest_log()
    assert row.status == BackupStatus.success
    assert "rclone" not in seen


async def test_the_audio_snapshot_is_shipped_alongside_the_dump(tmp_path):
    await _configure(remote="s3-backups:bucket", include_audio=True)
    audio = tmp_path / "audio"
    (audio / "s1").mkdir(parents=True)
    (audio / "s1" / "1.wav").write_bytes(b"wav")

    shipped = []

    def rclone_ok(command):
        if command[0] == "rclone":
            shipped.append(Path(_operand(command)).name)

        class R:
            returncode = 0
            stderr = b""
            stdout = b""

        return R()

    with patch("app.config.settings.audio_temp_dir", str(audio)):
        with patch("shutil.which", return_value="/usr/bin/rclone"):
            with patch("subprocess.run", side_effect=_fake_pg_dump(rclone_ok)):
                await _run_backup_async(force=True)

    assert any(
        name.startswith("questboard_audio_") for name in shipped
    ), "the audio volume was not shipped; the DB dump cannot contain it"
    row = await _latest_log()
    assert row.status == BackupStatus.success


async def test_the_audio_archive_s_path_is_recorded_on_the_row(tmp_path):
    """#795 (3): a restore helper should not have to derive this name."""
    await _configure(include_audio=True)
    audio = tmp_path / "audio"
    (audio / "s1").mkdir(parents=True)
    (audio / "s1" / "1.wav").write_bytes(b"wav")

    with patch("app.config.settings.audio_temp_dir", str(audio)):
        with patch("subprocess.run", side_effect=_fake_pg_dump()):
            await _run_backup_async(force=True)

    row = await _latest_log()
    assert row.status == BackupStatus.success
    assert row.audio_archive_path is not None
    archive = Path(row.audio_archive_path)
    assert archive.is_file()
    assert archive.name.startswith("questboard_audio_")
    assert archive.parent == Path(row.destination).parent


async def test_no_audio_archive_path_is_recorded_when_no_archive_was_made():
    """`include_audio` off by default (#414): the common case leaves it null."""
    await _configure()

    with patch("subprocess.run", side_effect=_fake_pg_dump()):
        await _run_backup_async(force=True)

    row = await _latest_log()
    assert row.status == BackupStatus.success
    assert row.audio_archive_path is None


async def test_the_stored_destination_never_contains_credentials():
    await _configure(remote=":s3,secret_access_key=LEAKY:bucket")

    def rclone_ok(command):
        class R:
            returncode = 0
            stderr = b""
            stdout = b""

        return R()

    with patch("shutil.which", return_value="/usr/bin/rclone"):
        with patch("subprocess.run", side_effect=_fake_pg_dump(rclone_ok)):
            await _run_backup_async(force=True)

    row = await _latest_log()
    assert row.status == BackupStatus.success
    assert "LEAKY" not in (row.destination or "")
    assert "LEAKY" not in (row.remote_destination or "")
    assert row.remote_destination == ":s3,<redacted>:bucket"


# ── #753: a shipped backup keeps its local path ───────────────────────────────


def _rclone_ok(command):
    class R:
        returncode = 0
        stderr = b""
        stdout = b""

    return R()


async def test_a_local_only_backup_records_a_path_that_opens():
    await _configure()

    with patch("subprocess.run", side_effect=_fake_pg_dump()):
        await _run_backup_async(force=True)

    row = await _latest_log()
    assert row.status == BackupStatus.success
    assert row.remote_destination is None
    path = Path(row.destination)
    assert path.is_file()
    assert path.read_bytes() == b"dump-bytes"
    assert path.parent == (get_backup_root() / "offsite-tests").resolve()


async def test_a_shipped_backup_records_both_and_reads_back(admin_client):
    """The failure #753 was filed for, end to end.

    Before, the row's only location was ``s3-backups:bucket/path`` and the
    read-back said "No local copy of this backup was found" for exactly the
    instances that had configured an off-host copy.
    """
    await _configure(remote="s3-backups:bucket/path")

    with patch("shutil.which", return_value="/usr/bin/rclone"):
        with patch("subprocess.run", side_effect=_fake_pg_dump(_rclone_ok)):
            await _run_backup_async(force=True)

    row = await _latest_log()
    assert row.status == BackupStatus.success
    assert row.remote_destination == "s3-backups:bucket/path"
    assert Path(row.destination).is_file()
    assert Path(row.destination).name.startswith("questboard_")

    class Listed:
        returncode = 0
        stdout = b"111; 1259 24576 TABLE public campaigns postgres\n"
        stderr = b""

    with (
        patch("shutil.which", return_value="/usr/bin/pg_restore"),
        patch("subprocess.run", return_value=Listed()) as pg_restore,
    ):
        resp = await admin_client.post(
            "/api/admin/backup/verify", json={"log_id": str(row.id)}
        )

    data = resp.json()
    assert data["verified"] is True, data
    assert data["path"] == row.destination
    assert pg_restore.call_args_list[0].args[0] == [
        "pg_restore",
        "--list",
        row.destination,
    ]


async def test_a_failed_shipment_still_says_where_the_local_dump_is():
    """The run failed, but the dump did not: the row says where it is."""
    await _configure(remote="s3-backups:bucket/path")

    def rclone_fails(command):
        class R:
            returncode = 1
            stderr = b"nope"
            stdout = b""

        return R()

    with patch("shutil.which", return_value="/usr/bin/rclone"):
        with patch("subprocess.run", side_effect=_fake_pg_dump(rclone_fails)):
            await _run_backup_async(force=True)

    row = await _latest_log()
    assert row.status == BackupStatus.failed
    assert row.destination and Path(row.destination).is_file()
    # Nothing reached the remote, so the row does not claim it did.
    assert row.remote_destination is None


async def test_the_backup_log_reply_never_carries_an_unredacted_remote(admin_client):
    await _configure(remote="s3-backups,secret_access_key=LEAKYNAMED:bucket")

    with patch("shutil.which", return_value="/usr/bin/rclone"):
        with patch("subprocess.run", side_effect=_fake_pg_dump(_rclone_ok)):
            await _run_backup_async(force=True)

    resp = await admin_client.get("/api/admin/backup/logs")
    assert resp.status_code == 200
    assert "LEAKYNAMED" not in resp.text
    assert "s3-backups,<redacted>:bucket" in resp.text


# ── The redacted form coming back from the form (#1604) ───────────────────────


@pytest.mark.parametrize(
    "stored, typed, meant",
    [
        (":s3,key=K:a/b", ":s3,<redacted>:a/b", ":s3,key=K:a/b"),
        (":s3,key=K:a/b", " :s3,<redacted>:c ", ":s3,key=K:c"),
        ("nas,pass=K:a", "nas,<redacted>:b", "nas,pass=K:b"),
        # A quoted value with colons in it stays whole.
        (
            ':s3,endpoint="https://x:9000",key=K:a',
            ":s3,<redacted>:b",
            ':s3,endpoint="https://x:9000",key=K:b',
        ),
        # Nothing redacted: what was typed is what is meant.
        (":s3,key=K:a", "nas:a", "nas:a"),
        (":s3,key=K:a", "", ""),
    ],
)
def test_restore_remote(stored, typed, meant):
    assert restore_remote(typed, stored) == meant


@pytest.mark.parametrize(
    "stored, typed",
    [
        (":s3,key=K:a", ":b2,<redacted>:a"),
        (":s3,key=K:a", "s3,<redacted>:a"),
        (":s3,key=K:a", ":s3,<redacted>,endpoint=x:a"),
        (":s3,key=K:a", ":s3,<redacted>:<redacted>"),
        ("nas:a", "nas,<redacted>:a"),
        ("", ":s3,<redacted>:a"),
    ],
)
def test_restore_remote_refuses_when_more_than_the_folder_changed(stored, typed):
    with pytest.raises(ValueError, match="whole destination") as refused:
        restore_remote(typed, stored)
    assert "key=K" not in str(refused.value)


def test_validate_remote_refuses_the_placeholder():
    with pytest.raises(ValueError, match="whole destination"):
        validate_remote(":s3,<redacted>:a")


# ── Config compatibility ──────────────────────────────────────────────────────


async def test_a_config_written_before_this_feature_still_loads():
    """Neither key exists on an existing install; it must stay local-only."""
    async with AsyncSessionLocal() as db:
        await set_setting(
            db,
            KEY_BACKUP_CONFIG,
            {"enabled": True, "destination_path": ".", "retention_count": 3},
        )
        config = await get_backup_config(db)

    assert config.remote == ""
    assert config.include_audio is False


async def test_audio_snapshots_are_off_by_default():
    """Unlike `enabled`, this one could multiply an install's disk on upgrade."""
    async with AsyncSessionLocal() as db:
        await set_setting(db, KEY_BACKUP_CONFIG, {})
        config = await get_backup_config(db)

    assert config.include_audio is False


async def test_media_snapshots_are_on_by_default():
    """Unlike `include_audio`, this one (#795, IS-396, A6) ships on: uploaded
    media is content someone put there on purpose, not an incidental
    recording, and losing it silently is worse than the disk it costs."""
    async with AsyncSessionLocal() as db:
        await set_setting(db, KEY_BACKUP_CONFIG, {})
        config = await get_backup_config(db)

    assert config.include_media is True


async def test_a_config_written_before_media_snapshots_existed_still_loads():
    async with AsyncSessionLocal() as db:
        await set_setting(
            db,
            KEY_BACKUP_CONFIG,
            {"enabled": True, "destination_path": ".", "retention_count": 3},
        )
        config = await get_backup_config(db)

    assert config.include_media is True


# ── Media snapshots (#795, IS-396, A6) ─────────────────────────────────────────


async def test_the_media_snapshot_is_shipped_alongside_the_dump(tmp_path):
    await _configure(remote="s3-backups:bucket")
    media = tmp_path / "media"
    (media / "c1").mkdir(parents=True)
    (media / "c1" / "scene.png").write_bytes(b"png")

    shipped = []

    def rclone_ok(command):
        if command[0] == "rclone":
            shipped.append(Path(_operand(command)).name)

        class R:
            returncode = 0
            stderr = b""
            stdout = b""

        return R()

    with patch("app.config.settings.media_root", str(media)):
        with patch("shutil.which", return_value="/usr/bin/rclone"):
            with patch("subprocess.run", side_effect=_fake_pg_dump(rclone_ok)):
                await _run_backup_async(force=True)

    assert any(
        name.startswith("questboard_media_") for name in shipped
    ), "the media volume was not shipped; the DB dump cannot contain it"
    row = await _latest_log()
    assert row.status == BackupStatus.success


async def test_the_media_archive_s_path_is_recorded_on_the_row(tmp_path):
    media = tmp_path / "media"
    (media / "c1").mkdir(parents=True)
    (media / "c1" / "scene.png").write_bytes(b"png")

    with patch("app.config.settings.media_root", str(media)):
        with patch("subprocess.run", side_effect=_fake_pg_dump()):
            await _run_backup_async(force=True)

    row = await _latest_log()
    assert row.status == BackupStatus.success
    assert row.media_archive_path is not None
    archive = Path(row.media_archive_path)
    assert archive.is_file()
    assert archive.name.startswith("questboard_media_")
    assert archive.parent == Path(row.destination).parent


async def test_no_media_archive_path_is_recorded_when_turned_off():
    await _configure(include_media=False)

    with patch("subprocess.run", side_effect=_fake_pg_dump()):
        await _run_backup_async(force=True)

    row = await _latest_log()
    assert row.status == BackupStatus.success
    assert row.media_archive_path is None
