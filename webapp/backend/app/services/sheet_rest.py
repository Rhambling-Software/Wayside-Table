"""Rests, and hero points at the start of a session (lane 11 PR 11, #737;
D209; contract §3.8 route #14 and the session hook).

A definition's ``rests`` say what each of the game's rests gives back, in five
ops (:class:`app.sheets.definition_model.ResourceOp` documents them):

    restore {path, value?}               a resource (or a glob) to its max, or +value
    set {path, value}                    a resource's current / temp, or a track
    rows {path, column, value, where?}   a column of every matching row of a list
    condition {slug, add? | remove?}     a condition's value moves, or it goes
    spend {path, into, die, each?}       5e's Hit Point Dice: count spent, rolled + count × each

A rest is the hot half (IS-414): it is written under the row lock, makes **no
version**, bumps ``resources_rev`` for the table's poll, and refreshes the
projection. A ``rows`` op writes a list's column in place — the source half,
still no version: an expended spell or a spent Second Wind is at-the-table
state, and Put back must not un-rest anyone. Such a column is *hot*: route #7
may change it row by row too (Cast, the expended toggle).

**Dice (D85).** The one rest with a choice is 5e's short rest: how many Hit
Point Dice to spend, and what they came to. The dice are rolled **at the
table** and the total is typed in; the server rolls nothing here. D85 allows
dice only at creation and levelling, and a short rest is taken during play
(between scenes, at the table), so a server roll would be a roll button by
another name; and the table's own dice are the ones everyone saw.

**Session start.** :func:`session_started` applies every character sheet's
``rests.session`` (PF2e: hero points to 1) once per session: the sheet keeps
the session's id under ``resources["_rests"]``, a key no reader is sent.
"""

from __future__ import annotations

import copy
import logging
import uuid
from collections.abc import Mapping
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.lore_entry import LoreEntry
from app.models.sheet import CharacterSheet
from app.services import sheet_definitions_service as defs
from app.services import sheet_service as S
from app.services import sheet_values, wiki_audience
from app.sheets import expr as E
from app.sheets.evaluator import evaluate_expr, glob_match, scope
from app.sheets.validator import row_columns

logger = logging.getLogger(__name__)

#: The rest a session start applies; never offered as a rest to take.
SESSION = "session"
#: Server bookkeeping inside ``resources``: never sent, never written by a client.
BOOKKEEPING = "_rests"

NO_SUCH_REST = "That isn't a rest this sheet takes."
SAY_THE_ROLL = "Say what the dice came to."


# ── Reading the definition ──────────────────────────────────────────────────


rests_of = S.rests_of
hot_columns = S.hot_columns


def _expand(fields: Mapping[str, Mapping], path: str) -> list[str]:
    if "*" not in path:
        return [path] if path in fields else []
    glob = tuple(path.split("."))
    return [p for p in fields if glob_match(glob, p)]


def _num(value: Any) -> float | None:
    return value if sheet_values._number(value) else None


def _norm(value: Any) -> Any:
    return sheet_values._normal(value) if sheet_values._number(value) else value


# ── The state a rest works on ────────────────────────────────────────────────


