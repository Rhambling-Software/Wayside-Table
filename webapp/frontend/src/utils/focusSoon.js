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

/**
 * Whether the keyboard is nowhere: on the document itself, or still in a
 * dialog that has closed (which a browser puts right a moment later).
 */
function focusIsLost() {
  const now = document.activeElement;
  return !now || now === document.body || Boolean(now.closest("dialog:not([open])"));
}

/**
 * The same, but only when the last thing drawn took the focus away with it:
 * someone who has already moved on to another control is left there.
 */
export function focusIfLost(find) {
  focusSoon(() => {
    if (!focusIsLost()) return null;
    return typeof find === "string" ? document.getElementById(find) : find();
  });
}

/**
 * The keyboard's next stop after a row is taken out of a list (#1723).
 *
 * Call it with the button that was pressed, before the row goes; call what it
 * returns once the list has changed, and only if it did. The focus lands on
 * the same button of the row that moved into its place, or of the last row, or
 * on `fallback` (an id, or a function answering an element) when no row has
 * one. The buttons that do the same thing in a list share a `data-rowact`, so
 * a list inside a row can have its own.
 *
 * Someone who has already moved on to another control is left there.
 */
export function rowPlace(button, fallback) {
  const act = button.dataset.rowact;
  const list = button.closest("ul, ol");
  const peers = () => [...(list?.isConnected ? list.querySelectorAll(`[data-rowact="${act}"]`) : [])];
  const at = peers().indexOf(button);
  return () =>
    focusSoon(() => {
      if (!focusIsLost() && document.activeElement !== button) return null;
      const left = peers();
      const next = left[Math.min(Math.max(at, 0), left.length - 1)];
      if (next && !next.disabled) return next;
      return typeof fallback === "string" ? document.getElementById(fallback) : fallback?.();
    });
}
