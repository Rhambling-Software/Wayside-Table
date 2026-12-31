"""Audit logging service — write and query audit_log entries."""

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import false, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog
from app.models.campaign import Campaign
from app.models.user import User

#: "What happened" (AD-134), each a group of event-name prefixes. "Anything"
#: is the absence of this filter, not a member of it.
CATEGORY_EVENT_PREFIXES: dict[str, tuple[str, ...]] = {
    "accounts": (
        "admin.role.",
        "admin.user.",
        "admin.server_owner.",
        "user.",
        "campaign.owner.",
        "campaign.ownership.",
        "campaign.member.",
    ),
    "ai": ("ai.",),
    "content": ("content_pack.", "content_notice."),
    "retention_and_backup": (
        "retention.",
        "backup.",
        "admin.audio.",
        "admin.backup.",
        "audio.",
        "member.recordings_",
    ),
    "settings": (
        "admin.settings.",
        "admin.sign_ups.",
        "admin.about.",
        "admin.member_search_scope.",
        "admin.setup.",
        "admin.bot_key.",
        "admin.foundry_world.",
    ),
}


async def log_event(
    db: AsyncSession,
    event: str,
    description: str,
    *,
    actor_id: uuid.UUID | None = None,
    context: dict | None = None,
    campaign_id: uuid.UUID | None = None,
    target_type: str | None = None,
    target_id: str | None = None,
) -> AuditLog:
    """Write a single audit event and flush it within the current transaction.

    The caller's db session commit is responsible for persisting the row.
    If you need the row persisted even on downstream failure, commit immediately
    after this call.

    Args:
        db:          Active async DB session.
        event:       Machine-readable event name, e.g. "admin.role.grant".
        description: Human-readable summary of what happened.
        actor_id:    UUID of the user who performed the action (None = system).
        context:     Arbitrary JSON dict with additional details.
        campaign_id: Campaign this event is scoped to, where applicable.
        target_type: Type of the affected entity, e.g. "campaign"/"user"/"session"/"member".
        target_id:   ID of the affected entity (stored as text — not a FK, so it
                     can reference an already-deleted row).
    """
    entry = AuditLog(
        actor_id=actor_id,
        event=event,
        description=description,
        context=context,
        created_at=datetime.now(timezone.utc),
        campaign_id=campaign_id,
        target_type=target_type,
        target_id=target_id,
    )
    db.add(entry)
    await db.flush()
    return entry


def _apply_filters(
    stmt,
    *,
    event_filter: str | None,
    actor_id: uuid.UUID | None,
    campaign_id: uuid.UUID | None,
    actor_name: str | None = None,
    campaign_name: str | None = None,
    category: str | None = None,
    since: datetime | None,
    until: datetime | None,
):
    if event_filter:
        stmt = stmt.where(AuditLog.event.startswith(event_filter, autoescape=True))
    if actor_id:
        stmt = stmt.where(AuditLog.actor_id == actor_id)
    if campaign_id:
        stmt = stmt.where(AuditLog.campaign_id == campaign_id)
    if actor_name:
        stmt = stmt.where(
            AuditLog.actor_id.in_(
                select(User.id).where(
                    func.lower(
                        func.coalesce(User.display_name_override, User.display_name)
                    ).contains(actor_name.lower(), autoescape=True)
                )
            )
        )
    if campaign_name:
        stmt = stmt.where(
            AuditLog.campaign_id.in_(
                select(Campaign.id).where(
                    func.lower(Campaign.name).contains(
                        campaign_name.lower(), autoescape=True
                    )
                )
            )
        )
    if category:
        prefixes = CATEGORY_EVENT_PREFIXES.get(category, ())
        if prefixes:
            stmt = stmt.where(
                or_(*[AuditLog.event.startswith(p, autoescape=True) for p in prefixes])
            )
        else:
            # An unknown category name matches nothing, rather than everything.
            stmt = stmt.where(false())
    if since:
        stmt = stmt.where(AuditLog.created_at >= since)
    if until:
        stmt = stmt.where(AuditLog.created_at <= until)
    return stmt


