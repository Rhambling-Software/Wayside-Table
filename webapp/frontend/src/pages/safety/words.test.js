import {
  firstName,
  flagTitle,
  gmNamesOf,
  gmsAnd,
  gmsOr,
  nobodyCanSee,
  sentOn,
  whoChangesIt,
} from "./words.js";

const MEMBERS = [
  { user_id: "u-dana", display_name: "Dana Whitlock", role: "gm" },
  { user_id: "u-priya", display_name: "Priya Raghunathan", role: "player" },
  { user_id: "u-tomas", display_name: "Tomás Ferreira", role: "gm" },
];

describe("naming the GMs (T10(a))", () => {
  it("names every GM by first name, in the list's order", () => {
    expect(gmNamesOf(MEMBERS)).toEqual(["Dana", "Tomás"]);
    expect(gmNamesOf(MEMBERS, { except: "u-dana" })).toEqual(["Tomás"]);
    expect(gmNamesOf(null)).toEqual([]);
    expect(firstName("  Ines  Marlow ")).toBe("Ines");
  });

  it("says one, two, or “the GMs” beyond two", () => {
    expect(gmsAnd(["Dana"])).toBe("Dana");
    expect(gmsAnd(["Dana", "Tomás"])).toBe("Dana and Tomás");
    expect(gmsAnd(["Dana", "Tomás", "Ade"])).toBe("the GMs");
    expect(gmsAnd([])).toBeNull();
    expect(gmsOr(["Dana", "Tomás"])).toBe("Dana or Tomás");
    expect(gmsOr(["Dana", "Tomás", "Ade"])).toBe("the GMs");
  });

  it("keeps the drawn words, with every GM in them (T3(a))", () => {
    expect(nobodyCanSee(["Dana"])).toBe("No name is stored with it, ever. Not even Dana can see who sent it.");
    expect(nobodyCanSee(["Dana", "Tomás"])).toBe(
      "No name is stored with it, ever. Not even Dana or Tomás can see who sent it.",
    );
    expect(nobodyCanSee([])).toBe("No name is stored with it, ever. Nobody can see who sent it.");
    expect(flagTitle(["Dana"])).toBe("Flag something to Dana");
    expect(flagTitle(["Dana", "Tomás"])).toBe("Flag something to Dana and Tomás");
    expect(flagTitle([])).toBe("Flag something to the GMs");
  });

  it("says who changes the lists, to a player and to a GM", () => {
    expect(whoChangesIt({ gm: false, names: ["Dana"] })).toBe("only Dana changes it");
    expect(whoChangesIt({ gm: false, names: ["Dana", "Tomás"] })).toBe("only Dana and Tomás change it");
    expect(whoChangesIt({ gm: false, names: [] })).toBe("only a GM can change it");
    expect(whoChangesIt({ gm: true, names: [] })).toBe("you change it");
    expect(whoChangesIt({ gm: true, names: ["Tomás"] })).toBe("you and Tomás change it");
    expect(whoChangesIt({ gm: true, names: ["A", "B", "C"] })).toBe("you and the other GMs change it");
  });
});

describe("sentOn — a day, never a time (T3(a))", () => {
  // A Saturday, mid-afternoon.
  const now = new Date(2026, 8, 26, 15, 30);

  it("says today, yesterday, then the weekday within the week", () => {
    expect(sentOn("2026-09-26", now)).toBe("today");
    expect(sentOn("2026-09-25", now)).toBe("yesterday");
    expect(sentOn("2026-09-22", now)).toBe(new Date(2026, 8, 22).toLocaleDateString(undefined, { weekday: "long" }));
  });

  it("says the date beyond a week, with the year only when it is another one", () => {
    expect(sentOn("2026-09-08", now)).toBe(
      new Date(2026, 8, 8).toLocaleDateString(undefined, { day: "numeric", month: "long" }),
    );
    expect(sentOn("2025-12-30", now)).toMatch(/2025/);
    expect(sentOn(null, now)).toBeNull();
    expect(sentOn("not a day", now)).toBeNull();
  });
});
