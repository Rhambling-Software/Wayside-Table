// The expression language beyond the shared fixtures: limits, offsets in
// code points, the compiled object's API, and totality (lane 11, #737;
// contract §3.4). Mirrors `webapp/backend/tests/sheets/test_expr.py`.

import {
  ContextEnv,
  ERROR_CODES,
  ExprError,
  MAX_DEPTH,
  MAX_LENGTH,
  RepeatBinding,
  compareCodePoints,
  compileExpr,
  evaluateInContext,
  formatNumber,
  normalise,
  renderPath,
  substituteText,
} from "./expr.js";

function error(src, options) {
  try {
    compileExpr(src, options);
  } catch (exc) {
    if (exc instanceof ExprError) return exc;
    throw exc;
  }
  throw new Error(`${src} compiled`);
}

describe("limits", () => {
  it("an expression longer than the limit is a parse error at the limit", () => {
    const src = "1" + " + 1".repeat(600);
    expect(src.length).toBeGreaterThan(MAX_LENGTH);
    const err = error(src);
    expect([err.code, err.at]).toEqual(["parse", MAX_LENGTH]);
  });

  it("an expression at the limit compiles", () => {
    const src = " 1" + "+1".repeat((MAX_LENGTH - 2) / 2);
    expect(src.length).toBe(MAX_LENGTH);
    expect(evaluateInContext(src)).toBe(1000);
  });

  it("counts the limit in code points, as the server does, not UTF-16 units", () => {
    // 1,998 emoji between quotes: 2,000 code points, 3,998 UTF-16 units.
    const atLimit = `"${"😀".repeat(MAX_LENGTH - 2)}"`;
    expect(atLimit.length).toBeGreaterThan(MAX_LENGTH);
    expect(evaluateInContext(atLimit)).toBe("😀".repeat(MAX_LENGTH - 2));
    const over = `"${"😀".repeat(MAX_LENGTH - 1)}"`;
    expect([error(over).code, error(over).at]).toEqual(["parse", MAX_LENGTH]);
  });

  it("caps nesting so recursion never runs away", () => {
    const ok = "(".repeat(MAX_DEPTH) + "1" + ")".repeat(MAX_DEPTH);
    expect(evaluateInContext(ok)).toBe(1);
    const deep = "(".repeat(MAX_DEPTH + 1) + "1" + ")".repeat(MAX_DEPTH + 1);
    const err = error(deep);
    expect(err.code).toBe("parse");
    expect(err.at).toBe(MAX_DEPTH);
    expect(error("-".repeat(MAX_DEPTH + 1) + "1").code).toBe("parse");
    expect(error("not ".repeat(MAX_DEPTH + 1) + "1").code).toBe("parse");
    expect(error("abs(".repeat(MAX_DEPTH + 1) + "1" + ")".repeat(MAX_DEPTH + 1)).code).toBe("parse");
  });

  it("evaluates long flat chains", () => {
    expect(evaluateInContext("1" + " + 1".repeat(499))).toBe(500);
    expect(evaluateInContext("true" + " and true".repeat(200))).toBe(true);
  });
});

describe("errors", () => {
  it("carry a code, a message and an offset", () => {
    const err = error("1 + foo(2)");
    expect(err.toJSON()).toEqual({
      code: "unknown_function",
      message: "there is no function 'foo'",
      at: 4,
      path: null,
    });
  });

  it("give offsets in code points", () => {
    // `"😀" #`: the # is code point 4 (UTF-16 unit 5).
    expect(error('"😀" # 1').at).toBe(4);
    expect(error('"😀" + ').at).toBe(6);
  });

  it("put lexical errors before an earlier grammar error", () => {
    expect(error("1 + + 4d6").code).toBe("dice_not_allowed");
    expect(error("( 1 #").at).toBe(4);
  });

  it("list every documented code", () => {
    for (const code of ["parse", "unknown_function", "arity", "dice_not_allowed", "bad_path"]) {
      expect(ERROR_CODES).toContain(code);
    }
  });
});

describe("the compiled expression", () => {
  it("compiles numbers and booleans as literals", () => {
    const env = new ContextEnv({});
    expect(compileExpr(3).evaluate(env)).toBe(3);
    expect(compileExpr(2.5).src).toBe("2.5");
    expect(compileExpr(true).evaluate(env)).toBe(true);
    expect(error(null).code).toBe("parse");
  });

  it("splits only the top-level sum into terms", () => {
    const terms = compileExpr("10 + min(@a, @b) - (@c + @d) + -@e").terms();
    expect(terms.map(([sign]) => sign)).toEqual([1, 1, -1, 1]);
    expect(compileExpr("if(@a, 1 + 2, 3)").terms()).toHaveLength(1);
    expect(compileExpr("(1 + 2)").terms()).toHaveLength(1);
    expect(compileExpr("-1 + 2").terms()).toHaveLength(2);
  });

  it("lists paths and calls in order", () => {
    const compiled = compileExpr("rank(@p) + sum(@entries.inv[*], row.qty) + @tables.t.1");
    expect(compiled.paths().map((p) => renderPath(p.segs))).toEqual(["@p", "@entries.inv[*]", "@tables.t.1"]);
    expect(compiled.calls().map((c) => c.name)).toEqual(["rank", "sum"]);
    expect(compiled.paths()[1].key).toBe("entries.inv");
  });

  it("substitutes repeat bindings in path segments and text", () => {
    const binding = new RepeatBinding("dex", "Dexterity", { short: "Dex", n: 2 });
    const compiled = compileExpr("@abilities.$.mod + @x.$n", { repeat: binding });
    expect(compiled.paths().map((p) => renderPath(p.segs))).toEqual(["@abilities.dex.mod", "@x.2"]);
    expect(substituteText("$label ($short) $ $unknown", binding)).toBe("Dexterity (Dex) dex $unknown");
    expect(substituteText("$label", null)).toBe("$label");
  });

  it("binds locals only where the caller says", () => {
    expect(error("row.qty").code).toBe("bad_path");
    expect(compileExpr("row.qty", { bound: ["row", "entry", "it"] }).src).toBe("row.qty");
    // the per-element argument binds all three, the list argument none
    expect(error("sum(row.x, it)").code).toBe("bad_path");
    expect(compileExpr("any(@a[*], row.x and entry.y and it)").src).toBeTruthy();
  });
});

