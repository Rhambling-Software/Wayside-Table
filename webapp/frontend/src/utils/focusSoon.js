/**
 * Move the keyboard to something once the change just made has been drawn.
 *
 * For a control that leaves the page when it is pressed: without this the
 * focus falls to the top of the document, and the next Tab starts over
 * (WCAG 2.4.3, #1686). `find` runs after the draw, so it can look for what
 * took the control's place. Nothing found, nothing moved.
 *
 * Two frames, not a zero timeout: a change made after an `await` may not be
 * drawn yet when that timer fires, and a closing Modal hands the focus back
 * to its opener just after the draw. This has to come after both.
 */
export function focusSoon(find) {
  requestAnimationFrame(() =>
    requestAnimationFrame(() => {
      const el = typeof find === "string" ? document.getElementById(find) : find();
      el?.focus();
    }),
  );
}
