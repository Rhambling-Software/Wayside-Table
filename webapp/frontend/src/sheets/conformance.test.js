// The shared conformance fixtures (lane 11, #737; contract §3.5), run in the
// browser's engine. The server runs the very same files in
// `webapp/backend/tests/sheets/test_sheet_conformance.py`; the format is in
// `webapp/backend/app/sheets/conformance/README.md`.
//
// The files are read from the backend by a path relative to this file, the
// repository layout: `webapp/frontend/src/sheets/` -> `webapp/backend/app/
// sheets/`. CI's full checkout has that layout; a local Docker run copies the
// backend's `app/sheets/` to `/backend/app/sheets/` beside a frontend at
// `/app`, which resolves the same way. A missing directory fails here — it
// is never a skip.

import { readFileSync, readdirSync, existsSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { ExprError, evaluateInContext } from "./expr.js";
import { compileDefinition, evaluate, valuesEqual } from "./evaluate.js";

// Resolved with node:path, not `new URL(rel, import.meta.url)`: under the
// jsdom environment `URL` is jsdom's, which resolves against its page
// (http://localhost:3000/…) instead of the file URL.
const SHEETS = resolve(dirname(fileURLToPath(import.meta.url)), "../../../backend/app/sheets");
const CONFORMANCE = join(SHEETS, "conformance");
const BUILTIN = join(SHEETS, "builtin");

function jsonFiles(dir) {
  if (!existsSync(dir)) return [];
  return readdirSync(dir)
    .filter((name) => name.endsWith(".json"))
    .sort()
    .map((name) => ({ name, path: join(dir, name) }));
}

const read = (path) => JSON.parse(readFileSync(path, "utf-8"));

const EXPR_FILES = jsonFiles(join(CONFORMANCE, "expr"));
const SHEET_FILES = jsonFiles(join(CONFORMANCE, "sheet"));

const loadBuiltin = (ref) => {
  const [system, kind] = ref.split("/");
  return read(join(BUILTIN, system, `${kind}.json`));
};

// Every builtin system's own fixtures (`builtin/<system>/fixtures/*.json`),
// each run against the definition it names, or against every definition in
// its system when it names none — as the server's validator runs them.
function builtinFixtures() {
  if (!existsSync(BUILTIN)) return [];
  const out = [];
  for (const system of readdirSync(BUILTIN).sort()) {
    const dir = join(BUILTIN, system);
    const kinds = jsonFiles(dir).map((f) => `${system}/${f.name.replace(/\.json$/, "")}`);
    for (const file of jsonFiles(join(dir, "fixtures"))) {
      const doc = read(file.path);
      const targets = typeof doc.definition === "string" ? [doc.definition] : kinds;
      for (const ref of targets) out.push({ id: `${system}/fixtures/${file.name} (${ref})`, doc, ref });
    }
  }
  return out;
}
const BUILTIN_FIXTURES = builtinFixtures();

const exprCases = EXPR_FILES.flatMap((file) => {
  const doc = read(file.path);
  return doc.cases.map((c, i) => ({
    id: `${file.name.replace(/\.json$/, "")}[${i}] ${c.expr}`,
    c,
    context: Object.prototype.hasOwnProperty.call(c, "context") ? c.context : doc.context,
  }));
});

const termsAsLists = (derivation) =>
  derivation ? (derivation.terms || []).map((t) => ("note" in t ? [t.label, t.value, t.note] : [t.label, t.value])) : null;

/** The server's `run_fixture`: evaluate one sheet fixture; the failures,
 * empty when it passes. */
function runFixture(doc, definition = null) {
  let target = doc.definition;
  if (typeof target === "string") target = loadBuiltin(target);
  if (target === null || typeof target !== "object") target = definition;
  const failures = [];
  const fail = (path, expected, got) => failures.push({ path, expected, got });
  if (target === null || typeof target !== "object") {
    fail("definition", "a definition", null);
    return failures;
  }
  const sheet = { data: doc.data, entries: doc.entries, resources: doc.resources, overrides: doc.overrides };
  const result = evaluate(target, sheet, { reference: doc.reference, ext: doc.ext });
  const expect = doc.expect || {};

  for (const [path, want] of Object.entries(expect.values || {})) {
    const got = result.values[path];
    if (!valuesEqual(want, got)) fail(`values.${path}`, want, got ?? null);
  }
  for (const [path, want] of Object.entries(expect.derivations || {})) {
    const got = termsAsLists(result.derivations[path]);
    if (got === null || got.length !== want.length) {
      fail(`derivations.${path}`, want, got);
      continue;
    }
    for (let k = 0; k < want.length; k += 1) {
      const w = want[k];
      const g = got[k];
      if (w[0] !== g[0] || !valuesEqual(w[1], g[1]) || (w.length > 2 && (g.length < 3 || w[2] !== g[2]))) {
        fail(`derivations.${path}`, want, got);
        break;
      }
    }
  }
  for (const [path, want] of Object.entries(expect.modifiers || {})) {
    const d = result.derivations[path];
    const got = d ? d.modifiers.map((m) => [m.label, m.value, m.applied]) : null;
    if (!valuesEqual(want, got)) fail(`modifiers.${path}`, want, got);
  }
  for (const [path, want] of Object.entries(expect.overrides || {})) {
    const d = result.derivations[path];
    const got = d ? d.override : null;
    if (!got || Object.entries(want).some(([k, v]) => !valuesEqual(v, got[k]))) fail(`overrides.${path}`, want, got);
  }
  for (const path of expect.absent || []) {
    if (!result.absent.includes(path)) fail(`absent.${path}`, "absent", "present");
  }
  for (const path of expect.present || []) {
    if (result.absent.includes(path)) fail(`present.${path}`, "present", "absent");
  }
  const key = (e) => JSON.stringify([e.path, e.code]);
  const want = new Set((expect.errors || []).map(key));
  const got = new Set(result.errors.map(key));
  if (want.size !== got.size || [...want].some((k) => !got.has(k))) {
    fail("errors", [...want].sort(), [...got].sort());
  }
  return failures;
}

describe("the shared fixtures are where the repository layout says", () => {
  it("finds conformance/expr, conformance/sheet and the builtin fixtures", () => {
    expect(existsSync(CONFORMANCE), `no ${CONFORMANCE}`).toBe(true);
    expect(EXPR_FILES.length).toBeGreaterThan(0);
    expect(SHEET_FILES.length).toBeGreaterThanOrEqual(6);
    expect(BUILTIN_FIXTURES.length).toBeGreaterThanOrEqual(2);
    expect(exprCases.length).toBeGreaterThanOrEqual(80);
  });
});

describe("expression fixtures", () => {
  it.each(exprCases)("$id", ({ c, context }) => {
    if ("error" in c) {
      let caught = null;
      try {
        evaluateInContext(c.expr, context);
      } catch (exc) {
        caught = exc;
      }
      expect(caught, `${c.expr} should not compile`).toBeInstanceOf(ExprError);
      expect(caught.code, caught.message).toBe(c.error);
      if ("at" in c) expect(caught.at, caught.message).toBe(c.at);
    } else {
      const got = evaluateInContext(c.expr, context);
      expect(valuesEqual(c.expect, got), `${c.expr}: expected ${JSON.stringify(c.expect)}, got ${JSON.stringify(got)}`).toBe(
        true,
      );
    }
  });
});

describe("sheet fixtures", () => {
  it.each(SHEET_FILES)("$name", ({ path }) => {
    const doc = read(path);
    expect(doc.name && doc.description, "a sheet case says what it is").toBeTruthy();
    expect(runFixture(doc)).toEqual([]);
  });

  it.each(SHEET_FILES)("$name: a valid definition compiles with nothing broken", ({ path }) => {
    const doc = read(path);
    const definition = typeof doc.definition === "string" ? loadBuiltin(doc.definition) : doc.definition;
    const fatal = compileDefinition(definition).issues.filter((i) => i.fatal);
    if (doc.invalid_definition) return; // the server's validator is the judge of these
    expect(fatal).toEqual([]);
  });
});

describe("builtin definitions' own fixtures", () => {
  it.each(BUILTIN_FIXTURES)("$id", ({ doc, ref }) => {
    expect(runFixture(doc, loadBuiltin(ref))).toEqual([]);
  });
});
