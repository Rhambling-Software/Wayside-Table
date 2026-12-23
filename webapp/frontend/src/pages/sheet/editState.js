/**
 * Editing a sheet: what is on screen, what is not saved yet, and what happens
 * when the server and this window disagree (lane 11 PR 10, #737; D40).
 *
 * The same shape as the prep sheet's autosave (`pages/prep/sheetState.js`),
 * pure so the rules can be read and tested without a page:
 *
 * - `server` is the sheet as last read or saved, `base` the `version` the
 *   edits sit on: the one the next PATCH names as `expected_version`.
 * - `draft` is what has been typed and not saved: source values by path
 *   (`null` clears one), an audience by key, a lock by key, and a content
 *   row's own fields by row id (`entries`: `{id: {qty: 2}}`, or `null` when
 *   the row is removed). A key leaves the draft when a save that carried it
 *   came back and it has not been typed in since.
 * - The hot half (hit points, conditions, slots, an expended spell) is not
 *   drafted: it is written at once and has no version (`hot` lays the
 *   server's answer over `server` without touching the version).
 * - `save` is one of `saved`, `saving`, `failed` (the text is still here, and
 *   on this device) and `conflict` (somebody else saved first).
 *
 * A save that comes back replaces `server` with the answer, so every computed
 * value on screen is the server's again (`live.js` only stands in for it while
 * there is a draft).
 */

import { lockTest } from "./locks.js";

export const DEBOUNCE = 800;

export const EMPTY_DRAFT = Object.freeze({ data: {}, visibility: {}, locks: {}, entries: {}, creation: {} });

/**
 * A character being started (lane 11 PR 15) also keeps what its steps chose
 * (route #5's `creation`): `{methods: {generator: id}, boosts: {generator:
 * grid}, picked: {path: entry}}`, each part a map sent as it stands.
 */
const creationSize = (c) => Object.values(c ?? {}).reduce((n, part) => n + Object.keys(part ?? {}).length, 0);

export const initialEditor = {
  server: null,
  from: null,
  base: null,
  draft: EMPTY_DRAFT,
  /**
   * The `resources_rev` the draft's lists are up with (#1708). A list is saved
   * whole, uses spent and all, so the save names it: when it is not the
   * sheet's own any more (or is null, not known) the server keeps what was
   * spent at the table since.
   */
  hotBase: null,
  save: "saved",
  savedAt: null,
  failures: 0,
  retryable: true,
  /** `[{path, message}]` from a 422: shown at the field. */
  problems: [],
  /** A 403 that said a field is locked: the sentence, shown until it is edited past. */
  refusal: null,
  /** The rest of a refused save is going by itself: `refusal` outlives that save. */
  keepRefusal: false,
  /** The sheet as somebody else saved it, while `save` is `conflict`. */
  current: null,
  message: null,
};

/**
 * A player's draft less what the GM has locked on *sheet*; the GM keeps all of
 * it. By the server's own rule (`lockTest`: a group, a parent, the field), and
 * for content rows too, by the list each is in. The server refuses a whole save
 * for one locked part, so anything missed here stops every later save.
 */
function withoutLocked(draft, sheet, definition) {
  if (!sheet || sheet.access?.can_lock) return draft;
  const isLocked = lockTest(sheet, definition);
  const fieldOfRow = new Map((sheet.entries ?? []).map((e) => [e.id, String(e.field ?? "")]));
  const keep = (part, pathOf) => Object.fromEntries(Object.entries(part ?? {}).filter(([k]) => !isLocked(pathOf(k))));
  return {
    ...draft,
    data: keep(draft.data, (path) => path),
    entries: keep(draft.entries, (id) => fieldOfRow.get(id) ?? ""),
  };
}

/**
 * Changing something past a refusal starts over: the same words would only be
 * refused again, and the next ones may not be.
 */
const pastRefusal = (state) => (state.save === "failed" && !state.retryable ? { save: "saved", retryable: true } : {});

/**
 * Whether typing *what the server holds* undoes an edit. Not while a save is on
 * its way: the server is about to hold what that save carries, so a value put
 * back is an edit like any other (#1748).
 */
const undoes = (state) => state.save !== "saving";

const isBlank = (v) => v === null || v === undefined || v === "" || (Array.isArray(v) && v.length === 0);

