import { turnLines } from "./turns.js";

const fight = (over = {}) => ({
  active: true,
  source: "quest_board",
  round: 3,
  current: "a",
  entries: [
    { id: "a", name: "Ossian Vale" },
    { id: "b", name: "Wren Halloway" },
  ],
  ...over,
});

describe("turnLines", () => {
  it("says the round, whose turn and who is next", () => {
    expect(turnLines(fight())).toEqual({ headline: "Round 3 · Ossian Vale’s turn", next: "Next: Wren Halloway" });
  });
  it("wraps to the first after the last", () => {
    expect(turnLines(fight({ current: "b" })).next).toBe("Next: Ossian Vale");
  });
  it("has no next line for a fight of one, and no whose-turn when current is unset or hidden", () => {
    expect(turnLines(fight({ entries: [{ id: "a", name: "Ossian Vale" }] })).next).toBeNull();
    expect(turnLines(fight({ current: null }))).toEqual({ headline: "Round 3", next: null });
  });
  it("is nothing when no fight runs", () => {
    expect(turnLines({ active: false })).toBeNull();
    expect(turnLines(null)).toBeNull();
  });
});
