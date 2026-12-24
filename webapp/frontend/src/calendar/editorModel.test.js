import { fromModel, newFestival, newMoon, problems, sameDefinition, toModel } from "./editorModel.js";
import { HARPTOS, TENDAYS } from "./testCalendars.js";

describe("the editor's model", () => {
  it("round-trips a definition", () => {
    expect(fromModel(toModel(HARPTOS))).toEqual({
      ...HARPTOS,
      months: HARPTOS.months.map((m) => (m.kind ? { ...m } : m)),
    });
    expect(sameDefinition(HARPTOS, HARPTOS)).toBe(true);
  });

  it("places a festival day after the month it names, and keeps reads_as on the right month", () => {
    const model = toModel(HARPTOS);
    const leap = model.extras.find((e) => e.kind === "leap");
    leap.reads_as_id = "alturiak";
    leap.reads_as_day = 29;
    const fest = newFestival(model);
    fest.after = "hammer";
    model.extras.push(fest);
    const out = fromModel(model);
    expect(out.months.map((m) => m.name)).toEqual(["Hammer", "Midwinter", "Festival day", "Alturiak", "Leap Day"]);
    expect(out.months[4].reads_as).toEqual({ month_index: 3, day: 29 });
  });

  it("keeps a moon on the day it was set when months are added before it", () => {
    const model = toModel(HARPTOS);
    const before = fromModel(model).moons[0].full_on;
    model.months = [{ id: "new", name: "New month", days: 10 }, ...model.months];
    const after = fromModel(model).moons[0].full_on;
    expect(before.m).toBe(0);
    expect(after.m).toBe(1);
  });

  it("finds what is wrong before the server is asked", () => {
    const model = toModel(TENDAYS);
    expect(problems(model)).toEqual([]);
    model.months[0].name = "";
    model.months[1].name = "Month 3";
    model.moons.push({ ...newMoon(toModel(TENDAYS)), name: "" });
    const texts = problems(model).map((p) => p.text);
    expect(texts).toContain("Every month and day needs a name.");
    expect(texts).toContain("2 entries are called Month 3.");
    expect(texts).toContain("Every moon needs a name.");
  });

  it("refuses leap years that take too long to repeat, before building their table (#1719)", () => {
    const model = toModel(HARPTOS);
    const leap = model.extras.find((e) => e.kind === "leap");
    // Counted out, this table would have ten thousand million rows: the test would never end.
    leap.rules = [
      { every: 99991, offset: 0, skip: false },
      { every: 99989, offset: 0, skip: true },
    ];
    expect(problems(model)).toEqual([
      { id: leap.id, text: expect.stringMatching(/more than 10,000 years to repeat/), box: "number" },
    ]);
    leap.rules = [
      { every: 4, offset: 0, skip: false },
      { every: 100, offset: 0, skip: true },
      { every: 10000, offset: 0, skip: false },
    ];
    expect(problems(model)).toEqual([]);
  });
});
