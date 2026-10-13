/**
 * Start a character, as rules (lane 11 PR 15, #737; contract §3.8 routes
 * #22–25, the definition's `steps` and `generators`).
 *
 * Pure, so each step's arithmetic can be read and tested without a page. The
 * server is the judge — route #24 refuses a step that is not done, and its
 * `creation.steps` come back with every save — but a step's own controls say
 * what is still wanted as it is chosen, not 800 ms later, so the few rules a
 * step checks are written here too, in the server's words
 * (`app/services/sheet_creation.py`).
 */

export const ABILITY_WORDS = {
  str: "Strength",
  dex: "Dexterity",
  con: "Constitution",
  int: "Intelligence",
  wis: "Wisdom",
  cha: "Charisma",
};

export const generatorsOf = (definition) => definition?.generators ?? {};

export const methodsOf = (definition, generator) => generatorsOf(definition)[generator]?.methods ?? [];

export const methodId = (m) => String(m?.id ?? m?.kind);

/** A generator's method by id, else by kind when only one is of that kind; with no id, the only one. */
export function methodOf(definition, generator, id) {
  const methods = methodsOf(definition, generator);
  if (id == null) return methods.length === 1 ? methods[0] : null;
  const byId = methods.find((m) => m.id === id);
  if (byId) return byId;
  const same = methods.filter((m) => m.kind === id);
  return same.length === 1 ? same[0] : null;
}

/** The definition's steps; the generic sheet, which has none, asks only for a name. */
export function stepsOf(definition) {
  const steps = definition?.steps ?? [];
  if (steps.length) return steps;
  return definition?.fields?.name ? [{ id: "name", label: "Name", fields: ["name"] }] : [];
}

/** The part of *path* the `*` of *pattern* stands for (`abilities.*.score`, `abilities.dex.score` → `dex`). */
export function keyOf(pattern, path) {
  const a = pattern.split(".");
  const b = path.split(".");
  const at = a.indexOf("*");
  return at >= 0 ? b[at] : path;
}

/** The generator a step fills, and the paths it fills: `{generator, paths}` or null. */
export function generatorOfStep(step, definition, model) {
  const gens = generatorsOf(definition);
  for (const pattern of step?.fields ?? []) {
    const paths = model.expand(pattern);
    if (gens[pattern]) return { generator: pattern, paths };
    const named = paths.map((p) => model.spec(p)?.generator).find((g) => g && gens[g]);
    if (named) return { generator: named, paths };
  }
  return null;
}

/** What the steps chose, as saved with the edits on this screen laid over it. */
export function creationOf(sheet, draftCreation = {}) {
  const saved = sheet?.creation ?? {};
  const out = {};
  for (const part of ["methods", "boosts", "picked"]) out[part] = { ...(saved[part] ?? {}), ...(draftCreation?.[part] ?? {}) };
  return out;
}

/* ── Pathfinder 2e: boosts by source ──────────────────────────────────────── */

/**
 * Each attribute as a modifier: +0, a flaw −1, a boost +1 — above
 * `partial_above` a boost is partial and two partials make one (the server's
 * `boost_counts`).
 */
export function boostCounts(method, grid, keys) {
  const above = method?.partial_above ?? null;
  const out = {};
  for (const k of keys) {
    let mod = -(grid?.flaws ?? []).filter((f) => f === k).length;
    let partial = false;
    for (const source of method?.steps ?? []) {
      for (const b of grid?.[source] ?? []) {
        if (b !== k) continue;
        if (above === null || mod < above) mod += 1;
        else if (partial) {
          mod += 1;
          partial = false;
        } else partial = true;
      }
    }
    out[k] = mod;
  }
  return out;
}

const SOURCE_WORDS = { ancestry: "Ancestry", background: "Background", class: "Class", free: "Free" };

/**
 * What each source gives, from the content the step named (`picked`): how
 * many boosts, to which attributes, and an ancestry's flaws. Typed by hand
 * (owner answer Q8), a source gives what most do: two, or one for a class.
 */
