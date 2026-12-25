// The sheet evaluator in the browser (lane 11, #737; contract §3.4
// "Evaluation order"). The same algorithm as the server's
// `app/sheets/evaluator.py`; the conformance fixtures under
// `webapp/backend/app/sheets/conformance/sheet/` pin the two together.
//
// It recomputes live while someone edits a sheet, so a definition is
// compiled once (`compileDefinition`, cached by digest when the caller has
// one, else by the definition object) and each evaluation is one pass over
// the fields in topological order. The server stays authoritative: every save
// response's `values` replace the ones computed here.
//
// Per field, in this order: `when` (false -> the field is absent, null to its
// dependents), the base value (the expression, the source value or its
// default, the hot resource), modifiers (`add` stacked, then `multiply`,
// `upgrade`, `downgrade`, `cap`, `override`), a manual override if the field
// is `overridable`, and `round` last.
//
// What the browser does not do: the validator's work (unknown paths,
// did-you-mean, unused modifiers, derivation lengths) stays on the server.
// `compileDefinition(...).issues` lists only what changes evaluation — an
// expression that does not compile (its field evaluates to null with a
// runtime error), a duplicate field, a cycle.

import {
  ALL_LOCALS,
  ExprError,
  MAX_WORK,
  RepeatBinding,
  bindElement,
  compareCodePoints,
  compileExpr,
  ev,
  finite,
  formatNumber,
  isNumber,
  isObject,
  normalise,
  own,
  ownHas,
  roundHalfAway,
  substituteText,
  toNumber,
  toText,
  truthy,
} from "./expr.js";

const HOT_TYPES = new Set(["resource", "track"]);
const LIST_TYPES = new Set(["rows", "entries", "derived_rows"]);
// Types whose value is never modified: prose, lists, the hot half.
const UNMODIFIED_TYPES = new Set(["richtext", "rows", "entries", "derived_rows", "resource", "track"]);
const RESOURCE_SUBPATHS = ["current", "max", "temp"];
const MODES = new Set(["add", "multiply", "override", "upgrade", "downgrade", "cap"]);
const NUMERIC_MODES = new Set(["add", "multiply", "upgrade", "downgrade", "cap"]);
const NO_LOCALS = new Set();

const CACHE_SIZE = 64;
const DYNAMIC_SIZE = 4096;
const byDigest = new Map(); // digest -> CompiledDefinition (LRU)
const byObject = new WeakMap(); // definition object -> CompiledDefinition
const dynamic = new Map(); // "bound|src" -> Expr | ExprError

// ── Python-compatible little helpers ────────────────────────────────────────

/** Python truthiness (`x or y` in the evaluator's own code, not the
 * expression language's): None, False, 0, "", [] and {} are false. */
function py(value) {
  if (value === null || value === undefined || value === false) return false;
  if (typeof value === "number") return value !== 0;
  if (typeof value === "string") return value !== "";
  if (Array.isArray(value)) return value.length > 0;
  if (typeof value === "object") return Object.keys(value).length > 0;
  return true;
}

const pyOr = (...values) => {
  for (const v of values) if (py(v)) return v;
  const last = values[values.length - 1];
  return last === undefined ? null : last;
};

/** Python's `str()` for the values a definition or sheet can hold in a label
 * position. Integral floats cannot be told from ints once parsed as JSON. */
function pyStr(value) {
  if (value === null || value === undefined) return "None";
  if (value === true) return "True";
  if (value === false) return "False";
  if (typeof value === "string") return value;
  return String(value);
}

const asArray = (value) => (Array.isArray(value) ? value : []);
const asObject = (value) => (isObject(value) ? value : {});

/** `*` matches exactly one dotted segment; other segments literally. */
// Paths split once: modifiers are matched against every field on every
// evaluation, and a sheet is re-evaluated on every keystroke.
const SEGS = new Map();
function segsOf(path) {
  let segs = SEGS.get(path);
  if (segs === undefined) {
    if (SEGS.size >= 20000) SEGS.clear();
    segs = path.split(".");
    SEGS.set(path, segs);
  }
  return segs;
}

export function globMatch(glob, path) {
  const segs = segsOf(path);
  if (segs.length !== glob.length) return false;
  for (let k = 0; k < segs.length; k += 1) {
    if (glob[k] !== "*" && glob[k] !== segs[k]) return false;
  }
  return true;
}

function roundAs(value, how) {
  if (how === null || how === undefined || !isNumber(value) || !Number.isFinite(value)) return value;
  if (how === "down") return Math.floor(value);
  if (how === "up") return Math.ceil(value);
  return roundHalfAway(value);
}

// ── Compile ─────────────────────────────────────────────────────────────────

function issueOf(code, message, where, extra = {}) {
  return { code, message, where, ...extra };
}

function substSpec(spec, binding) {
  if (!isObject(spec)) return spec;
  const out = { ...spec };
  for (const key of ["label", "hint", "group"]) {
    if (typeof out[key] === "string") out[key] = substituteText(out[key], binding);
  }
  if (Array.isArray(out.selectors)) {
    out.selectors = out.selectors.map((s) => (typeof s === "string" ? substituteText(s, binding) : s));
  }
  if (Array.isArray(out.derivation)) {
    out.derivation = out.derivation.map((item) => {
      if (typeof item === "string") return substituteText(item, binding);
      if (isObject(item) && typeof item.label === "string") {
        return { ...item, label: substituteText(item.label, binding) };
      }
      return item;
    });
  }
  return out;
}

