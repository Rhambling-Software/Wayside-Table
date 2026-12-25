"""Shipping backups off the host that made them, and snapshotting audio (#414).

The product's only backup mechanism wrote a `pg_dump` to a directory on the
same host it was backing up. Losing that host — hardware fault, accidental
deprovisioning, ransomware — took the database, the recordings, and every
backup of the database at the same moment, for every group on the instance.
A backup that only exists on the machine it protects is not a backup.

Two pieces live here:

* :func:`snapshot_directory` — a tar of a volume of files (the recordings, the
  uploaded media), which the DB dump does not and cannot contain.
* :func:`ship_to_remote` — an ``rclone copy`` of the finished artefacts to
  wherever the operator has configured.

**Why rclone rather than an S3 SDK.** One mechanism covers S3, B2, SFTP,
WebDAV and the rest, so a self-hoster with a NAS is served as well as a hosted
instance on object storage; `docs/OPERATIONS.md` already recommended it for the
manual version of this job; and rclone keeps its own credentials, so Wayside
Table never stores another secret it would have to encrypt, rotate, and leak.
"""

import logging
import re
import shutil
import subprocess
import tarfile
from pathlib import Path

from app.services.backup_dump_service import PARTIAL_SUFFIX

log = logging.getLogger(__name__)

# Generous, because these are large files over someone else's network. The
# point of a nightly job is that it finishes before the next one, not that it
# finishes quickly.
DEFAULT_SHIP_TIMEOUT_SECONDS = 3600
DEFAULT_ARCHIVE_TIMEOUT_SECONDS = 1800


class OffsiteBackupError(RuntimeError):
    """Raised when a backup could not be placed off-host."""


# What stands in for a parameter block wherever a remote is shown.
REDACTED = "<redacted>"


def redact_remote(remote: str) -> str:
    """Hide anything secret in a remote spec before it reaches a log or the DB.

    A named remote (``s3-backups:bucket/path``) is an alias into the operator's
    own rclone config and carries nothing sensitive. But rclone also accepts an
    inline *connection string* — ``:s3,access_key_id=AKIA…,secret_access_key=…:bucket``
    — which carries live credentials in the value itself. That form is easy to
    paste into an admin field without realising it will be written to
    `backup_logs.remote_destination` and read back by anyone who can see the
    backup history.

    So the parameter section is replaced wholesale rather than pattern-matched
    for known key names: a redactor that only knows the secrets it was told
    about leaks the next one rclone adds.

    Two shapes of parameter block are covered, because rclone accepts both and
    ``validate_remote`` lets both through (#753):

    * inline, ``:backend,params:path``;
    * on a *named* remote, ``name,params:path`` — rclone applies connection
      string parameters to a configured remote too, so
      ``s3-backups,secret_access_key=…:bucket`` is as secret as the inline form.

    The path is taken after the **last** colon, not the first. A parameter value
    containing a colon must be quoted to rclone (``endpoint="https://…"``), and
    splitting at the first colon would hand everything after ``https`` —
    including any later secret — through as "the path". Splitting at the last
    one can only over-redact a path that itself contains a colon.
    """
    if not remote:
        return ""
    # (":" or "") name "," params ":" path → keep the name and the path.
    match = re.match(r"^(:?)([A-Za-z0-9_][A-Za-z0-9_-]*),", remote)
    if match:
        rest = remote[match.end() :]
        path = rest.rpartition(":")[2] if ":" in rest else ""
        return f"{match.group(1)}{match.group(2)},{REDACTED}:{path}"
    if remote.startswith(":"):
        return f":{REDACTED}"
    return remote


def restore_remote(typed: str, stored: str) -> str:
    """The remote an administrator means by *typed*, given what is *stored*.

    The form shows :func:`redact_remote`'s version of the stored value, so what
    comes back may still have the placeholder in it (#1604). If only the folder
    after it changed, the stored parameters are put back in its place. If
    anything before the folder changed, the stored parameters may not belong
    to the new destination, so it is refused rather than guessed at.
    """
    trimmed = typed.strip()
    if REDACTED not in trimmed:
        return typed
    shown = redact_remote(stored)
    if trimmed == shown:
        return stored
    marker = f",{REDACTED}:"
    if marker in shown:
        kept = shown[: shown.index(marker) + len(marker)]
        folder = trimmed[len(kept) :]
        if trimmed.startswith(kept) and REDACTED not in folder:
            return f"{stored.rpartition(':')[0]}:{folder}"
    raise ValueError(
        "The saved keys can only be kept when nothing but the folder changes. "
        "Type the whole destination again, including its keys."
    )