export function boostSources(method, picked, keys) {
  return (method?.steps ?? []).map((source) => {
    if (source === "free") {
      const n = Number(method.free ?? 0);
      return { id: "free", label: n === 1 ? "One free" : `${numberWord(n)} free`, count: n, options: keys, flaws: [], name: null };
    }
    const entry = picked?.[source] ?? null;
    const fields = entry?.fields ?? {};
    let count = source === "class" ? 1 : 2;
    let options = keys;
    let boosts = null;
    if (source === "class" && Array.isArray(fields.key_attribute) && fields.key_attribute.length) {
      options = fields.key_attribute.filter((k) => keys.includes(k));
    } else if (Array.isArray(fields.boosts) && fields.boosts.length) {
      boosts = fields.boosts;
      count = boosts.length;
      const free = boosts.some((b) => b === "free");
      if (!free) options = [...new Set(boosts.flat())].filter((k) => keys.includes(k));
    }
    const flaws = Array.isArray(fields.flaws) ? fields.flaws.filter((k) => keys.includes(k)) : [];
    const name = entry?.name ?? null;
    return { id: source, label: name ? `${SOURCE_WORDS[source] ?? source}: ${name}` : (SOURCE_WORDS[source] ?? source), count, options, flaws, boosts, name };
  });
}

const NUMBERS = ["No", "One", "Two", "Three", "Four", "Five", "Six"];
export const numberWord = (n) => NUMBERS[n] ?? String(n);

const listOr = (words) => (words.length <= 1 ? words.join("") : `${words.slice(0, -1).join(", ")} or ${words[words.length - 1]}`);

/** "Sailor gives Strength or Dexterity, then a free boost." — a source's own rule, in words. */
export function sourceSentence(source) {
  if (!source.name) return null;
  if (source.id === "class") {
    if (source.options.length === 1) return `The ${source.name}’s key attribute is ${ABILITY_WORDS[source.options[0]] ?? source.options[0]}.`;
    if (source.options.length > 1) return `The ${source.name}’s key attribute is ${listOr(source.options.map((k) => ABILITY_WORDS[k] ?? k))}.`;
    return null;
  }
  if (!source.boosts) return null;
  const parts = source.boosts.map((b) => {
    if (b === "free") return "a free boost";
    if (Array.isArray(b)) return listOr(b.map((k) => ABILITY_WORDS[k] ?? k));
    return ABILITY_WORDS[b] ?? b;
  });
  const flaw = source.flaws.length ? `, and a flaw in ${listOr(source.flaws.map((k) => ABILITY_WORDS[k] ?? k))}` : "";
  return `${source.name} gives ${parts.join(", then ")}${flaw}.`;
}

/** Why an attribute can't take a boost from this source now, or null if it can (a disabled control says why). */
export function boostWhy(source, grid, key, counts, cap) {
  const mine = grid?.[source.id] ?? [];
  if (mine.includes(key)) return null;
  if (!source.options.includes(key)) return `${source.label} doesn’t boost ${ABILITY_WORDS[key] ?? key}`;
  if (mine.length >= source.count) return `${source.label} gives ${source.count === 1 ? "one boost" : `${source.count} boosts`}`;
  if (cap != null && (counts[key] ?? 0) >= cap) return `${ABILITY_WORDS[key] ?? key} is at +${cap}`;
  return null;
}

/* ── Why a step is not done (the server's `_generator_why`, `_field_why`) ── */

const count = (n, one, many) => (n === 1 ? one : many.replace("{n}", String(n)));
const sorted = (xs) => [...xs].sort((a, b) => a - b);
const sameList = (a, b) => a.length === b.length && sorted(a).every((v, i) => v === sorted(b)[i]);