function rowDefaults(row) {
  const out = {};
  if (!isObject(row)) return out;
  for (const [name, col] of Object.entries(row)) {
    if (isObject(col) && own(col, "default") !== null) out[name] = col.default;
  }
  return out;
}

function dynamicExpr(src, bound) {
  const key = `${bound.size ? "L" : "-"}|${typeof src}|${String(src)}`;
  let found = dynamic.get(key);
  if (found === undefined) {
    try {
      found = compileExpr(src, { bound });
    } catch (exc) {
      if (!(exc instanceof ExprError)) throw exc;
      found = exc;
    }
    if (dynamic.size >= DYNAMIC_SIZE) dynamic.clear();
    dynamic.set(key, found);
  }
  if (found instanceof ExprError) throw found;
  return found;
}

function compileMod(spec, where, { bound, repeat = null, isDynamic = false }) {
  const problems = [];
  if (!isObject(spec) || typeof spec.target !== "string" || !ownHas(spec, "value")) {
    return [null, [new ExprError("parse", "a modifier needs a target and a value", 0)]];
  }
  const mode = ownHas(spec, "mode") ? spec.mode : "add";
  if (!MODES.has(mode)) return [null, [new ExprError("parse", `unknown modifier mode '${mode}'`, 0)]];
  const m = {
    label: typeof spec.label === "string" ? spec.label : "",
    target: spec.target,
    glob: spec.target.split("."),
    mode,
    value: null,
    when: null,
    labelExpr: null,
    stack: typeof spec.stack === "string" ? spec.stack : "untyped",
    loc: null,
    where,
    broken: false,
  };
  for (const [key, prop] of [
    ["value", "value"],
    ["when", "when"],
    ["label_expr", "labelExpr"],
  ]) {
    const src = own(spec, key);
    if (src === null) continue;
    try {
      m[prop] = isDynamic ? dynamicExpr(src, bound) : compileExpr(src, { repeat, bound });
    } catch (exc) {
      if (!(exc instanceof ExprError)) throw exc;
      problems.push(exc);
      m.broken = true;
    }
  }
  if (m.value === null) m.broken = true;
  return [m, problems];
}

function modMatches(m, path, selectors) {
  if (globMatch(m.glob, path)) return true;
  return selectors.some((s) => globMatch(m.glob, s));
}

function compileField(cd, path, spec, where, binding) {
  const f = {
    path,
    type: own(spec, "type"),
    spec,
    where,
    when: null,
    expr: null,
    maxExpr: null,
    filter: null,
    over: null,
    whereExpr: null,
    columns: [],
    derivation: [],
    terms: [],
    selectors: asArray(spec.selectors).filter((s) => typeof s === "string"),
    rowDefaults: {},
    broken: false,
  };

  const cx = (src, key, bound = NO_LOCALS) => {
    try {
      return compileExpr(src, { repeat: binding, bound });
    } catch (exc) {
      if (!(exc instanceof ExprError)) throw exc;
      cd.addIssue(issueOf(exc.code, exc.message, `${where}.${key}`, { at: exc.at, fatal: true }));
      f.broken = true;
      return null;
    }
  };

  const derivation = (items, key, bound) => {
    const out = [];
    asArray(items).forEach((item, i) => {
      if (typeof item === "string") out.push([item, null, null]);
      else if (isObject(item)) {
        // `note` and `note_expr` are the same thing (an expression);
        // `note_expr` is the spelling that says so.
        const noteKey = own(item, "note_expr") !== null ? "note_expr" : "note";
        const note = own(item, noteKey);
        const labelExpr = own(item, "label_expr");
        out.push([
          pyStr(ownHas(item, "label") ? item.label : ""),
          note !== null ? cx(note, `${key}[${i}].${noteKey}`, bound) : null,
          labelExpr !== null ? cx(labelExpr, `${key}[${i}].label_expr`, bound) : null,
        ]);
      }
    });
    return out;
  };

  if (own(spec, "when") !== null) f.when = cx(spec.when, "when");
  const t = f.type;
  if (t === "computed") {
    f.expr = cx(own(spec, "expr"), "expr");
    f.derivation = derivation(spec.derivation, "derivation", NO_LOCALS);
  } else if (t === "resource") {
    if (own(spec, "max_expr") !== null) f.maxExpr = cx(spec.max_expr, "max_expr");
    f.derivation = derivation(spec.derivation, "derivation", NO_LOCALS);
  } else if (t === "entries") {
    if (own(spec, "filter") !== null) f.filter = cx(spec.filter, "filter", ALL_LOCALS);
    f.rowDefaults = rowDefaults(spec.row);
  } else if (t === "rows") {
    f.rowDefaults = rowDefaults(spec.row);
  } else if (t === "derived_rows") {
    f.over = cx(own(spec, "over"), "over");
    if (own(spec, "where") !== null) f.whereExpr = cx(spec.where, "where", ALL_LOCALS);
    for (const [name, col] of Object.entries(asObject(spec.columns))) {
      if (!isObject(col)) continue;
      const expr = cx(own(col, "expr"), `columns.${name}.expr`, ALL_LOCALS);
      f.columns.push({
        name,
        expr,
        derivation: derivation(col.derivation, `columns.${name}.derivation`, ALL_LOCALS),
        terms: expr !== null ? expr.terms() : [],
        selectors: asArray(col.selectors).filter((s) => typeof s === "string"),
        round: own(col, "round"),
        stack: pyOr(own(col, "stack"), "flat"),
      });
    }
  }
  if (f.expr !== null) f.terms = f.expr.terms();
  else if (f.maxExpr !== null) f.terms = f.maxExpr.terms();
  return f;
}

