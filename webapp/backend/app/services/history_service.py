"""Generation history as lane 6 reads it (PREP-3, #732, D39).

A run is kept by being in a prep sheet, For later, or a sheet's plan; anything
else clears 30 days after it was made, or after it was taken out of a sheet
(``generation_result_service.kept_clause`` is the sweep's side of the same
rule). A History row says where each run lives and when it clears (PR-150):

* ``kept_by`` — ``{as: "item", item_id, session, pin}`` for a run in a sheet
  (``session`` null for For later; ``pin`` its span, "pinned, Sessions 8–11"),
  ``{as: "plan", session}`` for the plan a sheet names, or null;
* ``clears_at`` — when the sweep will take it; null while it is kept, or while
  it keeps History's retired pin. A deleted run clears a day after deletion;
* ``replaced`` — a plan draft its sheet has since replaced ("Replaced · clears
  in 30 days");
* ``label`` — what it was: "The assay yard at dusk", "Settlement names",
  "Halvard Crane", "Session 14".
"""

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.generation_result import GenerationResult
from app.models.prep_item import PrepItem
from app.models.prep_sheet import PrepSheet
from app.models.session import Session
from app.models.shelf_pin import ShelfPin
from app.services import shelf_service
from app.services.generation_result_service import DELETED_GRACE, RETENTION_DAYS

_LABEL_MAX = 60


def _cut(text: str) -> str:
    text = " ".join(str(text or "").split())
    if len(text) > _LABEL_MAX:
        text = text[:_LABEL_MAX].rsplit(" ", 1)[0].rstrip(",;:.") + "…"
    return text[:1].upper() + text[1:]


def _count(output: dict, key: str) -> int:
    value = output.get(key)
    return len(value) if isinstance(value, list) else 0


def run_label(run: GenerationResult, session: Session | None) -> str:
    """What a run was, in a few words, from its params and output."""
    params = run.params if isinstance(run.params, dict) else {}
    output = run.output if isinstance(run.output, dict) else {}
    tool = run.tool_id
    label = ""
    if tool == "description":
        label = params.get("subject") or output.get("one_liner") or ""
    elif tool == "names":
        # Runs made before #1257 carry ``category``; newer ones ``kind``. Said
        # as the page type is ("NPC names", not "Npc names").
        from app.services.wiki_facts import TYPE_LABELS

        kind = str(params.get("kind") or params.get("category") or "")
        word = TYPE_LABELS.get(kind, kind.replace("_", " "))
        label = f"{word} names" if word else "Names"
    elif tool == "instant_npc":
        npcs = output.get("npcs") if isinstance(output.get("npcs"), list) else []
        if len(npcs) == 1 and isinstance(npcs[0], dict):
            label = npcs[0].get("name") or ""
        elif npcs:
            label = f"{len(npcs)} NPCs"
    elif tool == "rumor":
        n = _count(output, "rumors")
        label = f"{n} rumour{'s' if n != 1 else ''}" if n else ""
    elif tool == "random_table":
        label = params.get("prompt") or ""
    elif tool == "loot_parcel":
        label = params.get("source") or ""
    elif tool == "session_prep":
        label = (
            f"Session {session.number}"
            if session is not None and session.number
            else "The plan"
        )
    elif tool == "arc_suggester":
        n = _count(output, "arcs")
        label = f"{n} arc{'s' if n != 1 else ''}" if n else ""
    elif tool == "next_beat":
        label = output.get("beat") or ""
    elif tool == "npc_voice":
        label = "Voice cues"
    elif tool == "series_titles":
        label = "Title suggestions"
    return _cut(label) or tool.replace("_", " ").capitalize()


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