/** What a generator still wants, or null when its method is satisfied. */
export function generatorWhy({ definition, model, creation, generator, paths }) {
  const methods = methodsOf(definition, generator);
  const method = methodOf(definition, generator, creation?.methods?.[generator] ?? null);
  if (!method) return methods.length ? "Choose how to set them first." : null;
  if (method.kind === "boosts") {
    const grid = creation?.boosts?.[generator] ?? {};
    const keys = paths.map((p) => keyOf(generator, p));
    for (const source of method.steps ?? []) {
      const placed = (grid[source] ?? []).length;
      if (source === "free") {
        const left = Number(method.free ?? 0) - placed;
        if (left > 0) return count(left, "Place the last free boost first.", "Place the last {n} free boosts first.");
      } else if (source === "class" && placed < 1) return "Choose the class's boost first.";
      else if (placed < 1) return `Place the ${source}'s boosts first.`;
    }
    const counts = boostCounts(method, grid, keys);
    if (method.cap != null && Object.values(counts).some((v) => v > method.cap)) return `No attribute may pass +${method.cap}.`;
    return null;
  }
  const current = paths.map((p) => model.sheet?.data?.[p] ?? null);
  const unset = current.filter((v) => v === null || v === undefined).length;
  if (method.kind === "array") {
    if (unset) return count(unset, "Place the last number first.", "{n} numbers left to place.");
    return sameList(current, method.values ?? []) ? null : "Use each number of the array once.";
  }
  if (method.kind === "point_buy") {
    if (unset) return "Set every score first.";
    if (current.some((v) => !Number.isInteger(v) || v < method.floor || v > method.ceil)) return `Keep each score from ${method.floor} to ${method.ceil}.`;
    const spent = pointsSpent(method, current);
    return spent > method.budget ? `That spends ${spent} of ${method.budget} points.` : null;
  }
  if (method.kind === "roll" || method.kind === "fixed") {
    const rolls = rollsFor(model.sheet, generator, methodId(method));
    if (!rolls.length) return method.kind === "roll" ? "Roll first." : "Take the value first.";
    const totals = (rolls[rolls.length - 1].results ?? []).map((r) => r.total);
    const scalar = paths.every((p) => ["int", "number", "modifier"].includes(model.spec(p)?.type));
    if (!scalar || totals.length !== paths.length) return null;
    if (unset) return count(unset, "Assign the last roll first.", "Assign the last {n} rolls first.");
    return sameList(current, totals) ? null : "Use each roll once.";
  }
  return null;
}

export const pointsSpent = (method, scores) =>
  scores.reduce((n, v) => n + (Number.isInteger(v) ? Number(method.cost?.[String(v)] ?? 0) : 0), 0);

export const rollsFor = (sheet, generator, method) =>
  (sheet?.rolls_log ?? []).filter((r) => r?.generator === generator && r?.method === method);

const blank = (v) => v === null || v === undefined || v === "" || (Array.isArray(v) && v.length === 0);

/** A required field still empty: "Name is still empty." */
export function fieldWhy(model, path) {
  const spec = model.spec(path);
  if (!spec?.required) return null;
  const v = spec.type === "entries" ? model.entriesOf(path) : model.value(path);
  return blank(v) ? `${spec.label ?? path} is still empty.` : null;
}

/** Why *step* is not done, or null: its generator first, then its required fields. */
export function stepWhy(step, { definition, model, creation }) {
  const gen = generatorOfStep(step, definition, model);
  let why = null;
  for (const pattern of step.fields ?? []) {
    const paths = model.expand(pattern);
    if (gen && (pattern === gen.generator || paths.some((p) => model.spec(p)?.generator === gen.generator))) {
      why = why ?? generatorWhy({ definition, model, creation, generator: gen.generator, paths: gen.paths });
      continue;
    }
    for (const p of paths) why = why ?? fieldWhy(model, p);
  }
  return why;
}

/**
 * StepStrip's steps: the one on screen, the ones done, the rest to do. A step
 * with nothing required is "done" from the start, so only the steps up to the
 * furthest one reached can read as done: the strip never lets anyone skip ahead.
 */