/** A compiled definition. Keep one per definition and hand it to
 * `evaluate` on every keystroke. */
export class CompiledDefinition {
  constructor(definition, digest = null) {
    this.definition = definition;
    this.digest = digest;
    this.tables = asObject(own(definition, "tables"));
    this.scales = asObject(own(definition, "scales"));
    this.fields = new Map(); // path -> compiled field, in declaration order
    this.modifiers = [];
    this.issues = [];
    this.kindRowDefaults = new Map();
    this.order = [];
    this.maxNodes = new Map(); // "hp.max" -> "hp"
    this.deps = new Map();
    this.cycles = [];
    this.seen = new Set();
  }

  addIssue(issue) {
    const k = JSON.stringify([issue.code, issue.where, issue.at ?? null, issue.message]);
    if (this.seen.has(k)) return;
    this.seen.add(k);
    this.issues.push(issue);
  }

  /** The dependency node a path reads statically (or null for tables, ext,
   * conditions, hot values and unknown paths). */
  resolve(node) {
    const segs = node.segs;
    const head = segs[0];
    if (head === "tables" || head === "ext" || head === "conditions") return null;
    if (node.star >= 0) {
      const prefix = node.key;
      const owner = head === "entries" ? prefix.slice("entries.".length) : prefix;
      const f = this.fields.get(owner);
      if (!f || !LIST_TYPES.has(f.type) || (head === "entries" && f.type !== "entries")) return null;
      return f.path;
    }
    const full = node.key;
    if (head === "entries") {
      const owner = full.slice("entries.".length);
      const f = this.fields.get(owner);
      return f && f.type === "entries" ? owner : null;
    }
    if (this.fields.has(full)) return full;
    const dot = full.lastIndexOf(".");
    const base = dot < 0 ? "" : full.slice(0, dot);
    const last = full.slice(dot + 1);
    const f = this.fields.get(base);
    if (f) {
      if (f.type === "resource" && RESOURCE_SUBPATHS.includes(last)) return last === "max" ? `${base}.max` : base;
      if (f.type === "percentile" && asArray(own(f.spec, "derive")).includes(last)) return base;
    }
    return null;
  }
}

function build(definition, digest) {
  const cd = new CompiledDefinition(definition, digest);

  // 1. Expand: repeat groups first (in document order), then fields.
  const raw = [];
  for (const [group, rg] of Object.entries(asObject(own(definition, "repeat")))) {
    if (!isObject(rg)) continue;
    const labels = asObject(pyOr(own(rg, "labels"), {}));
    const params = asObject(pyOr(own(rg, "params"), {}));
    for (const k of asArray(own(rg, "keys"))) {
      const key = pyStr(k);
      const binding = new RepeatBinding(key, own(labels, key), own(params, key));
      for (const [name, spec] of Object.entries(asObject(own(rg, "fields")))) {
        raw.push([`${group}.${key}.${name}`, substSpec(spec, binding), binding, `repeat["${group}"].fields["${name}"]`]);
      }
    }
  }
  for (const [path, spec] of Object.entries(asObject(own(definition, "fields")))) {
    raw.push([path, spec, null, `fields["${path}"]`]);
  }

  for (const [path, spec, binding, where] of raw) {
    if (!isObject(spec)) continue;
    if (cd.fields.has(path)) {
      cd.addIssue(issueOf("duplicate", `'${path}' is declared twice`, where, { path }));
      continue;
    }
    cd.fields.set(path, compileField(cd, path, spec, where, binding));
  }

  for (const [path, f] of cd.fields) {
    if (f.type !== "resource") continue;
    cd.maxNodes.set(`${path}.max`, path);
    for (const sub of RESOURCE_SUBPATHS) {
      const other = cd.fields.get(`${path}.${sub}`);
      if (other) {
        cd.addIssue(
          issueOf("duplicate", `'${path}.${sub}' is the resource's own value; it cannot also be a field`, other.where, {
            path: `${path}.${sub}`,
          }),
        );
      }
    }
  }

  for (const [kind, spec] of Object.entries(asObject(own(definition, "entries")))) {
    if (isObject(spec)) cd.kindRowDefaults.set(kind, rowDefaults(spec.row));
  }

  // 2. The definition's own modifiers.
  asArray(own(definition, "modifiers")).forEach((spec, i) => {
    const [m, problems] = compileMod(spec, `modifiers[${i}]`, { bound: NO_LOCALS });
    for (const exc of problems) {
      cd.addIssue(issueOf(exc.code, exc.message, `modifiers[${i}]`, { at: exc.at, fatal: true }));
    }
    if (m !== null) {
      if (!m.label) m.label = pyStr(pyOr(own(spec, "id"), m.target));
      cd.modifiers.push(m);
    }
  });

  // 3. The graph, its cycles, and a topological order.
  graph(cd);
  return cd;
}