/** Deep equality for what a sheet holds (numbers, text, lists, rows). */
export function same(a, b) {
  if (a === b) return true;
  if (isBlank(a) && isBlank(b)) return true;
  if (a === null || b === null || typeof a !== "object" || typeof b !== "object") return false;
  if (Array.isArray(a) !== Array.isArray(b)) return false;
  const ka = Object.keys(a);
  const kb = Object.keys(b);
  if (ka.length !== kb.length) return false;
  return ka.every((k) => same(a[k], b[k]));
}

export const draftSize = (d) =>
  Object.keys(d.data).length +
  Object.keys(d.visibility).length +
  Object.keys(d.locks).length +
  Object.keys(d.entries ?? {}).length +
  creationSize(d.creation);
export const isDirty = (state) => draftSize(state.draft) > 0;

const hasList = (data) => Object.values(data).some(Array.isArray);

/** The PATCH for the draft, on the version the edits sit on. */
export function saveBody(state, toWire) {
  const { data, visibility, locks } = state.draft;
  const entries = state.draft.entries ?? {};
  const body = { expected_version: state.base };
  if (Object.keys(data).length) body.data = data;
  if (hasList(data) && Number.isInteger(state.hotBase)) body.resources_rev = state.hotBase;
  if (Object.keys(entries).length) {
    const update = Object.entries(entries)
      .filter(([, fields]) => fields !== null)
      .map(([id, fields]) => ({ id, fields }));
    const remove = Object.entries(entries)
      .filter(([, fields]) => fields === null)
      .map(([id]) => id);
    body.entries = {};
    if (update.length) body.entries.update = update;
    if (remove.length) body.entries.remove = remove;
  }
  if (Object.keys(visibility).length) {
    body.visibility = Object.fromEntries(Object.entries(visibility).map(([k, aud]) => [k, aud ? toWire(aud) : null]));
  }
  if (Object.keys(locks).length) body.locks = locks;
  if (creationSize(state.draft.creation)) {
    body.creation = Object.fromEntries(Object.entries(state.draft.creation).filter(([, part]) => Object.keys(part ?? {}).length));
  }
  return body;
}

/** `sent` is what a save carried; what it carried and has not been typed over since is done. */
function without(draft, sent) {
  const keep = (now, was) =>
    Object.fromEntries(Object.entries(now).filter(([k, v]) => !(k in was) || !same(v, was[k])));
  return {
    data: keep(draft.data, sent.data),
    visibility: keep(draft.visibility, sent.visibility),
    locks: keep(draft.locks, sent.locks),
    entries: keep(draft.entries ?? {}, sent.entries ?? {}),
    creation: Object.fromEntries(
      Object.entries(draft.creation ?? {}).map(([part, now]) => [part, keep(now ?? {}, sent.creation?.[part] ?? {})]),
    ),
  };
}

/** The server's sheet with a hot answer laid over it (routes #7, #8, #14). */
export function withHot(sheet, hot) {
  if (!sheet || !hot) return sheet;
  let entries = sheet.entries ?? [];
  let data = sheet.data ?? {};
  for (const [field, rows] of Object.entries(hot.rows ?? {})) {
    entries = entries.map((e) => (e.field === field && rows[e.id] ? { ...e, fields: { ...(e.fields ?? {}), ...rows[e.id] } } : e));
    if (Array.isArray(data[field])) {
      data = { ...data, [field]: data[field].map((r, i) => (rows[String(i)] && r && typeof r === "object" ? { ...r, ...rows[String(i)] } : r)) };
    }
  }
  return {
    ...sheet,
    entries,
    data,
    resources: hot.resources ?? sheet.resources,
    resources_rev: hot.resources_rev ?? sheet.resources_rev,
    values: hot.values ?? sheet.values,
    derivations: hot.derivations ?? sheet.derivations,
    absent: hot.absent ?? sheet.absent,
  };
}

const rowName = (row) => String(row?.name || row?.label || "").trim().toLowerCase();

/**
 * For each row of *rows*, the index of the row of *old* it is, or null: the
 * server's own rule (`sheet_keep.match_rows`), because a list has no ids.
 */
