/**
 * Whether the GM's table is on a phone (D34): the width the kit's container
 * query draws the phone form at (`@container app (max-width: 640px)`).
 *
 * The kit switches *styles* on the container, never on a prop. The GM's phone
 * face is not a restyle, though — it is a different set of things, with no
 * board at all — and drawing both and hiding one would put every control on
 * the page twice for anything that does not read CSS. Table mode's `.app` is
 * the whole viewport, so the viewport's width is the container's.
 *
 * **A phone held sideways is a phone (D272, #1020).** At 844x390 the width
 * alone would hand it the desktop board in 390px of height, so a short *touch*
 * screen gets the phone face too: `(max-height: 500px) and (pointer: coarse)`.
 * 500px is above the tallest phone on its side (430px, a large iPhone) and
 * below the shortest tablet (an iPad mini is 744px), and the Board's own
 * minimum (the stage plus a card row) does not fit under it. A desktop window
 * that is merely short has a fine pointer and keeps the board.
 *
 * This is the one place the choice is made. `TableFrame` puts the answer on
 * the frame as `data-face="phone"`, and TableMode.css keys every phone rule to
 * that, so the markup and the stylesheet cannot disagree (a container query
 * cannot see a pointer or a height). The two queries are read separately so
 * each is a plain string a test can answer.
 */

import { useSyncExternalStore } from "react";

export const NARROW_QUERY = "(max-width: 640px)";
export const SIDEWAYS_QUERY = "(max-height: 500px) and (pointer: coarse)";
const QUERIES = [NARROW_QUERY, SIDEWAYS_QUERY];

const canMatch = () => typeof window !== "undefined" && typeof window.matchMedia === "function";
const lists = () => (canMatch() ? QUERIES.map((q) => window.matchMedia(q)) : []);

function subscribe(onChange) {
  const mqs = lists();
  const offs = mqs.map((mq) => {
    if (mq.addEventListener) {
      mq.addEventListener("change", onChange);
      return () => mq.removeEventListener("change", onChange);
    }
    mq.addListener?.(onChange);
    return () => mq.removeListener?.(onChange);
  });
  return () => offs.forEach((off) => off());
}

/** Narrow, or short on a touch screen. */
export const isPhoneView = () => lists().some((mq) => Boolean(mq?.matches));

export function usePhone() {
  return useSyncExternalStore(subscribe, isPhoneView, () => false);
}
