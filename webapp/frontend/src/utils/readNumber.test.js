import { readNumber, readNumbers } from "./readNumber.js";

describe("readNumber", () => {
  it("reads a number, typed or stored", () => {
    expect(readNumber("14", { min: 1 })).toEqual({ value: 14 });
    expect(readNumber(" 30 ", { min: 1 })).toEqual({ value: 30 });
    expect(readNumber(587, { min: 1, max: 65535 })).toEqual({ value: 587 });
    expect(readNumber("0.5", { min: 0, whole: false })).toEqual({ value: 0.5 });
    expect(readNumber("0", { min: 0 })).toEqual({ value: 0 });
  });

  it.each(["", "   ", null, undefined, "soon", "12 days", "1e3", "0x10", "Infinity"])(
    "refuses %j rather than making a number of it",
    (text) => {
      expect(readNumber(text, { min: 1 })).toEqual({ error: "Type a whole number, 1 or more." });
    },
  );

  it("refuses a number outside what the setting takes, and says what it takes", () => {
    expect(readNumber("0", { min: 1 }).error).toBe("Type a whole number, 1 or more.");
    expect(readNumber("2.5", { min: 1 }).error).toBe("Type a whole number, 1 or more.");
    expect(readNumber("70000", { min: 1, max: 65535 }).error).toBe("Type a whole number from 1 to 65535.");
    expect(readNumber("-1", { min: 0, whole: false }).error).toBe("Type a number, 0 or more.");
  });
});

describe("readNumbers", () => {
  it("has no errors when every box can be saved", () => {
    expect(readNumbers({ a: ["1", { min: 1 }], b: ["2", { min: 1 }] })).toEqual({
      values: { a: 1, b: 2 },
      errors: null,
    });
  });

  it("names each box that can't, by its key", () => {
    const { errors } = readNumbers({ a: ["", { min: 1 }], b: ["2", { min: 1 }] });
    expect(errors).toEqual({ a: "Type a whole number, 1 or more." });
  });
});
