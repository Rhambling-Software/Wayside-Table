/**
 * Where cards go on the GM's board when nobody has put them anywhere (#980):
 * the cards never placed, packed; and a card added at the table, beside the
 * last card on screen.
 */

import { DEFAULT_H, DEFAULT_W } from "./cardKinds.js";
import { GAP, ORIGIN, collides, layoutBoard, lowestFree, placeNew } from "./placement.js";

const at = (x, y, w = DEFAULT_W, h = DEFAULT_H) => ({ position: { x, y, w, h } });
const loose = () => ({ position: {} });
const COL = DEFAULT_W + GAP;
const ROW = DEFAULT_H + GAP;

const overlapFree = (boxes) => {
  for (let i = 0; i < boxes.length; i += 1) {
    for (let j = i + 1; j < boxes.length; j += 1) {
      if (collides(boxes[i], boxes[j])) return false;
    }
  }
  return true;
};

describe("layoutBoard: the cards nobody placed are packed", () => {
  it("fills four columns, then the next row, with one gap between", () => {
    const boxes = layoutBoard(Array.from({ length: 5 }, loose));
    expect(boxes.map(({ x, y }) => [x, y])).toEqual([
      [ORIGIN, ORIGIN],
      [ORIGIN + COL, ORIGIN],
      [ORIGIN + 2 * COL, ORIGIN],
      [ORIGIN + 3 * COL, ORIGIN],
      [ORIGIN, ORIGIN + ROW],
    ]);
  });

  it("never moves a card the GM placed", () => {
    const cards = [at(900, 700), loose(), at(40, 40, 300, 150)];
    const boxes = layoutBoard(cards);
    expect(boxes[0]).toEqual({ x: 900, y: 700, w: DEFAULT_W, h: DEFAULT_H });
    expect(boxes[2]).toEqual({ x: 40, y: 40, w: 300, h: 150 });
  });

  it("fills the gaps around placed cards instead of leaving a slot per card", () => {
    // Twenty cards placed well away from the corner, then one never placed.
    // The old cascade put it in slot 21 — six rows down; now it takes the
    // first free spot, at the top-left.
    const placed = Array.from({ length: 20 }, (_, i) => at(2000 + (i % 4) * COL, 24 + Math.floor(i / 4) * ROW));
    const boxes = layoutBoard([...placed, loose()]);
    expect(boxes[20]).toMatchObject({ x: ORIGIN, y: ORIGIN });
  });

  it("goes round a placed card, never onto it", () => {
    const cards = [at(ORIGIN, ORIGIN), loose(), loose(), loose(), loose()];
    const boxes = layoutBoard(cards);
    expect(overlapFree(boxes)).toBe(true);
    // The first row still has room for three beside the placed one.
    expect(boxes.slice(1, 4).every((b) => b.y === ORIGIN)).toBe(true);
    expect(boxes[4]).toMatchObject({ x: ORIGIN, y: ORIGIN + ROW });
  });

  it("packs under a short card rather than starting a new row below the tall ones", () => {
    const cards = [at(ORIGIN, ORIGIN, DEFAULT_W, 100), at(ORIGIN + COL, ORIGIN, DEFAULT_W, 600)];
    const boxes = layoutBoard([...cards, loose(), loose(), loose()]);
    // Columns 3 and 4 first (top row), then under the short card in column 1.
    expect(boxes[2]).toMatchObject({ x: ORIGIN + 2 * COL, y: ORIGIN });
    expect(boxes[3]).toMatchObject({ x: ORIGIN + 3 * COL, y: ORIGIN });
    expect(boxes[4]).toMatchObject({ x: ORIGIN, y: ORIGIN + 100 + GAP });
  });

  it("is stable: a card added in a free spot does not shuffle the packed ones", () => {
    const cards = Array.from({ length: 6 }, loose);
    const before = layoutBoard(cards);
    const spot = placeNew(before, { left: 0, top: 0, width: 1400, height: 900 });
    const after = layoutBoard([...cards, { position: spot }]);
    expect(after.slice(0, 6)).toEqual(before);
  });

  it("keeps the packed cards still while one is in hand", () => {
    const cards = [loose(), loose(), loose()];
    const before = layoutBoard(cards);
    // The first card, picked up and dragged somewhere else entirely.
    const dragged = [{ id: "a", position: { ...before[0], x: 3000 } }, ...cards.slice(1)];
    const holding = layoutBoard(dragged, { id: "a", box: before[0] });
    expect(holding.slice(1)).toEqual(before.slice(1));
    expect(holding[0].x).toBe(3000);
  });
});

describe("lowestFree", () => {
  it("jumps past what it hits to the first free spot in that column", () => {
    const obstacles = [
      { x: 0, y: 0, w: 100, h: 100 },
      { x: 0, y: 116, w: 100, h: 50 },
    ];
    expect(lowestFree(0, 100, 100, obstacles, 0)).toBe(166 + GAP);
    expect(lowestFree(200, 100, 100, obstacles, 0)).toBe(0);
  });
});

