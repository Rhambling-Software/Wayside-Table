/**
 * What the GM's lock covers. In a file of its own because two sides ask it:
 * the inputs (`ed.js`), and the draft, which lets go of what it can no longer
 * save (`editState.js`).
 */

import { compileDefinition } from "../../sheets/index.js";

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
export function lockTest(sheet, definition) {
  const locked = new Set(sheet.locked_paths ?? []);
  const groups = groupSpecs(definition);
  const fields = definition ? compileDefinition(definition, { digest: sheet.definition?.digest ?? null }).fields : null;
  return (path) => {
    const fp = fieldPath(path);
    if (fields?.get(fp)?.spec?.locked) return true;
    // A level this player can't type (D415): the server says which path.
    if (sheet.level_held && sheet.level_held === fp) return true;
    for (const lock of locked) {
      if (lock === path || lock === fp || path.startsWith(`${lock}.`) || path.startsWith(`${lock}[`)) return true;
    }
    return groups.some(([gid, specs]) => locked.has(gid) && specs.some((s) => specMatches(s, path)));
  };
}
