// The evaluator beyond the shared fixtures: it never throws, it compiles
// once, and cycles that slipped past the validator are nulls with errors
// (lane 11, #737; contract §3.4). Mirrors
// `webapp/backend/tests/sheets/test_evaluator.py`.

import { CompiledDefinition, compileDefinition, evaluate, globMatch, valuesEqual } from "./evaluate.js";
import * as sheets from "./index.js";

const definition = (fields, extra = {}) => ({
  sheet: { id: "t", system: "test", entity_kind: "character", version: 1, name: "T" },
  fields,
  ...extra,
});

describe("evaluation never throws", () => {
  it("a cycle that slipped past the validator is null, not a crash", () => {
    const d = definition({
      a: { type: "computed", expr: "@b + 1" },
      b: { type: "computed", expr: "@a + 1" },
      c: { type: "computed", expr: "5" },
    });
    expect(compileDefinition(d).issues.map((i) => i.code)).toEqual(["cycle"]);
    const result = evaluate(d, { data: {} });
    expect(result.values.c).toBe(5);
    expect(result.errors.length).toBeGreaterThan(0);
    expect(result.errors.every((e) => e.code === "runtime")).toBe(true);
  });

  it("a when that reads its own field is absent, not a crash", () => {
    const result = evaluate(definition({ x: { type: "int", when: "@x > 0" } }), { data: { x: 3 } });
    expect(result.absent).toEqual(["x"]);
    expect(result.errors).toContainEqual({ path: "x", code: "runtime" });
  });

  it("a modifier that reads its own target is skipped with an error", () => {
    const d = definition({ ac: { type: "computed", expr: "10" } }, {
      modifiers: [{ label: "Loop", target: "ac", value: "@ac" }],
    });
    const result = evaluate(d, { data: {} });
    expect(result.values.ac).toBe(10);
    expect(result.errors.length).toBeGreaterThan(0);
  });

  it("bad modifiers carried by entries are skipped and reported", () => {
    const d = definition({ inv: { type: "entries", kinds: ["item"] }, ac: { type: "computed", expr: "10" } });
    const sheet = { entries: [{ id: "r1", field: "inv", kind: "item", ref: { entry_id: "e1" } }] };
    const reference = {
      e1: {
        kind: "item",
        name: "Cursed ring",
        fields: {
          modifiers: [
            { target: "ac", value: "1d4" },
            { target: "ac", value: "1 +" },
            { target: "ac", value: "2", mode: "explode" },
            "not a modifier",
            { target: "ac", value: "1", stack: "item" },
          ],
        },
      },
    };
    const result = evaluate(d, sheet, { reference });
    expect(result.values.ac).toBe(11);
    expect(new Set(result.errors.map((e) => e.path))).toEqual(
      new Set([0, 1, 2, 3].map((i) => `entries[r1].modifiers[${i}]`)),
    );
    expect(result.derivations.ac.modifiers).toEqual([
      { label: "Cursed ring", value: 1, stack: "item", mode: "add", applied: true },
    ]);
  });

  it.each([
    null,
    {},
    { data: null, entries: null, resources: null, overrides: null },
    { data: "nope", entries: "nope", resources: [], overrides: 3 },
    { entries: [1, "x", null, { field: 3, ref: "x", fields: [], snapshot: 2 }] },
    { entries: [{ id: "x", field: "inv", kind: ["item"] }, { id: "y", field: "inv", kind: { a: 1 } }] },
    { resources: { conditions: ["frightened"], hp: "lots" } },
    { resources: { conditions: { frightened: 2, sick: null } } },
    { data: { lores: "not a list", level: { a: 1 }, constructor: 1 } },
  ])("a malformed sheet never throws (%j)", (sheet) => {
    const d = definition({
      level: { type: "int" },
      lores: { type: "rows", row: { name: { type: "str" } } },
      inv: { type: "entries" },
      hp: { type: "resource", max_expr: "@level * 2" },
      total: { type: "computed", expr: "sum(@lores[*].rank) + @level + @hp + count(@inv[*])" },
      fright: { type: "computed", expr: "@conditions.frightened.value" },
    });
    const result = evaluate(d, sheet, { reference: { x: 1 }, ext: { xp_awarded: "a lot" } });
    expect(Object.keys(result).sort()).toEqual(["absent", "derivations", "errors", "values"]);
  });

  it("a malformed definition never throws either", () => {
    for (const d of [null, {}, { fields: [] }, { fields: { x: 3, y: { type: "computed" } }, modifiers: "no" }]) {
      expect(() => evaluate(d, {})).not.toThrow();
    }
  });

  it("reads a condition given as a bare number as its value", () => {
    const d = definition({ f: { type: "computed", expr: "@conditions.frightened.value" } });
    expect(evaluate(d, { resources: { conditions: { frightened: 2 } } }).values.f).toBe(2);
  });
});