function exprDeps(cd, compiled) {
  if (compiled === null) return [];
  const out = [];
  for (const node of compiled.paths()) {
    const dep = cd.resolve(node);
    if (dep !== null) out.push(dep);
  }
  return out;
}

function graph(cd) {
  const deps = new Map();
  for (const [path, f] of cd.fields) {
    let d = [];
    d = d.concat(exprDeps(cd, f.when), exprDeps(cd, f.expr), exprDeps(cd, f.filter));
    d = d.concat(exprDeps(cd, f.over), exprDeps(cd, f.whereExpr));
    for (const [, note, labelExpr] of f.derivation) d = d.concat(exprDeps(cd, note), exprDeps(cd, labelExpr));
    for (const c of f.columns) {
      d = d.concat(exprDeps(cd, c.expr));
      for (const [, note, labelExpr] of c.derivation) d = d.concat(exprDeps(cd, note), exprDeps(cd, labelExpr));
    }
    deps.set(path, d);
    if (f.type === "resource") deps.set(`${path}.max`, [path, ...exprDeps(cd, f.maxExpr)]);
  }
  // Modifier edges: a target depends on whatever its modifiers read.
  for (const m of cd.modifiers) {
    const mdeps = [...exprDeps(cd, m.value), ...exprDeps(cd, m.when), ...exprDeps(cd, m.labelExpr)];
    for (const [path, f] of cd.fields) {
      const targets = [];
      if (!UNMODIFIED_TYPES.has(f.type) && modMatches(m, path, f.selectors)) targets.push(path);
      if (f.type === "resource" && globMatch(m.glob, `${path}.max`)) targets.push(`${path}.max`);
      if (f.type === "derived_rows" && f.columns.some((c) => modMatches(m, `${path}.${c.name}`, c.selectors))) {
        targets.push(path);
      }
      for (const t of targets) deps.set(t, deps.get(t).concat(mdeps));
    }
  }
  cd.deps = deps;

  // Iterative DFS: post-order is a topological order (dependencies first).
  const color = new Map();
  const order = [];
  const seenCycles = new Set();
  for (const root of deps.keys()) {
    if (color.has(root)) continue;
    color.set(root, 1);
    const stack = [[root, 0]];
    const trail = [root];
    while (stack.length) {
      const top = stack[stack.length - 1];
      const [node] = top;
      const list = deps.get(node);
      let pushed = false;
      while (top[1] < list.length) {
        const dep = list[top[1]];
        top[1] += 1;
        if (!deps.has(dep)) continue;
        const state = color.get(dep);
        if (state === undefined) {
          color.set(dep, 1);
          stack.push([dep, 0]);
          trail.push(dep);
          pushed = true;
          break;
        }
        if (state === 1) {
          const cycle = [...trail.slice(trail.indexOf(dep)), dep];
          const sig = [...new Set(cycle)].sort().join("\u0000");
          if (!seenCycles.has(sig)) {
            seenCycles.add(sig);
            cd.cycles.push(cycle);
            const where = cd.fields.has(cycle[0]) ? cd.fields.get(cycle[0]).where : cycle[0];
            cd.addIssue(issueOf("cycle", `a cycle: ${cycle.join(" → ")}`, where, { path: cycle[0] }));
          }
        }
      }
      if (!pushed) {
        stack.pop();
        trail.pop();
        color.set(node, 2);
        order.push(node);
      }
    }
  }
  cd.order = order;
}

/** Compile (or fetch) a definition. Pass the server's `digest` when there is
 * one: definitions are then cached by digest (LRU, 64), so a refetched but
 * identical definition is not compiled again. Without one the cache is keyed
 * by the definition object itself — keep the same object between renders. */
export function compileDefinition(definition, { digest = null } = {}) {
  if (definition instanceof CompiledDefinition) return definition;
  if (typeof digest === "string" && digest) {
    const found = byDigest.get(digest);
    if (found) {
      byDigest.delete(digest);
      byDigest.set(digest, found);
      return found;
    }
    const cd = build(definition, digest);
    byDigest.set(digest, cd);
    if (byDigest.size > CACHE_SIZE) byDigest.delete(byDigest.keys().next().value);
    return cd;
  }
  if (definition !== null && typeof definition === "object") {
    const found = byObject.get(definition);
    if (found) return found;
    const cd = build(definition, null);
    byObject.set(definition, cd);
    return cd;
  }
  return build({}, null);
}

// ── Evaluate ────────────────────────────────────────────────────────────────

/** One evaluation. Implements the expression environment (`get`, `tables`,
 * `scales`, `ext`, `rankScale`, `has`). */