class _Work:
    """A copy of the sheet's hot half (and the lists a ``rows`` op writes),
    the values to measure it by, and the lines the dialog shows."""

    def __init__(self, ctx: S.Ctx, state: Mapping[str, Any], resolved: S.Resolved):
        self.ctx = ctx
        self.fields = ctx.fields
        self.resources: dict[str, Any] = copy.deepcopy(dict(state["resources"]))
        self.data: dict[str, Any] = copy.deepcopy(dict(state["data"]))
        self.entries: list = copy.deepcopy(list(state["entries"]))
        self.source_changed = False
        evaluation = S.run(ctx, state, resolved)
        self.values = evaluation.get("values") or {}
        self.absent = set(evaluation.get("absent") or [])
        self.env = scope(ctx.cd, dict(state), resolved.reference, {})
        self.changes: list[dict[str, Any]] = []

    def ev(self, src: Any, loc: Mapping[str, Any] | None = None) -> Any:
        if isinstance(src, bool) or src is None:
            return src
        return evaluate_expr(self.env, src, loc)

    def label(self, path: str) -> str:
        return str((self.fields.get(path) or {}).get("label") or path)

    def present(self, path: str) -> bool:
        return path in self.fields and path not in self.absent

    # resources ----------------------------------------------------------

    def maximum(self, path: str) -> float | None:
        return _num(self.values.get(f"{path}.max"))

    def current(self, path: str) -> float:
        raw = self.resources.get(path)
        cur = raw.get("current") if isinstance(raw, Mapping) else raw
        if _num(cur) is None:
            cur = self.maximum(path)
        return cur if _num(cur) is not None else 0

    def put(self, path: str, value: float, part: str = "current") -> None:
        raw = self.resources.get(path)
        raw = (
            dict(raw)
            if isinstance(raw, Mapping)
            else ({"current": raw} if raw is not None else {})
        )
        raw[part] = _norm(value)
        self.resources[path] = raw

    def temp(self, path: str) -> float:
        raw = self.resources.get(path)
        t = raw.get("temp") if isinstance(raw, Mapping) else None
        return t if _num(t) is not None else 0

    def track(self, path: str) -> float:
        raw = self.resources.get(path)
        v = raw.get("value") if isinstance(raw, Mapping) else raw
        return v if _num(v) is not None else 0

    def line(self, path: str, label: str, before: Any, after: Any, **kw: Any) -> None:
        line = {"path": path, "label": label, "before": _norm(before)}
        line["after"] = _norm(after)
        for k, v in kw.items():
            if v is not None:
                line[k] = _norm(v)
        self.changes.append(line)


# ── The ops ─────────────────────────────────────────────────────────────────


def _restore(w: _Work, op: Mapping[str, Any], note: str | None) -> None:
    path = str(op["path"])
    paths = [
        p for p in _expand(w.fields, path) if w.present(p) and (w.maximum(p) or 0) > 0
    ]
    glob = "*" in path
    label = op.get("label") or (w.label(paths[0]) if paths and not glob else None)
    label = label or w.label(path)
    if not paths:
        # A line the definition named ("Spell slots") says there is none.
        if op.get("label"):
            w.line(path, label, None, None, none=True)
        return
    total_before = total_after = total_max = 0
    for p in paths:
        mx = w.maximum(p) or 0
        cur = w.current(p)
        amount = _num(w.ev(op.get("value"))) if op.get("value") is not None else None
        new = mx if amount is None else min(mx, cur + max(amount, 0))
        new = max(new, cur) if amount is not None else new
        if new != cur:
            w.put(p, new)
        total_before += cur
        total_after += new
        total_max += mx
    w.line(path, label, total_before, total_after, max=total_max, note=note)


def _set(w: _Work, op: Mapping[str, Any], note: str | None) -> None:
    path = str(op["path"])
    value = _num(w.ev(op.get("value")))
    if value is None:
        return
    base, _, last = path.rpartition(".")
    if last == "temp" and (w.fields.get(base) or {}).get("type") == "resource":
        if not w.present(base):
            return
        before = w.temp(base)
        after = max(value, 0)
        if after != before:
            w.put(base, after, "temp")
            w.line(path, f"{w.label(base)} (temporary)", before, after, note=note)
        return
    if not w.present(path):
        return
    spec = w.fields[path]
    if spec.get("type") == "track":
        size = spec.get("size") or len(spec.get("labels") or []) or None
        before = w.track(path)
        after = S._clamp(value, 0, size)
        if after != before:
            w.resources[path] = after
            w.line(path, w.label(path), before, after, max=size, note=note)
        return
    mx = w.maximum(path)
    before = w.current(path)
    after = S._clamp(value, spec.get("min", 0), mx)
    if after != before:
        w.put(path, after)
    w.line(path, w.label(path), before, after, max=mx, note=note)


