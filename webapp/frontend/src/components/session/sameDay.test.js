import { alsoThatDay } from "./sameDay.js";

const at = (day, hour) => new Date(2030, 9, day, hour, 0).toISOString();
const s = (id, number, day, hour, status = "confirmed") => ({
  id,
  number,
  title: null,
  status,
  confirmed_time: at(day, hour),
});

describe("alsoThatDay (D299)", () => {
  it("names the other session on the same local day, on each of them", () => {
    const out = alsoThatDay([s("a", 15, 20, 18), s("b", 16, 20, 20), s("c", 17, 27, 20)]);
    expect(out.get("a")).toEqual(["Session 16"]);
    expect(out.get("b")).toEqual(["Session 15"]);
    expect(out.has("c")).toBe(false);
  });

  it("says nothing when no day is shared", () => {
    expect(alsoThatDay([s("a", 15, 6, 20), s("b", 16, 20, 20)]).size).toBe(0);
  });

  it("does not count a cancelled or played session, or one with no time", () => {
    const out = alsoThatDay([
      s("a", 15, 20, 18),
      s("b", 16, 20, 20, "cancelled"),
      s("c", 17, 20, 21, "completed"),
      { id: "d", number: 18, status: "proposed", confirmed_time: null },
    ]);
    expect(out.size).toBe(0);
  });
});