class Run {
  constructor(cd, sheet, reference, ext) {
    this.cd = cd;
    this.fields = cd.fields;
    this.tables = cd.tables;
    this.scales = cd.scales;
    this.ext = asObject(ext);
    this.workLeft = MAX_WORK;
    const s = asObject(sheet);
    this.data = asObject(s.data);
    this.resources = asObject(s.resources);
    this.overrides = asObject(s.overrides);
    this.reference = asObject(reference);
    this.memo = new Map();
    this.maxMemo = new Map();
    this.presence = new Map();
    this.visiting = new Set();
    this.absent = new Set();
    this.errors = [];
    this.errorPaths = new Set();
    this.derivations = {};
    this.modState = new Map();

    this.hasPairs = new Set();
    this.conditions = new Map();
    const conditionItems = [];
    const rawConditions = own(this.resources, "conditions");
    if (isObject(rawConditions)) {
      for (const slug of Object.keys(rawConditions).sort(compareCodePoints)) {
        let cond = rawConditions[slug];
        if (!isObject(cond)) cond = { value: cond === undefined ? null : cond };
        this.conditions.set(slug.split("-").join("_"), cond);
        this.hasPairs.add(pairKey("condition", slug));
        conditionItems.push([slug, cond]);
      }
    }

    this.rows = []; // [row object, owning field]
    for (const r of asArray(s.entries)) if (isObject(r)) this.addRow(r);

    this.mods = cd.modifiers.filter((m) => !m.broken);
    for (const m of cd.modifiers) if (m.broken) this.error(m.where);
    for (const [obj] of this.rows) {
      const entry = obj.entry;
      this.addDynamicMods(
        isObject(entry) ? own(entry, "modifiers") : null,
        `entries[${pyStr(obj.id)}]`,
        { it: obj, row: obj.fields, entry },
        pyStr(pyOr(obj.name, "")),
      );
    }
    for (const [slug, cond] of conditionItems) {
      const ref = isObject(own(cond, "ref")) ? cond.ref : {};
      let live = py(own(ref, "entry_id")) ? own(this.reference, pyStr(ref.entry_id)) : null;
      live = isObject(live) ? live : {};
      const fields = isObject(own(live, "fields")) ? live.fields : {};
      const name = pyOr(own(live, "name"), own(ref, "name"), slug);
      const value = own(cond, "value");
      const label = isNumber(value) ? `${pyStr(name)} ${formatNumber(value)}` : pyStr(name);
      this.addDynamicMods(own(fields, "modifiers"), `conditions.${slug}`, { it: cond, row: cond, entry: fields }, label);
    }
  }

  // rows and modifiers ------------------------------------------------------

  addRow(raw) {
    const ref = isObject(own(raw, "ref")) ? raw.ref : null;
    const entryId = py(ref) ? own(ref, "entry_id") : null;
    let live = entryId !== null ? own(this.reference, pyStr(entryId)) : null;
    live = isObject(live) ? live : null;
    const snapshot = isObject(own(raw, "snapshot")) ? raw.snapshot : {};
    const refObj = ref || {};
    let base;
    let kind;
    let name;
    let slug;
    if (live !== null) {
      base = own(live, "fields");
      kind = pyOr(own(raw, "kind"), own(live, "kind"));
      name = pyOr(own(raw, "name"), own(live, "name"));
      slug = pyOr(own(live, "slug"), own(refObj, "slug"));
    } else {
      base = own(snapshot, "fields");
      kind = pyOr(own(raw, "kind"), own(refObj, "kind"));
      name = pyOr(own(raw, "name"), own(refObj, "name"));
      slug = own(refObj, "slug");
    }
    const entry = isObject(base) ? { ...base } : {};
    if (isObject(own(raw, "overrides"))) Object.assign(entry, raw.overrides);
    const owner = own(raw, "field");
    const fields = { ...(typeof kind === "string" ? this.cd.kindRowDefaults.get(kind) || {} : {}) };
    const ownerField = typeof owner === "string" ? this.fields.get(owner) : undefined;
    if (ownerField) Object.assign(fields, ownerField.rowDefaults);
    if (isObject(own(raw, "fields"))) Object.assign(fields, raw.fields);
    const obj = { id: own(raw, "id"), kind, name, fields, entry };
    this.rows.push([obj, owner]);
    if (typeof kind === "string" && typeof slug === "string") this.hasPairs.add(pairKey(kind, slug));
  }

  addDynamicMods(specs, where, loc, label) {
    if (!Array.isArray(specs)) return;
    specs.forEach((spec, i) => {
      const [m, problems] = compileMod(spec, `${where}.modifiers[${i}]`, { bound: ALL_LOCALS, isDynamic: true });
      if (m === null || problems.length || m.broken) {
        this.error(`${where}.modifiers[${i}]`);
        return;
      }
      m.loc = loc;
      if (!m.label) m.label = label;
      this.mods.push(m);
    });
  }

  error(path) {
    if (this.errorPaths.has(path)) return;
    this.errorPaths.add(path);
    this.errors.push({ path, code: "runtime" });
  }

  // the expression environment ---------------------------------------------

  rankScale(path) {
    const f = this.fields.get(path);
    return f && f.type === "rank" ? own(f.spec, "scale") : null;
  }