export function stripSteps(steps, current, doneOf, reached = -1) {
  return steps.map((s, i) => ({
    id: s.id,
    label: s.label,
    state: s.id === current ? "on" : i <= reached && doneOf(s) ? "done" : "todo",
  }));
}

/* The furthest step reached is kept on this device (the server keeps no such thing), so a character carried on opens where it was left. */
const reachedKey = (sheetId) => `qb.start.reached.${sheetId}`;
export function readReached(sheetId) {
  try {
    const n = Number(window.localStorage.getItem(reachedKey(sheetId)));
    return Number.isInteger(n) && n > 0 ? n : 0;
  } catch {
    return 0;
  }
}
export function writeReached(sheetId, n) {
  try {
    window.localStorage.setItem(reachedKey(sheetId), String(n));
  } catch {
    // Not kept: it opens at the first step next time.
  }
}
export function forgetReached(sheetId) {
  try {
    window.localStorage.removeItem(reachedKey(sheetId));
  } catch {
    // Nothing to forget.
  }
}

/** "4d6kh3" in the drawing's words: "each four d6 keeping the best three"; any other expression as it is. */
export function describeDice(expr) {
  const m = /^(\d+)d(\d+)kh(\d+)$/.exec(String(expr ?? ""));
  if (!m) return String(expr ?? "");
  return `each ${numberWord(Number(m[1])).toLowerCase()} d${m[2]} keeping the best ${numberWord(Number(m[3])).toLowerCase()}`;
}

/** Where to carry on: the first step not done (the last when all are). */
export function firstOpen(steps, doneOf) {
  return (steps.find((s) => !doneOf(s)) ?? steps[steps.length - 1])?.id ?? null;
}

/* ── The standard array, tapped or dragged ────────────────────────────────── */

/** The numbers not placed yet: the array less what the slots hold (each value once per use). */
export function poolOf(values, placed) {
  const left = [...values];
  for (const v of placed) {
    const at = left.indexOf(v);
    if (at >= 0) left.splice(at, 1);
  }
  return left;
}

/**
 * The array's taps: a number then an ability, or an ability then a number,
 * places it; an ability then another swaps them; an ability tapped twice
 * gives its number back. `picked` is `{chip: index}` or `{slot: key}` or
 * null. → `{picked, set: {key: value|null}}` (what to change).
 */
export function arrayTap(picked, target, { pool, scores }) {
  if (target.chip !== undefined) {
    if (picked?.slot !== undefined) return { picked: null, set: { [picked.slot]: pool[target.chip] } };
    return { picked: picked?.chip === target.chip ? null : { chip: target.chip }, set: {} };
  }
  const key = target.slot;
  if (picked?.chip !== undefined) return { picked: null, set: { [key]: pool[picked.chip] } };
  if (picked?.slot !== undefined) {
    if (picked.slot === key) return { picked: null, set: { [key]: null } };
    return { picked: null, set: { [key]: scores[picked.slot] ?? null, [picked.slot]: scores[key] ?? null } };
  }
  return { picked: { slot: key }, set: {} };
}

/* ── A roll's results, assigned ──────────────────────────────────────────── */

/**
 * Which ability each result is assigned to, read back from the scores: each
 * ability's score takes the first result of that total not already taken.
 * → `[key | null]`, one per result.
 */
export function assignmentOf(results, keys, scores) {
  const out = results.map(() => null);
  for (const k of keys) {
    const v = scores[k];
    if (v === null || v === undefined) continue;
    const at = results.findIndex((r, i) => out[i] === null && r.total === v);
    if (at >= 0) out[at] = k;
  }
  return out;
}

/* ── Finished ─────────────────────────────────────────────────────────────── */

/** The prose sections the page was made with (the definition's `richtext` `wiki_section`s). */
export function pageSections(definition) {
  const out = [];
  for (const spec of Object.values(definition?.fields ?? {})) {
    if (spec?.type === "richtext" && spec.wiki_section && !out.includes(spec.wiki_section)) out.push(spec.wiki_section);
  }
  return out;
}