describe("compiling", () => {
  it("is cached by digest, and evaluate takes a compiled definition", () => {
    const d = definition({ x: { type: "computed", expr: "1" } });
    const first = compileDefinition(d, { digest: "sha-x-1" });
    expect(compileDefinition(JSON.parse(JSON.stringify(d)), { digest: "sha-x-1" })).toBe(first);
    expect(first).toBeInstanceOf(CompiledDefinition);
    expect(evaluate(first, {}).values).toEqual({ x: 1 });
    const changed = definition({ x: { type: "computed", expr: "2" } });
    expect(compileDefinition(changed, { digest: "sha-x-2" })).not.toBe(first);
    expect(evaluate(changed, {}, { digest: "sha-x-2" }).values).toEqual({ x: 2 });
  });

  it("is cached by the definition object when there is no digest", () => {
    const d = definition({ x: { type: "computed", expr: "1" } });
    expect(compileDefinition(d)).toBe(compileDefinition(d));
    expect(compileDefinition(JSON.parse(JSON.stringify(d)))).not.toBe(compileDefinition(d));
  });

  it("orders dependencies first", () => {
    const d = definition({
      c: { type: "computed", expr: "@b + 1" },
      b: { type: "computed", expr: "@a + 1" },
      a: { type: "int" },
    });
    const order = compileDefinition(d).order;
    expect(order.indexOf("a")).toBeLessThan(order.indexOf("b"));
    expect(order.indexOf("b")).toBeLessThan(order.indexOf("c"));
  });

  it("evaluates a long dependency chain", () => {
    const fields = { f0: { type: "int", default: 0 } };
    for (let i = 1; i < 1500; i += 1) fields[`f${i}`] = { type: "computed", expr: `@f${i - 1} + 1` };
    // declared last-first, so evaluation relies on the topological order
    const d = definition(Object.fromEntries(Object.entries(fields).reverse()));
    const result = evaluate(d, {});
    expect(result.values.f1499).toBe(1499);
    expect(result.errors).toEqual([]);
  });

  it("recomputes a large sheet quickly enough to follow typing", () => {
    // 20 abilities x 30 skills with modifiers: ~650 fields.
    const fields = {};
    for (let a = 0; a < 20; a += 1) fields[`ab${a}`] = { type: "int", default: 10 + a };
    for (let s = 0; s < 600; s += 1) {
      fields[`sk${s}`] = {
        type: "computed",
        expr: `floor((@ab${s % 20} - 10) / 2) + @ab${(s + 1) % 20} % 3`,
        derivation: ["Ability", "Other"],
        stack: "bonus",
        selectors: ["checks.skill"],
      };
    }
    fields.best = { type: "computed", expr: "max(@sk0, @sk1, @sk2)" };
    const d = definition(fields, {
      modifiers: [
        { label: "Status", target: "checks.skill", value: "1", stack: "status" },
        { label: "Circ", target: "checks.skill", value: "-1", stack: "circumstance" },
      ],
    });
    const cd = compileDefinition(d);
    evaluate(cd, {}); // warm up
    const t0 = performance.now();
    const runs = 10;
    for (let k = 0; k < runs; k += 1) evaluate(cd, { data: { ab0: 10 + k } });
    const each = (performance.now() - t0) / runs;
    expect(evaluate(cd, { data: { ab0: 18 } }).values.sk0).toBe(4 + (11 % 3));
    // Generous: a CI runner under load, not a benchmark.
    expect(each).toBeLessThan(250);
  });
});

describe("labels from expressions", () => {
  it("a null label or note expression keeps the label and leaves no note", () => {
    const d = definition({
      name: { type: "str" },
      x: {
        type: "computed",
        expr: "1 + 2",
        derivation: [
          { label: "A", label_expr: "@name", note_expr: "@name" },
          { label: "B", label_expr: 'concat("B ", 2)', note: "3" },
        ],
      },
    });
    expect(evaluate(d, { data: {} }).derivations.x.terms).toEqual([
      { label: "A", value: 1 },
      { label: "B 2", value: 2, note: "3" },
    ]);
    expect(evaluate(d, { data: { name: "Dex" } }).derivations.x.terms[0]).toEqual({ label: "Dex", value: 1, note: "Dex" });
  });

  it("a label expression on a carried modifier sees its entry", () => {
    const d = definition({ inv: { type: "entries" }, ac: { type: "computed", expr: "10" } });
    const sheet = { entries: [{ id: "r", field: "inv", kind: "item", ref: { entry_id: "e" } }] };
    const reference = {
      e: {
        kind: "item",
        name: "Shield",
        fields: {
          raised: 2,
          modifiers: [{ target: "ac", value: "entry.raised", label_expr: 'concat("Raised ", entry.raised)' }],
        },
      },
    };
    const listing = evaluate(d, sheet, { reference }).derivations.ac.modifiers;
    expect(listing.map((m) => [m.label, m.value])).toEqual([["Raised 2", 2]]);
  });
});

describe("helpers", () => {
  it("glob matching takes one segment per star", () => {
    expect(globMatch(["checks", "*"], "checks.save")).toBe(true);
    expect(globMatch(["checks", "*"], "checks.save.reflex")).toBe(false);
    expect(globMatch(["*"], "ac")).toBe(true);
    expect(globMatch(["ac"], "ac.max")).toBe(false);
  });

  it("valuesEqual is strict about types", () => {
    expect(valuesEqual(1, true)).toBe(false);
    expect(valuesEqual(true, 1)).toBe(false);
    expect(valuesEqual(null, 0)).toBe(false);
    expect(valuesEqual(0, null)).toBe(false);
    expect(valuesEqual("1", 1)).toBe(false);
    expect(valuesEqual(0.3, 0.1 + 0.2)).toBe(true);
    expect(valuesEqual([1, 2], [1, 2, 3])).toBe(false);
    expect(valuesEqual({ a: 1 }, { a: 1, b: 2 })).toBe(false);
    expect(valuesEqual({ a: [1, { b: null }] }, { a: [1, { b: null }] })).toBe(true);
  });

  it("the index exports the public API", () => {
    for (const name of [
      "compileDefinition",
      "evaluate",
      "compileExpr",
      "evaluateInContext",
      "readRoll",
      "diceProps",
      "describeRoll",
      "parseDice",
    ]) {
      expect(typeof sheets[name]).toBe("function");
    }
  });
});
