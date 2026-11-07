"""Running a definition's migrations over a sheet's source half (D83, §5.8).

Pure: no database. ``plan_path`` picks the chain of migrations from one
version to another; ``run`` applies a chain's ops to copies of the sheet's
stored state and says what each did. The service
(:mod:`app.services.sheet_upgrade`) loads the definitions, previews, and
saves.

The ops, on the state ``{data, entries, overrides, visibility, locked}``:

``rename``  a field's value, override, audience, lock and listed rows follow
            it to the new path.
``move``    a value to another path, or only the rows of some kinds from one
            list to another.
``default`` set only where the sheet has no value.
``drop``    the value leaves; it is listed, and kept in the version the
            update is made from.
``compute`` an expression (no dice) over the stored values as the ops before
            it left them.

Nothing is overwritten silently: a value already at the destination of a
rename or move stays, and the one that would have replaced it is listed as
dropped. An op that finds nothing on this sheet to do is not listed.
"""

from __future__ import annotations

import copy
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from app.sheets import expr as E
from app.sheets.definition_model import Migration


class MigrationError(Exception):
    """A migration that can't be run on this sheet (an expression that fails)."""

    def __init__(self, message: str, path: str = ""):
        super().__init__(message)
        self.message = message
        self.path = path


@dataclass
class State:
    data: dict[str, Any]
    entries: list[dict[str, Any]]
    overrides: dict[str, Any]
    visibility: dict[str, Any]
    locked: list[str]

    def copy(self) -> State:
        return State(
            copy.deepcopy(self.data),
            copy.deepcopy(self.entries),
            copy.deepcopy(self.overrides),
            copy.deepcopy(self.visibility),
            list(self.locked),
        )


@dataclass
class Changed:
    """One line of "what changes"."""

    op: str
    path: str
    #: Where it came from (rename, move).
    from_path: str | None = None
    before: Any = None
    after: Any = None
    #: List rows involved, for a list that moves or goes.
    rows: int = 0
    #: True when a value left the sheet.
    dropped: bool = False
    note: str | None = None
    step: tuple[int, int] = (0, 0)

    def out(self, label: Callable[[str], str]) -> dict[str, Any]:
        return {
            "op": self.op,
            "path": self.path,
            "label": label(self.path),
            "from_path": self.from_path,
            "from_label": label(self.from_path) if self.from_path else None,
            "before": self.before,
            "after": self.after,
            "rows": self.rows,
            "dropped": self.dropped,
            "note": self.note,
            "from_version": self.step[0],
            "to_version": self.step[1],
        }


def plan_path(
    migrations: Mapping[int, list[Migration]], start: int, goal: int
) -> list[Migration] | None:
    """The fewest migrations that take version *start* to *goal*, in order
    (``migrations`` maps a version to those arriving at it); ``None`` if no
    chain of them does. v1 → v2 → v3 is two steps unless the pack also ships
    a direct v1 → v3."""
    if goal <= start:
        return None
    edges: dict[int, list[Migration]] = {}
    for version, listed in migrations.items():
        if start < version <= goal:
            for mig in listed:
                if mig.from_ >= start:
                    edges.setdefault(mig.from_, []).append(mig)
    queue: deque[int] = deque([start])
    came: dict[int, Migration] = {}
    seen = {start}
    while queue:
        here = queue.popleft()
        for mig in sorted(edges.get(here, []), key=lambda m: -m.to):
            if mig.to in seen:
                continue
            seen.add(mig.to)
            came[mig.to] = mig
            if mig.to == goal:
                chain = []
                at = goal
                while at != start:
                    chain.append(came[at])
                    at = came[at].from_
                return chain[::-1]
            queue.append(mig.to)
    return None


