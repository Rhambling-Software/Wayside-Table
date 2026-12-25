/**
 * The prep sheet's autosave, as a reducer (D40, PR-060 to PR-068).
 *
 * Pure, so the rules can be read and tested without a page: what is on
 * screen, what is not saved yet, and what happens when the server and this
 * window disagree.
 *
 * **Three fields are the GM's typing**: `want` ("What I want from this
 * session"), `beats` (the session's `beat_notes`, one beat a line) and `plan`
 * (an edit of the drafted plan). Only these move the sheet's `version`, so
 * only these can meet another window's save.
 *
 * - `server` is the sheet as last read or saved; everything the page draws
 *   that is not being typed comes from here (items, pins, the plan's state).
 * - `local` holds a field's value once the GM has typed in it, and keeps it
 *   after it is saved — so a beat just added, still empty, does not vanish
 *   when the save that did not include it comes back.
 * - `edits` and `saved` count, per field: a field is *dirty* while it has
 *   been edited more times than it has been saved. Counting rather than
 *   comparing values means an old sheet whose beat notes are not in this
 *   page's one-a-line shape is never "changed" merely by being read.
 * - `base` is what the edits sit on: the `version` (and the plan's
 *   `plan_drafted_at`) the next save names.
 */

export const FIELDS = ["want", "beats", "plan"];

/* ── Beats ─────────────────────────────────────────────────────────────── */

/* A list marker the old editor, or a GM, may have typed: "- ", "* ", "1. ".
   The sheet numbers the beats itself. */
const MARKER = /^\s*(?:[-*•]|\d+[.)])\s+/;

/** `beat_notes` as the sheet's numbered list: one beat a line, blanks dropped. */
export function parseBeats(text) {
  return String(text ?? "")
    .split("\n")
    .map((line) => line.replace(MARKER, "").trim())
    .filter(Boolean);
}

/** The list back to `beat_notes`. An empty beat is not a beat. */
export function serializeBeats(beats) {
  return (beats ?? [])
    .map((b) => String(b).replace(/\n/g, " ").trim())
    .filter(Boolean)
    .join("\n");
}

/* ── The plan, as the GM edits it ──────────────────────────────────────── */

const DASH = " — ";

/**
 * The plan as five plain texts, one part a line — what the edit form holds.
 * An NPC reads "Odile Marsh — the surveyor", the dash only when there is a
 * note.
 */
export function planToText(plan) {
  const p = plan ?? {};
  const lines = (xs) => (xs ?? []).join("\n");
  return {
    strong_start: p.strong_start ?? "",
    scenes: lines((p.scenes ?? []).map((s) => s.text)),
    secrets: lines((p.secrets ?? []).map((s) => s.text)),
    npcs: lines((p.npcs ?? []).map((n) => (n.note ? `${n.name}${DASH}${n.note}` : n.name))),
    loose_ends: lines(p.loose_ends),
  };
}

const nonBlank = (text) =>
  String(text ?? "")
    .split("\n")
    .map((l) => l.trim())
    .filter(Boolean);

/**
 * The server's part each edited line is, or null for a new one.
 *
 * First by its words, so taking a line out or moving one leaves every other
 * part itself. Then, when the list is as long as it was, a line that matched
 * nothing is the part that stood in its place, reworded. A longer or shorter
 * list can't say that: the line after a deleted one stands in its place too.
 */
function partsWere(keys, old, keyOf) {
  const list = old ?? [];
  const taken = new Set();
  const take = (i) => {
    taken.add(i);
    return list[i];
  };
  const were = keys.map((key) => {
    const i = list.findIndex((o, at) => !taken.has(at) && keyOf(o) === key);
    return i < 0 ? null : take(i);
  });
  if (keys.length !== list.length) return were;
  return were.map((o, i) => o ?? (taken.has(i) ? null : take(i)));
}

const partKey = (p) => String(p?.text ?? "").trim();
const npcKey = (n) => String(n?.name ?? "").trim().toLowerCase();

const linesWere = (parts, old) => partsWere(parts.map(partKey), old, partKey);
const npcsWere = (npcs, old) => partsWere(npcs.map(npcKey), old, npcKey);