describe("placeNew: a card added at the table", () => {
  const view = { left: 0, top: 0, width: 1400, height: 900 };

  it("goes to the right of the last card on screen", () => {
    const boxes = layoutBoard([at(ORIGIN, ORIGIN), at(ORIGIN + COL, ORIGIN)]);
    expect(placeNew(boxes, view)).toEqual({ x: ORIGIN + 2 * COL, y: ORIGIN, w: DEFAULT_W, h: DEFAULT_H });
  });

  it("goes under it when there is no room to its right on screen", () => {
    const boxes = [{ x: 1100, y: 100, w: DEFAULT_W, h: DEFAULT_H }];
    expect(placeNew(boxes, view)).toMatchObject({ x: 1100, y: 100 + DEFAULT_H + GAP });
  });

  it("ignores cards off screen when choosing which to go beside", () => {
    const boxes = [
      { x: 100, y: 100, w: DEFAULT_W, h: DEFAULT_H },
      // The last card on the shelf, but far down the board.
      { x: 100, y: 3000, w: DEFAULT_W, h: DEFAULT_H },
    ];
    expect(placeNew(boxes, view)).toMatchObject({ x: 100 + DEFAULT_W + GAP, y: 100 });
  });

  it("works in the scrolled view's own coordinates", () => {
    const boxes = [{ x: 2000, y: 1500, w: DEFAULT_W, h: DEFAULT_H }];
    const scrolled = { left: 1800, top: 1400, width: 1400, height: 900 };
    expect(placeNew(boxes, scrolled)).toMatchObject({ x: 2000 + DEFAULT_W + GAP, y: 1500 });
  });

  it("never lands on another card", () => {
    // The last card on screen is the first one; the card to its right is
    // where "beside it" would have gone.
    const boxes = [
      { x: ORIGIN + COL, y: ORIGIN, w: DEFAULT_W, h: DEFAULT_H },
      { x: ORIGIN, y: ORIGIN + ROW, w: DEFAULT_W, h: DEFAULT_H },
      { x: ORIGIN, y: ORIGIN, w: DEFAULT_W, h: DEFAULT_H },
    ];
    const spot = placeNew(boxes, view);
    expect(overlapFree([...boxes, spot])).toBe(true);
    // Its right was taken, so under it: also taken; so the first free spot.
    expect(spot).toMatchObject({ x: ORIGIN + 2 * COL, y: ORIGIN });
  });

  it("takes the first free spot on screen when the last card is boxed in", () => {
    // A row across a narrow view, the last card at its right end with its
    // right off screen and a card already under it.
    const row = [0, 1, 2].map((i) => ({ x: ORIGIN + i * COL, y: ORIGIN, w: DEFAULT_W, h: DEFAULT_H }));
    const boxes = [row[0], row[1], { x: ORIGIN + 2 * COL, y: ORIGIN + ROW, w: DEFAULT_W, h: DEFAULT_H }, row[2]];
    const narrow = { left: 0, top: 0, width: ORIGIN + 3 * COL, height: 900 };
    expect(placeNew(boxes, narrow)).toMatchObject({ x: ORIGIN, y: ORIGIN + ROW });
  });

  it("goes below the screen, in the same stretch of board, when the screen is full", () => {
    const view2 = { left: 0, top: 0, width: ORIGIN + 2 * COL, height: ROW + ORIGIN };
    const boxes = [
      { x: ORIGIN, y: ORIGIN, w: DEFAULT_W, h: DEFAULT_H },
      { x: ORIGIN + COL, y: ORIGIN, w: DEFAULT_W, h: DEFAULT_H },
      { x: ORIGIN, y: ORIGIN + ROW, w: DEFAULT_W, h: DEFAULT_H },
      { x: ORIGIN + COL, y: ORIGIN + ROW, w: DEFAULT_W, h: DEFAULT_H },
    ];
    const spot = placeNew(boxes, view2);
    expect(overlapFree([...boxes, spot])).toBe(true);
    expect(spot.x).toBeLessThan(view2.width);
    expect(spot.y).toBe(ORIGIN + 2 * ROW);
  });

  it("starts at the corner of an empty view", () => {
    expect(placeNew([], view)).toMatchObject({ x: ORIGIN, y: ORIGIN });
    expect(placeNew([], { left: 500, top: 300, width: 1000, height: 800 })).toMatchObject({
      x: 500 + GAP,
      y: 300 + GAP,
    });
  });

  it("only goes beside a card in the scene on show", () => {
    const boxes = [
      { x: 100, y: 100, w: DEFAULT_W, h: DEFAULT_H },
      { x: 100, y: 500, w: DEFAULT_W, h: DEFAULT_H }, // another scene's, faded
    ];
    const spot = placeNew(boxes, view, { shown: [true, false] });
    expect(spot).toMatchObject({ x: 100 + DEFAULT_W + GAP, y: 100 });
  });

  it("says nothing before the board has been measured", () => {
    expect(placeNew([], null)).toBeNull();
    expect(placeNew([], { left: 0, top: 0, width: 0, height: 0 })).toBeNull();
  });
});
