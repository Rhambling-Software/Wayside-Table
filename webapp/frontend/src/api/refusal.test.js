import { refusalText } from "./refusal.js";

describe("refusalText (#1681)", () => {
  it("gives a route's own sentence as it is", () => {
    expect(refusalText("That name is taken.")).toBe("That name is taken.");
  });

  it("gives a validator's sentence without the validator's label", () => {
    expect(refusalText([{ type: "value_error", loc: ["body"], msg: "Value error, A scene needs a name." }])).toBe(
      "A scene needs a name.",
    );
  });

  it("says which field is over its limit, and what the limit is", () => {
    const item = { type: "string_too_long", loc: ["body", "display_name"], msg: "String should have at most 100 characters", ctx: { max_length: 100 } };
    expect(refusalText([item])).toBe("Display name: use at most 100 characters.");
    expect(refusalText([{ type: "less_than_equal", loc: ["body", "level"], ctx: { le: 20 } }])).toBe(
      "Level: the highest is 20.",
    );
  });

  it("takes the first item that can be read", () => {
    expect(
      refusalText([
        { type: "missing", loc: ["body", "x"], msg: "Field required" },
        { type: "value_error", msg: "Value error, A post needs something in it." },
      ]),
    ).toBe("A post needs something in it.");
  });

  it.each([
    ["nothing", undefined],
    ["an empty sentence", " "],
    ["an empty list", []],
    ["words about our own fields", [{ type: "value_error", msg: "Value error, Send scene_id or scene, not both." }]],
    ["a validator's half sentence", [{ type: "value_error", msg: "Value error, a name cannot be blank" }]],
    ["a type message", [{ type: "int_parsing", loc: ["body", "level"], msg: "Input should be a valid integer" }]],
    ["a limit on a place in a list", [{ type: "string_too_long", loc: ["body", 3], ctx: { max_length: 5 } }]],
    ["an object", { code: 3 }],
  ])("says nothing for %s", (_what, detail) => {
    expect(refusalText(detail)).toBeNull();
  });
});