/**
 * The edit form's texts back to the plan the server takes (`PrepPlanIn`).
 *
 * A part keeps the card it went to the shelf as (`partsWere`): rewording a
 * secret is still the same secret. An NPC keeps its wiki article
 * only while it keeps its name; renamed, it is somebody else.
 */
export function textToPlan(text, prev) {
  const was = prev ?? {};
  const parts = (lines, old) => {
    const now = nonBlank(lines).map((t) => ({ text: t }));
    const were = linesWere(now, old);
    return now.map((p, i) => ({ ...p, shelf_card_id: were[i]?.shelf_card_id ?? null }));
  };
  const npcs = nonBlank(text.npcs).map((line) => {
    const at = line.indexOf(DASH.trim());
    return {
      name: (at > 0 ? line.slice(0, at) : line).trim(),
      note: at > 0 ? line.slice(at + 1).trim() : "",
    };
  });
  const npcWas = npcsWere(npcs, was.npcs);
  return {
    strong_start: String(text.strong_start ?? "").trim(),
    scenes: parts(text.scenes, was.scenes),
    secrets: parts(text.secrets, was.secrets),
    npcs: npcs.map((n, i) => {
      const old = npcWas[i];
      return {
        ...n,
        lore_entry_id: old && npcKey(old) === npcKey(n) ? (old.lore_entry_id ?? null) : null,
        shelf_card_id: old?.shelf_card_id ?? null,
      };
    }),
    loose_ends: nonBlank(text.loose_ends),
  };
}

/**
 * The plan to draw: the server's, or — while the GM has edited it — the edit,
 * with each part's shelf state taken from the server's part that it is.
 */
export function shownPlan(localText, serverPlan) {
  if (!localText) return serverPlan ?? null;
  const plan = textToPlan(localText, serverPlan);
  const withShelf = (parts, were) => parts.map((p, i) => ({ ...p, on_shelf: Boolean(were[i]?.on_shelf) }));
  return {
    ...plan,
    scenes: withShelf(plan.scenes, linesWere(plan.scenes, serverPlan?.scenes)),
    secrets: withShelf(plan.secrets, linesWere(plan.secrets, serverPlan?.secrets)),
    npcs: withShelf(plan.npcs, npcsWere(plan.npcs, serverPlan?.npcs)),
  };
}

/* ── The state ─────────────────────────────────────────────────────────── */

const ZERO = { want: 0, beats: 0, plan: 0 };

export const initialSheet = {
  status: "loading", // loading | ready | error | blocked | missing
  error: null,
  server: null,
  base: null, // { version, plan_drafted_at }
  local: {},
  edits: ZERO,
  saved: ZERO,
  save: "idle", // idle | saving | failed | conflict
  failures: 0,
  retryable: true,
  failure: null, // the server's sentence, for a failure that is not the network
  conflict: null, // { current, detail }
  writes: 0, // saves started: a read begun before one is stale when it lands
};

const baseOf = (sheet) => ({ version: sheet.version, plan_drafted_at: sheet.plan_drafted_at ?? null });

/** The fields edited since they were last saved. */
export const dirtyFields = (state) => FIELDS.filter((f) => state.edits[f] > state.saved[f]);

/** What is on screen for the three typed fields. */
export function valuesOf(state) {
  const s = state.server;
  return {
    want: state.local.want ?? s?.want ?? "",
    beats: state.local.beats ?? parseBeats(s?.beat_notes),
    plan: shownPlan(state.local.plan, s?.plan),
  };
}

/** A field's local copy, kept only while it is dirty (for a reload from elsewhere). */
function keepDirty(state) {
  const dirty = new Set(dirtyFields(state));
  return Object.fromEntries(Object.entries(state.local).filter(([f]) => dirty.has(f)));
}

/** The request body for the fields that are dirty now, on `base`. */
export function saveBody(state) {
  const body = { expected_version: state.base.version };
  for (const f of dirtyFields(state)) {
    if (f === "want") body.want = state.local.want ?? "";
    if (f === "beats") body.beat_notes = serializeBeats(state.local.beats);
    if (f === "plan") {
      body.plan = textToPlan(state.local.plan, state.server?.plan);
      body.plan_drafted_at = state.base.plan_drafted_at;
    }
  }
  return body;
}

