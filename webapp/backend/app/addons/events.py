"""What the app tells an add-on, and the job that tells it (#1143, step 3).

An event is written in the same transaction as the change it is about, so none
is lost, and none is sent for a change that didn't happen. The writing hangs on
the models themselves: a new way to archive a campaign can't forget it.

:func:`deliver` hands the events over in order, one at a time. An add-on that
raises, or takes too long, gets the same event again on the next run, and the
ones behind it wait. The same event can arrive twice, so each has an id.

With no add-on, or one that doesn't listen, nothing is written.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from sqlalchemy import delete, event, func, insert, inspect, select, update
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncSession

from app.addons import loader
from app.models.addon_event import AddonEvent
from app.models.campaign import Campaign
from app.models.session import Session
from app.models.session_usage import SessionUsage
from app.models.user import User

logger = logging.getLogger(__name__)

Name = Literal[
    "campaign.created",
    "campaign.archived",
    "campaign.unarchived",
    "campaign.trashed",
    "campaign.untrashed",
    "campaign.deleted",
    "campaign.owner_changed",
    "usage.recorded",
    "account.created",
    "account.deleted",
]

#: How long an add-on has to take one event.
TAKE_SECONDS = 30.0
#: How long one that was delivered is kept.
KEEP_DAYS = 30
#: How many are handed over in one run of the job.
BATCH = 500
#: Only one job hands them over at a time.
_LOCK = "addon-events"


@dataclass(frozen=True)
class Event:
    #: The same each time this event is handed over.
    id: uuid.UUID
    name: Name
    #: Ids and figures, as JSON has them: ids and amounts of money are strings.
    data: dict[str, Any]
    at: datetime


#: Returns when the add-on has taken the event. Raises to be given it again.
Listener = Callable[[Event], Awaitable[None]]


def _listening() -> bool:
    addon = loader.current()
    return addon is not None and addon.on_event is not None


def _values(name: Name, data: dict[str, Any]) -> dict[str, Any]:
    return {"id": uuid.uuid4(), "name": name, "data": data}


# ── Writing ──────────────────────────────────────────────────────────────────


async def account_deleted(db: AsyncSession, user_id: uuid.UUID) -> None:
    """The one change made without its model: the row goes in a bulk delete."""
    if _listening():
        values = _values("account.deleted", {"account_id": str(user_id)})
        await db.execute(insert(AddonEvent).values(**values))


def _write(connection: Connection, name: Name, data: dict[str, Any]) -> None:
    connection.execute(insert(AddonEvent.__table__).values(**_values(name, data)))


def _campaign(campaign: Campaign) -> dict[str, Any]:
    return {"campaign_id": str(campaign.id), "owner_id": str(campaign.owner_id)}


@event.listens_for(Campaign, "after_insert")
def _campaign_created(_mapper, connection, campaign: Campaign) -> None:
    if _listening():
        _write(connection, "campaign.created", _campaign(campaign))


@event.listens_for(Campaign, "after_update")
def _campaign_changed(_mapper, connection, campaign: Campaign) -> None:
    if not _listening():
        return
    changed = inspect(campaign).attrs
    if changed.is_archived.history.has_changes():
        name = "campaign.archived" if campaign.is_archived else "campaign.unarchived"
        _write(connection, name, _campaign(campaign))
    if changed.deleted_at.history.has_changes():
        name = "campaign.trashed" if campaign.deleted_at else "campaign.untrashed"
        _write(connection, name, _campaign(campaign))
    if changed.owner_id.history.has_changes():
        _write(connection, "campaign.owner_changed", _campaign(campaign))


@event.listens_for(Campaign, "after_delete")
def _campaign_deleted(_mapper, connection, campaign: Campaign) -> None:
    if _listening():
        _write(connection, "campaign.deleted", _campaign(campaign))


@event.listens_for(User, "after_insert")
def _account_created(_mapper, connection, user: User) -> None:
    if _listening() and not user.is_system:
        _write(connection, "account.created", {"account_id": str(user.id)})


@event.listens_for(SessionUsage, "after_insert")
def _usage_recorded(_mapper, connection, row: SessionUsage) -> None:
    if not _listening():
        return
    data = {
        "usage_id": str(row.id),
        "campaign_id": str(row.campaign_id),
        # Who was asked about, also if the campaign has changed hands since.
        "owner_id": str(
            row.began_with_owner
            or connection.scalar(
                select(Campaign.owner_id).where(Campaign.id == row.campaign_id)
            )
        ),
        "session_id": str(row.session_id) if row.session_id else None,
        "purpose": row.purpose,
        "succeeded": row.status == "succeeded",
        # A run whose summary failed keeps its transcript.
        "transcript_saved": row.transcript_saved,
        # Started from Admin, to help a campaign that needn't be theirs.
        "by_administrator": bool(row.by_administrator),
        "started_at": row.started_at.isoformat(),
        "finished_at": row.finished_at.isoformat(),
        # How long the session ran. The audio figures below add up its speakers.
        "recording_seconds": connection.scalar(
            select(Session.recorded_seconds).where(Session.id == row.session_id)
        )
        if row.session_id
        else None,
    }
    data |= {
        name: getattr(row, name)
        for name in (
            "audio_seconds_submitted",
            "audio_seconds_transcribed",
            "asr_provider",
            "asr_model",
            "asr_own_keys",
            "llm_provider",
            "llm_model",
            "llm_own_keys",
            "llm_calls",
            "llm_prompt_tokens",
            "llm_completion_tokens",
            "llm_cached_tokens",
        )
    }
    for name in ("asr_cost_usd", "llm_cost_usd"):
        cost = getattr(row, name)
        data[name] = None if cost is None else str(cost)
    _write(connection, "usage.recorded", data)


# ── Handing over ─────────────────────────────────────────────────────────────


async def deliver(db: AsyncSession) -> int:
    """Hand over what is waiting, oldest first. Returns how many were taken."""
    addon = loader.current()
    if addon is None or addon.on_event is None:
        return 0
    taken = 0
    while taken < BATCH:
        if not await db.scalar(
            select(func.pg_try_advisory_xact_lock(func.hashtext(_LOCK)))
        ):
            break
        row = await db.scalar(
            select(AddonEvent)
            .where(AddonEvent.delivered_at.is_(None))
            .order_by(AddonEvent.seq)
            .limit(1)
        )
        if row is None:
            await db.execute(
                delete(AddonEvent).where(
                    AddonEvent.delivered_at
                    < datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)
                )
            )
            break
        told = Event(id=row.id, name=row.name, data=row.data, at=row.created_at)
        try:
            await asyncio.wait_for(addon.on_event(told), TAKE_SECONDS)
        except Exception as exc:  # noqa: BLE001 - whatever it is, try again later
            logger.error(
                "The add-on didn't take event %s (%s): %s. It is given it again, "
                "and the events after it wait.",
                told.id,
                told.name,
                type(exc).__name__,
            )
            break
        await db.execute(
            update(AddonEvent)
            .where(AddonEvent.seq == row.seq)
            .values(delivered_at=datetime.now(timezone.utc))
        )
        await db.commit()
        taken += 1
    await db.commit()
    return taken