def validate_remote(remote: str | None) -> str:
    """Normalise a configured remote, or "" for "no off-host copy".

    Rejects anything that is not recognisably an rclone destination, so a
    mistyped value fails when it is saved rather than silently at 3am when the
    backup it was supposed to protect is the one that needed it.
    """
    if remote is None:
        return ""
    trimmed = remote.strip()
    if not trimmed:
        return ""

    # No leading dash, so a remote can never look like a flag to rclone.
    #
    # This is defence in depth rather than a live hole: the check below already
    # demands a "," or ":" straight after the name, and rclone's parser accepts
    # neither in flag syntax, so probes like "--dry-run:", "--config:x",
    # "--dump:headers" and "-P:x" all come back as "unknown flag" today. But
    # that argument is a property of rclone's *current* flag grammar, and it
    # would have to be re-derived every time rclone adds a flag. Rejecting the
    # shape outright — with the "--" separator in ship_to_remote as the second
    # layer — costs two lines and removes the need to make the argument at all.
    #
    # Only an admin can set this field, so the exposure was never anonymous;
    # but "admin of the app" and "can hand arbitrary flags to a subprocess" are
    # different privileges, and --config or --dump would bridge them.
    if trimmed.startswith("-"):
        raise ValueError("Remote must not begin with '-'")

    # The placeholder is never a real destination (see restore_remote).
    if REDACTED in trimmed:
        raise ValueError(
            f"Remote still has {REDACTED} in it. "
            "Type the whole destination again, including its keys."
        )

    # Either ":backend,params:path" (inline) or "name:path" (configured remote).
    #
    # The name may not *start* with a dash either, which duplicates the check
    # above on purpose: it is what still refuses a flag-shaped remote if that
    # one is ever removed as redundant. No test can observe this clause
    # independently while the explicit check stands in front of it — that is
    # the nature of the redundancy, not an oversight.
    if not re.match(r"^:?[A-Za-z0-9_][A-Za-z0-9_-]*[,:]", trimmed):
        raise ValueError(
            "Remote must be an rclone destination, e.g. 's3-backups:my-bucket/questboard'"
        )
    if ":" not in trimmed.lstrip(":"):
        raise ValueError(
            "Remote must include a colon separating the remote name from the path, "
            "e.g. 's3-backups:my-bucket/questboard'"
        )
    return trimmed


def rclone_available() -> bool:
    """Is the rclone binary on PATH?"""
    return shutil.which("rclone") is not None


def snapshot_directory(
    source_dir: Path,
    dest_path: Path,
    *,
    timeout: int = DEFAULT_ARCHIVE_TIMEOUT_SECONDS,
    leave_out: tuple[str, ...] = (),
) -> int:
    """Tar *source_dir* to *dest_path*. Returns the archive size in bytes.

    *leave_out* names directories, relative to *source_dir*, that are not
    part of what the volume is for and are not archived, nor anything under
    them. The media snapshot leaves out the uploads waiting to be imported
    (``private/.imports``, #1054): they are other servers' campaigns in
    transit, up to the import limit each, gone within the hour, and no
    restore would know what to do with one.

    Shared by the audio and media snapshots (#795, IS-396, A6) — same volume
    shape, same caveats, different directory. Originally written for audio
    alone (as ``snapshot_audio_volume``); the DB dump cannot contain either:
    the recordings and the uploaded media are files on their own volumes, and
    only their metadata is in Postgres. `docs/OPERATIONS.md` used to call the
    audio volume "transient scratch … nothing here needs to survive a
    restore", and that stopped being true some time ago — `process_audio`
    never deletes a session directory (it waits for a GM to approve it),
    `retain_indefinitely` is a supported retention mode, and a session whose
    transcription *failed* has its audio as the only copy of anything at all.
    Uploaded media (a scene's image, a handout) is content someone put there
    on purpose and was never "scratch" in the first place.

    Consistency caveat, which the docs also carry: a file being written while
    this runs is captured mid-write. Nothing is locked, because the
    alternative is blocking a live session's capture (or an upload) to take a
    backup. A torn tail on one in-progress file is an acceptable price; every
    completed file in the same archive is intact.
    """
    if not source_dir.is_dir():
        log.info("Volume %s does not exist; skipping snapshot.", source_dir)
        return 0

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    # tarfile rather than shelling out to tar: no extra binary to depend on,
    # and the errors come back as exceptions rather than a return code.
    skipped = {f"./{name.strip('/')}" for name in leave_out}

    def kept(member: tarfile.TarInfo) -> tarfile.TarInfo | None:
        if member.name in skipped or any(
            member.name.startswith(f"{name}/") for name in skipped
        ):
            return None
        return member

    # Renamed into place once whole, for the reason write_database_dump gives.
    partial = dest_path.with_name(dest_path.name + PARTIAL_SUFFIX)
    try:
        with tarfile.open(partial, "w:gz") as tar:
            tar.add(source_dir, arcname=".", filter=kept)
        partial.replace(dest_path)
    finally:
        partial.unlink(missing_ok=True)
    return dest_path.stat().st_size