def _move_key(state: State, src: str, dst: str) -> tuple[bool, Any, Any]:
    """Move *src*'s value, override, audience and lock to *dst*. Returns
    ``(moved a value, the value, one displaced from the source)``."""
    moved = False
    value: Any = None
    displaced: Any = None
    if src in state.data:
        value = state.data.pop(src)
        moved = True
        if dst in state.data:
            displaced = value
        else:
            state.data[dst] = value
    for table in (state.overrides, state.visibility):
        if src in table:
            carried = table.pop(src)
            table.setdefault(dst, carried)
    if src in state.locked:
        state.locked = [dst if p == src else p for p in state.locked]
        state.locked = list(dict.fromkeys(state.locked))
    return moved, value, displaced


def _kind_of(row: Mapping[str, Any]) -> Any:
    return (row.get("ref") or {}).get("kind") or row.get("kind")


def _rows_matching(state: State, path: str, kinds: list[str] | None) -> list[dict]:
    if kinds is None:
        return [r for r in state.entries if r.get("field") == path]
    return [
        r for r in state.entries if r.get("field") == path and _kind_of(r) in kinds
    ]


def _apply_op(
    state: State,
    op: Any,
    *,
    context: Mapping[str, Any],
    step: tuple[int, int],
) -> list[Changed]:
    out: list[Changed] = []
    if op.op in ("rename", "move"):
        src, dst = op.from_path, op.to_path
        kinds = getattr(op, "kinds", None)
        rows = _rows_matching(state, src, kinds)
        if rows:
            for row in rows:
                row["field"] = dst
            out.append(
                Changed(op.op, dst, from_path=src, rows=len(rows), note=op.note)
            )
        if kinds is None:
            before = copy.deepcopy(state.data.get(src))
            moved, value, displaced = _move_key(state, src, dst)
            if moved:
                if displaced is not None:
                    out.append(
                        Changed(
                            op.op,
                            src,
                            before=value,
                            dropped=True,
                            note=f"{dst} already had a value, which stays",
                        )
                    )
                else:
                    out.append(
                        Changed(
                            op.op,
                            dst,
                            from_path=src,
                            before=before,
                            after=copy.deepcopy(value),
                            note=op.note,
                        )
                    )
    elif op.op == "default":
        if op.path not in state.data:
            state.data[op.path] = copy.deepcopy(op.value)
            out.append(
                Changed("default", op.path, after=copy.deepcopy(op.value), note=op.note)
            )
    elif op.op == "drop":
        path = op.path
        gone = _rows_matching(state, path, None)
        had = path in state.data
        value = state.data.pop(path, None)
        state.entries = [r for r in state.entries if r.get("field") != path]
        state.overrides.pop(path, None)
        state.visibility.pop(path, None)
        state.locked = [p for p in state.locked if p != path]
        if had or gone:
            out.append(
                Changed(
                    "drop",
                    path,
                    before=value,
                    rows=len(gone),
                    dropped=True,
                    note=op.note,
                )
            )
    elif op.op == "compute":
        try:
            result = E.evaluate_in_context(
                str(op.expr) if not isinstance(op.expr, (int, float)) else op.expr,
                {**context, "data": state.data},
            )
        except E.ExprError as exc:
            raise MigrationError(
                f"can't work out {op.path}: {exc.message}", op.path
            ) from exc
        if result is not None and state.data.get(op.path) != result:
            before = copy.deepcopy(state.data.get(op.path))
            state.data[op.path] = result
            out.append(
                Changed("compute", op.path, before=before, after=result, note=op.note)
            )
    for c in out:
        c.step = step
    return out


def run(
    chain: list[Migration],
    state: State,
    contexts: Mapping[int, Mapping[str, Any]],
) -> tuple[State, list[Changed]]:
    """Apply *chain* in order to a copy of *state*. ``contexts[n]`` is the
    expression context (``tables``, ``scales``, ``fields``) of version *n*,
    the one a migration arrives at."""
    state = state.copy()
    changes: list[Changed] = []
    for mig in chain:
        context = contexts.get(mig.to) or {}
        for op in mig.ops:
            changes.extend(
                _apply_op(state, op, context=context, step=(mig.from_, mig.to))
            )
    return state, changes