function matchRows(rows, old, hot) {
  const cold = (row) =>
    row && typeof row === "object"
      ? Object.fromEntries(Object.entries(row).filter(([k, v]) => !hot.has(k) && v !== null && v !== undefined))
      : row;
  const found = rows.map(() => null);
  const free = new Set(old.keys());
  const claim = (i, j) => {
    found[i] = j;
    free.delete(j);
  };
  const take = (alike) => {
    rows.forEach((row, i) => {
      if (found[i] === null && free.has(i) && alike(row, old[i])) claim(i, i);
    });
    rows.forEach((row, i) => {
      if (found[i] !== null) return;
      const j = [...free].sort((a, b) => a - b).find((k) => alike(row, old[k]));
      if (j !== undefined) claim(i, j);
    });
  };
  take((a, b) => same(cold(a), cold(b)));
  take((a, b) => rowName(a) !== "" && rowName(a) === rowName(b));
  if (rows.length === old.length) {
    rows.forEach((_, i) => {
      if (found[i] === null && free.has(i)) claim(i, i);
    });
  }
  return found;
}

/**
 * The lists being typed in, with what was just spent at the table laid over
 * them. A use typed here and not saved yet stays as typed.
 */
function draftWithHot(data, sheet, hot) {
  let out = data;
  for (const [field, rows] of Object.entries(hot.rows ?? {})) {
    const list = data[field];
    const old = sheet.data?.[field];
    if (!Array.isArray(list) || !Array.isArray(old)) continue;
    const columns = new Set(Object.values(rows).flatMap((row) => Object.keys(row ?? {})));
    const at = matchRows(list, old, columns);
    const next = list.map((row, i) => {
      const now = at[i] === null ? null : rows[String(at[i])];
      if (!now || !row || typeof row !== "object") return row;
      const untouched = Object.entries(now).filter(([k]) => same(row[k], old[at[i]]?.[k]));
      return { ...row, ...Object.fromEntries(untouched) };
    });
    out = { ...out, [field]: next };
  }
  return out;
}

