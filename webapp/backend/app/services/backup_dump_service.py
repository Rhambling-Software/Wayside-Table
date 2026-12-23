"""Writing one database dump, for the nightly task and the command line (#1602).

Both used to carry their own copy of this, and a fix to one did not reach the
other. What a dump has to get right lives here once: the role it runs as, the
client version it is written with (#429), and never leaving half a dump under a
name that retention, or a person restoring in a hurry, would take for a whole
one.
"""

import logging
import os
import subprocess
import time
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.services.backup_client_service import (
    check_dump_client_compatibility,
    local_pg_dump_major,
    server_major_from_version_num,
)

log = logging.getLogger(__name__)

#: What a file is called until it is complete. Retention's globs end in
#: ``.dump`` and ``.tar.gz``, so an unfinished file is never counted as a backup.
PARTIAL_SUFFIX = ".partial"

#: An unfinished file older than this belongs to a run that was killed.
ABANDONED_PARTIAL_SECONDS = 24 * 60 * 60


class BackupDumpError(RuntimeError):
    """The database could not be dumped. The message is safe to show an admin."""


def _dump_url() -> URL:
    # The migrate role owns the schema and so sees every table; the app's own
    # role is DML-only.
    url = make_url(settings.database_migrate_url.replace("+asyncpg", ""))
    if not url.username or not url.password or not url.database:
        raise BackupDumpError("Database URL is missing pg_dump connection details")
    return url


async def check_dump_client(db: AsyncSession) -> None:
    """Refuse a dump this server could not restore (#429).

    Asked before any file is written, so a mismatch is a failed backup rather
    than a success recording something unrestorable.
    """
    _dump_url()
    version_num = await db.scalar(text("SHOW server_version_num"))
    check_dump_client_compatibility(
        local_pg_dump_major(),
        server_major_from_version_num(int(version_num) if version_num else None),
    )


def write_database_dump(dest_path: Path) -> int:
    """Dump the database to *dest_path*. Returns its size in bytes.

    Written beside its final name and renamed once ``pg_dump`` has succeeded.
    Under its final name from the start, a dump that timed out or ran out of
    disk counted as the newest backup, and a few bad nights in a row pushed
    every good dump out through retention.
    """
    url = _dump_url()
    timeout = settings.backup_dump_timeout_seconds
    partial = dest_path.with_name(dest_path.name + PARTIAL_SUFFIX)
    try:
        try:
            result = subprocess.run(
                [
                    "pg_dump",
                    "--format=custom",
                    f"--file={partial}",
                    "--host",
                    url.host or "localhost",
                    "--port",
                    str(url.port or 5432),
                    "--username",
                    url.username,
                    url.database,
                ],
                capture_output=True,
                env={**os.environ, "PGPASSWORD": url.password},
                timeout=timeout,
            )
        except subprocess.TimeoutExpired as exc:
            raise BackupDumpError(
                f"pg_dump did not finish within {timeout} seconds. Set "
                "BACKUP_DUMP_TIMEOUT_SECONDS higher if the database needs longer."
            ) from exc
        except OSError as exc:
            raise BackupDumpError(f"Could not run pg_dump: {exc}") from exc
        if result.returncode != 0:
            raise BackupDumpError(
                result.stderr.decode(errors="replace") or "pg_dump exited non-zero"
            )
        partial.replace(dest_path)
    finally:
        partial.unlink(missing_ok=True)
    return dest_path.stat().st_size


def clear_abandoned_partials(directory: Path) -> None:
    """Remove what a killed run left behind: nothing else ever would."""
    cutoff = time.time() - ABANDONED_PARTIAL_SECONDS
    for path in directory.glob(f"questboard_*{PARTIAL_SUFFIX}"):
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink(missing_ok=True)
        except OSError as exc:
            log.warning("Could not remove unfinished backup %s: %s", path.name, exc)