  has(kind, slug) {
    return this.hasPairs.has(pairKey(kind, slug));
  }

  get(path) {
    if (this.fields.has(path)) return this.fieldValue(path);
    if (path.startsWith("entries.")) {
      const owner = this.fields.get(path.slice("entries.".length));
      if (owner && owner.type === "entries") return this.fieldValue(owner.path);
      return null;
    }
    if (path.startsWith("conditions.")) {
      const parts = path.split(".");
      if (parts.length === 3 && parts[2] === "value") {
        const cond = this.conditions.get(parts[1]);
        if (cond === undefined) return null;
        const value = own(cond, "value");
        return value === null ? true : value;
      }
      return null;
    }
    const dot = path.lastIndexOf(".");
    const base = dot < 0 ? "" : path.slice(0, dot);
    const last = path.slice(dot + 1);
    const f = this.fields.get(base);
    if (f) {
      if (f.type === "resource" && RESOURCE_SUBPATHS.includes(last)) {
        if (!this.present(base)) return null;
        if (last === "max") return this.resourceMax(base);
        if (last === "current") return this.fieldValue(base);
        const raw = own(this.resources, base);
        const temp = isObject(raw) ? own(raw, "temp") : null;
        return temp !== null ? temp : 0;
      }
      if (f.type === "percentile" && asArray(own(f.spec, "derive")).includes(last)) {
        const v = this.fieldValue(base);
        if (v === null || v === undefined) return null;
        return Math.floor(toNumber(v) / (last === "half" ? 2 : 5));
      }
    }
    return own(this.data, path);
  }

  // fields ------------------------------------------------------------------

  guarded(key, report, fn, fallback = null) {
    if (this.visiting.has(key)) {
      this.error(report);
      return fallback;
    }
    this.visiting.add(key);
    try {
      return fn();
    } catch {
      // evaluation is total; anything odd is null
      this.error(report);
      return fallback;
    } finally {
      this.visiting.delete(key);
    }
  }

  present(path) {
    if (this.presence.has(path)) return this.presence.get(path);
    const f = this.fields.get(path);
    let ok = true;
    if (f.when !== null) {
      ok = Boolean(this.guarded(`?${path}`, path, () => truthy(f.when.evaluate(this)), false));
    }
    this.presence.set(path, ok);
    if (!ok) this.absent.add(path);
    return ok;
  }

  fieldValue(path) {
    if (this.memo.has(path)) return this.memo.get(path);
    let value = this.guarded(path, path, () => this.compute(this.fields.get(path)));
    if (value === undefined) value = null;
    this.memo.set(path, value);
    return value;
  }

  compute(f) {
    if (f.broken) {
      this.error(f.path);
      return null;
    }
    if (!this.present(f.path)) return null;
    const t = f.type;
    if (t === "computed") return this.computed(f);
    if (t === "derived_rows") return this.derivedRows(f);
    if (t === "entries") return this.entries(f);
    if (t === "rows") {
      const rows = own(this.data, f.path);
      if (!Array.isArray(rows)) return [];
      return rows.map((r) => (isObject(r) ? { ...f.rowDefaults, ...r } : r === undefined ? null : r));
    }
    if (t === "richtext") return null;
    if (HOT_TYPES.has(t)) {
      let raw = own(this.resources, f.path);
      if (isObject(raw)) raw = ownHas(raw, "current") ? own(raw, "current") : own(raw, "value");
      if (raw === null) return t === "resource" ? this.resourceMax(f.path) : 0;
      return raw;
    }
    let base = own(this.data, f.path);
    if (base === null) base = own(f.spec, "default");
    const pairs = this.modsFor(f.path, f.selectors);
    if (!pairs.length) return base;
    const [value, listing] = this.apply(base, pairs, pyOr(own(f.spec, "stack"), "flat"));
    this.derivations[f.path] = { total: normalise(value), terms: [], modifiers: listing, override: null };
    return value;
  }

  terms(terms, derivation, loc) {
    const out = [];
    const n = Math.min(terms.length, derivation.length);
    for (let k = 0; k < n; k += 1) {
      const [sign, node] = terms[k];
      const [fixed, note, labelExpr] = derivation[k];
      const value = finite(sign * toNumber(ev(node, this, loc)));
      let label = fixed;
      if (labelExpr !== null) {
        const text = labelExpr.evaluate(this, loc);
        if (text !== null && text !== undefined) label = toText(text);
      }
      const term = { label, value: normalise(value) };
      if (note !== null) {
        const text = note.evaluate(this, loc);
        if (text !== null && text !== undefined) term.note = toText(text);
      }
      out.push(term);
    }
    return out;
  }

  computed(f) {
    const spec = f.spec;
    let value = f.expr.evaluate(this);
    const terms = f.derivation.length ? this.terms(f.terms, f.derivation, null) : [];
    const pairs = this.modsFor(f.path, f.selectors);
    let listing = [];
    if (pairs.length) [value, listing] = this.apply(value, pairs, pyOr(own(spec, "stack"), "flat"));
    let override = null;
    const manual = py(own(spec, "overridable")) ? own(this.overrides, f.path) : null;
    if (isObject(manual) && ownHas(manual, "value")) {
      const computedValue = roundAs(value, own(spec, "round"));
      const reason = own(manual, "reason");
      override = {
        value: normalise(manual.value),
        reason: typeof reason === "string" ? reason : "",
        computed: normalise(computedValue),
      };
      value = manual.value === undefined ? null : manual.value;
    }
    value = roundAs(value, own(spec, "round"));
    this.derivations[f.path] = { total: normalise(value), terms, modifiers: listing, override };
    return value;
  }

