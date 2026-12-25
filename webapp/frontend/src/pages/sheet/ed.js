/**
 * The editing hand the page gives every input (lane 11 PR 10, #737): what may
 * be changed, what is refused and why, and how a change is made. One object so
 * the pieces in `Fields.jsx` and `EditFields.jsx` take one prop, and so a
 * reading page passes none.
 */

import { suggester } from "./EditFields.jsx";
import { lockTest } from "./locks.js";

export function makeEd({ campaignId, sheet, definition, state, actions, roster }) {
  const locked = new Set(sheet.locked_paths ?? []);
  const canLock = Boolean(sheet.access?.can_lock);
  const lockedBy = lockTest(sheet, definition);
  const gms = roster?.gms ?? [];
  return {
    on: true,
    edit: actions.edit,
    editEntry: actions.editEntry,
    removeEntry: actions.removeEntry,
    addFrom: actions.addFrom ?? null,
    setLock: actions.setLock,
    setAudience: actions.setAudience,
    problems: state.problems,
    refusal: state.refusal,
    isGm: sheet.access?.role === "gm",
    canLock,
    entityKind: sheet.entity_kind,
    roster,
    // The GM is never stopped by a lock, only shown it; anyone else is.
    isLocked: (path) => !canLock && lockedBy(path),
    isLockedKey: (key) => locked.has(key),
    isHeld: (path) => sheet.level_held === path && !locked.has(path),
    suggest: suggester(campaignId, sheet.id),
    defaultAudience(kind) {
      const k = kind ?? (sheet.entity_kind === "character" ? "party" : "gm");
      return k === "mine"
        ? { kind: k, user: roster?.me ?? null, people: [], by: "players", gms }
        : { kind: k, people: [], by: "players", gms };
    },
  };
}