def _rows(w: _Work, op: Mapping[str, Any], note: str | None) -> None:
    path = str(op["path"])
    column = str(op["column"])
    spec = w.fields.get(path) or {}
    if not w.present(path):
        return
    col_spec = row_columns(w.ctx.definition, spec).get(column) or {}
    col_label = str(col_spec.get("label") or column).lower()
    value = w.ev(op.get("value"))
    where = op.get("where")
    if spec.get("type") == "entries":
        changed = 0
        for row in w.entries:
            if not isinstance(row, dict) or row.get("field") != path:
                continue
            fields = dict(row.get("fields") or {})
            if where is not None and not E.truthy(w.ev(where, {"row": fields})):
                continue
            if fields.get(column, col_spec.get("default")) == value:
                continue
            fields[column] = value
            row["fields"] = fields
            changed += 1
        if changed:
            w.source_changed = True
            w.line(path, w.label(path), f"{changed} {col_label}", "ready", note=note)
        return
    rows = w.data.get(path)
    if not isinstance(rows, list):
        return
    out = []
    for row in rows:
        if not isinstance(row, Mapping):
            out.append(row)
            continue
        row = dict(row)
        before = row.get(column, col_spec.get("default"))
        if (where is None or E.truthy(w.ev(where, {"row": row}))) and before != value:
            row[column] = value
            name = str(row.get("name") or row.get("label") or w.label(path))
            said = (
                col_label
                if before is True or before == 1
                else f"{_norm(before)} {col_label}"
            )
            w.line(f"{path}[{len(out)}].{column}", name, said, "ready", note=note)
            w.source_changed = True
        out.append(row)
    w.data[path] = out


def _condition_name(w: _Work, slug: str, cond: Mapping) -> str:
    ref = cond.get("ref") if isinstance(cond.get("ref"), Mapping) else {}
    return str(ref.get("name") or slug.replace("_", " ").replace("-", " ").title())


def _condition(w: _Work, op: Mapping[str, Any], note: str | None) -> None:
    slug = str(op["slug"])
    conditions = dict(w.resources.get("conditions") or {})
    cond = conditions.get(slug)
    if cond is None:
        return
    cond = cond if isinstance(cond, Mapping) else {"value": cond}
    name = _condition_name(w, slug, cond)
    before = cond.get("value")
    if op.get("remove"):
        conditions.pop(slug)
        w.line(f"conditions.{slug}", name, before, None, gone=True, note=note)
    else:
        amount = _num(before) if _num(before) is not None else 0
        after = amount + int(op.get("add") or 0)
        if after <= 0:
            conditions.pop(slug)
            w.line(f"conditions.{slug}", name, before, None, gone=True, note=note)
        else:
            conditions[slug] = {**cond, "value": _norm(min(after, 99))}
            w.line(f"conditions.{slug}", name, before, after, note=note)
    if conditions:
        w.resources["conditions"] = conditions
    else:
        w.resources.pop("conditions", None)


def _spend(
    w: _Work,
    op: Mapping[str, Any],
    note: str | None,
    choice: Mapping[str, Any] | None,
    problems: list[tuple[str, str]],
) -> None:
    path, into = str(op["path"]), str(op["into"])
    if not (w.present(path) and w.present(into)):
        return
    choice = choice or {}
    count = choice.get("count") or 0
    left = w.current(path)
    die = _num(w.ev(op.get("die")))
    if not isinstance(count, int) or isinstance(count, bool) or count < 0:
        problems.append(("spend.count", "is a whole number"))
        return
    if count == 0:
        return
    if count > left:
        problems.append(
            ("spend.count", f"is at most {_norm(left)}: that is how many are left")
        )
        return
    rolled = choice.get("rolled")
    if rolled is None:
        problems.append(("spend.rolled", SAY_THE_ROLL))
        return
    if not isinstance(rolled, int) or isinstance(rolled, bool):
        problems.append(("spend.rolled", "is a whole number"))
        return
    if die and not count <= rolled <= count * die:
        problems.append(
            (
                "spend.rolled",
                f"is from {count} to {_norm(count * die)} on {count}d{_norm(die)}",
            )
        )
        return
    each = _num(w.ev(op.get("each"))) or 0
    # SRD 5.2.1: each die spent regains its roll + the Con modifier, minimum
    # of 1 per die. The table types one total for all the dice, so the rule
    # can't be applied die by die, so the whole is floored at `count` (1 per
    # die). That is exact when no die, or every die, is at the floor; with a
    # negative Con and a mix of low and high dice it can come out a little
    # under the per-die sum, which only the dice on the table know.
    gain = max(rolled + count * each, count)
    w.put(path, left - count)
    w.line(path, w.label(path), left, left - count, max=w.maximum(path), note=note)
    mx = w.maximum(into)
    before = w.current(into)
    after = min(before + gain, mx) if mx is not None else before + gain
    w.put(into, after)
    bonus = count * each
    said = (
        f"{rolled} rolled {'+' if bonus >= 0 else '−'} {_norm(abs(bonus))}"
        if bonus
        else f"{rolled} rolled"
    )
    w.line(into, w.label(into), before, after, max=mx, note=said)


