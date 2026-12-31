"""What people asked to delete, so that a restore can delete it again (#1866).

A backup still has what was deleted after it was made. Each deletion is written
to a small file of its own beside the backups, with ids and nothing that names
anyone, and sent off-site at once if off-site copies are on: the nightly backup
could be too late for it. ``python -m app.cli delete_again`` reads them after a
restore.

One file each, because the off-site copy only adds files. A single list would be
overwritten by the shorter one of a server that has just been restored.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from app.enqueue import enqueue
from app.services.backup_path_service import get_backup_root

logger = logging.getLogger(__name__)

ACCOUNT = "account"
RECORDINGS = "recordings"
#: A backup older than this has more wrong with it than what it brings back.
KEPT = timedelta(days=400)
STAMP = "%Y%m%dT%H%M%SZ"


def folder() -> Path:
    return get_backup_root() / "deletions"


async def note(kind: str, **ids: uuid.UUID) -> None:
    """Write one down, after it is saved. Never raises: it has been deleted."""
    now = datetime.now(timezone.utc)
    entry = {"at": now.isoformat(), "kind": kind}
    entry |= {key: str(value) for key, value in ids.items()}
    try:
        folder().mkdir(parents=True, exist_ok=True)
        path = folder() / f"deleted_{now.strftime(STAMP)}_{uuid.uuid4().hex}.json"
        path.write_text(json.dumps(entry))
    except OSError as exc:
        logger.error("Could not record a deletion beside the backups: %s", exc)
        return
    from app.tasks.cleanup_tasks import ship_deletions

    try:
        await enqueue(ship_deletions)
    except Exception as exc:  # noqa: BLE001 - the nightly backup sends it too
        logger.warning("Could not queue a deletion's copy: %s", type(exc).__name__)


def since(moment: datetime) -> list[dict]:
    """What was deleted after *moment*, oldest first."""
    found = []
    for path in sorted(folder().glob("deleted_*.json")):
        try:
            entry = json.loads(path.read_text())
            entry["at"] = datetime.fromisoformat(entry["at"])
            if entry["at"] >= moment:
                found.append(entry)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise ValueError(f"{path.name} can't be read") from exc
    return sorted(found, key=lambda entry: entry["at"])


def prune(now: datetime) -> None:
    for path in folder().glob("deleted_*.json"):
        if path.name[8:24] < (now - KEPT).strftime(STAMP):
            path.unlink(missing_ok=True)


async def delete_again(db: AsyncSession, moment: datetime) -> tuple[int, list[str]]:
    """Do each deletion after *moment* again. Returns how many are now done, and
    a sentence for each that isn't."""
    done, left = 0, []
    for entry in since(moment):
        again = {ACCOUNT: _account, RECORDINGS: _recordings}.get(entry["kind"])
        try:
            problem = (
                await again(db, entry)
                if again
                else f"This release doesn't know the kind {entry['kind']}."
            )
        except Exception as exc:  # noqa: BLE001 - the others still have to go
            await db.rollback()
            logger.exception("Could not delete again")
            problem = f"{type(exc).__name__}. See the log above."
        if problem:
            ids = ", ".join(
                f"{key} {value}"
                for key, value in entry.items()
                if key not in ("at", "kind")
            )
            left.append(f"{entry['kind']} ({ids}): {problem}")
        else:
            done += 1
    return done, left


async def _account(db: AsyncSession, entry: dict) -> str | None:
    from app.models.user import User
    from app.services import account_deletion_service as accounts

    user = await db.get(User, uuid.UUID(entry["user_id"]))
    if user is None:
        return None
    try:
        await accounts.delete_user_account(db, user, actor_id=user.id, again=True)
    except accounts.CampaignOwnerError:
        await db.rollback()
        return (
            "They own a campaign in this backup. Give it to the person who had it "
            "since, then run this again."
        )
    except (
        accounts.LastAdminError,
        accounts.ServerOwnerError,
        accounts.ImportUnderWayError,
    ) as exc:
        await db.rollback()
        return str(exc)
    return None


async def _recordings(db: AsyncSession, entry: dict) -> str | None:
    from app.services.foundry_members import member_foundry_user_ids
    from app.tasks import erasure_tasks

    about = (db, uuid.UUID(entry["campaign_id"]), uuid.UUID(entry["user_id"]))
    names, discord_user_id = await erasure_tasks.member_speaker_identity(*about)
    result = await erasure_tasks.run_member_erasure(
        *about,
        foundry_actor_ids=await erasure_tasks.member_foundry_actor_ids(*about) or None,
        foundry_user_ids=await member_foundry_user_ids(*about) or None,
        speaker_names=sorted(names) or None,
        discord_user_id=discord_user_id,
    )
    if result["left_behind"]:
        return "Something of theirs may be left. Admin → Audit log says what."
    return None
