/**
 * Which face the table is drawn in (D34, D272): the phone's, when the window is
 * narrow or when it is short and the screen is a touch one — a phone held
 * sideways — and the board otherwise. A short desktop window and a tablet on its
 * side keep the board.
 */

import { renderHook } from "@testing-library/react";
import { NARROW_QUERY, SIDEWAYS_QUERY, usePhone } from "./usePhone.js";

/** What a browser of this size and pointer would answer for our two queries. */
function device({ width, height, coarse }) {
  const answers = {
    [NARROW_QUERY]: width <= 640,
    [SIDEWAYS_QUERY]: height <= 500 && coarse,
  };
  window.matchMedia = (q) => ({
    matches: Boolean(answers[q]),
    addEventListener: () => {},
    removeEventListener: () => {},
    addListener: () => {},
    removeListener: () => {},
  });
}

describe("usePhone", () => {
  const before = window.matchMedia;
  afterEach(() => {
    window.matchMedia = before;
  });
  const face = (d) => {
    device(d);
    return renderHook(() => usePhone()).result.current;
  };

  it.each([
    ["a phone upright, 390 x 844", { width: 390, height: 844, coarse: true }, true],
    ["a phone on its side, 844 x 390 touch", { width: 844, height: 390, coarse: true }, true],
    ["a large phone on its side, 932 x 430 touch", { width: 932, height: 430, coarse: true }, true],
    ["a short desktop window, 844 x 390 with a mouse", { width: 844, height: 390, coarse: false }, false],
    ["a tablet on its side, 1180 x 820 touch", { width: 1180, height: 820, coarse: true }, false],
    ["a small tablet on its side, 1133 x 744 touch", { width: 1133, height: 744, coarse: true }, false],
    ["a desktop, 1440 x 900", { width: 1440, height: 900, coarse: false }, false],
    ["a narrow desktop window, 600 x 900 with a mouse", { width: 600, height: 900, coarse: false }, true],
  ])("%s", (_name, d, phone) => {
    expect(face(d)).toBe(phone);
  });
});