def _session_lines(w: _Work, definition: Mapping, touched: set[str]) -> None:
    """What the session start gives back and this rest doesn't: said, so a
    rest is not taken for hero points (the drawing's last line)."""
    session = rests_of(definition).get(SESSION) or {}
    for op in session.get("ops") or []:
        path = str(op.get("path") or "")
        if op.get("op") != "set" or path in touched or not w.present(path):
            continue
        if w.fields[path].get("type") != "resource":
            continue
        value = w.ev(op.get("value"))
        cur = w.current(path)
        w.line(
            path,
            w.label(path),
            cur,
            cur,
            max=w.maximum(path),
            unchanged=True,
            note=f"{E.format_number(value)} comes back at the start of each session"
            if _num(value) is not None
            else None,
        )


def _available(w: _Work, rest: Mapping[str, Any], name: str) -> tuple[bool, str | None]:
    """A rest none of whose targets are on this sheet is off, and says why
    ("Ossian has no focus points")."""
    first = None
    for op in rest.get("ops") or []:
        kind = op.get("op")
        if kind == "condition":
            return True, None
        path = str(op.get("path") or "")
        if kind == "set" and path.endswith(".temp"):
            path = path.rpartition(".")[0]
        for p in _expand(w.fields, path):
            if not w.present(p):
                continue
            t = w.fields[p].get("type")
            if t != "resource" or (w.maximum(p) or 0) > 0:
                return True, None
        if first is None:
            first = op.get("label") or w.label(path)
    what = str(first or "that").lower()
    return False, f"{name} has no {what}"


def _first_name(w: _Work, ctx: S.Ctx) -> str:
    name = w.data.get("name")
    if not (isinstance(name, str) and name.strip()):
        name = (
            wiki_audience.title_for(ctx.entry, ctx.viewer)
            if ctx.entry is not None
            else ""
        )
    return (name or "This character").split()[0]


def plan(
    ctx: S.Ctx,
    state: Mapping[str, Any],
    resolved: S.Resolved,
    key: str,
    choice: Mapping[str, Any] | None = None,
) -> tuple[_Work, dict[str, Any]]:
    """What resting *key* would do: the work (new state) and the dialog's
    answer ``{rest, label, hint, available, why, changes}``. Raises a 422 for
    a bad choice."""
    rest = rests_of(ctx.definition).get(key)
    if not isinstance(rest, Mapping):
        raise S.SheetError(
            NO_SUCH_REST, 422, [{"path": "rest", "message": NO_SUCH_REST}]
        )
    w = _Work(ctx, state, resolved)
    available, why = _available(w, rest, _first_name(w, ctx))
    problems: list[tuple[str, str]] = []
    touched: set[str] = set()
    for op in rest.get("ops") or []:
        kind = op.get("op")
        note = w.ev(op.get("note")) if op.get("note") is not None else None
        note = E.to_text(note) if note is not None else None
        touched.update(_expand(w.fields, str(op.get("path") or "")))
        if kind == "restore":
            _restore(w, op, note)
        elif kind == "set":
            _set(w, op, note)
        elif kind == "rows":
            _rows(w, op, note)
        elif kind == "condition":
            _condition(w, op, note)
        elif kind == "spend":
            _spend(w, op, note, choice, problems)
    if problems:
        raise S.SheetError(
            "Some of that doesn't fit the rest.", 422, S._problems(problems)
        )
    if key != SESSION:
        _session_lines(w, ctx.definition, touched)
    return w, {
        "rest": key,
        "label": rest.get("label") or key,
        "hint": rest.get("hint"),
        "available": available,
        "why": why,
        "changes": w.changes,
    }


