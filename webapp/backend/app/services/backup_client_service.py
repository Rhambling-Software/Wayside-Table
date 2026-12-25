"""Is the dump client able to produce something this server can restore? (#429)

The backup job runs ``pg_dump`` from the **backend** image; a restore runs
``pg_restore`` against the **db** image. They are different containers with
independently-chosen PostgreSQL versions, and the archive format is not
backwards compatible:

    prod   db server: PostgreSQL 16.15   backup client: pg_dump 17.10

``pg_dump`` 17 writes archive format 1.16, and ``pg_restore`` 16 refuses it
outright — not a warning, it reads nothing at all. The job still exited zero,
``backup_logs`` still recorded success, and the files were the right size. They
were simply not restorable by anything on the host that produced them, which is
discovered at exactly the moment nobody can afford to discover it.

So the mismatch is checked *before* the dump is written, and a backup that would
be unrestorable fails loudly instead of being recorded as a success. A backup
nobody has restored is not a backup; the least this can do is refuse to create
one it knows cannot be read.
"""

import logging
import re
import subprocess

log = logging.getLogger(__name__)

_VERSION_RE = re.compile(r"(\d+)(?:\.(\d+))?")


class BackupClientMismatchError(RuntimeError):
    """The local pg_dump cannot produce an archive this server can restore."""


def parse_pg_dump_major(version_output: str) -> int | None:
    """Major version from ``pg_dump --version`` output, or None if unparseable.

    Output looks like ``pg_dump (PostgreSQL) 16.15`` — and on some builds carries
    a vendor suffix such as ``17.6 (Debian 17.6-1.pgdg13+1)``, so this takes the
    first number after the parenthesised product name rather than the last number
    on the line.
    """
    match = re.search(r"\)\s*(\d+)", version_output)
    if match:
        return int(match.group(1))
    fallback = _VERSION_RE.search(version_output)
    return int(fallback.group(1)) if fallback else None


def local_pg_dump_major(timeout: float = 10.0) -> int | None:
    """Major version of the ``pg_dump`` on PATH, or None if it cannot be run."""
    try:
        result = subprocess.run(
            ["pg_dump", "--version"], capture_output=True, timeout=timeout
        )
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("Could not determine the local pg_dump version: %s", exc)
        return None
    if result.returncode != 0:
        return None
    return parse_pg_dump_major(result.stdout.decode(errors="replace"))


def server_major_from_version_num(server_version_num: int | None) -> int | None:
    """Major version from PostgreSQL's ``server_version_num`` (e.g. 160015 → 16)."""
    if not server_version_num:
        return None
    return int(server_version_num) // 10000


def check_dump_client_compatibility(
    client_major: int | None, server_major: int | None
) -> None:
    """Raise if a dump written here could not be restored by the server.

    A client **newer** than the server is the dangerous direction: it writes an
    archive version the server's ``pg_restore`` refuses. An older client passes
    here with a warning; ``pg_dump`` itself refuses a server of a newer major
    version, so that run fails at the dump.

    Unknown versions are allowed through with a warning rather than blocking the
    backup: refusing to back up because a version string could not be parsed
    would turn a diagnostic gap into a total loss of backups, which is a worse
    failure than the one being guarded against.
    """
    if client_major is None or server_major is None:
        log.warning(
            "Could not compare pg_dump and server versions (client=%s server=%s); "
            "proceeding, but this backup's restorability is unverified",
            client_major,
            server_major,
        )
        return

    if client_major > server_major:
        raise BackupClientMismatchError(
            f"pg_dump is version {client_major} but the database server is "
            f"{server_major}. A dump written by the newer client cannot be "
            f"restored by pg_restore {server_major} — it fails with "
            '"unsupported version ... in file header" and reads nothing. '
            "Refusing to write a backup that cannot be restored. Align the "
            "client with the server (see docs/OPERATIONS.md)."
        )

    if client_major < server_major:
        log.warning(
            "pg_dump is version %d against a server on %d. pg_dump refuses a "
            "server of a newer major version, so this backup will fail. Align "
            "the client with the server (see docs/OPERATIONS.md).",
            client_major,
            server_major,
        )
