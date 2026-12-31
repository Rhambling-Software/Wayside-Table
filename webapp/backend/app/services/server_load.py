"""How full this server is, and telling its administrators in time (#1152).

``readings`` measures it for Admin → Instance health. The ``check_server_load``
task measures it every 5 minutes and, with ``ALERT_AT_PERCENT`` set, tells every
administrator once when something passes that share, and once more at 90%. It is
told again only after it has dropped well below.

The processor and memory are the machine's, not the container's: Linux shows a
container the same ``/proc``. The database is assumed to be on the same disk, as
it is in the compose stack.
"""

from __future__ import annotations

import logging
import os
import shutil
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app import redis_pool
from app.config import settings
from app.models.session import AudioProcessingStatus, Session

logger = logging.getLogger(__name__)

#: The second time the administrators are told.
NEARLY_FULL = 90
#: How far below a level it must drop before passing that level is news again.
CLEAR_BELOW = 10
#: A wait this long counts as 100%.
LONGEST_WAIT_MINUTES = 60

TOLD_KEY = "qb:server-load:told"
WAITING_KEY = "qb:server-load:waiting"

#: In the order the page lists them.
RESOURCES = ("disk", "memory", "processor", "connections", "games", "waiting")

_NAMESPACE = uuid.UUID("5b0d4c1e-6a43-4f0b-9d53-1a5211520001")


@dataclass(frozen=True)
class Reading:
    resource: str
    percent: int
    #: What the percentage is of: bytes, people's games, minutes and so on.
    used: float
    total: float


def _share(resource: str, used: float, total: float) -> Reading:
    percent = round(100 * used / total) if total > 0 else 0
    return Reading(resource, percent, used, total)


def _disk() -> Reading | None:
    from app.services.backup_path_service import get_backup_root

    fullest = None
    for path in (settings.media_root, settings.audio_temp_dir, get_backup_root()):
        try:
            disk = shutil.disk_usage(path)
        except OSError:
            continue
        # As `df` counts it: what only root may still use is not free.
        found = _share("disk", disk.used, disk.used + disk.free)
        if fullest is None or found.percent > fullest.percent:
            fullest = found
    return fullest


def _memory(meminfo: Path = Path("/proc/meminfo")) -> Reading | None:
    try:
        lines = dict(
            line.split(":", 1)
            for line in meminfo.read_text().splitlines()
            if ":" in line
        )
        total, available = (
            int(lines[name].split()[0]) * 1024 for name in ("MemTotal", "MemAvailable")
        )
    except (OSError, KeyError, ValueError, IndexError):
        return None
    return _share("memory", total - available, total)


def _processor() -> Reading | None:
    """The average of the last 15 minutes, so a short burst is not news."""
    try:
        return _share("processor", os.getloadavg()[2], os.cpu_count() or 1)
    except OSError:
        return None


async def _connections(db: AsyncSession) -> Reading:
    used, most = (
        await db.execute(
            text(
                "SELECT (SELECT count(*) FROM pg_stat_activity "
                "        WHERE backend_type = 'client backend'), "
                "       current_setting('max_connections')::int "
                "       - current_setting('superuser_reserved_connections')::int"
            )
        )
    ).one()
    return _share("connections", used, most)


async def _games() -> Reading | None:
    """Games the bot is recording, of the most it may (``MAX_RECORDINGS_AT_ONCE``)."""
    import json

    from app.services.bot_pubsub import recording_status_key

    limit = settings.max_recordings_at_once
    if limit <= 0:
        return None
    client = redis_pool.client()
    keys = [key async for key in client.scan_iter(match=recording_status_key("*"))]
    running = 0
    for raw in await client.mget(keys) if keys else ():
        try:
            running += bool(raw and json.loads(raw).get("active"))
        except (ValueError, AttributeError):
            continue
    return _share("games", running, limit)