const and = (words) => (words.length <= 1 ? words.join("") : `${words.slice(0, -1).join(", ")} and ${words[words.length - 1]}`);

/** "The page is made too, with Appearance and Backstory waiting to be written. Level 1, with 15 gp." */
export function finishedLines({ name, sections, level, gold, madePage }) {
  const page = madePage
    ? sections.length
      ? `The page is made too, with ${and(sections)} waiting to be written.`
      : "The page is made too."
    : null;
  const lvl = typeof level === "number" ? (typeof gold === "number" && gold > 0 ? `Level ${level}, with ${gold} gp to spend.` : `Level ${level}.`) : null;
  return { title: `${name} is on the sheet`, lines: [page, lvl].filter(Boolean) };
}

/* ── Content a step names ─────────────────────────────────────────────────── */

/**
 * What choosing an ancestry, a class or a background from the loaded content
 * fills in beside it (PF2e: its hit points, size, speed, languages; the
 * class's key attribute; the background's trained skills and lore). Only
 * fields the sheet has; a skill already trained is left as it is.
 */
export function valuesFromContent(field, result, model) {
  const f = result?.fields ?? {};
  const out = {};
  const put = (path, v) => {
    if (v === undefined || v === null || (Array.isArray(v) && !v.length)) return;
    if (model.spec(path)) out[path] = v;
  };
  if (field === "ancestry") {
    put("ancestry.hp", f.hp);
    put("size", f.size);
    put("speed.base", f.speed);
    put("languages", Array.isArray(f.languages) ? f.languages : f.languages?.given);
    put("senses", f.vision ? [f.vision] : undefined);
    put("traits", Array.isArray(f.traits) ? f.traits : result?.traits);
  } else if (field === "class") {
    put("class.hp", f.hp);
    if (Array.isArray(f.key_attribute) && f.key_attribute.length === 1) put("class.key_attribute", f.key_attribute[0]);
  } else if (field === "background") {
    for (const s of f.skills ?? []) {
      const p = `skills.${s}.rank`;
      const now = model.value(p);
      if (model.spec(p) && !(typeof now === "number" && now > 0)) out[p] = 1;
    }
    if (Array.isArray(f.lore) && f.lore.length && model.spec("lores")) {
      const had = Array.isArray(model.value("lores")) ? model.value("lores") : [];
      // A Lore is stored by its subject ("Sailing"): the sheet adds the word.
      const subject = (n) => String(n ?? "").replace(/\s+lore$/i, "");
      const names = new Set(had.map((r) => subject(r?.name).toLowerCase()));
      const add = f.lore
        .map(subject)
        .filter((n) => !names.has(n.toLowerCase()))
        .map((name) => ({ name, rank: 1 }));
      if (add.length) out.lores = [...had, ...add];
    }
  }
  return out;
}

/** The entries field a step's `choose` from a kind goes into (an ancestry feat → the feats). */
export function fieldForKind(model, kind) {
  for (const [path, spec] of model.specs) if (spec?.type === "entries" && (spec.kinds ?? []).includes(kind)) return path;
  return null;
}

/** "Choose 1 ancestry feat" (and how many are on the sheet); a list path's choice names its options. */
export function chooseText(choose, model) {
  const n = choose.choose ?? 1;
  const from = choose.from;
  if (from && typeof from === "object") {
    const what = [from.category, from.kind].filter(Boolean).join(" ");
    return `Choose ${n} ${what}${n === 1 ? "" : "s"}`;
  }
  const m = typeof from === "string" ? /^@entries\.(\w+)\[\*\]\.entry\.(\w+)$/.exec(from) : null;
  if (m) {
    const found = model.entriesOf(m[1])[0]?.entry?.fields?.[m[2]];
    const options = Array.isArray(found?.from) ? found.from : Array.isArray(found) ? found : [];
    if (options.length) return `Choose ${found?.choose ?? n}: ${options.map((o) => String(o).replace(/_/g, " ")).join(", ")}`;
  }
  return null;
}
