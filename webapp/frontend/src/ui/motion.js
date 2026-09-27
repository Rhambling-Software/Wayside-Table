/**
 * Motion the reader asked for, and none they did not.
 *
 * The Book's scroller does not glide on its own (AppShell.css says why: a page
 * still moving when a tap's click arrives loses the tap). A jump the reader
 * chose — a Contents entry, an event's "at 1:09:12" — still glides, because
 * that is the one scroll whose travel tells them where they went. So it asks
 * for the glide itself, here, and only when the reader has not asked the
 * system for less motion.
 */

/** The reader has asked for less motion (`prefers-reduced-motion: reduce`). */
export function prefersReducedMotion() {
  return (
    typeof window !== "undefined" &&
    Boolean(window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches)
  );
}

/**
 * Bring `el` into view as a jump the reader asked for: smoothly, or at once
 * for a reader who wants less motion. `block` is `scrollIntoView`'s. Does
 * nothing without an element, or where there is no layout to scroll (jsdom).
 */
export function jumpTo(el, { block = "start" } = {}) {
  el?.scrollIntoView?.({ block, behavior: prefersReducedMotion() ? "auto" : "smooth" });
}