def ship_to_remote(
    paths: list[Path],
    remote: str,
    *,
    timeout: int = DEFAULT_SHIP_TIMEOUT_SECONDS,
    config_path: str | None = None,
) -> str:
    """Copy *paths* to *remote* with rclone. Returns the redacted destination.

    Uses ``rclone copy``, never ``rclone sync``, and that is deliberate rather
    than incidental. ``sync`` makes the destination mirror the source, so a run
    whose local backup directory was empty — a fresh volume, a bad mount, the
    disk failure this whole feature exists for — would delete the entire
    off-host backup set at exactly the moment it became the only copy. That is
    the same shape as the guard in `reconcile_audio_directories`: an empty
    source is evidence of a problem, never an instruction to delete.

    The cost is that the remote is never pruned by us. That is the right trade
    — object storage lifecycle rules and `rclone delete --min-age` both exist,
    and unbounded storage is recoverable while a deleted backup set is not.
    `docs/OPERATIONS.md` covers it.

    Raises :class:`OffsiteBackupError` on any failure, including rclone being
    absent, so the caller records a *failed* backup rather than a success that
    only ever existed on the host it was protecting.
    """
    if not paths:
        raise OffsiteBackupError("Nothing to ship")
    if not rclone_available():
        raise OffsiteBackupError(
            "An off-host backup remote is configured but rclone is not installed "
            "in this image. The local dump was written and kept."
        )

    safe_remote = redact_remote(remote)
    env_note = f" (config: {config_path})" if config_path else ""

    for path in paths:
        # "--" ends flag parsing, so neither the local path nor the operator's
        # remote can be read as a flag however they are spelled. Verified
        # against the rclone in this image: with it, "--dry-run:" is treated as
        # a destination ("didn't find section in config file") rather than an
        # unknown flag. validate_remote is the first layer; this is the one
        # that does not depend on rclone's flag grammar staying as it is.
        cmd = ["rclone", "copy"]
        if config_path:
            cmd += ["--config", config_path]
        cmd += ["--", str(path), remote]
        try:
            result = subprocess.run(
                cmd, capture_output=True, timeout=timeout, check=False
            )
        except subprocess.TimeoutExpired as exc:
            raise OffsiteBackupError(
                f"rclone timed out after {timeout}s copying {path.name} to {safe_remote}"
            ) from exc
        except OSError as exc:
            raise OffsiteBackupError(f"Could not run rclone: {exc}") from exc

        if result.returncode != 0:
            # rclone echoes the destination on failure, so its stderr can carry
            # an inline connection string straight into backup_logs.
            stderr = _redact_text(result.stderr.decode(errors="replace"), remote)
            raise OffsiteBackupError(
                f"rclone failed copying {path.name} to {safe_remote}: "
                f"{stderr.strip() or 'exited non-zero'}"
            )

    log.info(
        "Shipped %d backup artefact(s) off-host to %s%s",
        len(paths),
        safe_remote,
        env_note,
    )
    return safe_remote


def _remote_secret_values(remote: str) -> list[str]:
    """Every parameter *value* configured on ``remote``, worth scrubbing on sight.

    Matching the remote's own shape (as ``_redact_text`` did before #795)
    only catches rclone echoing the remote back **exactly** as configured.
    rclone is just as happy to print an error that quotes one parameter on
    its own, or with the parameters re-ordered, or re-quoted — none of which
    match the shape check. So this pulls each parameter's value out on its
    own, and the caller scrubs every occurrence of each one independently, on
    top of the shape match.

    Values of 4 characters or fewer are skipped: short, common strings like
    ``s3`` or ``true`` turn up in rclone's own routine output constantly, and
    scrubbing them on sight would turn an ordinary log line into a wall of
    ``<redacted>`` for no privacy gained. (The cutoff is "longer than 4", not
    "4 or more" — ``true``, the flag value named as an example of what must
    stay readable, is itself 4 characters.)
    """
    match = re.match(r"^(:?)([A-Za-z0-9_][A-Za-z0-9_-]*),", remote)
    if not match:
        return []
    rest = remote[match.end() :]
    params = rest.rpartition(":")[0] if ":" in rest else rest

    values: list[str] = []
    for token in params.split(","):
        token = token.strip()
        if not token or "=" not in token:
            continue
        _, _, value = token.partition("=")
        value = value.strip().strip("'\"")
        if len(value) > 4:
            values.append(value)
    return values


def _redact_text(text: str, remote: str) -> str:
    """Strip a verbatim remote spec out of captured output, by shape and by value."""
    if not remote:
        return text
    safe = redact_remote(remote)
    if safe != remote:
        text = text.replace(remote, safe)
    for value in _remote_secret_values(remote):
        text = text.replace(value, "<redacted>")
    return text


# Every scheduled dump is named on this scheme
# (``cleanup_tasks._SCHEDULED_BACKUP_NAMES``); keep the two in step.
_DUMP_TIMESTAMP_RE = re.compile(r"^questboard_(\d{8}T\d{6}Z)\.dump$")


def derive_audio_archive_path(dump_path: Path) -> Path | None:
    """Where the audio snapshot would sit beside a dump named the old way (#795).

    A backup row only started recording the audio archive's own path once
    ``backup_logs.audio_archive_path`` existed. A row from before that has no
    other way to find it: this rebuilds the same name
    (``questboard_audio_<timestamp>.tar.gz``) from the dump's, rather than
    leave it unrecoverable. A dump not named on this scheme — most often a
    manual backup — returns ``None`` instead of guessing at a path.
    """
    match = _DUMP_TIMESTAMP_RE.match(dump_path.name)
    if not match:
        return None
    return dump_path.with_name(f"questboard_audio_{match.group(1)}.tar.gz")