def _needs_spend(rest: Mapping[str, Any]) -> bool:
    return any(op.get("op") == "spend" for op in rest.get("ops") or [])


async def list_rests(db: AsyncSession, ctx: S.Ctx) -> list[dict[str, Any]]:
    """The rests this reader may take, with what each would give back now
    (the dialog's list; route #14's GET)."""
    if not ctx.access.can_rest:
        raise S.SheetError(S.NOT_YOURS, 403)
    state = S._state(ctx.sheet)
    resolved = await S.resolve_entries(db, ctx.campaign.id, state["entries"])
    out = []
    for key, rest in rests_of(ctx.definition).items():
        if key == SESSION or not isinstance(rest, Mapping):
            continue
        _w, answer = plan(ctx, state, resolved, key)
        answer["spend"] = _spend_offer(_w, rest) if _needs_spend(rest) else None
        out.append(answer)
    return out


def _spend_offer(w: _Work, rest: Mapping[str, Any]) -> dict[str, Any] | None:
    """For a rest that spends dice: how many there are, and of what."""
    for op in rest.get("ops") or []:
        if op.get("op") != "spend":
            continue
        path = str(op["path"])
        if not w.present(path):
            return None
        die = _num(w.ev(op.get("die")))
        return {
            "path": path,
            "label": w.label(path),
            "left": _norm(w.current(path)),
            "die": _norm(die) if die is not None else None,
            "each": _norm(_num(w.ev(op.get("each"))) or 0),
            "into": str(op["into"]),
        }
    return None


async def _write(db: AsyncSession, ctx: S.Ctx, w: _Work, resolved: S.Resolved) -> dict:
    sheet = ctx.sheet
    sheet.resources = w.resources
    if w.source_changed:
        sheet.data = w.data
        sheet.entries = w.entries
    sheet.resources_rev = (sheet.resources_rev or 0) + 1
    await db.flush()
    state = S._state(sheet)
    evaluation = S.run(ctx, state, resolved)
    await S.write_projection(db, ctx, state, evaluation)
    return evaluation


