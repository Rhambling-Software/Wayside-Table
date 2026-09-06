import { soonestFirst } from "./sessionOrder.js";

describe("soonestFirst", () => {
  it("puts the nearest confirmed_time first, whatever order the API sent", () => {
    // The shape #302 is about: a recurring series materialises its occurrences
    // in date order, so newest-created (which is how the API sorts) is the one
    // furthest in the future.
    const apiOrder = [
      { id: "week4", confirmed_time: "2026-10-01T18:00:00Z" },
      { id: "week3", confirmed_time: "2026-09-24T18:00:00Z" },
      { id: "week2", confirmed_time: "2026-09-17T18:00:00Z" },
      { id: "week1", confirmed_time: "2026-09-10T18:00:00Z" },
    ];

    expect(soonestFirst(apiOrder).map((s) => s.id)).toEqual([
      "week1",
      "week2",
      "week3",
      "week4",
    ]);
  });

  it("sends undated sessions to the back, in their original order", () => {
    const sessions = [
      { id: "someday" },
      { id: "soon", confirmed_time: "2026-09-10T18:00:00Z" },
      { id: "maybe", confirmed_time: null },
      { id: "later", confirmed_time: "2026-09-17T18:00:00Z" },
    ];

    expect(soonestFirst(sessions).map((s) => s.id)).toEqual([
      "soon",
      "later",
      "someday",
      "maybe",
    ]);
  });

  it("does not mutate its input, and tolerates nothing at all", () => {
    const sessions = [
      { id: "b", confirmed_time: "2026-09-17T18:00:00Z" },
      { id: "a", confirmed_time: "2026-09-10T18:00:00Z" },
    ];

    soonestFirst(sessions);

    expect(sessions.map((s) => s.id)).toEqual(["b", "a"]);
    expect(soonestFirst(undefined)).toEqual([]);
    expect(soonestFirst([])).toEqual([]);
  });
});