  resourceMax(path) {
    if (this.maxMemo.has(path)) return this.maxMemo.get(path);
    let value = this.guarded(`max:${path}`, `${path}.max`, () => this.computeResourceMax(this.fields.get(path)));
    if (value === undefined) value = null;
    this.maxMemo.set(path, value);
    return value;
  }

  computeResourceMax(f) {
    if (f.broken || !this.present(f.path)) return null;
    const spec = f.spec;
    const target = `${f.path}.max`;
    let value;
    let terms;
    if (f.maxExpr !== null) {
      value = f.maxExpr.evaluate(this);
      terms = f.derivation.length ? this.terms(f.terms, f.derivation, null) : [];
    } else {
      value = isNumber(own(spec, "max")) ? spec.max : own(this.data, target);
      terms = [];
    }
    const pairs = this.modsFor(target, []);
    let listing = [];
    if (pairs.length) [value, listing] = this.apply(value, pairs, pyOr(own(spec, "stack"), "flat"));
    if (f.maxExpr !== null || listing.length) {
      this.derivations[target] = { total: normalise(value), terms, modifiers: listing, override: null };
    }
    return value;
  }

  entries(f) {
    const kinds = own(f.spec, "kinds");
    const out = [];
    for (const [obj, owner] of this.rows) {
      if (owner !== f.path) continue;
      if (py(kinds) && !asArray(kinds).includes(obj.kind)) continue;
      if (f.filter !== null && !truthy(f.filter.evaluate(this, bindElement(obj)))) continue;
      out.push(obj);
    }
    return out;
  }

  derivedRows(f) {
    const items = f.over.evaluate(this);
    if (!Array.isArray(items)) return [];
    const out = [];
    for (const element of items) {
      const loc = bindElement(element);
      if (f.whereExpr !== null && !truthy(f.whereExpr.evaluate(this, loc))) continue;
      const index = out.length;
      const row = {};
      for (const c of f.columns) {
        if (c.expr === null) {
          row[c.name] = null;
          continue;
        }
        let value = c.expr.evaluate(this, loc);
        const terms = c.derivation.length ? this.terms(c.terms, c.derivation, loc) : [];
        const pairs = this.modsFor(`${f.path}.${c.name}`, c.selectors);
        let listing = [];
        if (pairs.length) [value, listing] = this.apply(value, pairs, c.stack);
        value = roundAs(value, c.round);
        if (c.derivation.length || listing.length) {
          this.derivations[`${f.path}[${index}].${c.name}`] = {
            total: normalise(value),
            terms,
            modifiers: listing,
            override: null,
          };
        }
        row[c.name] = value;
      }
      out.push(row);
    }
    return out;
  }

  // modifiers ---------------------------------------------------------------

  modValue(index, m) {
    if (this.modState.has(index)) return this.modState.get(index);
    // [active, value, label]: `label_expr`, when it gives a value, replaces
    // the modifier's fixed label.
    const resolve = () => {
      if (m.when !== null && !truthy(m.when.evaluate(this, m.loc))) return [false, null, m.label];
      const value = m.value.evaluate(this, m.loc);
      let label = m.label;
      if (m.labelExpr !== null) {
        const text = m.labelExpr.evaluate(this, m.loc);
        if (text !== null && text !== undefined) label = toText(text);
      }
      return [true, value, label];
    };
    const state = this.guarded(`mod:${index}`, m.where, resolve, [false, null, m.label]);
    this.modState.set(index, state);
    return state;
  }

  modsFor(path, selectors) {
    const out = [];
    this.mods.forEach((m, index) => {
      if (!modMatches(m, path, selectors)) return;
      const [active, value, label] = this.modValue(index, m);
      if (active && value !== null && value !== undefined) out.push([m, value, label]);
    });
    return out;
  }