async def take_rest(
    db: AsyncSession,
    ctx: S.Ctx,
    key: str,
    *,
    preview: bool = False,
    spend: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Route #14: take (or, with *preview*, only say) a rest. Under the row
    lock the caller took; no version."""
    if not ctx.access.can_rest:
        raise S.SheetError(S.NOT_YOURS, 403)
    if key == SESSION:
        raise S.SheetError(
            NO_SUCH_REST, 422, [{"path": "rest", "message": NO_SUCH_REST}]
        )
    state = S._state(ctx.sheet)
    resolved = await S.resolve_entries(db, ctx.campaign.id, state["entries"])
    w, answer = plan(ctx, state, resolved, key, spend)
    # A rest may not give back what the GM locked (their call, at the table).
    for line in answer["changes"]:
        if line.get("none") or line.get("unchanged"):
            continue
        lock = S._locked_by(ctx, line["path"], ctx.sheet.locked_paths or [])
        if lock:
            raise S._refuse_lock(lock)
    if preview:
        evaluation = S.run(ctx, state, resolved)
    else:
        if not answer["available"]:
            raise S.SheetError(answer["why"] or NO_SUCH_REST, 422)
        evaluation = await _write(db, ctx, w, resolved)
    return {**answer, **S.hot_out(ctx, evaluation)}


# ── Hero points at the start of a session (D209) ─────────────────────────────


async def session_started(
    db: AsyncSession, campaign_id: uuid.UUID, session_id: uuid.UUID
) -> int:
    """Apply ``rests.session`` to every character sheet of the campaign, once
    for *session_id* (idempotent: a sheet already given this session's is
    left alone). Returns how many sheets changed. Does not commit."""
    campaign = await db.get(Campaign, campaign_id)
    if campaign is None:
        return 0
    sheets = (
        await db.scalars(
            select(CharacterSheet)
            .where(
                CharacterSheet.campaign_id == campaign_id,
                CharacterSheet.entity_kind == "character",
                CharacterSheet.status == "active",
                CharacterSheet.lore_entry_id.is_not(None),
            )
            .order_by(CharacterSheet.id)
            .with_for_update(of=CharacterSheet)
            .execution_options(populate_existing=True)
        )
    ).all()
    done = 0
    for sheet in sheets:
        sheet_id = sheet.id
        try:
            # Each in its own savepoint, so one that fails takes no one else's
            # hero points with it (#1710).
            async with db.begin_nested():
                done += await _session_rest(db, campaign, session_id, sheet)
        except Exception:  # noqa: BLE001 - one sheet's data, whatever is in it
            logger.exception("Session-start rest failed for sheet %s", sheet_id)
    return done


async def _session_rest(
    db: AsyncSession, campaign: Campaign, session_id: uuid.UUID, sheet: CharacterSheet
) -> bool:
    """``rests.session`` on one sheet; whether it changed."""
    campaign_id = campaign.id
    marker = (sheet.resources or {}).get(BOOKKEEPING) or {}
    if isinstance(marker, Mapping) and marker.get(SESSION) == str(session_id):
        return False
    entry = await db.get(LoreEntry, sheet.lore_entry_id)
    if entry is None:
        return False
    ref = await defs.get_ref(db, sheet.definition_id)
    if ref is None:
        return False
    cd = await defs.compiled(db, ref)
    ctx = S.Ctx(
        sheet=sheet,
        entry=entry,
        campaign=campaign,
        roster=None,  # type: ignore[arg-type] - nobody reads it back
        viewer=None,  # type: ignore[arg-type]
        user=None,  # type: ignore[arg-type]
        is_owner=False,
        access=S.Access(role="system", can_rest=True),
        ref=ref,
        cd=cd,
    )
    if SESSION not in rests_of(cd.definition):
        return False
    ctx = await S.with_ext(db, ctx)
    if await _send_to_foundry(db, campaign_id, session_id, sheet, ctx, marker):
        return True
    state = S._state(sheet)
    resolved = await S.resolve_entries(db, campaign_id, state["entries"])
    w, _answer = plan(ctx, state, resolved, SESSION)
    w.resources[BOOKKEEPING] = {
        **(marker if isinstance(marker, Mapping) else {}),
        SESSION: str(session_id),
    }
    await _write(db, ctx, w, resolved)
    return True


async def _send_to_foundry(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    session_id: uuid.UUID,
    sheet: CharacterSheet,
    ctx: S.Ctx,
    marker: Any,
) -> bool:
    """A character linked to a Foundry actor (its choice made) does not take
    the session's rest here: Foundry owns its play state, so the reset is sent
    to the actor (``set_play``) and the pull brings it back (D367, D209). The
    sheet is stamped, so this is once per session. False for any other sheet."""
    from app.services import foundry_sheets

    linked = await foundry_sheets.linked_actor_for_reset(db, sheet)
    if linked is None:
        return False
    character, link = linked
    value = 1
    for op in (rests_of(ctx.definition).get(SESSION) or {}).get("ops") or []:
        if op.get("path") == "hero" and op.get("op") == "set":
            try:
                value = int(float(str(op.get("value"))))
            except ValueError:
                value = 1
    await foundry_sheets.queue_hero_reset(
        db, campaign_id, character, link, session_id, value
    )
    res = dict(sheet.resources or {})
    res[BOOKKEEPING] = {
        **(marker if isinstance(marker, Mapping) else {}),
        SESSION: str(session_id),
    }
    sheet.resources = res
    await db.flush()
    return True


async def session_started_safely(
    db: AsyncSession, campaign_id: uuid.UUID, session_id: uuid.UUID
) -> None:
    """:func:`session_started` in a savepoint: a sheet that fails is logged,
    never the reason a session did not start."""
    try:
        async with db.begin_nested():
            await session_started(db, campaign_id, session_id)
    except Exception:  # noqa: BLE001 - a session starts whatever the sheets do
        logger.exception("Session-start rest failed for session %s", session_id)
