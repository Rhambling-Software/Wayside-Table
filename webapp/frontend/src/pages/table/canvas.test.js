/**
 * The two pure pieces behind the canvas's edges (IS-326) and the quick note's
 * log (IS-381).
 */

import { offEdges } from "./Board.jsx";
import { logLines } from "./QuickNote.jsx";

describe("offEdges: the cards counted at each edge (IS-326)", () => {
  const boxes = [
    { x: 0, y: 0, w: 240, h: 200 }, // centre 120
    { x: 300, y: 0, w: 240, h: 200 }, // centre 420
    { x: 900, y: 0, w: 240, h: 200 }, // centre 1020
    { x: 1300, y: 0, w: 240, h: 200 }, // centre 1420
  ];

  it("counts what is past the right edge, scrolled to the left", () => {
    expect(offEdges(boxes, { left: 0, width: 800 }, 1)).toEqual({ left: 0, right: 2 });
  });

  it("counts both sides, scrolled to the middle", () => {
    expect(offEdges(boxes, { left: 400, width: 800 }, 1)).toEqual({ left: 1, right: 1 });
  });

  it("counts a card once more than half of it is out of sight", () => {
    // The first card is 0–240; from 130 on, its centre (120) is gone.
    expect(offEdges(boxes.slice(0, 1), { left: 110, width: 800 }, 1).left).toBe(0);
    expect(offEdges(boxes.slice(0, 1), { left: 130, width: 800 }, 1).left).toBe(1);
  });

  it("measures in drawn pixels, which D118's scale makes bigger than stored ones", () => {
    // At 125% the third card's centre is 1275, past a 1200-wide view.
    expect(offEdges(boxes, { left: 0, width: 1200 }, 1).right).toBe(1);
    expect(offEdges(boxes, { left: 0, width: 1200 }, 1.25).right).toBe(2);
  });

  it("counts nothing before the view has been measured", () => {
    expect(offEdges(boxes, null, 1)).toEqual({ left: 0, right: 0 });
    expect(offEdges(boxes, { left: 0, width: 0 }, 1)).toEqual({ left: 0, right: 0 });
  });
});

describe("logLines: the quick note's log (IS-381)", () => {
  it("splits the server's stamp off each line", () => {
    expect(logLines("[1:12:40] Tomás wants a word.\nNo stamp here")).toEqual([
      { at: "1:12:40", text: "Tomás wants a word." },
      { at: null, text: "No stamp here" },
    ]);
  });

  it("keeps the last few lines, and none that are blank", () => {
    const content = ["a", "", "b", "c", "  ", "d", "e", "f", "g"].join("\n");
    expect(logLines(content).map((l) => l.text)).toEqual(["b", "c", "d", "e", "f", "g"]);
  });

  it("is empty for no note", () => {
    expect(logLines(null)).toEqual([]);
    expect(logLines("")).toEqual([]);
  });
});