  apply(base, pairs, stackMode) {
    const listing = pairs.map(([m, value, label]) => ({
      label,
      value: m.mode === "override" ? normalise(value) : normalise(toNumber(value)),
      stack: m.stack,
      mode: m.mode,
      applied: false,
    }));
    const numeric = base === null || base === undefined || typeof base === "boolean" || isNumber(base);
    let value = base === undefined ? null : base;
    if (numeric && pairs.some(([m]) => NUMERIC_MODES.has(m.mode))) {
      let x = toNumber(base);
      const adds = [];
      pairs.forEach(([m, v], i) => {
        if (m.mode === "add") adds.push([i, toNumber(v), m]);
      });
      const chosen = new Set();
      if (stackMode === "bonus") {
        const best = new Map();
        const worst = new Map();
        for (const [i, n, m] of adds) {
          if (m.stack === "untyped") chosen.add(i);
          else if (n >= 0) {
            if (!best.has(m.stack) || n > best.get(m.stack)[0]) best.set(m.stack, [n, i]);
          } else if (!worst.has(m.stack) || n < worst.get(m.stack)[0]) worst.set(m.stack, [n, i]);
        }
        for (const [, i] of best.values()) chosen.add(i);
        for (const [, i] of worst.values()) chosen.add(i);
      } else {
        for (const [i] of adds) chosen.add(i);
      }
      for (const [i, n] of adds) {
        if (chosen.has(i)) {
          x += n;
          listing[i].applied = true;
        }
      }
      pairs.forEach(([m, v], i) => {
        if (m.mode === "multiply") {
          x *= toNumber(v);
          listing[i].applied = true;
        }
      });
      for (const [mode, upward] of [
        ["upgrade", true],
        ["downgrade", false],
        ["cap", false],
      ]) {
        const cands = [];
        pairs.forEach(([m, v], i) => {
          if (m.mode === mode) cands.push([toNumber(v), i]);
        });
        if (!cands.length) continue;
        // Python's max()/min(): the first of equal values wins.
        let target = cands[0][0];
        for (const [n] of cands) if (upward ? n > target : n < target) target = n;
        if (upward ? target > x : target < x) {
          x = target;
          listing[cands.find(([n]) => n === target)[1]].applied = true;
        }
      }
      value = finite(x);
    }
    let last = -1;
    pairs.forEach(([m], i) => {
      if (m.mode === "override") last = i;
    });
    if (last >= 0) {
      value = pairs[last][1];
      listing[last].applied = true;
    }
    return [value, listing];
  }
}

function pairKey(kind, slug) {
  return `${kind}\u0000${slug}`;
}

/**
 * Evaluate one sheet.
 *
 * @param definition a definition document, or a `CompiledDefinition`
 * @param sheet `{data, entries, resources, overrides}`
 * @param options `{reference, ext, digest}`: `reference` maps an entry id to
 *   its resolved pack record `{kind, slug, name, fields}`; `ext` carries the
 *   server-injected values (`xp_awarded`, `milestone`, `level_waiting`);
 *   `digest` keys the compile cache.
 * @returns `{values: {path: value}, derivations: {path: {total, terms,
 *   modifiers, override}}, absent: [path], errors: [{path, code}]}` — the
 *   same shape as the server's. Never throws on sheet data.
 */
export function evaluate(definition, sheet = null, { reference = null, ext = null, digest = null } = {}) {
  const cd = compileDefinition(definition, { digest });
  const run = new Run(cd, sheet || {}, reference || {}, ext || {});
  for (const node of cd.order) {
    if (cd.fields.has(node)) run.fieldValue(node);
    else if (cd.maxNodes.has(node)) run.resourceMax(cd.maxNodes.get(node));
  }

  const values = {};
  for (const [path, f] of cd.fields) {
    if (run.absent.has(path)) continue;
    const t = f.type;
    const value = run.memo.has(path) ? run.memo.get(path) : null;
    if (t === "resource") {
      const mx = run.maxMemo.has(path) ? run.maxMemo.get(path) : null;
      if (mx !== null) values[`${path}.max`] = normalise(mx);
      continue;
    }
    if (t === "track" || t === "richtext" || t === "entries") continue;
    if (t === "computed") {
      values[path] = normalise(value);
      continue;
    }
    if (t === "rows" || t === "derived_rows") {
      values[path] = normalise(value !== null ? value : []);
      continue;
    }
    if (value !== null) {
      values[path] = normalise(value);
      if (t === "percentile") {
        for (const d of asArray(own(f.spec, "derive"))) values[`${path}.${d}`] = normalise(run.get(`${path}.${d}`));
      }
    }
  }
  return {
    values,
    derivations: run.derivations,
    absent: [...cd.fields.keys()].filter((p) => run.absent.has(p)),
    errors: run.errors,
  };
}

// ── Comparing results (fixtures) ────────────────────────────────────────────

/** Fixture equality, as the server's `values_equal`: numbers within 1e-9
 * (after normalisation), booleans only equal booleans, lists and objects
 * element-wise. */
export function valuesEqual(expected, got) {
  const g = got === undefined ? null : got;
  if (expected === null || expected === undefined) return g === null;
  if (typeof expected === "boolean" || typeof g === "boolean") {
    return typeof expected === "boolean" && typeof g === "boolean" && expected === g;
  }
  if (typeof expected === "number") {
    const n = typeof g === "number" ? normalise(g) : null;
    return n !== null && Math.abs(n - expected) <= 1e-9;
  }
  if (typeof expected === "string") return typeof g === "string" && expected === g;
  if (Array.isArray(expected)) {
    return Array.isArray(g) && g.length === expected.length && expected.every((e, k) => valuesEqual(e, g[k]));
  }
  if (isObject(expected)) {
    if (!isObject(g)) return false;
    const ek = Object.keys(expected);
    const gk = Object.keys(g);
    if (ek.length !== gk.length || !ek.every((k) => Object.prototype.hasOwnProperty.call(g, k))) return false;
    return ek.every((k) => valuesEqual(expected[k], g[k]));
  }
  return expected === g;
}