describe("numbers and text", () => {
  it("normalise and format the edges the way the server does", () => {
    expect(Object.is(normalise(-0), 0)).toBe(true);
    expect(normalise(2.0)).toBe(2);
    expect(normalise(0.0078125)).toBe(0.007813); // half away from zero at the 7th decimal
    expect(normalise(-0.0078125)).toBe(-0.007813);
    expect(normalise(Infinity)).toBe(null);
    expect(normalise(true)).toBe(true);
    expect(normalise([1.0, { a: 2.5 }])).toEqual([1, { a: 2.5 }]);
    expect(formatNumber(1e16)).toBe("10000000000000000");
    expect(formatNumber(1e-7)).toBe("0");
    expect(formatNumber(-1.5)).toBe("-1.5");
    // Past 2^53 the exact integer the double holds (Python's str(int(x))),
    // not JavaScript's shortest round-trip digits or an exponent.
    expect(formatNumber(Number("12345678901234567890"))).toBe("12345678901234567168");
    expect(formatNumber(1e21)).toBe("1000000000000000000000");
    expect(formatNumber(-1e22)).toBe("-10000000000000000000000");
  });

  it("makes a non-finite result null, and null is 0 to the next operation", () => {
    const huge = "1" + "0".repeat(200);
    const big = `${huge} * ${huge}`;
    expect(evaluateInContext(big)).toBe(null);
    expect(evaluateInContext(`${big} * 2`)).toBe(0);
    expect(evaluateInContext(`floor(${big})`)).toBe(0);
    expect(evaluateInContext(`(${big}) % 3`)).toBe(0);
    expect(evaluateInContext(`str(${big})`)).toBe("");
    expect(evaluateInContext(`signed(${big})`)).toBe("");
    expect(evaluateInContext(`${huge} / 0.${"0".repeat(200)}1`)).toBe(null);
  });

  it("compares strings by code point, not UTF-16 unit", () => {
    // U+E000 is one unit (0xE000); 😀 is two starting 0xD83D, which a
    // UTF-16 comparison would put first.
    expect(evaluateInContext('"" < "😀"')).toBe(true);
    expect(evaluateInContext('"😀" > "￿"')).toBe(true);
    expect(compareCodePoints("a", "ab")).toBe(-1);
    expect(compareCodePoints("😀", "😀")).toBe(0);
  });

  it("never reads a path from the prototype", () => {
    expect(evaluateInContext("@constructor")).toBe(null);
    expect(evaluateInContext("@toString + 1")).toBe(1);
    expect(evaluateInContext('lookup("t", "constructor", 5)', { tables: { t: {} } })).toBe(5);
    expect(evaluateInContext("row.constructor", { locals: { row: {} } })).toBe(null);
  });
});

describe("totality", () => {
  it("returns a value whatever the data holds", () => {
    const exprs = [
      "@a + @b",
      "@a * @b - @a / @b % @b",
      "@a < @b or @a == @b and not @a",
      "min(@a, @b) + max(@a) + clamp(@a, @b, @a) + abs(@a) + floor(@b) + ceil(@a) + round(@b)",
      "concat(@a, @b) + str(@a) + signed(@b)",
      "sum(@a, it) + count(@b, it) + any(@a, it) + all(@b, it)",
      "sum(@a[*].x) + count(@b[*][*])",
      'lookup("t", @a, @b) + step("t", @b)',
      "if(@a, @b, @a)",
    ];
    const pool = [null, true, false, 0, -1, 2.5, 1e308, -1e308, "", "x", [], [1, null, "a"], { x: 1 }, [[1], 2]];
    const compiled = exprs.map((e) => compileExpr(e));
    let seed = 7;
    const pick = () => {
      seed = (seed * 1103515245 + 12345) % 2147483648;
      return pool[seed % pool.length];
    };
    for (let k = 0; k < 300; k += 1) {
      const env = new ContextEnv({ data: { a: pick(), b: pick() }, tables: { t: { 1: pick() } } });
      for (const c of compiled) expect(() => normalise(c.evaluate(env))).not.toThrow();
    }
  });
});

it("limits what one expression may cost (#1707)", () => {
  const list = Array.from({ length: 400 }, () => ({ n: 1 }));
  expect(evaluateInContext("sum(@list[*], sum(@list[*], row.n))", { data: { list } })).toBe(160000);
  expect(evaluateInContext("sum(@list[*], sum(@list[*], sum(@list[*], row.n)))", { data: { list } })).toBeNull();
  expect(evaluateInContext("concat(@t, @t)", { data: { t: "x".repeat(15000) } })).toBeNull();
});