/** A path's own problems (`attributes[0].value` belongs to `attributes`). */
export const fieldOfPath = (path) => String(path).split(/[[.]/)[0];
export const problemsFor = (problems, path) =>
  problems.filter((p) => p.path === path || p.path.startsWith(`${path}[`) || p.path.startsWith(`${path}.`));

/**
 * A draft this device kept, less what *sheet* already holds.
 *
 * A save can land without this window ever hearing so: the page was left (or
 * closed, or reloaded) while it was on its way, and leaving sends whatever is
 * waiting. The server kept the words and moved the version on; the device kept
 * the draft, on the version before. Put back as it stood, that draft would be
 * sent again on the old version and refused as "someone else changed this
 * sheet" — by the person's own save (found by J7, #737).
 *
 * So what the sheet already says is not a draft any more: a value the same as
 * the server's, a lock already as asked, a row's field already so, a row
 * already gone, a step's choice already kept. An audience is left as it is
 * (the draft holds it in the picker's shape, the sheet in the wire's).
 */
export function unsavedOf(draft, sheet) {
  const data = Object.fromEntries(
    Object.entries(draft.data ?? {}).filter(([path, value]) => !same(value, sheet?.data?.[path])),
  );
  const locked = new Set(sheet?.locked_paths ?? []);
  const locks = Object.fromEntries(Object.entries(draft.locks ?? {}).filter(([key, on]) => locked.has(key) !== Boolean(on)));
  const rows = new Map((sheet?.entries ?? []).map((e) => [e.id, e]));
  const entries = {};
  for (const [id, fields] of Object.entries(draft.entries ?? {})) {
    const row = rows.get(id);
    if (fields === null) {
      if (row) entries[id] = null;
      continue;
    }
    const left = Object.fromEntries(Object.entries(fields ?? {}).filter(([key, value]) => !same(value, row?.fields?.[key])));
    if (Object.keys(left).length) entries[id] = left;
  }
  const creation = {};
  for (const [part, chosen] of Object.entries(draft.creation ?? {})) {
    const left = Object.fromEntries(
      Object.entries(chosen ?? {}).filter(([key, value]) => !same(value, sheet?.creation?.[part]?.[key])),
    );
    if (Object.keys(left).length) creation[part] = left;
  }
  return { data, visibility: draft.visibility ?? {}, locks, entries, creation };
}

export function editorReducer(state, action) {
  // An answer about a sheet this window no longer has open says nothing of the
  // one it does: laid over it, the next save would write to the wrong sheet.
  if (action.sheetId && action.sheetId !== state.server?.id) return state;
  switch (action.type) {
    case "reset": {
      // What this device kept, less any field locked since (as "adopt" does)
      // and less what the server already holds: a save that landed after the
      // page was left is not typed again, on a version it has moved past.
      const kept = action.restored?.draft
        ? unsavedOf(withoutLocked(action.restored.draft, action.sheet, action.definition), action.sheet)
        : EMPTY_DRAFT;
      const unsaved = draftSize(kept) > 0;
      return {
        ...initialEditor,
        server: action.sheet,
        from: action.sheet,
        base: (unsaved ? action.restored?.base : null) ?? action.sheet?.version ?? null,
        draft: unsaved ? kept : EMPTY_DRAFT,
        // Nothing is said as saved until something is saved in this sitting.
        savedAt: null,
      };
    }

    case "edit": {
      const { path, value } = action;
      const data = { ...state.draft.data };
      const was = state.server?.data?.[path];
      if (undoes(state) && same(value, was) && !(value === null && was !== undefined)) delete data[path];
      else data[path] = value;
      return {
        ...state,
        draft: { ...state.draft, data },
        // The first list typed in was read with the hot half on screen now.
        hotBase: hasList(state.draft.data) ? state.hotBase : (state.server?.resources_rev ?? null),
        problems: state.problems.filter((p) => fieldOfPath(p.path) !== fieldOfPath(path)),
        refusal: null,
        ...pastRefusal(state),
      };
    }

    // A content row's own field (a quantity, where it is, prepared), or the row gone.
    case "entry": {
      const entries = { ...(state.draft.entries ?? {}) };
      const was = (state.server?.entries ?? []).find((e) => e.id === action.id);
      if (action.remove) {
        entries[action.id] = null;
      } else {
        const now = { ...(entries[action.id] ?? {}), [action.key]: action.value };
        if (undoes(state) && same(action.value, was?.fields?.[action.key])) delete now[action.key];
        if (Object.keys(now).length) entries[action.id] = now;
        else delete entries[action.id];
      }
      return {
        ...state,
        draft: { ...state.draft, entries },
        problems: state.problems.filter((p) => !String(p.path).startsWith("entries.")),
        refusal: null,
        ...pastRefusal(state),
      };
    }

    // The hot half changed (here, or at the table): the server's answer, laid
    // over the sheet as it stands. An older answer than the one shown is dropped.
    case "hot": {
      const s = state.server;
      if (!s || (action.hot?.resources_rev ?? 0) < (s.resources_rev ?? 0)) return state;
      // A write of mine that landed is past any lock that refused the last one.
      const refusal = action.mine && state.save !== "failed" ? null : state.refusal;
      const next = { ...state, server: withHot(s, action.hot), refusal };
      // Lists already behind stay behind: the server settles those.
      if (!hasList(state.draft.data) || state.hotBase === null || state.hotBase !== s.resources_rev) return next;
      return {
        ...next,
        draft: { ...state.draft, data: draftWithHot(state.draft.data, s, action.hot) },
        hotBase: next.server.resources_rev,
      };
    }

    // A hot write the GM's lock refused: nothing changed on the server, and
    // the save line says so in the refused-save words (the page shows only
    // what the server answers, so there is nothing on screen to put back).
    case "hotRefused":
      return { ...state, refusal: action.message };

    // A step's own choice while a character is being started: a method, the boosts, content named.
    case "creation": {
      const part = { ...(state.draft.creation?.[action.part] ?? {}), [action.key]: action.value };
      return {
        ...state,
        draft: { ...state.draft, creation: { ...(state.draft.creation ?? {}), [action.part]: part } },
        problems: state.problems.filter((p) => !String(p.path).startsWith(`creation.${action.part}.${action.key}`)),
        refusal: null,
        ...pastRefusal(state),
      };
    }

    // A roll the server made and kept (route #23): not a version, so only the log moves.
    case "rolled": {
      const s = state.server;
      if (!s) return state;
      return { ...state, server: { ...s, rolls_log: [...(s.rolls_log ?? []), action.roll] } };
    }

    case "audience": {
      const visibility = { ...state.draft.visibility, [action.key]: action.audience };
      return {
        ...state,
        draft: { ...state.draft, visibility },
        problems: state.problems.filter((p) => p.path !== `visibility.${action.key}`),
        ...pastRefusal(state),
      };
    }

    case "lock": {
      const now = new Set(state.server?.locked_paths ?? []).has(action.key);
      const locks = { ...state.draft.locks };
      if (undoes(state) && now === action.on) delete locks[action.key];
      else locks[action.key] = action.on;
      return { ...state, draft: { ...state.draft, locks }, refusal: null, ...pastRefusal(state) };
    }

    case "saveStart":
      return { ...state, save: "saving", refusal: state.keepRefusal ? state.refusal : null };

    case "saveOk":
      return {
        ...state,
        server: action.sheet,
        base: action.sheet.version,
        draft: without(state.draft, action.sent),
        save: "saved",
        savedAt: new Date(),
        failures: 0,
        retryable: true,
        problems: [],
        refusal: state.keepRefusal ? state.refusal : null,
        keepRefusal: false,
        current: null,
      };

    case "saveFailed":
      return {
        ...state,
        save: "failed",
        failures: state.failures + 1,
        retryable: action.retryable,
        problems: action.problems ?? [],
        message: action.message ?? null,
      };

    case "refused":
      return { ...state, save: "failed", failures: state.failures + 1, retryable: false, refusal: action.message, message: action.message };

    case "conflict":
      return { ...state, save: "conflict", current: action.current, message: action.detail ?? null };

    // Keep what I typed, on top of what they saved.
    case "keepMine":
      return { ...state, server: state.current, base: state.current.version, hotBase: null, save: "saved", current: null, failures: 0 };

    // Take what they saved; what I typed goes.
    case "takeTheirs":
      return { ...state, server: state.current, base: state.current.version, draft: EMPTY_DRAFT, save: "saved", current: null, problems: [], failures: 0 };

    // The sheet as the server has it now (a version put back, a lock refused):
    // typing on a field that has since been locked cannot be kept.
    case "adopt": {
      const draft = action.keepDraft ? withoutLocked(state.draft, action.sheet, action.definition) : EMPTY_DRAFT;
      const left = draftSize(draft);
      // Which version wins is still being asked: the answer is about the newest
      // one, and it is still the person's to give.
      if (state.save === "conflict" && left > 0) {
        const newest = (action.sheet?.version ?? 0) >= (state.current?.version ?? 0) ? action.sheet : state.current;
        return { ...state, draft, current: newest };
      }
      // What was refused is gone and the rest is not: the rest saves by itself,
      // and the line still says what could not be kept.
      const restGoes = action.keepDraft && left > 0 && left < draftSize(state.draft) && state.save === "failed" && !state.retryable;
      return {
        ...state,
        server: action.sheet,
        base: action.sheet.version,
        draft,
        // What was typed came from another version's lists.
        hotBase: null,
        // A refusal that left nothing to save is not a failed save.
        save: left > 0 && !restGoes ? state.save : "saved",
        retryable: restGoes ? true : state.retryable,
        keepRefusal: restGoes,
        savedAt: action.keepDraft ? state.savedAt : new Date(),
        current: null,
        problems: action.keepDraft ? state.problems : [],
        failures: action.keepDraft ? state.failures : 0,
      };
    }

    default:
      return state;
  }
}

/* ── The draft on this device ─────────────────────────────────────────────── */

const KEY = (sheetId) => `qb:sheet-draft:${sheetId}`;

export function readDraft(sheetId) {
  try {
    const raw = window.localStorage.getItem(KEY(sheetId));
    if (!raw) return null;
    const found = JSON.parse(raw);
    if (!found || typeof found !== "object" || !found.draft) return null;
    const draft = {
      data: found.draft.data ?? {},
      visibility: found.draft.visibility ?? {},
      locks: found.draft.locks ?? {},
      entries: found.draft.entries ?? {},
      creation: found.draft.creation ?? {},
    };
    return draftSize(draft) ? { base: found.base ?? null, draft } : null;
  } catch {
    return null;
  }
}

export function writeDraft(sheetId, base, draft) {
  try {
    if (draftSize(draft)) window.localStorage.setItem(KEY(sheetId), JSON.stringify({ base, draft }));
    else window.localStorage.removeItem(KEY(sheetId));
  } catch {
    // A full or blocked store: the draft is still on screen.
  }
}