async def get_recent_events(
    db: AsyncSession,
    *,
    limit: int = 200,
    offset: int = 0,
    event_filter: str | None = None,
    actor_id: uuid.UUID | None = None,
    campaign_id: uuid.UUID | None = None,
    actor_name: str | None = None,
    campaign_name: str | None = None,
    category: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> list[AuditLog]:
    """Return audit log entries, newest first, with optional filters and pagination."""
    stmt = select(AuditLog).order_by(AuditLog.created_at.desc(), AuditLog.id)
    stmt = _apply_filters(
        stmt,
        event_filter=event_filter,
        actor_id=actor_id,
        campaign_id=campaign_id,
        actor_name=actor_name,
        campaign_name=campaign_name,
        category=category,
        since=since,
        until=until,
    )
    stmt = stmt.offset(offset).limit(limit)
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def count_events(
    db: AsyncSession,
    *,
    event_filter: str | None = None,
    actor_id: uuid.UUID | None = None,
    campaign_id: uuid.UUID | None = None,
    actor_name: str | None = None,
    campaign_name: str | None = None,
    category: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> int:
    """Return the total number of audit log entries matching the given filters."""
    stmt = select(func.count()).select_from(AuditLog)
    stmt = _apply_filters(
        stmt,
        event_filter=event_filter,
        actor_id=actor_id,
        campaign_id=campaign_id,
        actor_name=actor_name,
        campaign_name=campaign_name,
        category=category,
        since=since,
        until=until,
    )
    return int(await db.scalar(stmt) or 0)


#: Shown for an event with no actor — a scheduled sweep, a beat task.
SYSTEM_ACTOR_LABEL = "The system"
#: Shown for an actor or target user id that no longer resolves — the row is
#: not a FK, so a hard-deleted account leaves this rather than a dangling
#: reference (see the model's own docstring for why that is deliberate).
DELETED_ACTOR_LABEL = "Deleted user"


@dataclass
class ResolvedAuditEntry:
    """One page row plus the names its ids alone cannot show (AD-139)."""

    entry: AuditLog
    actor_name: str
    campaign_name: str | None
    target_label: str | None


async def resolve_names(
    db: AsyncSession, entries: list[AuditLog]
) -> list[ResolvedAuditEntry]:
    """Attach ``actor_name``, ``campaign_name`` and ``target_label`` to a page.

    Two keyed queries total, however many rows are on the page: one for every
    user id the page mentions (as an actor, or as a ``target_type="user"``),
    one for every campaign id it mentions (scoped, or as
    ``target_type="campaign"``). A name that cannot be resolved (a row that
    predates this feature and names something else, or a genuinely unknown
    id) comes back ``None`` rather than raising — the id is still shown.
    """
    if not entries:
        return []

    user_ids: set[uuid.UUID] = set()
    campaign_ids: set[uuid.UUID] = set()
    for e in entries:
        if e.actor_id:
            user_ids.add(e.actor_id)
        if e.campaign_id:
            campaign_ids.add(e.campaign_id)
        if e.target_id:
            try:
                target_uuid = uuid.UUID(e.target_id)
            except ValueError:
                continue
            if e.target_type == "user":
                user_ids.add(target_uuid)
            elif e.target_type == "campaign":
                campaign_ids.add(target_uuid)

    names_by_user: dict[uuid.UUID, str] = {}
    if user_ids:
        rows = await db.execute(
            select(User.id, User.display_name, User.display_name_override).where(
                User.id.in_(user_ids)
            )
        )
        names_by_user = {uid: (override or name) for uid, name, override in rows}

    names_by_campaign: dict[uuid.UUID, str] = {}
    if campaign_ids:
        rows = await db.execute(
            select(Campaign.id, Campaign.name).where(Campaign.id.in_(campaign_ids))
        )
        names_by_campaign = dict(rows.all())

    resolved: list[ResolvedAuditEntry] = []
    for e in entries:
        if e.actor_id is None:
            actor_name = SYSTEM_ACTOR_LABEL
        else:
            actor_name = names_by_user.get(e.actor_id, DELETED_ACTOR_LABEL)

        campaign_name = names_by_campaign.get(e.campaign_id) if e.campaign_id else None

        target_label = None
        if e.target_id:
            try:
                target_uuid = uuid.UUID(e.target_id)
            except ValueError:
                target_uuid = None
            if target_uuid is not None:
                if e.target_type == "user":
                    target_label = names_by_user.get(target_uuid)
                elif e.target_type == "campaign":
                    target_label = names_by_campaign.get(target_uuid)

        resolved.append(
            ResolvedAuditEntry(
                entry=e,
                actor_name=actor_name,
                campaign_name=campaign_name,
                target_label=target_label,
            )
        )
    return resolved
