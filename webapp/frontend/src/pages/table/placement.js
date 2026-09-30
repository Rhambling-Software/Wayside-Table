/**
 * Where cards go on the GM's board when nobody has put them anywhere (#980).
 *
 * Two questions, both answered in stored pixels (D118) and both pure, so the
 * board and its tests ask them the same way:
 *
 * - **A card never placed** (`layoutBoard`). It used to cascade by its index
 *   in the whole shelf — four to a row, a slot per card whether or not that
 *   card had been moved by hand — so a shelf whose first twenty cards had been
 *   placed drew its twenty-first in slot twenty-one, far down the board, with
 *   a field of empty slots above it. Now the cards nobody placed are packed:
 *   each goes in the first free spot in reading order, four columns wide,
 *   around the cards the GM did place, which never move (#235).
 *
 *   The result is **stable**. Each column's spot is the lowest free one, which
 *   does not depend on what else is on the board beyond what it collides
 *   with; so a card added somewhere that was free does not shuffle the cards
 *   already drawn, and the same shelf lays out the same whichever scene is
 *   showing (the whole shelf is laid out, not what is on show).
 * - **A card added now** (`placeNew`), a note written or a card added from
 *   Find: next to the last card in the part of the board on screen — to its
 *   right, else under it — and failing that the first free spot on screen,
 *   and failing that the first free spot below, in the same stretch of board.
 *   Never on top of another card.
 */

import { DEFAULT_H, DEFAULT_W } from "./cardKinds.js";

/** Room between two cards, and from the board's corner. */
export const GAP = 16;
export const ORIGIN = 24;
/** How many columns the cards nobody placed are packed into. */
export const COLUMNS = 4;
/** Where the packed columns stop. */
export const ROW_RIGHT = ORIGIN + COLUMNS * (DEFAULT_W + GAP);

const num = (v) => typeof v === "number" && Number.isFinite(v);

/** The card's stored box, or null when it has never been placed. */
export function storedBox(card) {
  const p = card?.position || {};
  if (!num(p.x) || !num(p.y)) return null;
  return { x: p.x, y: p.y, w: num(p.w) ? p.w : DEFAULT_W, h: num(p.h) ? p.h : DEFAULT_H };
}

/** Whether two boxes come closer than `GAP` to each other. */
export function collides(a, b) {
  return (
    a.x < b.x + b.w + GAP && b.x < a.x + a.w + GAP && a.y < b.y + b.h + GAP && b.y < a.y + a.h + GAP
  );
}

const freeOf = (box, obstacles) => !obstacles.some((o) => collides(box, o));

/**
 * The lowest `y` at or below `from` where a `w` × `h` box at `x` touches
 * nothing. Each collision jumps past the card it hit, so this is the true
 * lowest free spot in that column, not the nearest point of some grid.
 */
export function lowestFree(x, w, h, obstacles, from) {
  let y = from;
  for (;;) {
    let next = null;
    for (const o of obstacles) {
      if (collides({ x, y, w, h }, o)) next = Math.max(next ?? -Infinity, o.y + o.h + GAP);
    }
    if (next === null) return y;
    y = next;
  }
}

/**
 * Every card's box, in the order given: a placed card where it was put, and
 * one never placed packed into the first free spot around them.
 *
 * `held` is a card in hand — `{ id, box }`, where it was when it was picked
 * up. The others are packed around *that* box until it is dropped, so a card
 * dragged across the board does not push the packed ones about under it; it
 * is still drawn wherever it is now.
 */
export function layoutBoard(cards, held = null) {
  const boxes = cards.map(storedBox);
  const taken = cards
    .map((card, i) => (held && card?.id === held.id ? held.box : boxes[i]))
    .filter(Boolean);
  cards.forEach((card, i) => {
    if (boxes[i]) return;
    if (held && card?.id === held.id) {
      boxes[i] = held.box;
      return;
    }
    const p = card?.position || {};
    const w = num(p.w) ? p.w : DEFAULT_W;
    const h = num(p.h) ? p.h : DEFAULT_H;
    let best = null;
    for (let c = 0; c < COLUMNS; c += 1) {
      const x = ORIGIN + c * (DEFAULT_W + GAP);
      // A card wider than a column still gets the first one.
      if (c > 0 && x + w > ROW_RIGHT) break;
      const y = lowestFree(x, w, h, taken, ORIGIN);
      if (!best || y < best.y) best = { x, y, w, h };
    }
    boxes[i] = best;
    taken.push(best);
  });
  return boxes;
}

const within = (b, view) =>
  b.x < view.left + view.width && b.x + b.w > view.left && b.y < view.top + view.height && b.y + b.h > view.top;

/**
 * Where a card added now goes: `{ x, y, w, h }`, or null with no view to
 * judge by (a board not laid out yet, or no board at all).
 *
 * @param boxes  every card's box on the board (`layoutBoard`), in shelf order
 * @param view   the part of the board on screen, stored px: `{left, top, width, height}`
 * @param shown  optional: which boxes count as "in the view" for the card to go
 *               beside (the scene on show); every box is still in the way
 */
export function placeNew(boxes, view, { shown, w = DEFAULT_W, h = DEFAULT_H } = {}) {
  if (!view || !(view.width > 0) || !(view.height > 0)) return null;
  const obstacles = boxes.filter(Boolean);
  const left = Math.max(ORIGIN, view.left + GAP);
  const top = Math.max(ORIGIN, view.top + GAP);
  const right = Math.max(left + w, view.left + view.width - GAP);
  const bottom = view.top + view.height;
  const fits = (b) => b.x >= left && b.x + b.w <= right && b.y >= top && b.y < bottom;
  const at = (x, y) => ({ x: Math.round(x), y: Math.round(y), w, h });

  // Beside the last card on screen: to its right, else under it.
  let anchor = null;
  for (let i = boxes.length - 1; i >= 0; i -= 1) {
    const b = boxes[i];
    if (!b || (shown && !shown[i])) continue;
    if (within(b, view)) {
      anchor = b;
      break;
    }
  }
  if (anchor) {
    for (const spot of [
      at(anchor.x + anchor.w + GAP, anchor.y),
      at(anchor.x, anchor.y + anchor.h + GAP),
    ]) {
      if (fits(spot) && freeOf(spot, obstacles)) return spot;
    }
  }

  // Else the first free spot on screen, reading across and down; and if the
  // screen is full, the first one below it in the same stretch of board.
  const xs = [left, ...obstacles.map((o) => o.x + o.w + GAP)].filter((x) => x >= left && x + w <= right);
  let best = null;
  for (const x of xs) {
    const y = lowestFree(x, w, h, obstacles, top);
    if (!best || y < best.y || (y === best.y && x < best.x)) best = { x, y };
  }
  return at(best.x, best.y);
}
