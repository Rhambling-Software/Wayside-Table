// Dice for display only (D85): the server rolls, the sheet shows the kept
// record. The records here have the shape `app/sheets/dice.py`'s `roll()`
// returns; the refusals mirror `tests/sheets/test_dice.py`.

import { describeRoll, diceProps, parseDice, parseNotation, readRoll } from "./dice-display.js";

const kept = {
  expr: "4d6kh3 + @bonus",
  resolved: "4d6kh3 + 2",
  total: 14,
  terms: [
    {
      op: "+",
      kind: "dice",
      notation: "4d6kh3",
      dice: [
        { value: 5, dropped: false },
        { value: 1, dropped: true },
        { value: 4, dropped: false },
        { value: 3, dropped: false },
      ],
      total: 12,
    },
    { op: "+", kind: "number", value: 2 },
  ],
};

describe("a kept roll record", () => {
  it("reads into groups and a flat list of dice with their sides", () => {
    const roll = readRoll(kept);
    expect(roll.total).toBe(14);
    expect(roll.groups[0]).toMatchObject({ kind: "dice", count: 4, sides: 6, keep: "kh", keepN: 3, total: 12 });
    expect(roll.groups[1]).toEqual({ op: "+", kind: "number", value: 2 });
    expect(roll.dice).toEqual([
      { sides: 6, value: 5, dropped: false },
      { sides: 6, value: 1, dropped: true },
      { sides: 6, value: 4, dropped: false },
      { sides: 6, value: 3, dropped: false },
    ]);
  });

  it("gives the Dice component its props", () => {
    expect(diceProps(kept)).toEqual({ dice: readRoll(kept).dice, total: 14 });
  });

  it("reads as one line, naming the dropped die", () => {
    expect(describeRoll(kept)).toBe("4d6kh3 (5, 1 dropped, 4, 3) + 2 = 14");
    const hp = { expr: "1d10 + -1", resolved: "1d10 + -1", total: 5, terms: [
      { op: "+", kind: "dice", notation: "1d10", dice: [{ value: 6, dropped: false }], total: 6 },
      { op: "+", kind: "number", value: -1 },
    ] };
    expect(describeRoll(hp)).toBe("1d10 (6) + -1 = 5");
  });

  it.each([
    null,
    "4d6",
    [],
    {},
    { terms: [], total: "12" },
    { terms: [{ kind: "dice", notation: "4x6", dice: [] }], total: 1 },
    { terms: [{ kind: "dice", notation: "1d6", dice: [{ value: "6" }] }], total: 6 },
    { terms: [{ kind: "number", value: 1.5 }], total: 1 },
    { terms: [null], total: 1 },
  ])("is null, never a throw, when malformed (%j)", (record) => {
    expect(readRoll(record)).toBe(null);
    expect(diceProps(record)).toBe(null);
    expect(describeRoll(record)).toBe("");
  });
});

describe("dice notation", () => {
  it("parses a term", () => {
    expect(parseNotation("d20")).toEqual({ count: 1, sides: 20, keep: null, keepN: null });
    expect(parseNotation("4d6dl1")).toEqual({ count: 4, sides: 6, keep: "dl", keepN: 1 });
    expect(parseNotation("4d6kx1")).toBe(null);
    expect(parseNotation(6)).toBe(null);
  });

  it("parses a generator the way the server would roll it", () => {
    const parsed = parseDice("2 + 1d4 * 3");
    expect(parsed.ok).toBe(true);
    expect(parsed.terms.map((t) => [t.op, t.kind])).toEqual([
      ["+", "number"],
      ["+", "dice"],
      ["*", "number"],
    ]);
    const values = { "class.hit_die": 10, "abilities.con.mod": -1, half: 2.5 };
    const hp = parseDice("1d@class.hit_die + @abilities.con.mod", (p) => values[p]);
    expect(hp.terms).toEqual([
      { op: "+", kind: "dice", notation: "1d10", count: 1, sides: 10, keep: null, keepN: null },
      { op: "+", kind: "number", value: -1 },
    ]);
    expect(parseDice("@missing + @half", (p) => values[p]).terms.map((t) => t.value)).toEqual([0, 3]);
    // with nothing to resolve, every path is 1, as the server's validate()
    expect(parseDice("1d@class.hit_die").ok).toBe(true);
  });

  it.each(["", "d", "2d", "0d6", "101d6", "1d0", "1d1001", "3d6kh4", "1d6 +", "+ 1d6", "1d6 2", "1d6 / 2", "-1d6", "1d6kx1"])(
    "refuses %j as the server does",
    (bad) => {
      const parsed = parseDice(bad);
      expect(parsed.ok).toBe(false);
      expect(typeof parsed.message).toBe("string");
    },
  );
});