async def _waiting(db: AsyncSession, *, note: bool) -> Reading:
    """The longest that a recording has waited to be picked up.

    A session doesn't say when its wait began, so the task writes down when it
    first saw each one (*note*)."""
    ids = {
        str(session_id)
        for session_id in await db.scalars(
            select(Session.id).where(
                Session.audio_processing_waiting,
                Session.audio_processing_status == AudioProcessingStatus.processing,
            )
        )
    }
    client = redis_pool.client()
    seen = {
        (k.decode() if isinstance(k, bytes) else k): float(v)
        for k, v in (await client.hgetall(WAITING_KEY)).items()
    }
    now = time.time()
    if note:
        if gone := set(seen) - ids:
            await client.hdel(WAITING_KEY, *gone)
        for session_id in ids - set(seen):
            await client.hset(WAITING_KEY, session_id, now)
    since = min((seen[i] for i in ids if i in seen), default=now)
    return _share("waiting", max(0.0, now - since) / 60, LONGEST_WAIT_MINUTES)


async def readings(db: AsyncSession, *, note: bool = False) -> list[Reading]:
    """Everything that could be measured. One that can't be is left out."""
    found = [_disk(), _memory(), _processor()]
    for measure in (_connections(db), _games(), _waiting(db, note=note)):
        try:
            found.append(await measure)
        except Exception as exc:  # noqa: BLE001 - the others still count
            logger.warning("Could not measure the server's load: %s", exc)
    return [reading for reading in found if reading is not None]


# ── Telling the administrators ────────────────────────────────────────────────


def levels() -> tuple[int, ...]:
    """The shares at which the administrators are told. None when it is off."""
    first = settings.alert_at_percent
    if first <= 0:
        return ()
    return (first, NEARLY_FULL) if first < NEARLY_FULL else (first,)


def subject_id(resource: str, level: int) -> uuid.UUID:
    """A notification points at a row, and this has none: an id that says which
    resource passed which level."""
    return uuid.uuid5(_NAMESPACE, f"{resource}:{level}")


#: The level is one of these numbers, whatever ``ALERT_AT_PERCENT`` is today.
_SUBJECTS = {
    subject_id(resource, level): (resource, level)
    for resource in RESOURCES
    for level in range(1, 101)
}


def sentence(subject: uuid.UUID) -> str:
    resource, level = _SUBJECTS.get(subject, ("", 0))
    return {
        "disk": f"The server’s disk is over {level}% full",
        "memory": f"The server’s memory is over {level}% full",
        "processor": f"The server’s processor is over {level}% busy",
        "connections": f"The database is using over {level}% of its connections",
        "games": f"The bot is recording over {level}% of the games it can at once",
        "waiting": "A recording has waited over "
        f"{LONGEST_WAIT_MINUTES * level // 100} minutes to be transcribed",
    }.get(resource, "The server is filling up")


async def check(db: AsyncSession) -> list[tuple[str, int]]:
    """Measure, and tell the administrators what passed a level. What it told."""
    found = await readings(db, note=True)
    steps = levels()
    client = redis_pool.client()
    if not steps:
        await client.delete(TOLD_KEY)
        return []

    told = {
        (k.decode() if isinstance(k, bytes) else k): int(v)
        for k, v in (await client.hgetall(TOLD_KEY)).items()
    }
    news = []
    for reading in found:
        before = told.get(reading.resource, 0)
        passed = max((s for s in steps if reading.percent >= s), default=0)
        if passed > before:
            if await _tell(db, reading.resource, passed):
                news.append((reading.resource, passed))
                await client.hset(TOLD_KEY, reading.resource, passed)
            continue
        # The highest level it has not yet dropped well below.
        still = max(
            (s for s in steps if s <= before and reading.percent >= s - CLEAR_BELOW),
            default=0,
        )
        if still == 0 and before:
            await client.hdel(TOLD_KEY, reading.resource)
        elif still != before:
            await client.hset(TOLD_KEY, reading.resource, still)
    return news


async def _tell(db: AsyncSession, resource: str, level: int) -> bool:
    from app.models.notification import NotificationKind
    from app.models.user import User
    from app.services.notification_service import notify

    admins = await db.scalars(
        select(User.id).where(User.is_admin.is_(True), User.is_system.is_(False))
    )
    rows = await notify(
        db,
        kind=NotificationKind.server_filling_up,
        subject_type="server_load",
        subject_id=subject_id(resource, level),
        recipients=list(admins),
    )
    await db.commit()
    logger.warning("Server load: %s", sentence(subject_id(resource, level)))
    return bool(rows)
