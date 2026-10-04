import { describe, expect, it } from "vitest";
import { isPressKey, pressedMarker } from "./mapHit.js";

// Two markers 12px apart: their 24px pressable areas overlap, and the right
// one is drawn on top, so the browser hands it every press in the overlap.
const pair = [
  { id: "left", x: 100, y: 100 },
  { id: "right", x: 112, y: 100 },
];

describe("pressedMarker", () => {
  it("gives a press on the middle of a covered dot to that dot", () => {
    expect(pressedMarker(pair, { x: 100, y: 100 }, "right")).toBe("left");
  });

  it("gives a press nearer the covered dot to it", () => {
    expect(pressedMarker(pair, { x: 104, y: 100 }, "right")).toBe("left");
  });

  it("leaves a press nearer the top marker with it", () => {
    expect(pressedMarker(pair, { x: 108, y: 100 }, "right")).toBe("right");
    expect(pressedMarker(pair, { x: 122, y: 100 }, "right")).toBe("right");
  });

  it("leaves a marker with nothing near it alone", () => {
    expect(pressedMarker([{ id: "only", x: 50, y: 50 }], { x: 60, y: 50 }, "only")).toBe("only");
  });

  it("keeps a tie with the marker on top: the party stands on its place", () => {
    const stacked = [
      { id: "place", x: 200, y: 200 },
      { id: "here", x: 200, y: 200 },
    ];
    expect(pressedMarker(stacked, { x: 203, y: 198 }, "here")).toBe("here");
    expect(pressedMarker(stacked, { x: 203, y: 198 }, "place")).toBe("place");
  });

  it("keeps the pressed marker when it is not in the list", () => {
    expect(pressedMarker([], { x: 1, y: 1 }, "gone")).toBe("gone");
  });
});

describe("isPressKey", () => {
  it("is Enter or Space", () => {
    expect(isPressKey({ key: "Enter" })).toBe(true);
    expect(isPressKey({ key: " " })).toBe(true);
  });

  it("is not the keys the map itself answers to", () => {
    for (const key of ["ArrowLeft", "ArrowUp", "+", "-", "=", "Tab", "Escape"]) {
      expect(isPressKey({ key })).toBe(false);
    }
  });

  it("is not a key with a modifier, or one held down", () => {
    expect(isPressKey({ key: "Enter", ctrlKey: true })).toBe(false);
    expect(isPressKey({ key: "Enter", metaKey: true })).toBe(false);
    expect(isPressKey({ key: " ", altKey: true })).toBe(false);
    expect(isPressKey({ key: "Enter", repeat: true })).toBe(false);
  });
});
