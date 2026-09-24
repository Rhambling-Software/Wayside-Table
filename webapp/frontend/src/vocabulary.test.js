import { sessionLabel } from "./vocabulary.js";

describe("sessionLabel (#760, D86)", () => {
  it("names a session by its number", () => {
    expect(sessionLabel({ number: 14, title: "The Amberwake Council" })).toBe("Session 14");
  });

  it("reads a number of 0 as a number, not as a missing one", () => {
    // No session is ever numbered 0, but `!number` is the bug this guards.
    expect(sessionLabel({ number: 0, title: "The Salt Marshal" })).toBe("Session 0");
  });

  it("falls back to the title only when there is no number", () => {
    // An old cached response from before the number existed.
    expect(sessionLabel({ title: "The Salt Marshal" })).toBe("The Salt Marshal");
    expect(sessionLabel({ number: null, title: "The Salt Marshal" })).toBe("The Salt Marshal");
  });

  it("says Session when it has nothing else to go on", () => {
    expect(sessionLabel({ number: null, title: "" })).toBe("Session");
    expect(sessionLabel(null)).toBe("Session");
    expect(sessionLabel(undefined)).toBe("Session");
  });
});
