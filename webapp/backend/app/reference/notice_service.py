"""Rightsholder notices, and acting on them (#555).

What this module does is narrow and deliberate: it **records** a claim, it
**applies** the actions an operator chose, it **tells** the person who imported
the content what happened and why, and it **writes** all of it to the audit log
with the notice id on every row. It decides nothing. There is no rule here that
disables a pack because a notice arrived, no counter that escalates a repeat
importer, no expiry that reinstates content because nobody followed up. Whether
a claim is valid, whether a counter-notice answers it, and what a jurisdiction
requires are all the operator's to decide, and encoding a guess at any of them
in software would be worse than useless — it would look authoritative.

Four things are worth stating because the rest follows from them.

**One action, one blast radius, any scope.** An admin acting on a notice may
disable or remove an instance pack, a campaign's pack in *any* campaign, or
individual records inside either. That is the whole reason ``require_admin``
governs these routes rather than the pack's owner: a host served with a notice
has to be able to act on everything on their server, not only on what they
imported themselves.

**Disable is immediate and reversible; remove is final.** Disabling flips the
pack's status, which takes it out of every search result and every record fetch
on the next query (see :mod:`app.reference.search_service`) while keeping every
row, so it can be undone if the claim turns out to be wrong. Removing deletes.
Nothing here soft-deletes a pack and calls it removed, because "we have taken
it down" has to mean the same thing to the operator and to the rightsholder.

**A batch is all-or-nothing.** :func:`apply_actions` runs the whole batch
inside a SAVEPOINT and the caller commits once. An operator who asks for
"disable this pack, remove those four records" gets both or neither; a
half-applied takedown is the state nobody can reason about afterwards. The
SAVEPOINT is what makes that a property of *this function* rather than of
whoever happens to be handling the request — the router's ``get_db`` would
also roll back on the way out, but a service whose atomicity depends on its
caller's error handling is one refactor away from not having any.

**The importer is told on the pack itself.** Every action that leaves a pack
standing writes ``status_detail`` — the field the pack API already returns and
the pack screens already show — naming the notice and pointing at the
affirmation *that importer actually made*, by the version stored on their own
pack row rather than whatever the current wording happens to be. Wayside Table
has no general per-user notification channel (its notification backends are
session-scheduling shaped: a Discord webhook and scheduling email), so the
in-app notice on the pack, plus an audit row that names the importer, is the
whole of the telling. Removing a pack outright leaves no row to carry a
message, which is the practical argument for disabling first and removing
after the importer has had a chance to see why.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.content_notice import ContentNotice
from app.models.content_pack import ContentPack, utcnow
from app.models.reference_entry import ReferenceEntry
from app.models.user import User
from app.reference import pack_state
from app.reference.affirmation import AFFIRMATION_VERSION
from app.services import audit_service

#: The operations an operator may ask for. Deliberately small and literal —
#: there is no "take down everything by this importer", because that is a
#: policy decision dressed up as a convenience.
OPS = ("disable", "enable", "remove_pack", "remove_records")

#: Cap on one batch. A notice naming more records than this is a bulk removal
#: that wants to be a pack-level decision, and an unbounded ``IN`` list is not
#: something to accept from a request body.
MAX_RECORDS_PER_ACTION = 1000


class NoticeActionError(Exception):
    """An action could not be applied; the message is shown to the operator."""


class NoticeTargetNotFound(NoticeActionError):
    """An action named a pack that does not exist. Routed to a 404."""


# ── What the importer is told ─────────────────────────────────────────────────


def affirmation_version(pack: ContentPack) -> str:
    """The affirmation version *this* pack's importer agreed to.

    Falls back to the current wording only when the pack predates the
    affirmation being recorded at all — quoting today's version at someone who
    agreed to a different one would be a small lie in a message whose whole job
    is to be checkable.
    """
    return str((pack.affirmation or {}).get("version") or AFFIRMATION_VERSION)


def _affirmation_clause(pack: ContentPack) -> str:
    return (
        f"The affirmation you made at import (version {affirmation_version(pack)}) "
        "noted that the operator may remove content on such a request."
    )


def _on(when: datetime) -> str:
    return when.date().isoformat()


def disabled_message(pack: ContentPack, notice: ContentNotice, when: datetime) -> str:
    return (
        f"Disabled on {_on(when)} following rightsholder notice {notice.id}. "
        f"{_affirmation_clause(pack)}"
    )


def enabled_message(pack: ContentPack, notice: ContentNotice, when: datetime) -> str:
    # No affirmation clause: the content is back, and repeating "the operator
    # may remove content" over a restoration reads as a threat rather than an
    # explanation.
    return f"Re-enabled on {_on(when)} following rightsholder notice {notice.id}."


def records_removed_message(
    pack: ContentPack, notice: ContentNotice, when: datetime, removed: int
) -> str:
    plural = "record" if removed == 1 else "records"
    return (
        f"{removed} {plural} removed on {_on(when)} following rightsholder "
        f"notice {notice.id}. {_affirmation_clause(pack)}"
    )


# ── Create, read, update ──────────────────────────────────────────────────────


async def create_notice(
    db: AsyncSession,
    *,
    reporter_name: str,
    reporter_contact: str,
    claim: str,
    reporter_organisation: str | None = None,
    targets: dict | None = None,
    received_at: datetime | None = None,
    notes: str | None = None,
    actor: User | None = None,
) -> ContentNotice:
    """File a notice. Recording it commits the operator to nothing."""
    notice = ContentNotice(
        reporter_name=reporter_name,
        reporter_organisation=reporter_organisation,
        reporter_contact=reporter_contact,
        claim=claim,
        targets=targets or {},
        received_at=received_at or utcnow(),
        status="received",
        notes=notes,
        actions_taken=[],
    )
    db.add(notice)
    await db.flush()

    await audit_service.log_event(
        db,
        event="content_notice.create",
        description=(
            f"Recorded a rightsholder notice from {reporter_name}"
            + (f" ({reporter_organisation})" if reporter_organisation else "")
        ),
        actor_id=actor.id if actor else None,
        target_type="content_notice",
        target_id=str(notice.id),
        context={
            "notice_id": str(notice.id),
            "status": notice.status,
            "targets": notice.targets,
        },
    )
    return notice


async def list_notices(
    db: AsyncSession, *, status: str | None = None, limit: int = 200
) -> list[ContentNotice]:
    """Notices, most recently received first."""
    stmt = select(ContentNotice)
    if status:
        stmt = stmt.where(ContentNotice.status == status)
    stmt = stmt.order_by(ContentNotice.received_at.desc(), ContentNotice.id).limit(
        limit
    )
    return list((await db.execute(stmt)).scalars().all())


async def get_notice(db: AsyncSession, notice_id: uuid.UUID) -> ContentNotice | None:
    return await db.get(ContentNotice, notice_id)


async def update_notice(
    db: AsyncSession,
    notice: ContentNotice,
    *,
    changes: dict,
    actor: User | None = None,
) -> ContentNotice:
    """Apply the fields the operator actually sent.

    *changes* holds only the keys present in the request, so ``None`` means
    "clear this" and an absent key means "leave it alone" — the distinction a
    PATCH needs and a plain keyword signature cannot express.
    """
    before = notice.status
    for field in ("status", "notes", "counter_notice", "reviewer_id"):
        if field in changes:
            setattr(notice, field, changes[field])
    notice.updated_at = utcnow()
    await db.flush()

    await audit_service.log_event(
        db,
        event="content_notice.update",
        description=(
            f"Updated rightsholder notice {notice.id}"
            + (
                f": status {before} → {notice.status}"
                if before != notice.status
                else ""
            )
        ),
        actor_id=actor.id if actor else None,
        target_type="content_notice",
        target_id=str(notice.id),
        context={
            "notice_id": str(notice.id),
            "changed": sorted(changes),
            "status": notice.status,
            "previous_status": before,
        },
    )
    return notice


# ── Acting on a notice ────────────────────────────────────────────────────────


async def _pack_or_404(db: AsyncSession, pack_id: uuid.UUID | None) -> ContentPack:
    if pack_id is None:
        raise NoticeActionError("This action needs a pack_id.")
    pack = await pack_state.locked(db, pack_id)
    if pack is None:
        raise NoticeTargetNotFound(f"There is no content pack {pack_id}.")
    return pack


async def recount_pack(db: AsyncSession, pack: ContentPack) -> dict:
    """Recompute ``counts.records`` and ``counts.by_kind`` from the rows.

    ``counts.warnings`` is left alone: it describes the import that produced
    the pack, and removing records does not make the import cleaner.
    """
    rows = (
        await db.execute(
            select(ReferenceEntry.kind, func.count())
            .where(ReferenceEntry.pack_id == pack.id)
            .group_by(ReferenceEntry.kind)
        )
    ).all()
    by_kind = {row[0]: int(row[1]) for row in rows}
    counts = dict(pack.counts or {})
    counts["records"] = sum(by_kind.values())
    counts["by_kind"] = dict(sorted(by_kind.items()))
    # Reassign rather than mutate: SQLAlchemy does not track in-place changes
    # to a plain JSONB value, so an edit made in the dict it handed back would
    # never reach the UPDATE.
    pack.counts = counts
    return counts


async def _audit_action(
    db: AsyncSession,
    notice: ContentNotice,
    pack: ContentPack,
    *,
    event: str,
    description: str,
    actor: User | None,
    extra: dict | None = None,
) -> None:
    await audit_service.log_event(
        db,
        event=event,
        description=description,
        actor_id=actor.id if actor else None,
        campaign_id=pack.campaign_id,
        target_type="content_pack",
        target_id=str(pack.id),
        context={
            "notice_id": str(notice.id),
            "scope": pack.scope,
            "key": pack.key,
            "imported_by": str(pack.imported_by) if pack.imported_by else None,
            "affirmation_version": affirmation_version(pack),
            **(extra or {}),
        },
    )


async def _do_disable(
    db: AsyncSession,
    notice: ContentNotice,
    action: dict,
    *,
    actor: User | None,
    when: datetime,
) -> dict:
    pack = await _pack_or_404(db, action.get("pack_id"))
    await pack_state.turn_off(
        db,
        pack,
        detail=disabled_message(pack, notice, when),
        by=actor.id if actor else None,
        when=when,
    )
    await _audit_action(
        db,
        notice,
        pack,
        event="content_notice.pack_disabled",
        description=(
            f"Disabled content pack '{pack.name}' following rightsholder "
            f"notice {notice.id}"
        ),
        actor=actor,
        extra={"records": (pack.counts or {}).get("records", 0)},
    )
    return _result(pack, op="disable", detail=pack.status_detail)


async def _do_enable(
    db: AsyncSession,
    notice: ContentNotice,
    action: dict,
    *,
    actor: User | None,
    when: datetime,
) -> dict:
    pack = await _pack_or_404(db, action.get("pack_id"))
    await pack_state.turn_on(
        db, pack, detail=enabled_message(pack, notice, when), when=when
    )
    await _audit_action(
        db,
        notice,
        pack,
        event="content_notice.pack_enabled",
        description=(
            f"Re-enabled content pack '{pack.name}' following rightsholder "
            f"notice {notice.id}"
        ),
        actor=actor,
    )
    return _result(pack, op="enable", detail=pack.status_detail)


async def _do_remove_pack(
    db: AsyncSession,
    notice: ContentNotice,
    action: dict,
    *,
    actor: User | None,
    when: datetime,
) -> dict:
    pack = await _pack_or_404(db, action.get("pack_id"))
    counts = pack.counts or {}
    await _audit_action(
        db,
        notice,
        pack,
        event="content_notice.pack_removed",
        description=(
            f"Removed content pack '{pack.name}' ({counts.get('records', 0)} "
            f"records) following rightsholder notice {notice.id}"
        ),
        actor=actor,
        extra={"counts": counts, "final": True},
    )
    result = _result(
        pack,
        op="remove_pack",
        detail=None,
        records_removed=int(counts.get("records", 0)),
    )
    # The audit row is written first on purpose: after this the pack, its name
    # and its records are gone, and the log line is the only thing left that
    # says what was removed.
    await pack_state.remove(db, pack)
    return result


async def _do_remove_records(
    db: AsyncSession,
    notice: ContentNotice,
    action: dict,
    *,
    actor: User | None,
    when: datetime,
) -> dict:
    record_ids = list(action.get("record_ids") or [])
    if not record_ids:
        raise NoticeActionError("This action needs at least one record id.")
    if len(record_ids) > MAX_RECORDS_PER_ACTION:
        raise NoticeActionError(
            f"One action may remove at most {MAX_RECORDS_PER_ACTION} records."
        )

    rows = (
        await db.execute(
            select(ReferenceEntry.id, ReferenceEntry.pack_id).where(
                ReferenceEntry.id.in_(record_ids)
            )
        )
    ).all()
    if not rows:
        raise NoticeTargetNotFound("None of those reference records exist.")

    pack_ids = {row.pack_id for row in rows}
    named_pack = action.get("pack_id")
    if named_pack is not None:
        # A pack_id on this action is a guard, not a filter: silently removing
        # a different pack's records than the operator named is exactly the
        # mistake worth failing loudly on.
        if pack_ids != {named_pack}:
            raise NoticeActionError(
                "Those records do not all belong to the pack this action names."
            )
    if len(pack_ids) > 1:
        raise NoticeActionError(
            "Those records span several packs. Send one action per pack."
        )

    pack = await _pack_or_404(db, next(iter(pack_ids)))
    found = [row.id for row in rows]
    await db.execute(delete(ReferenceEntry).where(ReferenceEntry.id.in_(found)))
    await db.flush()
    counts = await recount_pack(db, pack)
    removed = records_removed_message(pack, notice, when, len(found))
    # A pack that is off keeps the reason it is off.
    why_off = pack.status_detail if pack.status == "disabled" else None
    pack.status_detail = f"{why_off} {removed}" if why_off else removed
    pack.updated_at = when

    await _audit_action(
        db,
        notice,
        pack,
        event="content_notice.records_removed",
        description=(
            f"Removed {len(found)} record(s) from content pack '{pack.name}' "
            f"following rightsholder notice {notice.id}"
        ),
        actor=actor,
        extra={
            "record_ids": [str(rid) for rid in found],
            "missing": sorted(
                str(rid) for rid in set(map(str, record_ids)) - set(map(str, found))
            ),
            "counts": counts,
            "final": True,
        },
    )
    return _result(
        pack,
        op="remove_records",
        detail=pack.status_detail,
        records_removed=len(found),
    )


def _result(
    pack: ContentPack,
    *,
    op: str,
    detail: str | None,
    records_removed: int = 0,
) -> dict:
    return {
        "op": op,
        "pack_id": str(pack.id),
        "pack_name": pack.name,
        "scope": pack.scope,
        "campaign_id": str(pack.campaign_id) if pack.campaign_id else None,
        "imported_by": str(pack.imported_by) if pack.imported_by else None,
        "records_removed": records_removed,
        "status_detail": detail,
    }


_HANDLERS = {
    "disable": _do_disable,
    "enable": _do_enable,
    "remove_pack": _do_remove_pack,
    "remove_records": _do_remove_records,
}


async def apply_actions(
    db: AsyncSession,
    notice: ContentNotice,
    actions: list[dict],
    *,
    actor: User | None = None,
) -> list[dict]:
    """Apply *actions* on behalf of *notice*. Does not commit.

    Each action is ``{"op": "disable"|"enable"|"remove_pack"|"remove_records",
    "pack_id"?, "record_ids"?}``. They are applied in order inside a SAVEPOINT,
    so a failure anywhere in the batch leaves the database exactly as it was
    and an operator never has to work out which half of a takedown landed.

    The notice's ``actions_taken`` grows and ``actioned_at`` is set, because
    both are facts. ``status`` is **not** touched — deciding that having acted
    means the notice is answered is the operator's call, made with a PATCH.
    """
    if not actions:
        raise NoticeActionError("Send at least one action.")

    when = utcnow()
    stamped: list[dict] = []
    async with db.begin_nested():
        results: list[dict] = []
        for action in actions:
            op = str(action.get("op") or "").strip()
            handler = _HANDLERS.get(op)
            if handler is None:
                raise NoticeActionError(
                    f"{op!r} is not an action. Use one of: {', '.join(OPS)}."
                )
            results.append(await handler(db, notice, action, actor=actor, when=when))

        stamped = [
            {
                **result,
                "at": when.isoformat(),
                "actor_id": str(actor.id) if actor else None,
                "notice_id": str(notice.id),
            }
            for result in results
        ]
        # Reassign; a JSONB list is not change-tracked in place.
        notice.actions_taken = [*(notice.actions_taken or []), *stamped]
        notice.actioned_at = when
        notice.updated_at = when
        await db.flush()
    return stamped
