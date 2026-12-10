/**
 * The editing hand the page gives every input (lane 11 PR 10, #737): what may
 * be changed, what is refused and why, and how a change is made. One object so
 * the pieces in `Fields.jsx` and `EditFields.jsx` take one prop, and so a
 * reading page passes none.
 */

import { suggester } from "./EditFields.jsx";

/** A group's field spec covers a path or one of its sub-paths (`sheet_projection._spec_matches`). */
export function specMatches(spec, path) {
  if (spec === path || path.startsWith(`${spec}.`) || path.startsWith(`${spec}[`)) return true;
  if (!spec.includes("*")) return false;
  const norm = path.replace(/\[\d+\]/g, "[*]");
  if (spec === norm || norm.startsWith(`${spec}.`)) return true;
  const a = spec.replace(/\[\*\]/g, ".[*]").split(".");
  const b = norm.replace(/\[\*\]/g, ".[*]").split(".");
  if (b.length < a.length) return false;
  return a.every((x, i) => x === "*" || x === b[i]);
}

/** The definition's audience groups: its reveal groups, then each view group marked `audience_group`. */
export function groupSpecs(definition) {
  const out = [];
  for (const r of definition?.reveal ?? []) if (r?.id) out.push([String(r.id), (r.fields ?? []).map(String)]);
  // Every rules edition's pages too: a lock holds whichever edition is drawn.
  const views = definition?.views ?? {};
  for (const pages of [views.sheet ?? [], ...Object.values(views.sheet_editions ?? {})]) {
    (pages ?? []).forEach((page, p) => {
      const pageId = page.id ?? String(p);
      (page.groups ?? []).forEach((group, g) => {
        if (!group.audience_group) return;
        out.push([`view:${pageId}:${g}`, (group.blocks ?? []).filter((b) => b.field).map((b) => String(b.field))]);
      });
    });
  }
  return out;
}

const fieldPath = (path) => (path.includes("[") ? path.slice(0, path.indexOf("[")) : path);

/**
 * Whether the GM's lock covers *path* (the server's `_locked_by`): the field's
 * own `locked`, a locked path it is or sits under, or a locked audience group
 * that names it. Says nothing of who is asking: callers exempt the GM.
 */
export function lockTest(sheet, model, definition) {
  const locked = new Set(sheet.locked_paths ?? []);
  const groups = groupSpecs(definition);
  return (path) => {
    const fp = fieldPath(path);
    if (model.spec(fp)?.locked) return true;
    for (const lock of locked) {
      if (lock === path || lock === fp || path.startsWith(`${lock}.`) || path.startsWith(`${lock}[`)) return true;
    }
    return groups.some(([gid, specs]) => locked.has(gid) && specs.some((s) => specMatches(s, path)));
  };
}

export function makeEd({ campaignId, sheet, model, definition, state, actions, roster }) {
  const locked = new Set(sheet.locked_paths ?? []);
  const canLock = Boolean(sheet.access?.can_lock);
  const lockedBy = lockTest(sheet, model, definition);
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
    suggest: suggester(campaignId, sheet.id),
    defaultAudience(kind) {
      const k = kind ?? (sheet.entity_kind === "character" ? "party" : "gm");
      return k === "mine"
        ? { kind: k, user: roster?.me ?? null, people: [], by: "players", gms }
        : { kind: k, people: [], by: "players", gms };
    },
  };
}
