/**
 * The sheet as it reads while it is being typed on (lane 11 PR 10, #737).
 *
 * The server's `values` are the truth for a reader, and its evaluator knows
 * things this one is not told (`ext`: the XP awarded, the milestone flag, and
 * whatever this reader may not see). So the draft is not evaluated *instead*
 * of the server's sheet: the saved state and the drafted state are each
 * evaluated here, and only what the draft *changes* is laid over the server's
 * own answer. A field the draft did not move keeps the server's value, whatever
 * this evaluator would have said for it.
 *
 * After every save the server's answer replaces all of it (`editState`'s
 * `saveOk`), so anything this got slightly wrong is gone within a second.
 */

import { evaluate, valuesEqual } from "../../sheets/index.js";

/** The rows' resolved entries as the evaluator's `reference` (entry id → record). */
function referenceOf(entries) {
  const reference = {};
  for (const row of entries ?? []) {
    const id = row?.ref?.entry_id;
    const e = row?.entry;
    if (id && e) reference[id] = { kind: e.kind, slug: e.slug, name: e.name, fields: e.fields ?? {} };
  }
  return reference;
}

const stateOf = (sheet, data, entries = sheet.entries ?? []) => ({
  data,
  entries,
  resources: sheet.resources ?? {},
  overrides: sheet.overrides ?? {},
});

/** `data` with the draft's values laid over it; a `null` clears a value. */
export function draftedData(data, draftData) {
  const out = { ...(data ?? {}) };
  for (const [path, value] of Object.entries(draftData ?? {})) {
    if (value === null) delete out[path];
    else out[path] = value;
  }
  return out;
}

/** The rows with the draft's own fields laid over them; a removed row is gone. */
export function draftedEntries(entries, draftEntries) {
  if (!draftEntries || !Object.keys(draftEntries).length) return entries ?? [];
  const out = [];
  for (const row of entries ?? []) {
    if (!(row.id in draftEntries)) {
      out.push(row);
      continue;
    }
    const fields = draftEntries[row.id];
    if (fields === null) continue;
    const merged = { ...(row.fields ?? {}) };
    for (const [k, v] of Object.entries(fields)) {
      if (v === null) delete merged[k];
      else merged[k] = v;
    }
    out.push({ ...row, fields: merged });
  }
  return out;
}

/** The locks as the draft has them, for the marker that says a field is the GM's. */
function lockedWith(locked, draftLocks) {
  if (!Array.isArray(locked) && !Object.keys(draftLocks).length) return locked;
  const set = new Set(locked ?? []);
  for (const [key, on] of Object.entries(draftLocks)) {
    if (on) set.add(key);
    else set.delete(key);
  }
  return [...set];
}

/**
 * The sheet with the draft on it: `data`, and the `values`, `derivations` and
 * `absent` that changes, plus the audiences and locks as the draft has them.
 * Returns the sheet itself when there is no draft to show.
 */
export function liveSheet(sheet, definition, draft) {
  if (!sheet) return sheet;
  const { data: draftData, visibility, locks } = draft;
  const draftEntries = draft.entries ?? {};
  const hasEntries = Object.keys(draftEntries).length > 0;
  const hasData = Object.keys(draftData).length > 0 || hasEntries;
  const hasVis = Object.keys(visibility).length > 0;
  const hasLocks = Object.keys(locks).length > 0;
  if (!hasData && !hasVis && !hasLocks) return sheet;

  let out = sheet;
  if (hasVis) {
    out = { ...out, visibility: { ...(sheet.visibility ?? {}), ...Object.fromEntries(Object.entries(visibility).filter(([, v]) => v)) } };
  }
  if (hasLocks) out = { ...out, locked_paths: lockedWith(sheet.locked_paths, locks) };
  if (!hasData) return out;

  const data = draftedData(sheet.data, draftData);
  const entries = draftedEntries(sheet.entries, draftEntries);
  out = { ...out, data, entries };
  try {
    const digest = sheet.definition?.digest ?? null;
    const options = { reference: referenceOf(sheet.entries), ext: {}, digest };
    const before = evaluate(definition, stateOf(sheet, sheet.data ?? {}), options);
    const after = evaluate(definition, stateOf(sheet, data, entries), options);

    const values = { ...(sheet.values ?? {}) };
    for (const path of new Set([...Object.keys(before.values), ...Object.keys(after.values)])) {
      if (valuesEqual(before.values[path], after.values[path])) continue;
      if (path in after.values) values[path] = after.values[path];
      else delete values[path];
    }

    const derivations = { ...(sheet.derivations ?? {}) };
    for (const path of new Set([...Object.keys(before.derivations), ...Object.keys(after.derivations)])) {
      if (JSON.stringify(before.derivations[path]) === JSON.stringify(after.derivations[path])) continue;
      if (path in after.derivations) derivations[path] = after.derivations[path];
      else delete derivations[path];
    }

    const was = new Set(before.absent);
    const now = new Set(after.absent);
    const absent = new Set(sheet.absent ?? []);
    for (const p of now) if (!was.has(p)) absent.add(p);
    for (const p of was) if (!now.has(p)) absent.delete(p);

    return { ...out, values, derivations, absent: [...absent] };
  } catch {
    // Never throws on sheet data; if it ever does, the saved values stand.
    return out;
  }
}