async def run_views(db: AsyncSession, runs: list[GenerationResult]) -> list[dict]:
    """History rows for *runs*, in the order given (``GenerationResultResponse``)."""
    if not runs:
        return []
    ids = [r.id for r in runs]
    campaign_id = runs[0].campaign_id
    _, sessions = await shelf_service.timeline(db, campaign_id)

    items = list(
        (
            await db.scalars(
                select(PrepItem).where(PrepItem.generation_result_id.in_(ids))
            )
        ).all()
    )
    live: dict[uuid.UUID, PrepItem] = {}
    removed_last: dict[uuid.UUID, datetime] = {}
    for item in items:
        if item.removed_at is None:
            # A run in two sheets: the earliest item is where it lives.
            held = live.get(item.generation_result_id)
            if held is None or _aware(item.created_at) < _aware(held.created_at):
                live[item.generation_result_id] = item
        else:
            when = _aware(item.removed_at)
            prior = removed_last.get(item.generation_result_id)
            if prior is None or when > prior:
                removed_last[item.generation_result_id] = when

    pin_ids = {i.pin_id for i in live.values() if i.pin_id}
    pins = (
        {
            p.id: p
            for p in await db.scalars(select(ShelfPin).where(ShelfPin.id.in_(pin_ids)))
        }
        if pin_ids
        else {}
    )

    session_ids = {r.session_id for r in runs if r.session_id}
    sheets = (
        {
            s.session_id: s
            for s in await db.scalars(
                select(PrepSheet).where(PrepSheet.session_id.in_(session_ids))
            )
        }
        if session_ids
        else {}
    )
    plan_of = {s.plan_result_id: s for s in sheets.values() if s.plan_result_id}

    views = []
    for run in runs:
        session = sessions.get(run.session_id) if run.session_id else None
        kept_by = None
        if run.id in live:
            item = live[run.id]
            pin = pins.get(item.pin_id) if item.pin_id else None
            kept_by = {
                "as": "item",
                "item_id": item.id,
                "session": shelf_service._session_ref(sessions.get(item.session_id))
                if item.session_id
                else None,
                "pin": shelf_service.pin_view(pin, sessions) if pin else None,
            }
        elif run.id in plan_of:
            kept_by = {
                "as": "plan",
                "item_id": None,
                "session": shelf_service._session_ref(
                    sessions.get(plan_of[run.id].session_id)
                ),
                "pin": None,
            }
        sheet = sheets.get(run.session_id) if run.session_id else None
        replaced = (
            run.tool_id == "session_prep"
            and sheet is not None
            and sheet.plan_result_id != run.id
        )
        if run.deleted_at is not None:
            clears_at = _aware(run.deleted_at) + DELETED_GRACE
        elif kept_by is not None:
            clears_at = None
        else:
            start = max(
                _aware(run.created_at),
                removed_last.get(run.id) or _aware(run.created_at),
            )
            clears_at = start + timedelta(days=RETENTION_DAYS)
        views.append(
            {
                "id": run.id,
                "tool_id": run.tool_id,
                "params": run.params,
                "output": run.output,
                "status": run.status,
                "error": run.error,
                "session_id": run.session_id,
                "created_at": run.created_at,
                "token_usage": run.token_usage,
                "deleted_at": run.deleted_at,
                "label": run_label(run, session),
                "kept_by": kept_by,
                "clears_at": clears_at,
                "replaced": replaced,
            }
        )
    return views


async def is_kept(db: AsyncSession, run: GenerationResult) -> bool:
    """Whether a sheet keeps *run* (an item, For later, or its plan), so it
    can't be deleted from History: it is removed from its sheet instead."""
    (view,) = await run_views(db, [run])
    return view["kept_by"] is not None


async def sheet_history(db: AsyncSession, session: Session) -> list[dict]:
    """The sheet's History section: runs made for this session that no live
    item keeps and that aren't its current plan, newest first ("Made for this
    sheet and not kept")."""
    runs = list(
        (
            await db.scalars(
                select(GenerationResult)
                .where(
                    GenerationResult.session_id == session.id,
                    GenerationResult.deleted_at.is_(None),
                )
                .order_by(
                    GenerationResult.created_at.desc(), GenerationResult.id.desc()
                )
                .limit(50)
            )
        ).all()
    )
    return [view for view in await run_views(db, runs) if view["kept_by"] is None]