/** A background read, a poll, or what an action answered: newer than ours? */
function fresh(state, sheet) {
  const dirty = dirtyFields(state);
  if (sheet.version !== state.base.version) {
    // Another window (or GM) saved. A clean sheet just takes it (PR-068); a
    // sheet with typing not yet saved stops and asks, rather than overwrite
    // either side.
    if (!dirty.length) {
      return { ...state, server: sheet, base: baseOf(sheet), local: {}, conflict: null };
    }
    return {
      ...state,
      server: sheet,
      local: keepDirty(state),
      save: "conflict",
      conflict: {
        current: sheet,
        detail: "This sheet changed in another window since you opened it. Wayside Table didn't save over it.",
      },
    };
  }
  const drafted = sheet.plan_drafted_at ?? null;
  if (drafted !== state.base.plan_drafted_at) {
    // A draft landed. It is not anybody's typing, so the version did not
    // move; but an edit of the plan made on the old draft must not quietly
    // replace the new one.
    if (dirty.includes("plan")) {
      return {
        ...state,
        server: sheet,
        save: "conflict",
        conflict: {
          current: sheet,
          detail: "A new draft of the plan arrived while you were editing it. Wayside Table didn't save over it.",
        },
      };
    }
    const local = { ...state.local };
    delete local.plan;
    return { ...state, server: sheet, local, base: { ...state.base, plan_drafted_at: drafted } };
  }
  return { ...state, server: sheet };
}

export function sheetReducer(state, action) {
  switch (action.type) {
    case "loading":
      return { ...initialSheet };
    case "loaded":
      return { ...initialSheet, status: "ready", server: action.sheet, base: baseOf(action.sheet) };
    case "loadFailed":
      return {
        ...initialSheet,
        status: action.status === 403 ? "blocked" : action.status === 404 ? "missing" : "error",
        error: action.error ?? null,
      };
    case "fresh":
      if (state.status !== "ready") return state;
      // A read that began before a save started (or while one was on the
      // wire) may be from either side of it: never let it decide anything.
      if (state.save === "saving" || action.writes !== state.writes) return state;
      if (state.save === "conflict") return { ...state, server: action.sheet };
      return fresh(state, action.sheet);
    case "edit":
      return {
        ...state,
        local: { ...state.local, [action.field]: action.value },
        edits: { ...state.edits, [action.field]: state.edits[action.field] + 1 },
        // Past a refusal, it saves by itself again: only the same words would
        // be refused again, and these are others (#1748).
        ...(state.save === "failed" && !state.retryable ? { save: "idle", retryable: true, failure: null } : {}),
      };
    case "saveStart":
      return { ...state, save: "saving", writes: state.writes + 1 };
    case "saveOk": {
      const saved = { ...state.saved };
      for (const [f, n] of Object.entries(action.counts)) saved[f] = Math.max(saved[f], n);
      return {
        ...state,
        server: action.sheet,
        base: baseOf(action.sheet),
        saved,
        save: "idle",
        failures: 0,
        failure: null,
        retryable: true,
      };
    }
    case "saveFailed":
      return {
        ...state,
        save: "failed",
        failures: state.failures + 1,
        retryable: action.retryable,
        failure: action.message ?? null,
      };
    case "saveConflict": {
      // The other window's words for everything this one has not changed.
      const next = { ...state, server: action.current, local: keepDirty(state) };
      return { ...next, save: "conflict", conflict: { current: action.current, detail: action.detail } };
    }
    case "retry":
      return state.save === "failed" ? { ...state, save: "idle" } : state;
    case "keepMine": {
      // Save again on the version the other window left: this window's
      // typing wins, and only the fields it typed are sent.
      const current = state.conflict?.current ?? state.server;
      return {
        ...state,
        server: current,
        base: baseOf(current),
        local: keepDirty(state),
        conflict: null,
        save: "idle",
      };
    }
    case "useTheirs": {
      const current = state.conflict?.current ?? state.server;
      return {
        ...state,
        server: current,
        base: baseOf(current),
        local: {},
        saved: { ...state.edits },
        conflict: null,
        save: "idle",
        failures: 0,
        failure: null,
      };
    }
    default:
      return state;
  }
}
