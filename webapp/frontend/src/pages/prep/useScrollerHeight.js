/**
 * useScrollerHeight — tells an element how tall the thing it scrolls inside is
 * (#1020), as `--scroller-h` on the element itself.
 *
 * The prep sheet's tool margin sticks beside the sheet and scrolls on its own
 * when a drawer is long. To end inside the screen it has to be no taller than
 * the room it sticks in, and that room is the Book's scroller (`.book__main`),
 * not the window: the app bar, a live bar or a banner, and the footer all
 * come out of the window first, and how much they take changes (a footer that
 * wraps, a banner that appears). CSS has no unit for "my scroller's height"
 * short of making the scroller a size container, which would change how
 * every page inside it lays out. So it is measured, here, and kept in step.
 *
 * Returns `[ref, setRef]`: give `setRef` to the element's `ref`, and read the
 * element from `ref.current` as from any ref. With no scrolling ancestor (the
 * window scrolls), or no ResizeObserver (jsdom), nothing is set and the
 * stylesheet's own fallback stands.
 */

import { useCallback, useRef } from "react";

function scrollerOf(el) {
  for (let at = el.parentElement; at; at = at.parentElement) {
    if (/^(auto|scroll)$/.test(getComputedStyle(at).overflowY)) return at;
  }
  return null;
}

export function useScrollerHeight() {
  const ref = useRef(null);
  const stop = useRef(null);
  const setRef = useCallback((el) => {
    stop.current?.();
    stop.current = null;
    ref.current = el;
    if (!el || typeof ResizeObserver === "undefined") return;
    const scroller = scrollerOf(el);
    if (!scroller) return;
    const measure = () => el.style.setProperty("--scroller-h", `${scroller.clientHeight}px`);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(scroller);
    stop.current = () => observer.disconnect();
  }, []);
  return [ref, setRef];
}
